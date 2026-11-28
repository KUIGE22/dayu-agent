"""为实际双单元共同截面封存两次原生零发送成本。"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from tests.integration.investment import o28_research_parent as research
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_model_cost_knowledge as knowledge
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_billing_cost_writers as writers
from tests.integration.investment import test_b0_staged_cost_cuts as cuts
from tests.integration.investment import test_b0_staged_no_send_cost as no_send
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system_login
from tests.integration.investment.o28_research_parent import Row

_EXPECTED_INVOCATIONS = 2
_BILLED_CHILDREN = text("""
    SELECT count(*) FROM dayu_platform.provider_bill_matches WHERE tenant_id=:tenant_id
""")


def _seed_no_send_invocation(admin: Engine, app: Engine, unit: Row, monkeypatch: pytest.MonkeyPatch) -> Row:
    """参数为隔离管理与应用引擎、Q12 和夹具替换器，返回带实际 O01 的 Q29 键，失配时抛异常。"""
    assert isinstance(tenant := unit["tenant_id"], UUID) and isinstance(unit_id := unit["unit_id"], UUID)
    arc = research.enqueue_and_reserve(admin, app, unit)
    fixture_hash = research._hash
    with admin.begin() as conn, monkeypatch.context() as patch:
        phase.snapshots._set_tenant(conn, tenant)
        # 同租户原 Q24 活跃路由必须唯一，两个单元各用不同的合成摘要。
        patch.setattr(research, "_hash", lambda label: fixture_hash(f"{unit_id}:{label}"))
        invocation = research.seed_bound_research_invocation(conn, unit, arc)
        writers._seed_budget_hold(conn, invocation)
    generic = research.commit_generic_fixture(app, arc)
    assert generic["host_outcome"] == "NO_SEND_PROVEN"
    keys = {**unit, **invocation, "tenant": tenant}
    no_send._cancel_original_job(app, keys)
    return keys


def _install_no_send_and_cost_cut(conn: Connection) -> None:
    """参数为已有 protected SELL 与原成本编解码器的管理连接，安装原守卫和候选入口，摘要失配时失败。"""
    writers._install_original_budget_guards(conn)
    no_send._install_no_send_guards(conn)
    writers._install_writers(conn)
    for filename, pin in ((no_send._O20_FILE, no_send._O20_PIN), (no_send._NO_SEND_FILE, no_send._NO_SEND_PIN)):
        raw = codec._pinned(billing._CANDIDATE.with_name(filename), pin)
        conn.exec_driver_sql(raw.decode(), execution_options=archive._NO_PARAMETERS)
    cuts._install_cost_cut_owners(conn)


def seal_protected_shared_cut_cost(
    admin: Engine, app: Engine, *, buy: Row, sell: Row, monkeypatch: pytest.MonkeyPatch, evaluation_version: int = 1,
) -> Row:
    """为已冻结的两个合成 Q12 以 SYSTEM O43 封存真实零费用截点。

    Args:
        admin: 已安装受保护 SELL 与原 research/O15 例程的管理引擎。
        app: 执行真实 Job、ARC 和 O01 的受限应用引擎。
        buy: 原 BUY O15 义务携带的完整 Q12 键。
        sell: 受保护 SELL 风险结果携带的完整 Q12 键。
        monkeypatch: 用于夹具路由摘要及真实提交回执丢失注入。
        evaluation_version: 共同评估对应的原生版本号。

    Returns:
        已封存的完整 Q70，包含 Q53 所需成本键、截点及精确 Q88 键。

    Raises:
        AssertionError: 不同实验、分摊数量、执行结果或持久回读不合时抛出。
        SQLAlchemyError: 原生父链或权限拒绝时传播。
    """
    tenant, experiment, version, config = (buy[key] for key in phase._EXPERIMENT_KEY)
    assert (tenant, experiment, version, config) == tuple(sell[key] for key in phase._EXPERIMENT_KEY)
    assert buy["unit_id"] != sell["unit_id"] and evaluation_version > 0
    assert isinstance(tenant, UUID) and isinstance(experiment, UUID)
    assert isinstance(version, int) and isinstance(config, str)
    invocations = tuple(_seed_no_send_invocation(admin, app, unit, monkeypatch) for unit in (buy, sell))
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        _install_no_send_and_cost_cut(conn)
        horizon = conn.execute(text("""
            SELECT horizon_id FROM dayu_platform.quant_experiments
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256) AND state='FROZEN'
        """), sell).scalar_one()
        assert isinstance(horizon, str)
        knowledge._ensure(conn, (tenant, experiment, version, config))

    request: Row = {**sell, "tenant": tenant, "horizon_id": horizon,
                    "evaluation_version": evaluation_version, "idempotency_request_id": uuid4()}
    resolved: dict[UUID, Row] = {}
    with system_login.staged_system_engine(admin) as system:
        for ordinal, keys in enumerate(invocations, start=1):
            closed = writers._call(system, no_send._O20, keys)
            no_send._verify_close_event(closed, keys)
            resolution = writers._call(system, no_send._COST, keys)
            assert (resolution["effective_cost_basis"], resolution["billing_status"], resolution["effective_charge_minor"],
                    resolution["adjustment_minor"], resolution["cost_knowledge_commit_ordinal"]) == (
                "NO_SEND", "MATCHED", 0, 0, ordinal,
            )
            assert isinstance(invocation_id := resolution["invocation_id"], UUID)
            resolved[invocation_id] = resolution
            allocation = writers._call(system, cuts._O23, resolution | {"tenant": tenant})
            assert (allocation["state"], allocation["expected_entry_count"]) == ("SEALED", 1)
        cost, writer_xid = cuts._seal_with_ack(system, request, monkeypatch)

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, request)
        cut = cuts._read_verified_native_cost_cut(conn, request, cost)
        assert (cut["cut_transaction_snapshot_xid"], cut["cost_knowledge_commit_ordinal"]) == (
            writer_xid, _EXPECTED_INVOCATIONS,
        )
        assert (cost["state"], cost["expected_invocation_count"], cost["expected_entry_count"],
                cost["total_effective_cost_minor"]) == ("SEALED", _EXPECTED_INVOCATIONS, _EXPECTED_INVOCATIONS, 0)
        entries = conn.execute(cuts._Q71_ROWS, cost).mappings().all()
        assert len(entries) == _EXPECTED_INVOCATIONS and {entry["invocation_id"] for entry in entries} == resolved.keys()
        for entry in entries:
            source = resolved[entry["invocation_id"]]
            assert entry["cost_resolution_sha256"] == source["cost_resolution_sha256"]
            assert (entry["recipient_kind"], entry["arm_recipient_arm_code"], entry["arm_allocated_minor"],
                    entry["effective_cost_basis"], entry["billing_status"]) == ("ARM", "Q0", 0, "NO_SEND", "MATCHED")
        assert conn.execute(_BILLED_CHILDREN, request).scalar_one() == 0
    return cost
