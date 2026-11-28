"""真实 I 前沿上的严格连续 Q60 前缀探针；首个图缺边即停，不跳步、不签发安装回执。"""

from datetime import UTC, datetime, timedelta
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from pathlib import Path
import json

from psycopg import Error as PgError
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from utils import check_q60_creation_policy as policy_v2
from utils import check_q60_body_order as body_order
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline_policy
from utils import q60_generated_selectors as generated
from utils import q60_recursive_function_group as recursive
from utils import q60_post_create as guard
from utils import q60_table_post_create as tables
from utils import q60_schema_post_create as schemas
from utils import q60_constraint_post_create as constraints
from utils.q60_acl_post_create import execute_verified_acl
from utils.q60_alter_post_create import execute_verified_alter
from utils.q60_order_runtime import Q60OrderEdgeMissing, execute_ordered_step
from utils.q60_pg16_ast import record
from utils.q60_provenance_registry import ProvenanceRegistry
from utils.q60_body_trusted import verify_executor_body
from utils.run_q60_creation_slice import _catalog_bytes, _is_check, _source, _verify_create

_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_DEFAULT_BUDGET_SECONDS = 1_200
_PG16_MAJOR = 16
_PG_MAJOR_DIVISOR = 10_000
_CREATION_KINDS = frozenset(("schema", "table", "constraint", "index", "function", "type", "view", "policy", "trigger"))


@dataclass
class StatementExecution:
    """单条原文已成功执行的观测；与后置核验是否通过分开，不授予继续执行权限。"""

    completed: bool = False


def execute_prefix_statement(connection: Connection, witness: MigrationLockWitness, source: bytes, *,
                             before: dict[str, JsonValue], kind: str, bindings: dict[str, tuple[str, ...]],
                             protected: dict[str, JsonValue], execution: StatementExecution) -> dict[str, JsonValue]:
    """参数为已核顺序的同根上下文、原文与独立前像；执行原文一次并返回类型验后；不支持或漂移以 PG 拒绝。

    原 ACL/ALTER 执行器在执行原文前核对保护面并推导独立期望，不能先执行再调用它们。
    CREATE 与 ADD CONSTRAINT 使用原创建后守卫；此分派不免除静态未决或前驱检查。
    """
    words = order.tokens(source)
    if kind == "grant":
        checked = execute_verified_acl(connection, witness, before, source, protected)
        execution.completed = True
        return checked
    if words[:1] == ("alter",) and not (kind == "constraint" and "add" in words):
        checked = execute_verified_alter(connection, witness, before, source, protected)
        execution.completed = True
        return checked
    if kind not in _CREATION_KINDS or (kind != "constraint" and words[:1] != ("create",)):
        guard._deny(connection, "0A000", "Q60_PREFIX_EXECUTION_HANDLER_REQUIRED:" + kind)
    schema = schemas.preflight_schema_create(connection, witness, before, source) if kind == "schema" else None
    if kind == "constraint" and _is_check(source):
        constraints.preflight_created_constraint(connection, witness, before, source, protected=protected)
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    execution.completed = True
    return _verify_create(connection, witness, before, source, kind, bindings, protected=protected, schema=schema)


def _execute_and_record(connection: Connection, witness: MigrationLockWitness, source: bytes, *,
                   before: dict[str, JsonValue], kind: str, bindings: dict[str, tuple[str, ...]],
                   entry: dict[str, JsonValue], cursor: list[dict[str, JsonValue]],
                   protected: dict[str, JsonValue], external_calls: tuple[str, ...],
                   provenance: ProvenanceRegistry | None = None) -> None:
    """参数为原文与类型验后上下文；返回无并记录实际目录后像；任何预检、执行或验后错误原样传播，全根回滚。"""
    words = order.tokens(source)
    if words[:1] == ("create",) or kind == "constraint" and "add" in words:
        entry["create_status"] = "attempted"
    entry["execution_status"] = "attempted"
    _assert_external_names(connection, external_calls)
    entry["catalog"] = {"validation_status": "ran", "result": "running"}
    execution = StatementExecution()
    try:
        if provenance is not None and kind == "function" and words[:1] == ("create",):
            verify_executor_body(connection, source, provenance, order.text_value(entry["id"]))
        checked = execute_prefix_statement(connection, witness, source, before=before, kind=kind,
                                           bindings=bindings, protected=protected, execution=execution)
    finally:
        if execution.completed:
            entry["execution_status"] = "ran"
            if entry["create_status"] == "attempted":
                entry["create_status"] = "ran"
    after = checked.pop("catalog")
    if not isinstance(after, dict):
        guard._deny(connection, "55000", "Q60_PREFIX_VERIFIED_CATALOG_REQUIRED")
    assert isinstance(after, dict)
    expected_core = protected.get("pg_core_bindings_sha256")
    if not isinstance(expected_core, str) or after.get("pg_core_bindings_sha256") != expected_core:
        guard._deny(connection, "55000", "Q60_PREFIX_CORE_BINDINGS_CHANGED")
    if provenance is not None:
        provenance.verified_after(before, after)
    cursor[0] = after
    entry["catalog"] = checked
    entry["catalog_after_sha256"] = sha256(_catalog_bytes(after)).hexdigest()
    entry["result"] = "pass"


def _assert_external_names(connection: Connection, names: tuple[str, ...]) -> None:
    """参数为原根连接及图中没有创建者的调用名；返回无；实际函数或类型不存在以42883拒绝，不假定未知名全是内置。"""
    for name in names:
        parts = name.split(".")
        if len(parts) == 1:
            schema, routine = "pg_catalog", parts[0]
        elif len(parts) == 2:
            schema, routine = parts
        else:
            guard._deny(connection, "0A000", "Q60_BODY_EXTERNAL_QUALIFICATION_UNSUPPORTED:" + name)
            raise AssertionError("unreachable")
        present = connection.exec_driver_sql("""SELECT EXISTS(SELECT FROM pg_catalog.pg_proc p
            JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname=%s)
            OR pg_catalog.to_regtype(pg_catalog.format('%%I.%%I',%s::text,%s::text)) IS NOT NULL""",
            (schema, routine, schema, routine)).scalar_one()
        if present is not True:
            guard._deny(connection, "42883", "Q60_BODY_EXTERNAL_CALL_MISSING:" + name)


def _execute_recursive_and_record(connection: Connection, witness: MigrationLockWitness, source: bytes, *,
                                  before: dict[str, JsonValue], entry: dict[str, JsonValue],
                                  cursor: list[dict[str, JsonValue]], members: tuple[recursive.RecursiveFunctionSource, ...],
                                  bindings: dict[str, tuple[str, ...]],
                                  provenance: ProvenanceRegistry | None = None) -> None:
    """参数为已核组外前驱的同根上下文和逐字节原组；返回无并记录验后；任一组员/ABI/外部缺失或恢复失败原样抛出。"""
    if source != b"".join(member.source for member in members):
        guard._deny(connection, "55000", "Q60_PREFIX_RECURSIVE_BUNDLE_DRIFT")
    entry["create_status"] = "attempted"
    checked = recursive.execute_verified_recursive_function_group(connection, witness, before, members, bindings)
    after = checked.pop("catalog")
    if not isinstance(after, dict):
        guard._deny(connection, "55000", "Q60_PREFIX_VERIFIED_CATALOG_REQUIRED")
    assert isinstance(after, dict)
    if provenance is not None:
        provenance.verified_after(before, after)
    cursor[0] = after
    entry.update({"create_status": "ran", "execution_status": "ran", "catalog": checked,
                  "created_members": len(members), "result": "pass",
                  "catalog_after_sha256": sha256(_catalog_bytes(after)).hexdigest()})


def _created_count(entry: dict[str, JsonValue]) -> int:
    """参数为实际执行记录；返回成功执行 CREATE 的原成员数；非创建或未成功返回零，无预期异常。"""
    if entry.get("create_status") != "ran":
        return 0
    members = entry.get("members")
    return len(members) if isinstance(members, list) else 1


def run_ordered_prefix(engine: Engine, root: Path,
                       budget_seconds: int = _DEFAULT_BUDGET_SECONDS) -> dict[str, JsonValue]:
    """参数为独占隔离 PG 引擎、仓库根及正秒数预算；返回真实连续前缀与全根回滚证据，不提交对象。

    逐步执行，不因 asset_order 或后续对象可独立创建而跳过任何前步。
    参数无效抛 ValueError；全目录恢复不精确抛 AssertionError；未预期运行错误原样传播。
    首个缺边或数据库拒绝记录原 SQLSTATE 和消息后停止；不把可解析、未运行或失败的义务计为通过。
    """
    if type(budget_seconds) is not int or budget_seconds <= 0:
        raise ValueError("Q60_PREFIX_POSITIVE_BUDGET_REQUIRED")
    graph_raw = (root / body_order.OUTPUT).read_bytes()
    graph = body_order.validate_body_order(graph_raw, root)
    expected = baseline_policy._pinned_document(root, policy_v2._POLICY,
                                               order.text_value(record(graph["policy"])["sha256"]))
    steps = order.rows(expected, "steps")
    if steps[0]["id"] != _FRONTIER:
        raise ValueError("Q60_PREFIX_FRONTIER_REQUIRED")
    step_index = {order.text_value(step["id"]): step for step in steps}
    old_ordinals = {order.text_value(step["id"]): ordinal for ordinal, step in enumerate(steps, 1)}
    for override in order.rows(graph, "effective_step_overrides"):
        step = step_index[order.text_value(override["id"])]
        step["static_unresolved"], step["status"] = override["static_unresolved"], override["status"]
    units = {order.text_value(unit["id"]): unit for unit in order.rows(graph, "execution_units")}
    execution_order = baseline_policy._strings(graph["execution_order"])
    if not execution_order or execution_order[0] != _FRONTIER:
        raise ValueError("Q60_PREFIX_GRAPH_FRONTIER_REQUIRED")
    all_members = [name for unit in units.values() for name in baseline_policy._strings(unit["members"])]
    if len(all_members) != len(set(all_members)) or set(all_members) != set(step_index):
        raise ValueError("Q60_PREFIX_GRAPH_MEMBER_SET_MISMATCH")
    external_names: dict[str, list[str]] = {}
    for prerequisite in order.rows(graph, "external_call_preconditions"):
        for consumer in baseline_policy._strings(prerequisite["consumers"]):
            external_names.setdefault(consumer, []).append(order.text_value(prerequisite["name"]))
    bindings_lists: dict[str, list[str]] = {}
    for step in steps:
        if step["object_type"] != "function":
            continue
        identity = order.text_value(step["object"])
        if identity.startswith("function:"):
            signature = identity.removeprefix("function:")
            bindings_lists.setdefault(signature.split("(", 1)[0], []).append(signature)
    bindings = {name: tuple(dict.fromkeys(signatures)) for name, signatures in bindings_lists.items()}
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        version = int(connection.exec_driver_sql("SHOW server_version_num").scalar_one())
        if version // _PG_MAJOR_DIVISOR != _PG16_MAJOR:
            raise ValueError("Q60_PREFIX_REQUIRES_PG16")
        if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() != ["0010_agent_run_outcomes"]:
            raise ValueError("Q60_PREFIX_REQUIRES_REAL_0010_I")
        baseline = tables.capture_table_catalog(connection, witness)
    baseline_bytes = _catalog_bytes(baseline)
    completed = {_FRONTIER}
    entries: list[dict[str, JsonValue]] = [{"ordinal": 1, "id": _FRONTIER, "result": "pass",
                                         "validation_status": "ran", "evidence": "strict_M3_authority_carrier_anchor_history"}]
    current: dict[str, JsonValue] = {"ordinal": 0, "id": "body-order-admission", "object": "requires_graph",
                                   "create_status": "not_run", "catalog": {"validation_status": "not_run"}}
    failure: dict[str, JsonValue] | None = None
    deadline = datetime.now(UTC) + timedelta(seconds=budget_seconds)
    try:
        with engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            provenance = ProvenanceRegistry(connection, graph)
            connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog, pg_temp',true)")
            cursor = [tables.capture_table_catalog(connection, witness)]
            if _catalog_bytes(cursor[0]) != baseline_bytes:
                raise ValueError("Q60_PREFIX_BASELINE_DRIFT")
            if graph["execution_topological_order_possible"] is not True:
                guard._deny(connection, "55000", "Q60_BODY_ORDER_UNSUPPORTED_CYCLE")
            for ordinal, unit_id in enumerate(execution_order[1:], start=2):
                unit = units[unit_id]
                member_ids = baseline_policy._strings(unit["members"])
                step = dict(step_index[member_ids[0]])
                step["requires"] = unit["requires"]
                step["id"] = unit_id
                current = {"ordinal": ordinal, "id": unit_id, "object": step["object"],
                           "original_ordinals": [old_ordinals[name] for name in member_ids],
                           "members": [name for name in member_ids],
                           "create_status": "not_run", "catalog": {"validation_status": "not_run"},
                           "source_reference": step["source_reference"], "result": "running"}
                entries.append(current)
                if datetime.now(UTC) >= deadline:
                    guard._deny(connection, "57014", "Q60_PREFIX_TIME_BUDGET_REACHED")
                kind = order.text_value(step["object_type"])
                if len(member_ids) > 1:
                    originals = {member.source_id: member for member in recursive.original_recursive_function_group()}
                    if set(member_ids) != set(originals):
                        guard._deny(connection, "0A000", "Q60_PREFIX_RECURSIVE_GROUP_AUTHORITY_REQUIRED")
                    members = tuple(originals[name] for name in member_ids)
                    for member in members:
                        if member.source != _source(root, step_index[member.source_id]):
                            guard._deny(connection, "55000", "Q60_PREFIX_RECURSIVE_MEMBER_DRIFT")
                    source = b"".join(member.source for member in members)
                    step["source_reference"] = {"sha256": sha256(source).hexdigest()}
                    check = partial(_execute_recursive_and_record, before=cursor[0], entry=current, cursor=cursor,
                                    members=members, bindings=bindings, provenance=provenance)
                else:
                    reference = record(step["source_reference"])
                    if reference.get("source") is None:
                        source = b""
                        step["source_reference"] = {"sha256": sha256(source).hexdigest()}
                    elif reference.get("selector") is None:
                        generation: JsonValue = json.loads((root / order.text_value(record(graph["generated"])["path"])).read_bytes())
                        source = b"".join(generated.load_generated_units(root, record(generation))[unit_id])
                    else:
                        source = _source(root, step)
                    check = partial(_execute_and_record, before=cursor[0], kind=kind, bindings=bindings,
                                    entry=current, cursor=cursor, protected=baseline,
                                    external_calls=tuple(external_names.get(unit_id, [])), provenance=provenance)
                execute_ordered_step(connection, witness, step, source, completed, check, provenance=provenance)
                completed.update(member_ids)
            connection.rollback()
    except Q60OrderEdgeMissing as error:
        failure = {"sqlstate": error.sqlstate, "message": str(error), "native_message": error.native_message,
                   "identity": error.identity}
    except DBAPIError as error:
        if not isinstance(error.orig, PgError):
            raise
        failure = {"sqlstate": error.orig.sqlstate, "message": error.orig.diag.message_primary}
    if failure is not None:
        failure.update({"ordinal": current["ordinal"], "id": current["id"], "object": current["object"]})
        current["result"] = "fail"
        current["failure"] = failure
        catalog = current["catalog"]
        if isinstance(catalog, dict) and catalog.get("result") == "running":
            catalog["result"] = "fail"
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        restored = tables.capture_table_catalog(connection, witness)
        if _catalog_bytes(restored) != baseline_bytes:
            raise AssertionError("Q60_PREFIX_FULL_ROOT_ROLLBACK_MISMATCH")
        require_human_session_schema(connection, witness)
    counts = graph["effective_policy_counts"]
    assert isinstance(counts, dict)
    return {"format": "DAYU_Q60_ORDERED_PREFIX_V2", "execution_kind": "contiguous_prefix_no_skips",
            "entries": [entry for entry in entries], "failure": failure,
            "created": sum(_created_count(entry) for entry in entries),
            "passed": sum(entry.get("create_status") == "ran" and entry["result"] == "pass" for entry in entries),
            "passed_steps": sum(entry["result"] == "pass" for entry in entries),
            "static_unresolved": counts["unresolved"], "remaining_issues": counts["issues"],
            "base_policy_counts": expected["after"], "body_order_sha256": sha256(graph_raw).hexdigest(),
            "execution_units": len(units), "source_steps": len(steps),
            "root_rollback_exact": True, "retained_objects": 0,
            "baseline_catalog_sha256": sha256(baseline_bytes).hexdigest(),
            "restored_catalog_sha256": sha256(_catalog_bytes(restored)).hexdigest(),
            "installable": False, "live_acl_verified": False}
