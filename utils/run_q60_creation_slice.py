"""仅回放冻结 v1 创建子图的历史探针；当前连续顺序门禁不跳步，出错必全根回滚。"""

from hashlib import sha256
from datetime import UTC, datetime
from collections import Counter
import json
from pathlib import Path

from psycopg import Error as PgError
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from utils import q60_creation_policy_baseline as creation
from utils import check_q60_install_order as order
from utils import q60_post_create as function_guard
from utils import q60_table_post_create as table_guard
from utils import q60_schema_post_create as schema_guard
from utils import q60_constraint_post_create as constraint_guard
from utils import q60_key_constraint as key_guard
from utils import q60_index_trigger_policy as index_guard
from utils import q60_type_view as type_guard
from utils import q60_function_post_create as complete_function_guard
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source

_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_CREATES = frozenset(("schema", "table", "constraint", "index", "function", "type", "view", "policy", "trigger"))
_FRONTIER = "external:original-0010-real-I-and-M3-0009"


def _source(root: Path, step: dict[str, JsonValue]) -> bytes:
    """参数为根路径和固定步骤；返回原 selector 字节；资产、选择器或摘要漂移抛 ValueError/OSError。"""
    reference = step["source_reference"]
    if not isinstance(reference, dict):
        raise ValueError("Q60_SLICE_SOURCE_REQUIRED")
    source = read_source(root, root.parent, order.text_value(reference["source"]))
    if len(source) != reference["asset_bytes"] or sha256(source).hexdigest() != reference["asset_sha256"]:
        raise ValueError("Q60_SLICE_SOURCE_DRIFT")
    selector = reference["selector"]
    if not isinstance(selector, list) or len(selector) != 2:
        raise ValueError("Q60_SLICE_SELECTOR_REQUIRED")
    start, end = selector
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
        raise ValueError("Q60_SLICE_SELECTOR_INVALID")
    result = source[start:end]
    if sha256(result).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_SLICE_STATEMENT_DRIFT")
    return result


def _catalog_bytes(document: dict[str, JsonValue]) -> bytes:
    """参数为真实目录；返回稳定 JSON 字节；非 JSON 形状抛序列化异常。"""
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def _is_check(source: bytes) -> bool:
    """参数为原约束语句；返回是否原生 CHECK；多命令或非 ADD CONSTRAINT 抛 ValueError。"""
    statement = pgast.record(pgast.parse_statement(source)["AlterTableStmt"])
    commands = pgast.array(statement["cmds"])
    if len(commands) != 1:
        raise ValueError("Q60_SLICE_SINGLE_CONSTRAINT_REQUIRED")
    command = pgast.record(pgast.record(commands[0])["AlterTableCmd"])
    if command["subtype"] != "AT_AddConstraint":
        raise ValueError("Q60_SLICE_ADD_CONSTRAINT_REQUIRED")
    declaration = pgast.record(pgast.record(command["def"])["Constraint"])
    return declaration["contype"] == "CONSTR_CHECK"


def _verify_create(connection: Connection, witness: MigrationLockWitness, before: dict[str, JsonValue],
        source: bytes, kind: str, bindings: dict[str, tuple[str, ...]], *, protected: dict[str, JsonValue],
        schema: schema_guard.PreparedSchemaCreate | None = None) -> dict[str, JsonValue]:
    """参数为原根上下文、原件、类别、重载图和可选 schema 前检；返回验后；缺 handler 或语义不支持即 PG 拒绝。"""
    if kind == "schema":
        if schema is None or schema.source_sha256 != sha256(source).hexdigest():
            function_guard._deny(connection, "55000", "Q60_SCHEMA_PREFLIGHT_REQUIRED")
        assert schema is not None
        return schema_guard.verify_created_schema(connection, witness, before, schema)
    if kind == "table":
        return table_guard.verify_created_table(connection, witness, before, source)
    if kind == "constraint":
        return (constraint_guard.verify_created_constraint(connection, witness, before, source, protected=protected) if _is_check(source)
            else key_guard.verify_created_key_constraint(connection, witness, before, source))
    if kind == "index":
        return index_guard.verify_created_index(connection, witness, before, source)
    if kind == "trigger":
        return index_guard.verify_created_trigger(connection, witness, before, source)
    if kind == "policy":
        return index_guard.verify_created_policy(connection, witness, before, source)
    if kind == "type":
        return type_guard.verify_created_type(connection, witness, before, source)
    if kind == "view":
        return type_guard.verify_created_view(connection, witness, before, source)
    if kind == "function":
        return complete_function_guard.verify_created_function(connection, witness, before, source, bindings)
    function_guard._deny(connection, "0A000", "Q60_SLICE_CREATE_HANDLER_REQUIRED:" + kind)
    raise AssertionError("unreachable")


def run_resolved_creation_slice(engine: Engine, root: Path, deadline_utc: datetime | None = None) -> dict[str, JsonValue]:
    """参数为调用方新建的独占 PG16 引擎与仓库根；返回真实创建/验后/失败及回滚证据。

    本函数只按原 ordinal 执行 static_unresolved 为空且前驱实际满足的创建子图，
    明确不是完整连续前缀。首个不支持的 handler、缺前驱或数据库失败即停止。
    永不提交新对象；数据库错误后整根回滚，再精确比对完整目录、版本和原权威历史。
    非数据库错误同样由根上下文回滚并向调用方传播，不签发成功证据。
    """
    if deadline_utc is not None and deadline_utc.tzinfo is None:
        raise ValueError("Q60_SLICE_TIMEZONE_AWARE_DEADLINE_REQUIRED")
    raw = (root / creation._POLICY).read_bytes()
    if sha256(raw).hexdigest() != _POLICY_SHA:
        raise ValueError("Q60_SLICE_POLICY_PIN_DRIFT")
    policy = creation.build_policy(root, root.parent)
    creation.validate_policy(raw, policy)
    entries: list[JsonValue] = []
    base = creation._pinned_document(root, creation._BASE, creation._BASE_SHA)
    grouped: dict[str, list[str]] = {}
    for item in order.rows(base, "objects"):
        if item["object_type"] == "function":
            signature = order.text_value(item["target"])
            grouped.setdefault(signature.split("(", 1)[0], []).append(signature)
    bindings = {name: tuple(dict.fromkeys(signatures)) for name, signatures in grouped.items()}
    completed = {_FRONTIER}
    policy_steps = order.rows(policy, "steps")
    first_blocked = next(step for step in policy_steps if step["static_unresolved"])
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        if connection.exec_driver_sql("SHOW server_version_num").scalar_one() != "160014":
            raise ValueError("Q60_SLICE_REQUIRES_ISOLATED_PG16_14")
        if connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() != ["0010_agent_run_outcomes"]:
            raise ValueError("Q60_SLICE_REQUIRES_REAL_0010_I")
        baseline = table_guard.capture_table_catalog(connection, witness)
        baseline_bytes = _catalog_bytes(baseline)
        baseline_owner: JsonValue = connection.exec_driver_sql("SELECT session_user::text").scalar_one()
        database_oid: JsonValue = connection.exec_driver_sql("SELECT oid::bigint FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()").scalar_one()
        baseline_heads = {"head": baseline["head"], "m3_head": baseline["m3_head"]}
    current: dict[str, JsonValue] = {}
    failure: dict[str, JsonValue] | None = None
    with engine.connect() as connection:
        try:
            with connection.begin():
                witness = acquire_migration_lock(connection)
                require_human_session_schema(connection, witness)
                connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path','pg_catalog, pg_temp',true)")
                cursor = table_guard.capture_table_catalog(connection, witness)
                if _catalog_bytes(cursor) != baseline_bytes:
                    raise ValueError("Q60_SLICE_BASELINE_DRIFT")
                entries.append({"ordinal": 1, "id": _FRONTIER, "validation_status": "ran", "result": "pass"})
                for ordinal, step in enumerate(policy_steps, 1):
                    if step["object_type"] not in _CREATES or step["static_unresolved"]:
                        continue
                    current = {"ordinal": ordinal, "id": step["id"], "object": step["object"],
                        "source_reference": step["source_reference"], "validation_status": "ran",
                        "create_status": "not_run", "catalog": {"validation_status": "not_run"},
                        "body": {"validation_status": "not_run"}, "result": "running"}
                    entries.append(current)
                    if deadline_utc is not None and datetime.now(UTC) >= deadline_utc:
                        function_guard._deny(connection, "57014", "Q60_SLICE_TIME_BUDGET_REACHED")
                    required = creation._strings(step["requires"])
                    missing = sorted(set(required) - completed)
                    if missing:
                        current["missing_predecessors"] = [value for value in missing]
                        function_guard._deny(connection, "55000", "Q60_SLICE_PREDECESSOR_NOT_EXECUTED:" + order.text_value(step["id"]))
                    source = _source(root, step)
                    kind = order.text_value(step["object_type"])
                    try:
                        words = order.tokens(source)
                        if kind != "constraint" and words[:1] != ("create",):
                            function_guard._deny(connection, "0A000", "Q60_SLICE_MUTATION_HANDLER_REQUIRED:" + kind)
                        if kind == "table":
                            table_guard.compile_table_source(source)
                        elif kind == "constraint":
                            if _is_check(source):
                                constraint_guard.compile_constraint_source(source)
                            else:
                                key_guard.compile_key_constraint_source(source)
                    except (ValueError, KeyError, IndexError) as error:
                        function_guard._deny(connection, "0A000", "Q60_SLICE_SOURCE_HANDLER_REQUIRED:" + str(error))
                    before = cursor
                    schema = (schema_guard.preflight_schema_create(connection, witness, before, source)
                              if kind == "schema" else None)
                    if kind == "constraint" and _is_check(source):
                        constraint_guard.preflight_created_constraint(connection, witness, before, source, protected=baseline)
                    current["create_status"] = "attempted"
                    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
                    current["create_status"] = "ran"
                    current["catalog"] = {"validation_status": "ran", "result": "running"}
                    checked = _verify_create(connection, witness, before, source, kind, bindings, protected=baseline, schema=schema)
                    after = checked.pop("catalog")
                    if not isinstance(after, dict):
                        function_guard._deny(connection, "55000", "Q60_SLICE_VERIFIED_CATALOG_REQUIRED")
                    assert isinstance(after, dict)
                    cursor = after
                    current["catalog"] = checked
                    current["body"] = checked.get("body", {"validation_status": "ran", "result": "not_applicable", "reason": "DDL expressions verified in catalog handler"})
                    current["result"] = "pass"
                    current["effect"] = "uncommitted_will_be_rolled_back"
                    current["catalog_after_sha256"] = sha256(_catalog_bytes(cursor)).hexdigest()
                    completed.add(order.text_value(step["id"]))
                    assert_migration_lock(connection, witness)
                    print(f"Q60_SLICE_RAN ordinal={ordinal} id={step['id']} OID={checked['oid']} owner={checked['owner']} catalog=pass body=not_applicable", flush=True)
                connection.rollback()
        except DBAPIError as error:
            if not isinstance(error.orig, PgError):
                raise
            failure = {"ordinal": current["ordinal"], "id": current["id"], "object": current["object"],
                "sqlstate": error.orig.sqlstate, "message": error.orig.diag.message_primary}
            current["result"] = "fail"
            current["failure"] = failure
            catalog = current["catalog"]
            if isinstance(catalog, dict) and catalog.get("result") == "running":
                catalog["result"] = "fail"
            print("Q60_SLICE_FAILURE " + json.dumps(failure, ensure_ascii=False), flush=True)
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        restored = table_guard.capture_table_catalog(connection, witness)
        if _catalog_bytes(restored) != baseline_bytes:
            differences: dict[str, JsonValue] = {}
            for key in baseline:
                if baseline[key] != restored[key]:
                    old, new = baseline[key], restored[key]
                    if isinstance(old, list) and isinstance(new, list):
                        old_rows = {json.dumps(row, sort_keys=True): row for row in old}
                        new_rows = {json.dumps(row, sort_keys=True): row for row in new}
                        differences[key] = {"removed": [row for digest, row in old_rows.items() if digest not in new_rows],
                            "added": [row for digest, row in new_rows.items() if digest not in old_rows]}
                    else:
                        differences[key] = {"before": old, "after": new}
            diagnostic = json.dumps(differences, ensure_ascii=False, indent=2)
            (root / "workspace/tmp/q60-rollback-catalog-difference.json").write_text(diagnostic)
            print("Q60_ROLLBACK_DIFFERENCE " + diagnostic, flush=True)
            raise AssertionError("Q60_SLICE_FULL_ROOT_ROLLBACK_MISMATCH")
        require_human_session_schema(connection, witness)
    created = sum(isinstance(entry, dict) and entry.get("create_status") == "ran" for entry in entries)
    passed = sum(isinstance(entry, dict) and entry.get("create_status") == "ran" and entry["result"] == "pass" for entry in entries)
    eligible = [step for step in policy_steps if step["object_type"] in _CREATES and not step["static_unresolved"]]
    remaining = Counter(order.text_value(step["object_type"]) for step in eligible if step["id"] not in completed)
    return {"format": "DAYU_Q60_CREATION_SLICE_REAL_RUN_V1", "policy_sha256": _POLICY_SHA,
        "execution_kind": "resolved_creation_subgraph_not_contiguous_install_prefix", "database_oid": database_oid,
        "session_owner": baseline_owner, "version": "160014", "entries": entries, "failure": failure,
        "created_steps": created, "passed_creations": passed, "passed_preconditions": 1,
        "deadline_utc": deadline_utc.isoformat() if deadline_utc is not None else None,
        "stop_reason": "time_budget" if failure is not None and failure["message"] == "Q60_SLICE_TIME_BUDGET_REACHED" else "guard_or_database_rejection" if failure is not None else "selected_creations_exhausted",
        "finished_at_utc": datetime.now(UTC).isoformat(), "eligible_creations": len(eligible),
        "remaining_by_object_type": {name: count for name, count in sorted(remaining.items())},
        "deferred_noncreation_resolved_steps": sum(step["object_type"] not in _CREATES and not step["static_unresolved"] for step in policy_steps),
        "unchanged_static_issues": pgast.record(policy["after"])["issues"],
        "unresolved_before": 1126, "unresolved_after": 1126,
        "unresolved_reduction": 0, "original_obligation_counts": policy["transferred_obligations"],
        "original_transferred_obligations_verified": 0,
        "full_prefix_blocked_at": first_blocked["id"], "full_prefix_static_unresolved": first_blocked["static_unresolved"],
        "heads": baseline_heads, "baseline_catalog_sha256": sha256(baseline_bytes).hexdigest(),
        "restored_catalog_sha256": sha256(_catalog_bytes(restored)).hexdigest(), "root_rollback_exact": True,
        "retained_objects": 0, "installable": False, "live_acl_verified": False}
