"""在真实 I 上执行已声明依赖闭包；首错停止、逐步验后、整根回滚，不冒称连续前缀或正式安装。"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from typing import TypeAlias

from psycopg import Error as PgError
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock, assert_migration_lock
from utils import check_q60_body_order as body_order
from utils import check_q60_creation_policy as policy
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline_policy
from utils import q60_generated_selectors as generated
from utils import q60_post_create as guard
from utils import q60_recursive_function_group as recursive
from utils import q60_table_post_create as tables
from utils.q60_dependency_closure import build_dependency_closed_plan
from utils.q60_order_runtime import Q60OrderEdgeMissing, execute_ordered_step
from utils.q60_pg16_ast import array, record
from utils.q60_provenance_registry import ProvenanceRegistry
from utils.run_q60_creation_slice import _catalog_bytes, _source
from utils.run_q60_ordered_prefix import _execute_and_record, _execute_recursive_and_record

_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_DEFAULT_BUDGET_SECONDS = 3_600
_MILLISECONDS_PER_SECOND = 1_000
_PG16_MAJOR = 16
_PG_MAJOR_DIVISOR = 10_000
_CHECKPOINT_INTERVAL = 25


DependencyInputPreparation: TypeAlias = Callable[[Path, Connection, MigrationLockWitness], tuple[dict[str, JsonValue], dict[str, JsonValue]]]


@dataclass(frozen=True)
class DependencyClosedRun:
    """本次核验报告与实际采用的图/策略三个独立文档；不持有连接，不代表安装许可。"""

    report: dict[str, JsonValue]
    graph: dict[str, JsonValue]
    policy: dict[str, JsonValue]


def prepare_frozen_v1_inputs(root: Path, connection: Connection, witness: MigrationLockWitness) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为仓库根及原准入根上下文；返回旧输入的原字节重放图/策略；来源或锁漂移抛异常，不执行 SQL。"""
    assert_migration_lock(connection, witness)
    graph_raw = (root / body_order.OUTPUT).read_bytes()
    graph = body_order.validate_body_order(graph_raw, root)
    expected = baseline_policy._pinned_document(root, policy._POLICY, order.text_value(record(graph["policy"])["sha256"]))
    graph["verified_artifact_sha256"] = sha256(graph_raw).hexdigest()
    graph["artifact_path"] = body_order.OUTPUT
    graph["reference_creator_index"] = record(graph["object_reference_evidence"])["creators"]
    assert_migration_lock(connection, witness)
    return graph, expected


def _bindings(steps: dict[str, dict[str, JsonValue]]) -> dict[str, tuple[str, ...]]:
    """参数为原步骤索引；返回保留全部签名候选的名字表；非法 JSON 文本抛 ValueError，不裁定重载。"""
    candidates: dict[str, list[str]] = {}
    for step in steps.values():
        if step["object_type"] == "function":
            signature = order.text_value(step["object"]).removeprefix("function:")
            candidates.setdefault(signature.split("(", 1)[0], []).append(signature)
    return {name: tuple(dict.fromkeys(signatures)) for name, signatures in candidates.items()}


def _unit_source(root: Path, graph: dict[str, JsonValue], step: dict[str, JsonValue],
                 member_ids: tuple[str, ...], steps: dict[str, dict[str, JsonValue]]) -> tuple[bytes, tuple[recursive.RecursiveFunctionSource, ...]]:
    """参数为固定图、单元与完整成员索引；返回原 SQL 及原子组成员；来源/组身份漂移抛异常，不改写 SQL。"""
    if not member_ids:
        raise ValueError("Q60_SUBGRAPH_EMPTY_EXECUTION_UNIT")
    if len(member_ids) > 1:
        originals = {member.source_id: member for member in recursive.original_recursive_function_group()}
        if set(originals) != set(member_ids):
            raise ValueError("Q60_SUBGRAPH_RECURSIVE_GROUP_AUTHORITY_REQUIRED")
        members = tuple(originals[name] for name in member_ids)
        if any(member.source != _source(root, steps[member.source_id]) for member in members):
            raise ValueError("Q60_SUBGRAPH_RECURSIVE_MEMBER_DRIFT")
        return b"".join(member.source for member in members), members
    reference = record(step["source_reference"])
    if reference.get("source") is None:
        return b"", ()
    if reference.get("selector") is None:
        generation = record(json.loads((root / order.text_value(record(graph["generated"])["path"])).read_bytes()))
        return b"".join(generated.load_generated_units(root, generation)[next(iter(member_ids))]), ()
    return _source(root, step), ()


def _fallback_counts(graph: dict[str, JsonValue], plan: dict[str, JsonValue], entries: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为固定图、闭包及真实记录；返回原80个pending词法兜底的互斥运行分类；结构错误抛异常。"""
    recoveries = [row for row in order.rows(graph, "body_parser_recoveries") if row["pending_in_base_policy"] is True]
    blocked_members = {name for row in order.rows(plan, "blocked") for name in baseline_policy._strings(row["members"])}
    tainted_members = {name for row in order.rows(plan, "tainted") for name in baseline_policy._strings(row["members"])}
    attempted = {name for row in entries for name in baseline_policy._strings(row["members"])}
    passed = {name for row in entries if row["result"] == "pass" for name in baseline_policy._strings(row["members"])}
    rows: list[JsonValue] = []
    for recovery in recoveries:
        identity = order.text_value(recovery["id"])
        status = ("passed" if identity in passed else "failed" if identity in attempted else
                  "not_run_blocked" if identity in blocked_members else "not_run_tainted" if identity in tainted_members else "not_run_after_stop")
        rows.append({"id": identity, "status": status, "parser_error": recovery["parser_error"],
                     "candidate_call_names": recovery["candidate_call_names"], "confidence": recovery["confidence"]})
    return {"pending_total": len(recoveries), "all_outer_body_failures": len(order.rows(graph, "body_parser_recoveries")),
        "syntactic_fallback_used_in_graph": len(recoveries),
        "eligible": sum(order.text_value(row["id"]) not in blocked_members | tainted_members for row in recoveries),
        "attempted": sum(order.text_value(row["id"]) in attempted for row in recoveries),
        "passed": sum(order.text_value(row["id"]) in passed for row in recoveries),
        "not_run_blocked": sum(order.text_value(row["id"]) in blocked_members for row in recoveries),
        "not_run_tainted": sum(order.text_value(row["id"]) in tainted_members for row in recoveries),
        "not_run_after_stop": sum(order.text_value(row["id"]) not in blocked_members | tainted_members | attempted for row in recoveries),
        "functions": rows,
        "scope": "conservative_syntactic_names_not_overload_dispatch_or_complete_body_execution_proof"}


def run_dependency_closed_subgraph(engine: Engine, root: Path, *, prepare_inputs: DependencyInputPreparation,
                                  budget_seconds: int = _DEFAULT_BUDGET_SECONDS) -> DependencyClosedRun:
    """参数为独占 PG16 引擎、根、同准入根输入准备器及正预算；返回报告、实际图与策略，不提交任何对象。

    executed 是进入核验路径的单元数，含真实 I 准入与首个失败，不等于 SQL 成功数；passed 只计验后通过。
    直接阻断、传递受牵连及首错之后未尝试三类互斥，均为 not_run。原生缺失错误保留原码并记缺边归因。
    参数/图漂移抛 ValueError，非预期异常传播但仍核回滚；目录恢复不精确抛 AssertionError。
    """
    if type(budget_seconds) is not int or budget_seconds <= 0:
        raise ValueError("Q60_SUBGRAPH_POSITIVE_BUDGET_REQUIRED")
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        if int(connection.exec_driver_sql("SHOW server_version_num").scalar_one()) // _PG_MAJOR_DIVISOR != _PG16_MAJOR:
            raise ValueError("Q60_SUBGRAPH_REQUIRES_PG16")
        if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() != ["0010_agent_run_outcomes"]:
            raise ValueError("Q60_SUBGRAPH_REQUIRES_REAL_0010_I")
        baseline = tables.capture_table_catalog(connection, witness)
        graph, expected = prepare_inputs(root, connection, witness)
        if tables.capture_table_catalog(connection, witness) != baseline:
            raise ValueError("Q60_SUBGRAPH_INPUT_PREPARATION_WROTE_CATALOG")
    plan = build_dependency_closed_plan(graph, expected)
    steps = {order.text_value(step["id"]): dict(step) for step in order.rows(expected, "steps")}
    for override in order.rows(graph, "effective_step_overrides"):
        steps[order.text_value(override["id"])].update(static_unresolved=override["static_unresolved"], status=override["status"])
    units = {order.text_value(unit["id"]): unit for unit in order.rows(graph, "execution_units")}
    ranks = {identity: ordinal for ordinal, identity in enumerate(baseline_policy._strings(graph["execution_order"]), 1)}
    eligible = baseline_policy._strings(plan["eligible_order"])
    if not eligible or eligible[0] != _FRONTIER:
        raise ValueError("Q60_SUBGRAPH_REAL_I_FRONTIER_REQUIRED")
    external: dict[str, list[str]] = {}
    for prerequisite in order.rows(graph, "external_call_preconditions"):
        for consumer in baseline_policy._strings(prerequisite["consumers"]):
            external.setdefault(consumer, []).append(order.text_value(prerequisite["name"]))
    bindings = _bindings(steps)
    baseline_bytes = _catalog_bytes(baseline)
    entries: list[dict[str, JsonValue]] = []
    current: dict[str, JsonValue] = {"id": _FRONTIER, "execution_ordinal": 1, "members": [_FRONTIER],
        "object": "precondition:real_I", "result": "running", "validation_status": "ran",
        "catalog": {"validation_status": "not_run", "result": "not_run"}}
    failure: dict[str, JsonValue] | None = None
    checkpoints: list[JsonValue] = []
    completed: set[str] = set()
    started = monotonic()
    deadline = started + budget_seconds
    try:
        entries.append(current)
        with engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog, pg_temp',true)")
            cursor = [tables.capture_table_catalog(connection, witness)]
            if _catalog_bytes(cursor[0]) != baseline_bytes:
                raise ValueError("Q60_SUBGRAPH_BASELINE_DRIFT")
            provenance = ProvenanceRegistry(connection, graph)
            current.update(result="pass", evidence="strict_M3_authority_carrier_anchor_history")
            completed.add(_FRONTIER)
            for identity in eligible[1:]:
                unit = units[identity]
                member_ids = tuple(baseline_policy._strings(unit["members"]))
                step = {**steps[member_ids[0]], "id": identity, "requires": unit["requires"]}
                current = {"id": identity, "execution_ordinal": ranks[identity], "members": [name for name in member_ids],
                    "object": step["object"], "source_reference": step["source_reference"], "result": "running",
                    "validation_status": "ran", "execution_status": "not_run", "create_status": "not_run",
                    "catalog": {"validation_status": "not_run"}}
                entries.append(current)
                remaining = deadline - monotonic()
                if remaining <= 0:
                    guard._deny(connection, "57014", "Q60_SUBGRAPH_TIME_BUDGET_REACHED")
                connection.exec_driver_sql("SELECT pg_catalog.set_config('statement_timeout',%s,true)",
                    (str(max(1, int(remaining * _MILLISECONDS_PER_SECOND))),))
                source, members = _unit_source(root, graph, step, member_ids, steps)
                if members or record(step["source_reference"]).get("source") is None:
                    step["source_reference"] = {"sha256": sha256(source).hexdigest()}
                if members:
                    check = partial(_execute_recursive_and_record, before=cursor[0], entry=current, cursor=cursor,
                                    members=members, bindings=bindings, provenance=provenance)
                else:
                    check = partial(_execute_and_record, before=cursor[0], kind=order.text_value(step["object_type"]),
                        bindings=bindings, entry=current, cursor=cursor, protected=baseline,
                        external_calls=tuple(external.get(member_ids[0], [])), provenance=provenance)
                execute_ordered_step(connection, witness, step, source, completed, check, provenance=provenance)
                completed.update(member_ids)
                if len(entries) % _CHECKPOINT_INTERVAL == 0:
                    actual = tables.capture_table_catalog(connection, witness)
                    if actual != cursor[0]:
                        guard._deny(connection, "55000", "Q60_SUBGRAPH_CHECKPOINT_CATALOG_MISMATCH")
                    checkpoint: dict[str, JsonValue] = {"executed": len(entries), "id": identity,
                        "execution_ordinal": ranks[identity], "catalog_sha256": sha256(_catalog_bytes(actual)).hexdigest(),
                        "validation_status": "ran", "result": "pass"}
                    checkpoints.append(checkpoint)
                    print("Q60_SUBGRAPH_CHECKPOINT " + json.dumps(checkpoint, sort_keys=True), flush=True)
            connection.rollback()
    except Q60OrderEdgeMissing as error:
        name = error.identity.split("(", 1)[0].strip('"')
        internal = any(order.text_value(row["name"]).split("(", 1)[0] == name
                       for row in order.rows(graph, "reference_creator_index"))
        classification = "Q60_ORDER_EDGE_MISSING" if internal else "Q60_EXTERNAL_PRECONDITION_MISSING"
        failure = {"sqlstate": error.sqlstate, "message": classification + ":" + error.identity,
                   "runtime_safety_net_message": str(error), "native_message": error.native_message,
                   "identity": error.identity, "classification": classification,
                   "classification_basis": "selected_object_creator_exists" if internal else "no_selected_object_creator"}
    except DBAPIError as error:
        if not isinstance(error.orig, PgError):
            raise
        failure = {"sqlstate": error.orig.sqlstate, "message": error.orig.diag.message_primary,
                   "native_message": error.orig.diag.message_primary, "classification": "database_or_verifier_rejection"}
    finally:
        with engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            restored = tables.capture_table_catalog(connection, witness)
            if _catalog_bytes(restored) != baseline_bytes:
                raise AssertionError("Q60_SUBGRAPH_FULL_ROOT_ROLLBACK_MISMATCH")
            require_human_session_schema(connection, witness)
    if failure is not None:
        failure.update(id=current["id"], execution_ordinal=current["execution_ordinal"], object=current.get("object"))
        current.update(result="fail", failure=failure)
        catalog = record(current["catalog"])
        if catalog.get("result") == "running":
            catalog.update(validation_status="not_verified", result="fail", post_verification_completed=False)
    attempted = {order.text_value(entry["id"]) for entry in entries}
    unattempted: list[JsonValue] = [{"id": identity, "execution_ordinal": ranks[identity], "members": units[identity]["members"],
        "validation_status": "not_run", "reason": "stopped_at_first_failure" if failure is not None else "not_reached",
        "stopped_by": current["id"] if failure is not None else None} for identity in eligible if identity not in attempted]
    passed = sum(entry["result"] == "pass" for entry in entries)
    report: dict[str, JsonValue] = {"format": "DAYU_Q60_DEPENDENCY_CLOSED_RUN_V2", "execution_kind": "dependency_closed_subgraph",
        "executed": len(entries), "passed": passed, "failed": int(failure is not None),
        "not_run_blocked": len(array(plan["blocked"])), "not_run_tainted": len(array(plan["tainted"])),
        "not_run_after_stop": len(unattempted), "eligible_units": len(eligible), "execution_units": len(units),
        "source_steps": len(steps), "includes_real_I_admission_unit": True,
        "count_semantics": "executed=entered_unit_verification_including_I_and_first_failure;not_successful_SQL_count",
        "entries": [entry for entry in entries], "failure": failure, "blocked": plan["blocked"], "tainted": plan["tainted"],
        "not_run_after_stop_units": unattempted, "checkpoints": checkpoints,
        "lexical_fallback": _fallback_counts(graph, plan, entries), "budget_seconds": budget_seconds,
        "elapsed_seconds": monotonic() - started, "body_order_path": graph["artifact_path"],
        "body_order_sha256": graph["verified_artifact_sha256"],
        "root_rollback_exact": True, "retained_objects": 0,
        "baseline_catalog_sha256": sha256(baseline_bytes).hexdigest(),
        "restored_catalog_sha256": sha256(_catalog_bytes(restored)).hexdigest(),
        "installable": False, "live_acl_verified": False}
    return DependencyClosedRun(report, graph, expected)
