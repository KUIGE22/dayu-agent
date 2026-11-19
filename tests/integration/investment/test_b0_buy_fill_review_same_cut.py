"""让实际 Q0 BUY 结算、同单位模型费用和人工确认在一个合成截面相交。"""

from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from json import loads
from time import sleep
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.contracts.agent_execution import (
    NativeDocumentV1,
    _envelope_identity_v1,
    build_result_envelope_v1,
    parse_receipt_set_v1,
)
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import AttemptReceiptOutcome, JobCompletion, parse_canonical_document
from dayu.investment.domain.portfolio_performance import PortfolioMetricInputsV1, PortfolioMetricValuedPointV1
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_combined_public_deployment as deployment
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_common_outcome_cut as native_cut
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_native_assessment_lineage as assessment
from tests.integration.investment import test_b0_native_cost_population as population
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.o28_research_parent import (
    Row,
    commit_generic_fixture,
    enqueue_and_reserve,
    install_fixture_research_routines,
    seed_bound_research_invocation,
    seed_invocation_result,
)
from tests.integration.investment.settled_observation_fixture import (
    install_settled_observation_fixture,
    observe_settled_checkpoint,
)
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_staged_o15_research_owner_coinstall import (
    install_research_owner_coinstall_fixture,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_OPENING_AT = phase._STAMP + timedelta(seconds=runtime._OPENING.ordinal)
_READ_MARK = text(f"""
    WITH retained AS (
        SELECT r.*, pg_catalog.convert_from(r.operation_bytes,'UTF8')::json
                    ->'simulation_intent'->'simulation_artifact' AS intent
        FROM {fill._RETAINED} r WHERE r.tenant_id=:tenant AND r.request_id=:request
    )
    SELECT a.artifact_content_sha256, a.inline_bytes, r.intent->'document',
           (pg_catalog.convert_from(a.inline_bytes,'UTF8')::json
               ->'market'->'quote'->>'price_minor')::bigint,
           pg_catalog.convert_from(a.inline_bytes,'UTF8')::json->'market'->'quote'->'currency_unit'->>'currency'
    FROM retained r JOIN dayu_platform.quant_artifacts a
      ON a.tenant_id=r.tenant_id AND a.artifact_id=(r.intent->>'artifact_id')::uuid
      AND a.artifact_version=(r.intent->>'artifact_version')::bigint
      AND a.artifact_content_sha256=r.intent->>'artifact_content_sha256'
    WHERE a.schema_name='investment.shadow-buy-simulation-intent' AND a.schema_version=1
      AND a.state='SEALED' AND a.content_mode='INLINE'
""")
_COST_CUT = text(f"""
    SELECT k.* FROM dayu_platform.model_cost_knowledge_cuts k
    JOIN dayu_platform.model_cost_sets s USING ({
    ", ".join(
        (
            *three._EXPERIMENT,
            *single._COST_KEY,
            "cost_knowledge_cut_id",
            "cost_knowledge_cut_version",
            "cost_knowledge_cut_sha256",
        )
    )
})
    WHERE s.tenant_id=:tenant_id AND s.cost_set_id=:cost_set_id AND s.cost_set_sha256=:cost_set_sha256
""")
_READ_CUTS = text(f"""
    SELECT c.arm_code,c.cut_transaction_snapshot_xid,c.cut_observed_at,q.cost_cutoff_at,
           q.ledger_cut_manifest_root_sha256
    FROM dayu_platform.common_outcome_snapshots q
    JOIN dayu_platform.common_outcome_ledger_cuts c USING ({", ".join(ledger._BOUNDARY)})
    WHERE q.tenant_id=:tenant_id AND q.outcome_snapshot_id=:outcome_snapshot_id
    ORDER BY {three._ARM_ORDER}
""")
_ACKNOWLEDGED_BILLING = text(f"""
    SELECT i.bs_invocation_id,i.bs_cost_resolution_sha256,i.bs_match_sha256,
           i.bs_effective_cost_basis,i.bs_billing_status
    FROM {human.review._ACTION} a
    JOIN dayu_platform.human_decision_brief_input_items i USING ({", ".join(human.review._TARGET_KEY)})
    WHERE a.tenant_id=:tenant AND a.operation_id=:operation AND i.source_kind='BILLING_STATUS'
""")
_Q0_ECONOMIC_TIMES = text(f"""
    SELECT r.authority_commit_ordinal, r.economic_operation_kind, r.created_at,
           array_agg(tx.created_at ORDER BY tx.economic_transaction_ordinal)
    FROM dayu_platform.shadow_projection_receipts r
    JOIN dayu_platform.shadow_ledger_transactions tx USING ({", ".join(genesis._IDENTITY)})
    WHERE {" AND ".join(f"r.{key}=:{key}" for key in genesis._IDENTITY)}
      AND r.subject_kind='ECONOMIC_COMMIT' AND r.authority_commit_ordinal BETWEEN 1 AND :economic_commit_ordinal
      AND (tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256)
        = (r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
    GROUP BY r.authority_commit_ordinal,r.economic_operation_kind,r.created_at
    ORDER BY r.authority_commit_ordinal
""")


def _seed_cut_source(conn: Connection, proposal: Row, captures: dict[str, JsonValue | bytes], *, due: datetime) -> None:
    """在发布前为合成策略设置可覆盖开仓到 T1 截面的整数窗口。

    Args:
        conn: 隔离管理写事务。
        proposal: 当前执行的实际合成提案键。
        captures: 即将发布的合成模拟配置来源。
        due: 实际数据库时钟上的下一市场开盘时间。
    Returns:
        无。
    Raises:
        AssertionError: 当前隔离策略不是唯一行。
        DBAPIError: 原生数据库拒绝夹具写入。
    """
    settlement._seed_source(conn, proposal, captures)
    # 原生 Q53 以持久 Q09 的整数秒数向观察时点回溯。包含最晚许可结算后的独立截面余量。
    latest_observation = due + 2 * settlement._DEADLINE_SPAN
    window_seconds = (latest_observation - _OPENING_AT) // timedelta(seconds=1) + 1
    raw = conn.execute(
        text("""
        SELECT policy_bytes FROM dayu_platform.quant_policy_snapshots WHERE tenant_id=:tenant_id
    """),
        proposal,
    ).scalar_one()
    assert isinstance(raw, bytes)
    policy: JsonValue = loads(raw)
    assert isinstance(policy, dict)
    policy["return_window_seconds"] = window_seconds
    assert (
        conn.execute(
            text("""
        UPDATE dayu_platform.quant_policy_snapshots p SET return_window_seconds=:window_seconds,
            policy_bytes=:policy_bytes
        WHERE p.tenant_id=:tenant_id
    """),
            {**proposal, "window_seconds": window_seconds, "policy_bytes": canonical_json_bytes(policy)},
        ).rowcount
        == 1
    )


def _fill_buy(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *, grant_base: int = v6._DEFAULT_GRANT_BASE,
) -> tuple[Row, Row]:
    """通过原公开入口一次提交 ADMISSION/FILL，完成执行 Job 并读取原义务。

    Args:
        admin: 隔离库管理引擎。
        app: 真实受限应用引擎。
        monkeypatch: 固定合成配置发布的部署摘要。
        grant_base: 全库唯一的合成授权身份基数。
    Returns:
        原 FILL 创建的持久 Q21 键与应用执行领取键。
    Raises:
        AssertionError: 原生键或重放标志不符。
        DBAPIError: 数据库拒绝任何原生写入。
    """
    monkeypatch.setattr(config, "_BODY", deployment._COMBINED_BODY_SHA)
    due = settlement._clock(admin) + settlement._DUE_LEAD
    claim, _, _ = locked._issued_locked_capture(
        admin,
        app,
        next_open=due,
        source_callback=partial(_seed_cut_source, due=due),
        grant_base=grant_base,
    )
    with app.begin() as conn:
        v6._tenant(conn, claim)
        result = conn.execute(admission._CALL, claim).scalar_one()
        assert result["replayed"] is False
        assert [effect["economic_commit_ordinal"] for effect in result["effects"]] == [2, 3]
        assert len(result["transactions"]) == 4
        raw = result["result_bytes"]
        assert isinstance(raw, str)
    with admin.begin() as conn:
        v6._tenant(conn, claim)
        lease = deployment._lease(conn, claim)
        obligation: Row = dict(conn.execute(settlement._OBLIGATION, claim).mappings().one())
    assert obligation["original_available_at"] == due
    completion = JobCompletion(
        parse_canonical_document(
            bytes.fromhex(raw.removeprefix("\\x")).decode(),
            schema_name="shadow_execution_result.v1",
            schema_version=1,
        )
    )
    assert completion.result.sha256 == result["result_sha256"]
    scope = Principal(tenant_id=lease.tenant_id, user_id="synthetic-fill-source-selection").to_scope()
    receipt = PostgresJobStore(create_platform_session_factory(app)).complete(scope, lease, completion)
    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result == completion.result
    return obligation, claim


def _install_lanes(admin: Engine, *, research_installed: bool = False) -> None:
    """参数为隔离引擎与研究 CLI 已装标记。补齐原模拟和结算，目录或数据库不符时抛异常。"""
    deployment._install(admin)
    if not research_installed:
        confirmation.install_staged_o15_confirmation_fixture(admin)
        install_staged_o15_dispatch_fixture(admin)
        install_staged_o15_claim_fixture(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (enqueue_state,continuation_job_run_id,job_request_receipt_id,job_request_receipt_version,
                job_request_receipt_sha256,continuation_sha256,economic_state,closed_at,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        settlement._install_adaptation(conn)
        if not research_installed:
            install_fixture_research_routines(conn)
            install_research_owner_coinstall_fixture(conn)
        native_cut.install_common_outcome_cut_fixture(conn)
        billing.install_sent_cost_fixture(conn)
        human._install_review(conn)
        install_settled_observation_fixture(conn)


def _settle_buy(admin: Engine, app: Engine, obligation: Row, claim: Row) -> None:
    """使用原 Q21 键和独立结算领取完成 O15。"""
    tenant, obligation_id, identity = (
        obligation["tenant_id"],
        obligation["obligation_id"],
        obligation["continuation_request_identity_sha256"],
    )
    assert isinstance(tenant, UUID) and isinstance(obligation_id, UUID) and isinstance(identity, str)
    due = obligation["original_available_at"]
    assert isinstance(due, datetime)
    worker = settlement._SETTLEMENT_WORKER
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    sessions = create_platform_session_factory(app)
    queued = enqueue_settlement_job(PostgresJobStore(sessions), scope, obligation_id, identity)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(confirmation._CONFIRM, obligation).mappings().one()["job_run_id"] == queued.job_id
    while (remaining := (due - settlement._clock(admin)).total_seconds()) > 0:
        sleep(min(remaining, 1))
    store = PostgresJobStore(sessions, settlement_only=True)
    due_claim = store.claim(scope, worker)
    assert due_claim is not None and due_claim.job_id == queued.job_id
    assert execute_claimed_settlement(store, scope, due_claim).outcome is AttemptReceiptOutcome.SUCCEEDED


def _prepare_sent_cost(admin: Engine, app: Engine, unit: Row) -> Row:
    """以同单位真实 Job/ARC 和 O01 原字节构造合成已发送费用。

    Args:
        admin: 隔离库管理引擎。
        app: 真实受限应用引擎。
        unit: 已结算的原 Q12 完整范围。
    Returns:
        原费用知识编解码器接受的 Q52 键及金额。
    Raises:
        AssertionError: 研究单元或回执失配。
        DBAPIError: 原父键或原账单守卫拒绝。
    """
    with admin.begin() as conn:
        phase._set_batch_phase(conn, unit, "FROZEN")
    arc = enqueue_and_reserve(admin, app, unit)
    with admin.begin() as conn:
        invocation = seed_bound_research_invocation(conn, unit, arc)
    raw = canonical_json_bytes({"schema_version": 1, "unit_id": str(unit["unit_id"]), "synthetic": True})
    template, usage = assessment._typed_outcome(arc, invocation, raw)
    envelope = build_result_envelope_v1(
        _envelope_identity_v1(template),
        template.terminal_ordinal,
        parse_receipt_set_v1(template.lifecycle_receipt_set_canonical_bytes),
        NativeDocumentV1("fixture.buy-cut-research", 1, raw, sha256(raw).hexdigest()),
    )
    generic = commit_generic_fixture(app, arc, envelope=envelope)
    assert generic["host_outcome"] == "RESULT_COMMITTED"
    with admin.begin() as conn:
        result = seed_invocation_result(conn, invocation, usage_observation_sha256=usage)
        assert result["generic_envelope_sha256"] == generic["envelope_sha256"]
        return billing.prepare_sent_cost_fixture(conn, unit)


def _durable_mark(conn: Connection, claim: Row) -> int:
    """读实际 FILL 计划固定的合成报价，校验其持久 Q02 内容后返回整数最小单位价格。

    Args:
        conn: 隔离库同截面事务。
        claim: 原 FILL 请求键。
    Returns:
        由已封存模拟意图选出的 USD 价格。
    Raises:
        AssertionError: 内容摘要、文档、币种或报价不符。
    """
    digest, raw, planned, mark, currency = conn.execute(_READ_MARK, claim).one()
    assert isinstance(raw, bytes) and sha256(raw).hexdigest() == digest
    assert canonical_json_bytes(planned) == canonical_json_bytes(loads(raw))
    assert type(mark) is int and mark == 137 and currency == "USD"
    return mark


def _value_same_cut(
    conn: Connection,
    boundary: Row,
    unit: Row,
    cuts: list[Row],
    mark: int,
) -> tuple[PortfolioMetricInputsV1, ...]:
    """以固定合成标记按各臂账本前缀计算估值，来源失配时抛断言。"""
    q0 = cuts[0]
    ordinal = q0["economic_commit_ordinal"]
    assert isinstance(ordinal, int)
    _, charges = three._read_arm_cost(conn, boundary, q0)
    evidence = metrics._read_metric_evidence(conn, unit, ordinal, charges, marks=(mark,) * ordinal)
    assert evidence.cut_authority == tuple(q0[key] for key in ledger._ECONOMIC)
    primary = evidence.inputs
    points = [primary]
    for arm, cut in zip(primary.arms[1:], cuts[1:], strict=True):
        _, charges = three._read_arm_cost(conn, boundary, cut)
        debit, credit = conn.execute(metrics._LEDGER, {**cut, "cut": 1}).all()
        assert (cut["arm_id"], cut["arm_code"]) == (arm.arm_id, arm.arm_code.value)
        assert debit[2:4] == credit[2:4] == ("OPENING", Decimal(1000))
        assert debit[5:10] == (0, "CASH_AVAILABLE", None, Decimal(1000), Decimal(0))
        assert credit[5:10] == (1, "SYSTEM_EQUITY", "OPENING_EQUITY", Decimal(0), Decimal(1000))
        cash = metrics._minor(debit[8])
        valued = tuple(PortfolioMetricValuedPointV1(point.ordinal, cash, 0, 0, 0) for point in primary.valuation_points)
        points.append(PortfolioMetricInputsV1(arm, primary.arms, valued, (), (), charges))
    return tuple(points)


def _actual_grid(conn: Connection, cut: Row, stamp: datetime) -> tuple[datetime, ...]:
    """以原 Q74/Q19 账本时钟重建打点，在真实 T1_RELEASE 后按截点观察终值。

    Args:
        conn: 同一切点隔离事务或独立只读观察者。
        cut: 原生 Q0 截点。
        stamp: 持久共同截点时间。
    Returns:
        开仓、准入、成交与终值观察时刻。
    Raises:
        AssertionError: 原生时间、交易数量、顺序或种类不一致。
    """
    expected = ((1, "OPENING", 2), (2, "ADMISSION", 1), (3, "FILL", 3), (4, "SETTLEMENT", 1))
    timestamps: list[datetime] = []
    for (ordinal, operation, created_at, tx_times), (index, kind, count) in zip(
        conn.execute(_Q0_ECONOMIC_TIMES, cut),
        expected,
        strict=True,
    ):
        assert (ordinal, operation) == (index, kind)
        assert isinstance(created_at, datetime) and tx_times == [created_at] * count
        timestamps.append(created_at)
    assert timestamps[0] == _OPENING_AT and timestamps[0] < timestamps[1] < timestamps[2] < timestamps[3] <= stamp
    return (*timestamps[:-1], stamp)


def test_same_cut_review_links_actual_buy_settlement_and_nonempty_cost(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从一次实际 Q0 BUY 回读同一结算账本、模型成本、估值、终态和独立人工确认。"""
    admin, app = shadow_v6_candidate_pg
    _install_lanes(admin)
    unit, claim = _fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    tenant, obligation = unit["tenant_id"], unit["obligation_id"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    resolution = _prepare_sent_cost(admin, app, unit)
    _settle_buy(admin, app, unit, claim)

    def cost_at_cut(conn: Connection, keys: Row, stamp: datetime, xid: int) -> Row:
        """以同一 RR 事务和观察时刻封存 Q70/Q88，实验键失配时抛断言。"""
        assert terminal._fields(resolution, three._EXPERIMENT) == keys
        cost = billing.seal_prepared_sent_cost_fixture(conn, resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        boundary, window_end, cost_xid = native_cut.make_draft_in_transaction(
            conn,
            unit,
            cost_at_cut=cost_at_cut,
            forward_count=1,
        )
        cuts = native_cut.owner_cut_rows(conn, boundary)
        stamp = cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime) and stamp >= window_end
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 1, 1]
        mark = _durable_mark(conn, claim)
        points = _value_same_cut(conn, boundary, unit, cuts, mark)
        times = _actual_grid(conn, cuts[0], window_end)
        assert points[0].valuation_points[-1].cash_minor == 726
        assert points[0].valuation_points[-1].market_value_minor == 1644
        human._seal_common(
            conn,
            boundary,
            unit,
            cuts,
            stamp,
            terminal_scopes={"Q0": unit},
            valuations=points,
            observe_settled=observe_settled_checkpoint,
            point_times=times,
            valuation_end=window_end,
        )
        target, draft = human._seal_brief_inputs(conn, boundary, stamp)
        actor, authority = human._review_actor(conn, tenant)

    params = {**actor, **target}
    v6._assert_rejected(app, human.review._RECORD, {**params, **draft}, "23514", "SHADOW_REVIEW_TARGET_INVALID")
    action = human._acknowledge_with_lost_commit(app, params, monkeypatch)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert (retained.arm_code, retained.economic_ordinal, retained.knowledge_ordinal) == ("Q0", 4, 4)
        assert retained.ledger_transaction_id == cuts[0]["ledger_transaction_id"]
        assert retained.economic_commit_sha256 == cuts[0]["economic_commit_sha256"]
        assert retained.settled_at <= window_end <= stamp
        assert _actual_grid(conn, cuts[0], window_end) == times
        point_document: list[JsonValue] = [
            [when.isoformat(), asdict(value)] for when, value in zip(times, points[0].valuation_points, strict=True)
        ]
        digest, start, end, seconds = conn.execute(
            text("""
            SELECT s.input_manifest_sha256, q.return_observation_start_at, q.return_observation_end_at,
                   q.return_window_seconds
            FROM dayu_platform.shadow_portfolio_snapshots s
            JOIN dayu_platform.common_outcome_snapshots q USING (tenant_id,outcome_snapshot_id,outcome_snapshot_version,
                outcome_snapshot_sha256)
            WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=:outcome_snapshot_id AND s.arm_code='Q0'
        """),
            boundary,
        ).one()
        assert digest == three._digest("POINTS", canonical_json_bytes(point_document))
        assert isinstance(start, datetime) and isinstance(seconds, int)
        assert end == window_end and start == window_end - timedelta(seconds=seconds) and start <= _OPENING_AT
        created_at = resolution["created_at"]
        assert isinstance(created_at, datetime) and times[2] <= created_at <= retained.settled_at <= stamp
        linked = human._read_linked_metrics(conn, params, boundary)
        assert [row[11] for row in linked] == ["Q0", "A1", "A2"]
        assert [row[15:17] for row in linked] == [(4, 4), (1, 1), (1, 1)]
        assert all(row[:6] == authority and row[6] == "ACKNOWLEDGE" and row[9:11] == (12, 4) for row in linked)
        assert all(row[17:] == ("SEALED", boundary["cost_set_sha256"]) for row in linked)
        assert (
            conn.execute(
                text(f"""
            SELECT pg_catalog.to_jsonb(a)::text FROM {human.review._ACTION} a WHERE operation_id=:operation
        """),
                params,
            ).scalar_one()
            == action
        )
        assert tuple(single._read_stored(conn, cuts[0])[5:]) == (
            726,
            1644,
            0,
            0,
            0,
            115611,
            693670,
            0,
            100,
            "ARM_ALLOCATED",
        )
        durable_cost: Row = dict(conn.execute(_COST_CUT, boundary).mappings().one())
        xid = cuts[0]["cut_transaction_snapshot_xid"]
        assert durable_cost["cut_transaction_snapshot_xid"] == cost_xid == xid
        assert durable_cost["cut_observed_at"] == window_end
        root = conn.execute(native_cut._HEAD, boundary).one()[2]
        assert conn.execute(_READ_CUTS, boundary).all() == [
            (arm, xid, stamp, window_end, root) for arm in ("Q0", "A1", "A2")
        ]
        _, charges = population._read_cost_population_at_cut(conn, durable_cost)
        assert charges == ((resolution["invocation_id"], Decimal(100)),)
        assert conn.execute(_ACKNOWLEDGED_BILLING, params).one() == (
            resolution["invocation_id"],
            resolution["cost_resolution_sha256"],
            resolution["billing_source_sha256"],
            "MAX",
            "UNAVAILABLE",
        )
        assert [(row[0], row[1], row[3]) for row in terminal._read_terminal_outcomes(conn, boundary)] == [
            ("Q0", "SETTLED", "OUTCOME_MISSING"),
            ("A1", "NO_EFFECT_CLOSED", "OUTCOME_MISSING"),
            ("A2", "NO_EFFECT_CLOSED", "OUTCOME_MISSING"),
        ]
        assert all(
            tuple(cuts[0][key] for key in ledger._ECONOMIC) != tuple(cut[key] for key in ledger._ECONOMIC)
            for cut in cuts[1:]
        )
