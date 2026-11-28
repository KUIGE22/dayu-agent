"""在隔离 PG16.14 验证带真实应用鉴权的合成 Q68 确认动作。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as pins
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_f0_predecessor_lineage import _await_f0_lock_wait
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar, _add_grant

pytestmark = pytest.mark.integration

_CANDIDATE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-review-action.sql"
_CANDIDATE_SHA = "dc00df06182efdb767cd6b145a29d055a8f0ae7b1381a26a8b0819ff52d860e7"
_ROW = dict[str, SqlScalar]
_REVIEW_TARGET = "human_decision_brief_inputs"
_FIXTURE_TABLES = frozenset((
    _REVIEW_TARGET, "settlement_knowledge_commits", "human_decision_safety_incident_commits",
    "cost_resolution_knowledge_commits", "model_cost_knowledge_cuts", "model_cost_sets", "common_outcome_snapshots",
))
_ACTION = "dayu_shadow_execution.human_review_actions"
_RECORD = text("""
    SELECT pg_catalog.to_jsonb(action)::pg_catalog.text FROM dayu_shadow_execution.record_human_decision_action_v1(
        :tenant, :operation, :brief_input_id, :brief_input_version, :brief_input_sha256, :bearer
    ) AS action
""")
_DENIED = "SHADOW_AUTHORIZATION_DENIED"
_ACTION_PERMISSION = "human_decision:record"
_ACK_LOST = "fixture review commit acknowledgement lost"
_TARGET_KEY = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
    "outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256", "horizon_id", "cost_cutoff_at",
    "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
    "brief_input_id", "brief_input_version", "brief_input_sha256",
)


def _digest(field: str) -> str:
    """参数为合成字段标签。返回独立夹具摘要，标签不能编码时抛异常。"""
    return sha256(f"fixture.m3.human-action/{field}".encode()).hexdigest()


def _insert(conn: Connection, table: str, values: _ROW) -> None:
    """参数为隔离连接、夹具表和列值。写入实际行，数据库失败时传播异常。"""
    assert table in _FIXTURE_TABLES
    columns = ", ".join(values)
    binds = ", ".join(f":{column}" for column in values)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({columns}) VALUES ({binds})"), values)


def _insert_cut_parents(conn: Connection, experiment: _ROW) -> _ROW:
    """参数为隔离事务及原生实验键。写入原生成本和知识截面，失败时传播数据库异常。"""
    stamp = phase._STAMP
    settlement = {
        "knowledge_commit_ordinal": 0,
        "knowledge_manifest_root_sha256": _digest("settlement-root"),
        "knowledge_commit_sha256": _digest("settlement-commit"),
    }
    incident = {
        "incident_commit_ordinal": 0,
        "incident_manifest_root_sha256": _digest("incident-root"),
        "incident_commit_sha256": _digest("incident-commit"),
    }
    costs = {
        "cost_knowledge_commit_ordinal": 0,
        "cost_knowledge_manifest_root_sha256": _digest("cost-root"),
        "cost_knowledge_commit_sha256": _digest("cost-commit"),
    }
    for table, values in (
        ("settlement_knowledge_commits", settlement),
        ("human_decision_safety_incident_commits", incident),
        ("cost_resolution_knowledge_commits", costs),
    ):
        _insert(conn, table, {**experiment, **values, "created_at": stamp})

    cut: _ROW = {
        **experiment, **costs, "horizon_id": "fixture-horizon", "evaluation_version": 1,
        "idempotency_request_id": uuid4(), "request_identity_sha256": _digest("cost-request"),
        "cost_set_id": uuid4(), "cost_set_version": 1, "cost_cutoff_at": stamp,
        "cost_knowledge_cut_id": uuid4(), "cost_knowledge_cut_version": 1,
        "cost_knowledge_cut_sha256": _digest("cost-cut"),
    }
    _insert(conn, "model_cost_knowledge_cuts", {
        **cut, "cut_observed_at": stamp, "created_at": stamp, "cut_transaction_snapshot_xid": 1,
    })
    allocation = dict(conn.execute(text("""
        SELECT cost_base_currency, cost_allocation_policy_version, cost_allocation_policy_sha256,
               cost_recipient_manifest_sha256, shared_pool_recipient_id, shared_pool_recipient_sha256
        FROM dayu_platform.quant_experiments WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id
    """), experiment).mappings().one())
    cost_sha = _digest("cost-set")
    _insert(conn, "model_cost_sets", {
        **cut, **allocation, "cost_set_sha256": cost_sha,
        "expected_invocation_count": 0, "invocation_population_manifest_root_sha256": _digest("invocations"),
        "expected_entry_count": 0, "total_effective_cost_minor": 0, "entry_manifest_root_sha256": _digest("entries"),
        "state": "SEALED", "row_version": 1, "created_at": stamp, "sealed_at": stamp,
    })
    return {
        **settlement, **incident,
        **{name: cut[name] for name in ("horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id", "cost_set_version")},
        "cost_set_sha256": cost_sha,
    }


def _seed_targets(admin: Engine, tenant: UUID) -> tuple[_ROW, _ROW]:
    """参数为管理引擎及合成租户。写入完整原生 FK 父图及 SEALED/DRAFT Q68，失败时传播异常。"""
    stamp = phase._STAMP
    assert isinstance(stamp, datetime)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        policy = phase._insert_policy(conn, tenant)
        experiment = phase._insert_experiment(conn, tenant, policy)
        frozen = conn.execute(text("""
            UPDATE dayu_platform.quant_experiments SET state='FROZEN', frozen_materialized_unit_count=1,
                frozen_materialized_unit_manifest_root_sha256=:root
            WHERE tenant_id=:tenant_id AND experiment_id=:experiment_id AND experiment_version=:experiment_version
        """), {**experiment, "root": phase._named_digest("unit-manifest")})
        assert frozen.rowcount == 1
        cut = _insert_cut_parents(conn, experiment)
        policy_echo = dict(conn.execute(text("""
            SELECT threshold_policy_version, threshold_policy_sha256, return_method_version, return_window_seconds,
                   return_anchor_kind, return_anchor_timezone, brief_policy_version, brief_policy_sha256,
                   billing_limitation_mode
            FROM dayu_platform.quant_policy_snapshots WHERE tenant_id=:tenant AND policy_snapshot_id=:policy_snapshot_id
        """), {**policy, "tenant": tenant}).mappings().one())
        boundary: _ROW = {
            **experiment, **policy, **policy_echo,
            **{name: cut[name] for name in ("horizon_id", "evaluation_version", "cost_cutoff_at", "cost_set_id",
                                            "cost_set_version", "cost_set_sha256")},
            "outcome_snapshot_id": uuid4(), "outcome_snapshot_version": 1,
            "outcome_snapshot_sha256": _digest("outcome"), "evaluation_policy_sha256": _digest("evaluation-policy"),
            "return_observation_start_at": stamp - timedelta(seconds=60), "return_observation_end_at": stamp,
            "return_anchor_identity_sha256": _digest("return-anchor"),
        }
        _insert(conn, "common_outcome_snapshots", {
            **boundary, "as_of_at": stamp, "cutoff_at": stamp, "calendar_snapshot_sha256": _digest("calendar"),
            "market_snapshot_sha256": _digest("market"), "corporate_action_snapshot_sha256": _digest("actions"),
            "fx_snapshot_sha256": _digest("fx"), "valuation_method": "fixture", "cost_set_state": "SEALED",
            "snapshot_state": "SEALED", "expected_arm_cut_count": 3, "ledger_cut_manifest_root_sha256": _digest("ledger"),
            "materialized_unit_count": 1, "materialized_unit_manifest_root_sha256": phase._named_digest("unit-manifest"),
            "expected_portfolio_snapshot_count": 3, "expected_portfolio_outcome_count": 3,
            "expected_unit_outcome_count": 3, "expected_forward_snapshot_count": 0, "expected_label_count": 0,
            "expected_pair_comparison_count": 3, "expected_calibration_metric_count": 0,
            **{f"{name}_manifest_root_sha256": _digest(name) for name in (
                "portfolio_snapshot", "portfolio_outcome", "unit_outcome", "forward_snapshot", "label",
                "pair_comparison", "calibration_metric",
            )},
            "row_version": 2, "snapshot_bytes": b"fixture.m3-outcome", "created_at": stamp,
            "cut_sealed_at": stamp, "sealed_at": stamp,
        })
        inputs: _ROW = {
            **boundary, **cut, "settlement_observation_cutoff_at": stamp, "last_observed_event_ordinal": -1,
            "last_observed_event_manifest_root_sha256": _digest("last-events"),
            **{f"{name}_item_count": 0 for name in (
                "portfolio_outcome", "unit_outcome", "pair_delta", "calibration", "continuation_incident",
                "open_continuation", "assessment_claim", "safety_incident", "billing_status",
            )},
            "cost_set_item_count": 1, "policy_snapshot_item_count": 1, "expected_item_count": 2,
            "item_manifest_root_sha256": _digest("items"), "created_at": stamp,
        }
        sealed: _ROW = {"brief_input_id": uuid4(), "brief_input_version": 1, "brief_input_sha256": _digest("sealed")}
        draft: _ROW = {"brief_input_id": uuid4(), "brief_input_version": 2, "brief_input_sha256": _digest("draft")}
        _insert(conn, _REVIEW_TARGET, {**inputs, **sealed, "state": "SEALED", "row_version": 1, "sealed_at": stamp})
        _insert(conn, _REVIEW_TARGET, {**inputs, **draft, "state": "DRAFT", "row_version": 0})
    return sealed, draft


def _action(app: Engine, params: _ROW, pid: Queue[int]) -> str:
    """参数为真实应用引擎、测试请求和 PID 队列。返回动作行；数据库拒绝时传播异常。"""
    with app.begin() as conn:
        v6._tenant(conn, params)
        backend = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert isinstance(backend, int)
        pid.put(backend)
        result = conn.execute(_RECORD, params).scalar_one()
        assert isinstance(result, str)
        return result


def _assert_target_fk(conn: Connection) -> None:
    """参数为管理连接。比对实际 Q68 FK 有序列、验证状态和约束时机，漂移时抛断言。"""
    row = conn.exec_driver_sql(f"""
        SELECT c.confmatchtype::text, c.convalidated, c.condeferrable,
            ARRAY(SELECT a.attname::text FROM pg_catalog.unnest(c.conkey) WITH ORDINALITY AS k(num, ord)
                JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.ord),
            ARRAY(SELECT a.attname::text FROM pg_catalog.unnest(c.confkey) WITH ORDINALITY AS k(num, ord)
                JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.confrelid AND a.attnum=k.num ORDER BY k.ord)
        FROM pg_catalog.pg_constraint AS c
        WHERE c.conrelid='{_ACTION}'::pg_catalog.regclass
            AND c.confrelid='dayu_platform.{_REVIEW_TARGET}'::pg_catalog.regclass AND c.contype='f'
    """).one()
    assert tuple(row) == ("f", True, False, list(_TARGET_KEY), list(_TARGET_KEY))


def test_synthetic_review_action_commits_replays_and_reauthorizes(
    shadow_v6_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离引擎。核实际 Q68、应用认证、重放、撤权竞态及零经济写入，失配时抛断言。"""
    admin, app = shadow_v6_pg
    params, _ = v6._seed_request(admin)
    tenant, actor = params["tenant"], params["actor"]
    assert isinstance(tenant, UUID) and isinstance(actor, UUID)
    sealed, draft = _seed_targets(admin, tenant)
    params.update(sealed, operation=uuid4())
    with admin.begin() as installer:
        installer.exec_driver_sql(pins._pinned(_CANDIDATE, _CANDIDATE_SHA).decode(), execution_options=archive._NO_PARAMETERS)
        _assert_target_fk(installer)
        for role in ("dayu_platform_app", "dayu_platform_function_owner"):
            assert installer.execute(text("""
                SELECT pg_catalog.has_any_column_privilege(:role, 'dayu_platform.human_decision_brief_inputs', 'UPDATE'),
                       pg_catalog.has_table_privilege(:role, 'dayu_platform.human_decision_brief_inputs', 'DELETE')
            """), {"role": role}).one() == (False, False)
    before = v6._snapshot(admin)
    with admin.connect() as conn:
        brief_before = conn.exec_driver_sql(
            f"SELECT pg_catalog.to_jsonb(q)::text FROM dayu_platform.{_REVIEW_TARGET} AS q ORDER BY 1"
        ).scalars().all()

    v6._assert_rejected(app, _RECORD, params, "42501", _DENIED)
    with admin.begin() as operator:
        grant = _add_grant(operator, tenant, actor, _ACTION_PERMISSION, 5600)
    v6._assert_rejected(app, _RECORD, {**params, **draft}, "23514", "SHADOW_REVIEW_TARGET_INVALID")
    v6._assert_rejected(app, _RECORD, {**params, "brief_input_sha256": _digest("wrong")}, "23514", "SHADOW_REVIEW_TARGET_INVALID")

    original_commit = app.dialect.do_commit
    with app.connect() as first, app.connect() as independent:
        driver = first.connection.driver_connection
        assert driver is not independent.connection.driver_connection

        def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
            """参数为实际驱动连接。只在成功提交首次连接后丢失 ACK，原错误向上传播。"""
            original_commit(conn)
            if conn.driver_connection is driver:
                raise OSError(_ACK_LOST)

        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOST}$"), first.begin():
                v6._tenant(first, params)
                first.exec_driver_sql("CREATE TEMP TABLE text (fixture integer) ON COMMIT DROP")
                first.execute(_RECORD, params).scalar_one()
        first.invalidate()
        with independent.begin():
            v6._tenant(independent, params)
            replay = independent.execute(_RECORD, params).scalar_one()
    with admin.connect() as reader:
        durable = reader.exec_driver_sql(f"""
            SELECT pg_catalog.to_jsonb(r)::text, actor_id, token_id, user_role_id, role_id, role_permission_id,
                   permission_id, permission_key, action_code, recorded_at, brief_input_sha256
            FROM {_ACTION} AS r
        """).one()
        assert durable[0] == replay
        assert tuple(durable[1:9]) == (
            actor, params["token"], grant.user_role, grant.role, grant.role_permission,
            grant.permission, _ACTION_PERMISSION, "ACKNOWLEDGE",
        )
        assert phase._STAMP < durable[9] <= reader.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert durable[10] == sealed["brief_input_sha256"]
    v6._assert_rejected(app, _RECORD, {**params, **draft}, "23505", "SHADOW_REVIEW_ACTION_CONFLICT")
    with pytest.raises(DBAPIError) as cross_tenant, app.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(_RECORD, {**params, "tenant": uuid4()}).one()
    runtime._assert_rejection(cross_tenant.value, "42501", _DENIED)
    for statement in (
        f"SELECT * FROM {_ACTION}", f"INSERT INTO {_ACTION} DEFAULT VALUES", f"DELETE FROM {_ACTION}",
        f"UPDATE {_ACTION} SET action_code='ACKNOWLEDGE'", f"TRUNCATE {_ACTION}",
    ):
        with pytest.raises(DBAPIError) as denied, app.begin() as conn:
            v6._tenant(conn, params)
            conn.exec_driver_sql(statement)
        runtime._assert_rejection(denied.value, "42501", "permission denied for table human_review_actions")
    with pytest.raises(DBAPIError) as owner_update, admin.begin() as conn:
        v6._tenant(conn, params)
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        conn.exec_driver_sql(f"UPDATE {_ACTION} SET action_code='ACKNOWLEDGE'")
    runtime._assert_rejection(owner_update.value, "42501", "permission denied for table human_review_actions")

    pending = {**params, "operation": uuid4()}
    pid: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with admin.begin() as holder, admin.connect() as observer:
            holder.execute(text("""
                SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
                    'dayu.shadow-review-action.v1/' || CAST(:tenant AS text) || '/' || CAST(:actor AS text) ||
                        '/' || CAST(:operation AS text), 0))
            """), pending)
            blocking = holder.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(blocking, int)
            with pytest.raises(DBAPIError) as no_authority, app.begin() as untrusted:
                v6._tenant(untrusted, pending)
                untrusted.exec_driver_sql("SET LOCAL lock_timeout='100ms'")
                untrusted.execute(_RECORD, {**pending, "bearer": b"A" * 43}).one()
            runtime._assert_rejection(no_authority.value, "42501", _DENIED)
            waiting = pool.submit(_action, app, pending, pid)
            _await_f0_lock_wait(observer, pid.get(timeout=5), blocking)
            holder.execute(text("DELETE FROM dayu_platform.role_permissions WHERE id=:id"), {"id": grant.role_permission})
        with pytest.raises(DBAPIError) as revoked:
            waiting.result(timeout=5)
        runtime._assert_rejection(revoked.value, "42501", _DENIED)
    v6._assert_rejected(app, _RECORD, params, "42501", _DENIED)
    assert v6._snapshot(admin) == before
    with admin.connect() as conn:
        assert conn.exec_driver_sql(f"SELECT pg_catalog.to_jsonb(r)::text FROM {_ACTION} AS r").scalars().all() == [replay]
        assert conn.exec_driver_sql(
            f"SELECT pg_catalog.to_jsonb(q)::text FROM dayu_platform.{_REVIEW_TARGET} AS q ORDER BY 1"
        ).scalars().all() == brief_before
