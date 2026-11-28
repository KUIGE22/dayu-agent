"""依赖封闭 runner 的纯准入故障回归；模拟三根上下文，不连接 PG、不伪装实际 I 或回滚实证。"""

from collections.abc import Iterator
from pathlib import Path
from typing import Literal
from unittest.mock import MagicMock, patch

from psycopg.errors import DeadlockDetected
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError
import pytest

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from utils import run_q60_dependency_closed as runner
from utils.q60_pg16_ast import array, record

_ROOT = Path(__file__).resolve().parents[3]
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_LATER = "synthetic:must_not_execute"
_NATIVE_MESSAGE = "unit-test deadlock during second-root admission"
_DEADLOCK_SQLSTATE = "40P01"
_MOCK_GRAPH_IDENTITY = "synthetic_unverified_graph_not_a_formal_artifact_digest"
_ROOT_COUNT = 3


@pytest.fixture(autouse=True)
def no_network_or_postgres() -> Iterator[None]:
    """参数无；禁止网络、SQLAlchemy连接和psycopg连接并产出无值；任何连接尝试抛AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("准入回归禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("准入回归禁止网络")
    ), patch("psycopg.connect", side_effect=AssertionError("准入回归禁止PG连接")), patch.object(
        Engine, "connect", side_effect=AssertionError("准入回归禁止SQLAlchemy连接")
    ):
        yield


def _synthetic_inputs() -> tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]]:
    """参数无；返回隔离准入错误所需的两单元合成输入；无异常，不声明来源、目录或实际I权威。"""
    graph: dict[str, JsonValue] = {
        "execution_topological_order_possible": True,
        "effective_step_overrides": [], "body_parser_recoveries": [], "external_call_preconditions": [],
        "execution_order": [_FRONTIER, _LATER], "verified_artifact_sha256": _MOCK_GRAPH_IDENTITY,
        "execution_units": [
            {"id": _FRONTIER, "members": [_FRONTIER], "requires": []},
            {"id": _LATER, "members": [_LATER], "requires": [_FRONTIER]},
        ],
    }
    policy: dict[str, JsonValue] = {"steps": [
        {"id": _FRONTIER, "object_type": "frontier", "object": "synthetic:admission", "static_unresolved": [], "status": "external_evidence_required"},
        {"id": _LATER, "object_type": "table", "object": "synthetic:later", "static_unresolved": [], "status": "static_order_proven"},
    ]}
    plan: dict[str, JsonValue] = {"eligible_order": [_FRONTIER, _LATER], "blocked": [], "tainted": []}
    return graph, policy, plan


@pytest.mark.parametrize("failure_point", ("lock", "admission", "capture"))
def test_second_root_failure_preserves_native_error_restores_and_never_passes_I(
    failure_point: Literal["lock", "admission", "capture"],
) -> None:
    """参数为第二根故障点；核40P01不被KeyError掩盖、第三根恢复及1/0/1记账，返回无；误记/续跑抛断言。

    Engine/Connection/witness只分配类型标识且全部使用点被mock，不初始化驱动或伪造真实准入；
    三个上下文的退出与目录回读只能证明runner控制流，不是PG事务回滚证明。
    """
    engine = Engine.__new__(Engine)
    connections = tuple(Connection.__new__(Connection) for _ in range(_ROOT_COUNT))
    witness = MigrationLockWitness.__new__(MigrationLockWitness)
    contexts = [MagicMock() for _ in range(_ROOT_COUNT)]
    for context, connection in zip(contexts, connections):
        context.__enter__.return_value = connection
        context.__exit__.return_value = False
    native = DeadlockDetected(_NATIVE_MESSAGE, info={ord("C"): _DEADLOCK_SQLSTATE.encode(), ord("M"): _NATIVE_MESSAGE.encode()})
    failure = DBAPIError("synthetic admission", None, native)
    baseline: dict[str, JsonValue] = {"snapshot": "synthetic_catalog_control_flow_only"}
    lock_results = [witness, failure, witness] if failure_point == "lock" else [witness] * _ROOT_COUNT
    admission_results = [None, failure, None] if failure_point == "admission" else [None] * _ROOT_COUNT
    capture_results = [baseline, baseline, failure, baseline] if failure_point == "capture" else [baseline, baseline, baseline]
    graph, policy, _ = _synthetic_inputs()
    graph["artifact_path"] = "synthetic_not_an_artifact"
    with patch.object(engine, "begin", side_effect=contexts) as begin, patch.object(
        connections[0], "exec_driver_sql"
    ) as baseline_query, patch.object(connections[1], "exec_driver_sql") as execution_query, patch.object(
        runner, "prepare_frozen_v1_inputs", return_value=(graph, policy)
    ), patch.object(runner, "acquire_migration_lock", side_effect=lock_results) as acquire, patch.object(
        runner, "require_human_session_schema", side_effect=admission_results
    ) as admission, patch.object(runner.tables, "capture_table_catalog", side_effect=capture_results) as capture, patch.object(
        runner, "_unit_source", side_effect=AssertionError("准入失败后不得读取后续SQL")
    ) as source, patch.object(runner, "execute_ordered_step", side_effect=AssertionError("准入失败后不得执行后续单元")) as execute:
        baseline_query.return_value.scalar_one.return_value = 160000
        baseline_query.return_value.scalars.return_value.all.return_value = ["0010_agent_run_outcomes"]
        result = runner.run_dependency_closed_subgraph(engine, _ROOT, prepare_inputs=runner.prepare_frozen_v1_inputs).report
    assert native.sqlstate == _DEADLOCK_SQLSTATE
    assert result["executed"] == 1 and result["passed"] == 0 and result["failed"] == 1
    assert result["eligible_units"] == result["source_steps"] == result["execution_units"] == 2
    rejected = record(result["failure"])
    assert rejected["id"] == _FRONTIER and rejected["execution_ordinal"] == 1
    assert rejected["sqlstate"] == _DEADLOCK_SQLSTATE
    assert rejected["message"] == rejected["native_message"] == _NATIVE_MESSAGE
    assert rejected["classification"] == "database_or_verifier_rejection"
    entries = [record(entry) for entry in array(result["entries"])]
    assert len(entries) == 1 and entries[0]["result"] == "fail"
    assert record(entries[0]["catalog"])["validation_status"] != "ran"
    assert "evidence" not in entries[0]
    assert result["not_run_blocked"] == result["not_run_tainted"] == 0
    assert result["not_run_after_stop"] == 1
    stopped = record(array(result["not_run_after_stop_units"])[0])
    assert stopped["id"] == _LATER and stopped["validation_status"] == "not_run"
    assert stopped["stopped_by"] == _FRONTIER
    assert begin.call_count == acquire.call_count == _ROOT_COUNT
    assert [call.args[0] for call in acquire.call_args_list] == list(connections)
    assert admission.call_args_list[-1].args[0] is connections[2]
    assert capture.call_args_list[-1].args[0] is connections[2]
    contexts[1].__exit__.assert_called_once()
    assert contexts[1].__exit__.call_args.args[1] is failure
    contexts[2].__enter__.assert_called_once()
    contexts[2].__exit__.assert_called_once_with(None, None, None)
    assert result["baseline_catalog_sha256"] == result["restored_catalog_sha256"]
    assert result["root_rollback_exact"] is True and result["retained_objects"] == 0
    assert result["installable"] is result["live_acl_verified"] is False
    assert result["execution_kind"] == "dependency_closed_subgraph"
    assert record(result["lexical_fallback"])["pending_total"] == 0
    source.assert_not_called()
    execute.assert_not_called()
    if failure_point == "admission":
        assert admission.call_count == _ROOT_COUNT
        assert [call.args[0] for call in admission.call_args_list] == list(connections)
        assert capture.call_count == 3
        execution_query.assert_not_called()
