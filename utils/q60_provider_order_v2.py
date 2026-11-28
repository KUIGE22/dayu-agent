"""补全原 provider 输入并以真实 I 目录核全量 dayu 引用；生成后继依赖图，不修改旧图或授予安装许可。"""

from collections import deque
from hashlib import sha256
import json
from pathlib import Path

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness
from utils import check_q60_body_order as bodies
from utils import check_q60_creation_policy as policy
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline
from utils import q60_generated_selectors as generated
from utils.q60_pg16_ast import array, record
from utils.q60_provider_inputs_v2 import build_provider_input_v2, render_provider_input_v2
from utils.q60_reference_baseline import capture_reference_baseline
from utils.q60_reference_inventory import StatementSource, inventory_references
from utils.build_q60_formal_inputs import read_source

_DIRECTORY = "docs/plans/q60-formal-20261125/"
_INPUT_V2 = _DIRECTORY + "formal-input-manifest-v2.json"
_ORDER_V2 = _DIRECTORY + "install-order-v2.json"
_GRAPH_V3 = _DIRECTORY + "body-order-v3.json"
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_ACL_PROOF = _DIRECTORY + "install-order-acl-resolution-v1.json"
_ACL_SHA = "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"
_FALLBACK_LIMIT = "body_native_parse_unresolved"


def canonical_bytes(document: dict[str, JsonValue]) -> bytes:
    """参数为 JSON 文档；返回后继图固定序列化字节；非法 JSON 值抛序列化异常。"""
    return (json.dumps(document, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode()


def _pinned(root: Path, path: str, digest: str) -> dict[str, JsonValue]:
    """参数为根、旧产物路径与独立摘要；返回核验对象；字节漂移或坏 JSON 抛异常。"""
    raw = (root / path).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Q60_PROVIDER_ORDER_PIN_DRIFT:" + path)
    return record(json.loads(raw))


def _selected(root: Path, step: dict[str, JsonValue], cache: dict[str, bytes], digests: dict[str, str]) -> bytes:
    """参数为根、原步骤和只读缓存；返回精确原 selector 字节；任一整源/片段漂移抛异常。"""
    reference = record(step["source_reference"])
    name = order.text_value(reference["source"])
    if name not in cache:
        cache[name] = read_source(root, root.parent, name)
        digests[name] = sha256(cache[name]).hexdigest()
    raw = cache[name]
    if len(raw) != reference["asset_bytes"] or digests[name] != reference["asset_sha256"]:
        raise ValueError("Q60_PROVIDER_ORDER_ASSET_DRIFT:" + name)
    start, end = array(reference["selector"])
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("Q60_PROVIDER_ORDER_SELECTOR_INVALID")
    selected = raw[start:end]
    if sha256(selected).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_PROVIDER_ORDER_STATEMENT_DRIFT")
    return selected


def _expand(root: Path) -> tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为根；返回旧图、增量输入及扩展策略；旧图或新输入未封存/漂移抛异常，不访问数据库。"""
    old_graph = bodies.validate_body_order((root / bodies.OUTPUT).read_bytes(), root)
    old_policy = _pinned(root, policy._POLICY, order.text_value(record(old_graph["policy"])["sha256"]))
    provider = build_provider_input_v2(root)
    raw = (root / _INPUT_V2).read_bytes()
    if raw != render_provider_input_v2(provider).encode():
        raise ValueError("Q60_PROVIDER_ORDER_V2_INPUT_NOT_FIXED")
    steps = [dict(step) for step in order.rows(old_policy, "steps")]
    by_id = {order.text_value(step["id"]): step for step in steps}
    for override in order.rows(old_graph, "effective_step_overrides"):
        by_id[order.text_value(override["id"])].update(status=override["status"], static_unresolved=override["static_unresolved"])
    old_edges = {order.text_value(step["id"]): step["requires"] for step in order.rows(old_graph, "steps")}
    for step in steps:
        step["requires"] = old_edges[order.text_value(step["id"])]
    for operation in order.rows(record(provider["provider_input"]), "new_operations"):
        identity = order.text_value(operation["id"])
        if identity in by_id:
            raise ValueError("Q60_PROVIDER_ORDER_DUPLICATE_NEW_ID")
        created = operation["native_node"] == "CreateFunctionStmt"
        step: dict[str, JsonValue] = {"id": identity, "object": operation["object"], "object_type": "function",
            "source_reference": operation["source_reference"], "requires": [_FRONTIER], "requires_real_0010_I": True,
            "static_unresolved": [], "status": "runtime_obligations_pending",
            "transferred_issues": ["catalog", "body_dependencies"] if created else ["catalog"],
            "before_execution": ["original_migration_lock_and_actual_predecessors"],
            "after_execution": ["exact_catalog_source_owner_acl_delta"], "statement_idempotent": False,
            "failure_policy": "rollback_entire_root_transaction_keep_original_heads_catalog_and_acl"}
        steps.append(step)
        by_id[identity] = step
    expanded: dict[str, JsonValue] = {**old_policy, "format": "DAYU_Q60_CREATION_POLICY_V3", "steps": [step for step in steps],
        "input_manifest": {"path": _INPUT_V2, "bytes": len(raw), "sha256": sha256(raw).hexdigest()},
        "installable": False, "live_acl_verified": False}
    return old_graph, provider, expanded


def _statements(root: Path, steps: list[dict[str, JsonValue]]) -> tuple[tuple[StatementSource, ...], dict[str, str]]:
    """参数为根及完整来源策略；返回真实原件与动作到父单元映射；生成/源字节漂移抛异常。"""
    manifest = record(json.loads((root / bodies._GENERATED).read_bytes()))
    encoder_units = generated.load_generated_units(root, manifest)
    cache: dict[str, bytes] = {}
    digests: dict[str, str] = {}
    statements: list[StatementSource] = []
    parents: dict[str, str] = {}
    for step in steps:
        identity = order.text_value(step["id"])
        reference = record(step["source_reference"])
        if reference.get("source") is None:
            continue
        if identity in encoder_units:
            for ordinal, raw in enumerate(encoder_units[identity], 1):
                action = identity + "#action:" + str(ordinal)
                provenance: dict[str, JsonValue] = {"parent_step_id": identity, "source_specification": reference,
                    "sha256": sha256(raw).hexdigest(), "coordinate_space": "derived_original_sql_action"}
                statements.append(StatementSource(action, raw, provenance))
                parents[action] = identity
        else:
            raw = _selected(root, step, cache, digests)
            statements.append(StatementSource(identity, raw, reference, "replacement" in baseline._strings(step["static_unresolved"])))
            parents[identity] = identity
    return tuple(statements), parents


def _is_dayu(kind: str, name: str) -> bool:
    """参数为引用类别与名字；返回是否属于本轮必须闭合的 dayu 身份；无异常。"""
    return name.startswith("dayu_") if kind in ("role", "schema") else name.split(".", 1)[0].startswith("dayu_") and "." in name


def _providers(kind: str, name: str, registry: dict[tuple[str, str], set[str]]) -> set[str]:
    """参数为引用身份与真实创建者表；返回全部保守候选；不选择多实现或重载，无异常。"""
    if kind == "function_name":
        return set().union(*(providers for (category, candidate), providers in registry.items()
                             if category == "function" and candidate.split("(", 1)[0] == name))
    if kind == "qualified_object":
        return set().union(*(providers for (_, candidate), providers in registry.items()
                             if candidate == name or candidate.split("(", 1)[0] == name))
    return set(registry.get((kind, name), set()))


def _baseline_present(kind: str, name: str, actual: set[tuple[str, str]]) -> bool:
    """参数为引用身份及原实际 I 目录集合；返回精确类别存在性；词法候选只证明名字而非重载。"""
    if kind == "qualified_object":
        return any(candidate == name or candidate.split("(", 1)[0] == name for _, candidate in actual)
    return (kind, name) in actual


def _unavailable_nodes(graph: dict[str, set[str]], blocked: set[str]) -> set[str]:
    """参数为依赖边与直接阻断集；返回含循环也可终止的传递不可运行集合；未知节点抛 KeyError。"""
    reverse: dict[str, set[str]] = {identity: set() for identity in graph}
    for consumer, providers in graph.items():
        for provider in providers:
            reverse[provider].add(consumer)
    result = set(blocked)
    pending = deque(sorted(blocked))
    while pending:
        provider = pending.popleft()
        for consumer in sorted(reverse[provider] - result):
            result.add(consumer)
            pending.append(consumer)
    return result


def _compact_inventory(inventory: dict[str, JsonValue], statements: tuple[StatementSource, ...],
                       parents: dict[str, str], registry: dict[tuple[str, str], set[str]],
                       actual: set[tuple[str, str]]) -> dict[str, JsonValue]:
    """参数为完整原生盘点与来源表；返回按对象/阶段去重的全量引用清单及可重算证据摘要，不删除唯一引用。

    每条原引用完整 JSON 的摘要纳入保留重复计数的排序摘要；原 selector、AST 路径及完整提取器可重建全部出现位置。
    不把重复的同一对象调用及整份 source/AST 子树拷贝数十万遍，不改变任何运行期或图判定。
    """
    groups: dict[tuple[str, str, str, str], dict[str, JsonValue]] = {}
    digests: dict[tuple[str, str, str, str], list[str]] = {}
    reasons: dict[tuple[str, str, str, str], set[str]] = {}
    confidences: dict[tuple[str, str, str, str], set[str]] = {}
    for reference in order.rows(inventory, "references"):
        statement_id = order.text_value(reference["consumer"])
        consumer = parents[statement_id]
        kind, name = order.text_value(reference["kind"]), order.text_value(reference["name"])
        phase = order.text_value(reference["phase"])
        key = consumer, kind, name, phase
        if key not in groups:
            groups[key] = {"consumer": consumer, "kind": kind, "name": name, "phase": phase,
                "source_ref": statement_id, "ast_path_witness": reference["ast_path"],
                "decoded_character_range_witness": reference["decoded_character_range"],
                "native_semantics_witness_sha256": sha256(canonical_bytes({"value": reference.get("native_semantics")})).hexdigest(),
                "creator_candidates": [identity for identity in sorted(_providers(kind, name, registry))],
                "baseline_present": _baseline_present(kind, name, actual)}
            digests[key], reasons[key], confidences[key] = [], set(), set()
        digests[key].append(sha256(canonical_bytes(reference)).hexdigest())
        reasons[key].add(order.text_value(reference["reason"]))
        confidences[key].add(order.text_value(reference["confidence"]))
    references: list[JsonValue] = []
    for key, row in sorted(groups.items()):
        references.append({**row, "occurrences": len(digests[key]),
            "reasons": [value for value in sorted(reasons[key])], "confidences": [value for value in sorted(confidences[key])],
            "all_occurrence_evidence_sha256": sha256("\n".join(sorted(digests[key])).encode()).hexdigest()})
    return {"format": "DAYU_Q60_REFERENCE_INVENTORY_COMPACT_V1",
        "source_table": {statement.identity: statement.source for statement in statements},
        "creators": [{**{key: value for key, value in creator.items() if key != "source"},
                      "source_ref": creator["step_id"]} for creator in order.rows(inventory, "creators")],
        "references": references, "unsupported": inventory["unsupported"],
        "original_reference_occurrences": len(order.rows(inventory, "references")), "unique_phase_references": len(references),
        "occurrence_digest_encoding": "sha256_of_newline_join_sorted_sha256_of_each_original_reference_canonical_bytes_keep_multiplicity",
        "runtime_binding_verified": False, "installable": False}


def _acl_resolution(root: Path, steps: list[dict[str, JsonValue]], registry: dict[tuple[str, str], set[str]],
                    actual: set[tuple[str, str]], new_ids: set[str]) -> list[JsonValue]:
    """参数为原 ACL 证据、当前步骤及双来源对象表；返回原25逐条原因，只有角色/目标真实闭合才清 ACL issue。"""
    proof = _pinned(root, _ACL_PROOF, _ACL_SHA)
    originals = {order.text_value(row["id"]): row for row in order.rows(proof, "entries")}
    result: list[JsonValue] = []
    for step in steps:
        if "acl" not in baseline._strings(step["static_unresolved"]):
            continue
        identity = order.text_value(step["id"])
        old = originals[identity]
        parsed = record(old["parsed"])
        category = order.text_value(parsed["object_type"])
        kind = "relation" if category == "table" else category
        missing: list[JsonValue] = []
        sources: set[str] = set()
        for target in baseline._strings(parsed["targets"]):
            providers = _providers(kind, target, registry)
            sources.update(providers)
            if kind == "function_wildcard" or not providers and not _baseline_present(kind, target, actual):
                missing.append({"kind": kind, "name": target, "reason": "wildcard_catalog_not_authorized" if kind == "function_wildcard" else "missing_object_provider"})
        for role in baseline._strings(parsed["target_roles"]):
            if role != "public" and not _providers("role", role, registry) and ("role", role) not in actual:
                missing.append({"kind": "role", "name": role, "reason": "missing_role_provider"})
        resolved = not missing
        if resolved:
            step["static_unresolved"] = [issue for issue in baseline._strings(step["static_unresolved"]) if issue != "acl"]
        result.append({"id": identity, "previous_missing": old["missing"], "resolved_acl_creator_prerequisite": resolved,
            "directly_resolved_by_provider_v2": resolved and bool(sources & new_ids), "remaining": missing,
            "creator_candidates": [name for name in sorted(sources)], "live_acl_verified": False,
            "meaning": "creator_and_role_provenance_only_actual_DCL_still_requires_exact_postcheck"})
    return result


def build_provider_order(root: Path, real_baseline: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为仓库根及原锁严格真实 I 的实读目录；返回新图/策略与全量外部前置，不执行任何安装 SQL。

    静态名字解析不是 overload/dispatch 证明；原 DO/动态范围仍阻断，元数据探针只登记存在性，不发明 CREATE 环。
    原件漂移、坏前驱或未获接纳的新强连通分量抛异常/返回不可执行标记，禁止随机删边。
    """
    if real_baseline.get("strict_I_verified") is not True:
        raise ValueError("Q60_PROVIDER_ORDER_STRICT_REAL_I_BASELINE_REQUIRED")
    old_graph, provider, expanded = _expand(root)
    steps = order.rows(expanded, "steps")
    by_id = {order.text_value(step["id"]): step for step in steps}
    ranks = {identity: ordinal for ordinal, identity in enumerate(by_id, 1)}
    graph = {identity: set(baseline._strings(step["requires"])) for identity, step in by_id.items()}
    statements, parents = _statements(root, steps)
    inventory = inventory_references(statements)
    registry: dict[tuple[str, str], set[str]] = {}
    for creator in order.rows(inventory, "creators"):
        identity = parents[order.text_value(creator["step_id"])]
        if creator.get("replacement") is True or "replacement" in baseline._strings(by_id[identity]["static_unresolved"]):
            continue
        registry.setdefault((order.text_value(creator["kind"]), order.text_value(creator["name"])), set()).add(identity)
    actual = {(order.text_value(row["kind"]), order.text_value(row["name"])) for row in order.rows(real_baseline, "objects")}
    new_ids = set(baseline._strings(provider["new_selection"]))
    acl_rows = _acl_resolution(root, steps, registry, actual, new_ids)
    missing: list[JsonValue] = []
    resolved: list[JsonValue] = []
    edge_proof: list[JsonValue] = []
    deferred: list[JsonValue] = []
    deferred_edges: dict[str, set[str]] = {}
    seen_refs: set[tuple[str, str, str, str, str]] = set()
    for reference in order.rows(inventory, "references"):
        identity = parents[order.text_value(reference["consumer"])]
        kind, name = order.text_value(reference["kind"]), order.text_value(reference["name"])
        if not _is_dayu(kind, name):
            continue
        key = identity, kind, name, order.text_value(reference["reason"]), order.text_value(reference["phase"])
        if key in seen_refs:
            continue
        seen_refs.add(key)
        candidates = _providers(kind, name, registry)
        row: dict[str, JsonValue] = {**reference, "consumer": identity, "creator_candidates": [name for name in sorted(candidates, key=ranks.__getitem__)],
               "baseline_present": _baseline_present(kind, name, actual)}
        if not candidates and row["baseline_present"] is not True:
            missing.append({**row, "classification": "Q60_EXTERNAL_PRECONDITION_MISSING", "runtime_validation_status": "not_run"})
            issues = baseline._strings(by_id[identity]["static_unresolved"])
            if "external_precondition" not in issues:
                by_id[identity]["static_unresolved"] = [*issues, "external_precondition"]
        else:
            resolved.append(row)
            lookup = reference.get("phase") == "runtime_body_lookup"
            if lookup and row["baseline_present"] is not True and candidates:
                deferred.append(row)
                deferred_edges.setdefault(identity, set()).update(candidates)
            for candidate in candidates - {identity}:
                if not lookup:
                    graph[identity].add(candidate)
                    edge_proof.append({"consumer": identity, "provider": candidate, "kind": kind, "name": name,
                                       "reason": reference["reason"], "confidence": reference["confidence"]})
    scope_unresolved: list[JsonValue] = []
    for gap in order.rows(inventory, "unsupported"):
        identity = parents[order.text_value(gap["consumer"])]
        reason = order.text_value(gap["reason"])
        if reason in (_FALLBACK_LIMIT, "DO_execution_and_creator_scope_unresolved"):
            continue
        scope_unresolved.append({**gap, "consumer": identity})
        issues = baseline._strings(by_id[identity]["static_unresolved"])
        if "reference_scope_unresolved" not in issues:
            by_id[identity]["static_unresolved"] = [*issues, "reference_scope_unresolved"]
    for step in steps:
        issues = baseline._strings(step["static_unresolved"])
        step["status"] = "external_evidence_required" if step["id"] == _FRONTIER else "unresolved" if issues else "runtime_obligations_pending" if baseline._strings(step["transferred_issues"]) else "static_order_proven"
    definitions, comparison, operations = bodies._definitions(root, steps)
    definition_index = {definition.identity: definition for definition in definitions}
    provider_body_audit: list[JsonValue] = []
    for function in order.rows(record(provider["provider_input"]), "all_functions"):
        identity = order.text_value(record(function["create_operation"])["id"])
        definition = definition_index[identity]
        if definition.body_sha256 != function["prosrc_sha256"]:
            raise ValueError("Q60_PROVIDER_ORDER_BODY_SHA_MISMATCH:" + identity)
        provider_body_audit.append({"id": identity, "signature": definition.signature,
            "prosrc_sha256": definition.body_sha256, "native_parser_status": definition.body_parser_status,
            "native_parser_error": definition.body_parser_error, "runtime_validation_status": "not_run"})
    creators, quarantined = bodies.resolve_creators(definitions)
    short_names: dict[str, list[bodies.Definition]] = {}
    for candidates in creators.values():
        for candidate in candidates:
            short_names.setdefault(candidate.name.rsplit(".", 1)[-1], []).append(candidate)
    for consumer in definitions:
        for name in set(consumer.calls):
            candidates = creators.get(name, ()) if "." in name else tuple(short_names.get(name, []))
            for candidate in candidates:
                if candidate.identity != consumer.identity:
                    graph[consumer.identity].add(candidate.identity)
    blocked = {identity for identity, step in by_id.items() if baseline._strings(step["static_unresolved"])}
    hard_unavailable = _unavailable_nodes(graph, blocked)
    readiness = {identity: required | deferred_edges.get(identity, set()) for identity, required in graph.items()}
    readiness_unavailable = _unavailable_nodes(readiness, blocked)
    deferred_blockers: list[JsonValue] = []
    for identity, candidates in deferred_edges.items():
        unavailable = candidates & readiness_unavailable
        if unavailable and identity not in hard_unavailable:
            by_id[identity]["static_unresolved"] = [*baseline._strings(by_id[identity]["static_unresolved"]), "deferred_presence_unavailable"]
            by_id[identity]["status"] = "unresolved"
            deferred_blockers.append({"consumer": identity, "blocked_by_providers": [name for name in sorted(unavailable, key=ranks.__getitem__)],
                "reason": "runtime_lookup_target_in_order_but_unavailable_in_executable_closure"})
    settled, cycles = bodies.topological_order(graph, ranks)
    execution = bodies.recursive_execution_units(graph, ranks, cycles, definitions)
    expanded["after"] = baseline._counts(steps, "static_unresolved")
    expanded["format"] = "DAYU_Q60_INSTALL_ORDER_V2"
    expanded["scope"] = "owner provider-original-byte completion; full dayu reference provenance and strict real-I baseline; no ACL broadening or runtime success implied"
    expanded["source_step_order"] = "provenance_only_execute_atomic_units_in_execution_order"
    for identity, step in by_id.items():
        step["requires"] = [name for name in sorted(graph[identity], key=ranks.__getitem__)]
    expanded["execution_order"] = execution["execution_order"]
    expanded["execution_units"] = execution["execution_units"]
    expanded["execution_topological_order_possible"] = execution["execution_topological_order_possible"]
    compact_inventory = _compact_inventory(inventory, statements, parents, registry, actual)
    unique_edge_proof: dict[tuple[str, str, str, str], JsonValue] = {}
    for edge in edge_proof:
        row = record(edge)
        key = (order.text_value(row["consumer"]), order.text_value(row["provider"]),
               order.text_value(row["kind"]), order.text_value(row["name"]))
        unique_edge_proof.setdefault(key, row)
    old_recoveries = {order.text_value(row["id"]): row for row in order.rows(old_graph, "body_parser_recoveries")}
    recoveries: list[JsonValue] = []
    for definition in definitions:
        if definition.body_parser_status != "unparsed":
            continue
        recovery: dict[str, JsonValue] = dict(old_recoveries[definition.identity]) if definition.identity in old_recoveries else {
            "id": definition.identity, "signature": definition.signature, "source": definition.source,
            "parser_error": definition.body_parser_error, "pending_in_base_policy": False,
            "candidate_call_names": [name for name in sorted(set(definition.calls))],
            "confidence": "conservative_syntactic_names_not_type_overload_or_dispatch_binding",
            "runtime_binding_validation": "not_run_original_complete_body_validator_or_reject"}
        recovery["provider_v2_added"] = definition.identity in new_ids
        recoveries.append(recovery)
    result: dict[str, JsonValue] = {"format": "DAYU_Q60_BODY_ORDER_V3", "artifact_path": _GRAPH_V3,
        "policy": {"path": _ORDER_V2}, "input_manifest": expanded["input_manifest"],
        "previous_graph": {"path": bodies.OUTPUT, "sha256": sha256((root / bodies.OUTPUT).read_bytes()).hexdigest()},
        "generator_pins": [{"path": path, "bytes": len((root / path).read_bytes()), "sha256": sha256((root / path).read_bytes()).hexdigest()}
                           for path in ("utils/q60_provider_order_v2.py", "utils/q60_provider_inputs_v2.py", "utils/q60_reference_inventory.py",
                                        "utils/q60_reference_baseline.py", "utils/run_q60_dependency_closed.py")],
        "source_revision_notes": [{"path": "utils/q60_reference_inventory.py",
            "old_sha256": "404418fec45f06f25c9eee8b07d9b3d37ceca823bc205c9a42ba37a8eae5705a",
            "intermediate_post_DO_sha256": "ae94855f611710f65d691e2a6378507911ead0787eb5859f2ea3f912d64af0e7",
            "new_sha256": sha256((root / "utils/q60_reference_inventory.py").read_bytes()).hexdigest(),
            "reason": "review M1 DO executes immediately; review M2 INSERT target column-list parentheses are relation syntax, not missing function calls; no source SQL rewritten",
            "old_artifact_bytes_changed": False}],
        "generated": old_graph["generated"], "effective_step_overrides": [], "effective_policy_counts": expanded["after"],
        "steps": [{"id": identity, "requires": [name for name in sorted(required, key=ranks.__getitem__)],
            "source": by_id[identity]["source_reference"], "native_operation": operations.get(identity)} for identity, required in graph.items()],
        "reference_creator_index": [{"kind": kind, "name": name, "candidates": [identity for identity in sorted(ids, key=ranks.__getitem__)]}
                                    for (kind, name), ids in sorted(registry.items())],
        "reference_inventory": compact_inventory,
        "reference_resolution_summary": {"resolved_unique_reason_phase_records": len(resolved), "external_unique_reason_phase_records": len(missing)},
        "external_preconditions": missing,
        "reference_scope_unresolved": scope_unresolved, "reference_edges": [value for _, value in sorted(unique_edge_proof.items())],
        "deferred_presence_requirements": [{key: value for key, value in record(row).items() if key not in ("source", "native_semantics")}
                                           for row in deferred], "deferred_presence_blockers": deferred_blockers,
        "acl_resolution_v2": acl_rows, "real_I_reference_baseline": real_baseline,
        "body_parser_recoveries": recoveries, "body_comparison": comparison, "provider_body_audit": provider_body_audit,
        "external_call_preconditions": old_graph["external_call_preconditions"],
        "quarantined_replacements": quarantined, "cycles": [[identity for identity in members] for members in cycles],
        "topological_order_possible": len(settled) == len(graph), "total_edges": sum(map(len, graph.values())),
        "provider_new_operations": [identity for identity in sorted(new_ids, key=ranks.__getitem__)],
        "previous_failure_reclassification": {"id": "a009:s0003", "historical_sqlstate": "42883",
            "historical_safety_net": "Q60_ORDER_EDGE_MISSING", "root_cause": "EXTERNAL_PRECONDITION_EXCLUDED_FROM_V1_INPUT",
            "selected_provider_v2": True}, "installable": False, "live_acl_verified": False}
    result.update(execution)
    result["verified_artifact_sha256"] = sha256(canonical_bytes(result)).hexdigest()
    return result, expanded


def prepare_provider_inputs(root: Path, connection: Connection, witness: MigrationLockWitness) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为根与原准入根连接/锁；返回基于同库真实 I 目录的新图/策略；锁/目录/来源/闭包不符抛异常，不写数据库。"""
    actual = capture_reference_baseline(connection, witness)
    return build_provider_order(root, actual)
