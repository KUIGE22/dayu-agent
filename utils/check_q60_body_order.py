"""从固定 Q60 原文构建正文名字依赖图；隔离覆盖定义，报告保守歧义和精确强连通分量，不签发安装许可。"""

import argparse
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
import heapq
import json
from pathlib import Path

from pglast.parser import scan

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_function_bodies as audit
from utils import check_q60_creation_policy as policy
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline
from utils import q60_generated_selectors as generated
from utils import q60_pg16_ast as pgast
from utils.q60_object_reference_edges import build_object_reference_edges
from utils.build_q60_formal_inputs import read_source

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = "docs/plans/q60-formal-20261125/body-order-v2.json"
_POLICY_SHA = "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
_GENERATED = "docs/plans/q60-formal-20261125/generated-selectors-v1.json"
_GENERATED_SHA = "c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c"
_COMMENTS = frozenset(("SQL_COMMENT", "C_COMMENT"))
_SCOPE = "syntactic_function_name_matching_not_overload_or_dispatch_resolution"


@dataclass(frozen=True)
class Definition:
    """原生 CREATE FUNCTION 的真实定义及调用证据；不把 ALTER OWNER 当创建者。"""

    identity: str
    signature: str
    name: str
    calls: tuple[str, ...]
    pending_calls: tuple[str, ...]
    source: dict[str, JsonValue]
    replacement: bool
    body_parser_status: str
    body_sha256: str
    body_bytes: int
    declaration_sha256: str
    body_parser_error: str | None


def lexical_call_names(body: str) -> tuple[str, ...]:
    """参数为已解码正文；返回忽略注释和字串的名字调用候选；词法错误传播，不解析重载或动态字串。

    词法坐标是 Python 字符位置，保留 quoted identifier 大小写；同名候选只在图层去重。
    """
    tokens = [token for token in scan(body) if token.name not in _COMMENTS]
    result: list[str] = []
    for index, token in enumerate(tokens):
        if token.name != "IDENT" or index and tokens[index - 1].name == "ASCII_46":
            continue
        if index and tokens[index - 1].name == "INTO":
            continue
        names: list[str] = []
        cursor = index
        while cursor < len(tokens) and (tokens[cursor].name == "IDENT" or names and
                body[tokens[cursor].start:tokens[cursor].end + 1].replace("_", "a").isalnum()):
            text = body[tokens[cursor].start:tokens[cursor].end + 1]
            names.append(text[1:-1].replace('""', '"') if text.startswith('"') else text.lower())
            cursor += 1
            if cursor + 1 >= len(tokens) or tokens[cursor].name != "ASCII_46":
                break
            cursor += 1
        if cursor < len(tokens) and tokens[cursor].name == "ASCII_40":
            result.append(".".join(names))
    return tuple(result)


def _body_literals(native: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为完整原生函数声明；返回逐个未改写的 AS 正文字面量；错误形状抛 ValueError。"""
    result: list[str] = []
    for value in pgast.array(native.get("options", [])):
        option = pgast.record(pgast.record(value)["DefElem"])
        if option["defname"] == "as":
            for item in pgast.array(pgast.record(pgast.record(option["arg"])["List"])["items"]):
                body = order.text_value(pgast.record(pgast.record(item)["String"])["sval"])
                result.append(body)
    return tuple(result)


def _body_calls(native: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为完整原生函数声明；返回所有 AS 正文与原生 SQL body 的名字调用；错误形状抛 ValueError。"""
    result = [name for body in _body_literals(native) for name in lexical_call_names(body)]
    for feature in (audit._sql_features(native.get("sql_body")),):
        for call in order.rows(feature, "calls"):
            parts = baseline._strings(call["name_parts"])
            result.append(".".join(parts))
    return tuple(result)


def _fragment_names(statement: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为 audit_statement 的原结果；返回与 owner 脚本完全相同的逐 fragment 调用记录，不扩 occurrences。"""
    body = statement.get("body")
    if not isinstance(body, dict):
        return ()
    result: list[str] = []
    for fragment in order.rows(body, "sql_fragments"):
        if fragment["parse_status"] != "parsed":
            continue
        for call in order.rows(pgast.record(fragment["sql"]), "calls"):
            parts = baseline._strings(call["name_parts"])
            if len(parts) == 2 and parts[0] == "dayu_platform" or len(parts) == 1:
                result.append(parts[-1])
    return tuple(result)


def _native_call_names(statement: dict[str, JsonValue]) -> tuple[str, ...]:
    """参数为原生正文审计；返回已解析 fragment 的完整调用名；缺失/未解析片段不冒充完整覆盖。"""
    body = statement.get("body")
    if not isinstance(body, dict):
        return ()
    return tuple(".".join(baseline._strings(call["name_parts"]))
                 for fragment in order.rows(body, "sql_fragments") if fragment["parse_status"] == "parsed"
                 for call in order.rows(pgast.record(fragment["sql"]), "calls"))


def _selected_source(root: Path, step: dict[str, JsonValue], cache: dict[str, bytes]) -> bytes:
    """参数为根、固定步骤和原件缓存；返回原 selector 字节；整份源或选中语句漂移抛 ValueError/OSError。"""
    reference = pgast.record(step["source_reference"])
    path = order.text_value(reference["source"])
    if path not in cache:
        cache[path] = read_source(root, root.parent, path)
    raw = cache[path]
    if len(raw) != reference["asset_bytes"] or sha256(raw).hexdigest() != reference["asset_sha256"]:
        raise ValueError("Q60_BODY_ORDER_ASSET_DRIFT:" + path)
    start, end = pgast.array(reference["selector"])
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("Q60_BODY_ORDER_SELECTOR_INVALID")
    selected = raw[start:end]
    if sha256(selected).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_BODY_ORDER_STATEMENT_DRIFT")
    return selected


def resolve_creators(definitions: tuple[Definition, ...]) -> tuple[dict[str, tuple[Definition, ...]], list[JsonValue]]:
    """参数为真实 CREATE 定义；返回按名字索引的签名身份锚点与隔离后继；多非 replacement 同签名抛 ValueError。

    身份锚点由冻结 v2 非 replacement 创建声明确定，只供依赖名字定位，不选择最终生效实现。
    被隔离定义仍保留原步骤及阻断，不删除 SQL、不跳过步骤，也不授予替换既有守卫的权限。
    """
    signatures: dict[str, list[Definition]] = {}
    for definition in definitions:
        signatures.setdefault(definition.signature, []).append(definition)
    result: dict[str, list[Definition]] = {}
    quarantined: list[JsonValue] = []
    for signature, versions in sorted(signatures.items()):
        origins = [version for version in versions if not version.replacement]
        if len(origins) > 1:
            raise ValueError("Q60_BODY_ORDER_MULTIPLE_UNDECLARED_ORIGINS:" + signature)
        for version in versions:
            if version.replacement:
                quarantined.append({"id": version.identity, "signature": signature, "source": version.source,
                    "canonical_creator": origins[0].identity if origins else None,
                    "decision": "reject_until_explicit_controlled_successor_preimage_postimage_proof",
                    "diagnostic": "Q60_BODY_ORDER_REPLACEMENT_NOT_AUTHORIZED", "unresolved_retained": True})
        if origins:
            result.setdefault(origins[0].name, []).append(origins[0])
    return {name: tuple(values) for name, values in result.items()}, quarantined


def implementation_conflicts(definitions: tuple[Definition, ...]) -> list[JsonValue]:
    """参数为全部原生 CREATE；返回同签名不同正文/声明的冲突组，所有版本均阻断；不裁定任何最终实现。"""
    by_signature: dict[str, list[Definition]] = {}
    for definition in definitions:
        by_signature.setdefault(definition.signature, []).append(definition)
    return [{"signature": signature, "effective_implementation_selected": None,
             "decision": "owner_semantic_authority_required_all_variants_blocked",
             "diagnostic": "Q60_FUNCTION_IMPLEMENTATION_CONFLICT:" + signature,
             "members": [{"id": item.identity, "source": item.source, "body_bytes": item.body_bytes,
                          "body_sha256": item.body_sha256, "declaration_sha256": item.declaration_sha256}
                         for item in values]}
            for signature, values in sorted(by_signature.items())
            if len({item.declaration_sha256 for item in values}) > 1]


def _tarjan_components(graph: dict[str, set[str]], rank: dict[str, int]) -> list[list[str]]:
    """参数为已验证有向图及稳定 ordinal；返回全量含环 Tarjan SCC；使用显式栈，深链不依赖 Python 递归。"""
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    active: set[str] = set()
    component_stack: list[str] = []
    cycles: list[list[str]] = []
    for root in sorted(graph, key=rank.__getitem__):
        if root in indices:
            continue
        indices[root] = low[root] = len(indices)
        component_stack.append(root)
        active.add(root)
        frames: list[tuple[str, Iterator[str], str | None]] = [
            (root, iter(sorted(graph[root], key=rank.__getitem__)), None)]
        while frames:
            name, children, parent = frames[-1]
            child = next(children, None)
            if child is not None:
                if child not in indices:
                    indices[child] = low[child] = len(indices)
                    active.add(child)
                    component_stack.append(child)
                    frames.append((child, iter(sorted(graph[child], key=rank.__getitem__)), name))
                elif child in active:
                    low[name] = min(low[name], indices[child])
                continue
            frames.pop()
            if parent is not None:
                low[parent] = min(low[parent], low[name])
            if low[name] == indices[name]:
                members: list[str] = []
                while component_stack:
                    member = component_stack.pop()
                    active.remove(member)
                    members.append(member)
                    if member == name:
                        break
                if len(members) > 1 or name in graph[name]:
                    cycles.append(sorted(members, key=rank.__getitem__))
    return sorted(cycles, key=lambda members: rank[members[0]])


def topological_order(graph: dict[str, set[str]], rank: dict[str, int]) -> tuple[list[str], list[list[str]]]:
    """参数为 consumer→requires 图及固定原 ordinal；返回稳定拓扑前缀与精确环 SCC；缺边目标抛 ValueError。

    Kahn 按原 ordinal 只在已满足前驱者之间稳定取值，绝不随机打破环；迭代 Tarjan 枚举全部含环 SCC。
    """
    reverse: dict[str, set[str]] = {name: set() for name in graph}
    for consumer, required in graph.items():
        for provider in required:
            if provider not in graph:
                raise ValueError("Q60_BODY_ORDER_UNKNOWN_PREDECESSOR:" + provider)
            reverse[provider].add(consumer)
    indegree = {name: len(required) for name, required in graph.items()}
    ready = [(rank[name], name) for name, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    settled: list[str] = []
    while ready:
        _, name = heapq.heappop(ready)
        settled.append(name)
        for consumer in reverse[name]:
            indegree[consumer] -= 1
            if indegree[consumer] == 0:
                heapq.heappush(ready, (rank[consumer], consumer))
    return settled, _tarjan_components(graph, rank)


def _owner_naive(steps: list[dict[str, JsonValue]], definitions: tuple[Definition, ...]) -> dict[str, JsonValue]:
    """参数为固定步骤和原 fragment 结果；返回逐项重现 owner 保守算法的统计，不把其候选标签当真实 CREATE。"""
    creators: dict[str, list[str]] = {}
    pending = {order.text_value(step["id"]) for step in steps if step["status"] == "runtime_obligations_pending"}
    graph = {order.text_value(step["id"]): set(baseline._strings(step["requires"])) for step in steps}
    for step in steps:
        name = step["object"]
        if isinstance(name, str) and name.startswith("function:dayu_platform.") and step["status"] in (
                "static_order_proven", "runtime_obligations_pending"):
            creators.setdefault(name.removeprefix("function:dayu_platform.").split("(", 1)[0], []).append(order.text_value(step["id"]))
    attempts = 0
    ambiguities: dict[str, int] = {}
    for definition in definitions:
        if definition.identity not in pending:
            continue
        for name in set(definition.pending_calls):
            candidates = [candidate for candidate in creators.get(name, []) if candidate != definition.identity]
            if len(candidates) > 1:
                ambiguities[name] = len(candidates)
            attempts += len(candidates)
            graph[definition.identity].update(candidates)
    reverse_degrees = dict.fromkeys(graph, 0)
    for required in graph.values():
        for provider in required:
            reverse_degrees[provider] += 1
    ready = [name for name, degree in reverse_degrees.items() if degree == 0]
    settled = 0
    while ready:
        name = ready.pop()
        settled += 1
        for provider in graph[name]:
            reverse_degrees[provider] -= 1
            if reverse_degrees[provider] == 0:
                ready.append(provider)
    return {"body_candidate_attempts": attempts, "total_unique_edges": sum(len(required) for required in graph.values()),
            "ambiguous_names": len(ambiguities), "ambiguous_total_candidates": sum(ambiguities.values()),
            "owner_reverse_orientation_settled": settled, "owner_reverse_orientation_unsettled": len(graph) - settled,
            "warning": "object_type function includes ALTER OWNER; reverse Kahn residual is not a cycle membership proof"}


def source_adjacency_edges(steps: list[dict[str, JsonValue]]) -> tuple[tuple[str, str], ...]:
    """参数为固定步骤；返回 owner 脚本同口径的同源首尾相接 requires 对；位置相邻不授予语义依赖证明。"""
    references = {order.text_value(step["id"]): pgast.record(step["source_reference"]) for step in steps}
    result: list[tuple[str, str]] = []
    for step in steps:
        name = order.text_value(step["id"])
        own = references[name]
        selector = own.get("selector")
        if not isinstance(selector, list) or len(selector) != 2 or own.get("source") is None:
            continue
        for predecessor in baseline._strings(step["requires"]):
            other = references[predecessor]
            span = other.get("selector")
            if isinstance(span, list) and len(span) == 2 and own["source"] == other.get("source") and span[1] == selector[0]:
                result.append((name, predecessor))
    return tuple(result)


def _owner_source_ab(steps: list[dict[str, JsonValue]], definitions: tuple[Definition, ...],
                     adjacency: tuple[tuple[str, str], ...]) -> dict[str, JsonValue]:
    """参数为固定步骤、原 fragment 调用和相邻候选；返回原 owner A/B 同口径完整 SCC，不把首条 witness 当全部环。"""
    rank = {order.text_value(step["id"]): ordinal for ordinal, step in enumerate(steps)}
    status = {order.text_value(step["id"]): step["status"] for step in steps}
    creator: dict[str, str] = {}
    for definition in definitions:
        if definition.name.startswith("dayu_platform.") and status[definition.identity] in (
                "static_order_proven", "runtime_obligations_pending"):
            creator.setdefault(definition.name.removeprefix("dayu_platform."), definition.identity)
    result: dict[str, JsonValue] = {}
    for label, drop in (("keep_source_edges", False), ("drop_source_edges", True)):
        graph = {order.text_value(step["id"]): set(baseline._strings(step["requires"])) for step in steps}
        if drop:
            for consumer, provider in adjacency:
                graph[consumer].remove(provider)
        for definition in definitions:
            if status[definition.identity] != "runtime_obligations_pending":
                continue
            for name in set(definition.pending_calls):
                provider = creator.get(name)
                if provider is not None and provider != definition.identity:
                    graph[definition.identity].add(provider)
        settled, components = topological_order(graph, rank)
        result[label] = {"requires_edges": sum(len(required) for required in graph.values()),
                         "source_edges_removed": len(adjacency) if drop else 0,
                         "topological": not components, "settled": len(settled),
                         "cyclic_scc_count": len(components),
                         "cyclic_components": [[name for name in members] for members in components]}
    return result


def _owner_final_merge(root: Path, steps: list[dict[str, JsonValue]], definitions: tuple[Definition, ...],
                       adjacency: tuple[tuple[str, str], ...]) -> dict[str, JsonValue]:
    """参数为固定输入；返回最终 owner 脚本同口径的14条标签查找边及完整SCC；不把标签当真实创建证明。"""
    rank = {order.text_value(step["id"]): ordinal for ordinal, step in enumerate(steps, 1)}
    status = {order.text_value(step["id"]): step["status"] for step in steps}
    graph = {order.text_value(step["id"]): set(baseline._strings(step["requires"])) for step in steps}
    labels: dict[str, str] = {}
    for step in steps:
        label = step["object"]
        if isinstance(label, str) and not label.startswith(("grant:", "unresolved:")):
            labels.setdefault(label, order.text_value(step["id"]))
    creators: dict[str, str] = {}
    for definition in definitions:
        if definition.name.startswith("dayu_platform.") and status[definition.identity] in (
                "static_order_proven", "runtime_obligations_pending"):
            creators.setdefault(definition.name.removeprefix("dayu_platform."), definition.identity)
    for consumer, provider in adjacency:
        graph[consumer].remove(provider)
    for definition in definitions:
        if status[definition.identity] == "runtime_obligations_pending":
            for name in set(definition.pending_calls):
                provider = creators.get(name)
                if provider is not None and provider != definition.identity:
                    graph[definition.identity].add(provider)
    proof = baseline._pinned_document(root, baseline._ACL, baseline._ACL_SHA)
    added: list[JsonValue] = []
    for entry in order.rows(proof, "entries"):
        consumer = order.text_value(entry["id"])
        for item in order.rows(entry, "object_proofs"):
            provider = labels.get(order.text_value(item["object"]))
            if provider is not None and rank[provider] > rank[consumer] and provider not in graph[consumer]:
                graph[consumer].add(provider)
                added.append({"consumer": consumer, "creator": provider, "object": item["object"],
                              "consumer_ordinal": rank[consumer], "creator_ordinal": rank[provider]})
    settled, components = topological_order(graph, rank)
    return {"acl_creator_edges_added": len(added), "acl_creator_edges": added,
            "requires_edges": sum(len(values) for values in graph.values()), "topological": not components,
            "settled": len(settled), "cyclic_scc_count": len(components),
            "cyclic_components": [[name for name in members] for members in components],
            "scope_gap": "label table:sealed does not match true view:sealed creator; OWNER and role-only cases not enumerated"}


def _effective_steps(steps: list[dict[str, JsonValue]], false_flags: list[dict[str, JsonValue]],
                     conflicts: list[JsonValue]) -> list[dict[str, JsonValue]]:
    """参数为原策略、已证明误标的唯一视图与真实实现冲突；返回新派生门禁，不改冻结 v2 或选择实现。"""
    corrected_views = {order.text_value(entry["id"]) for entry in false_flags if entry["native_operation"] == "ViewStmt"}
    conflict_members = {order.text_value(member["id"]) for conflict in conflicts
                        for member in order.rows(pgast.record(conflict), "members")}
    result: list[dict[str, JsonValue]] = []
    for step in steps:
        identity = order.text_value(step["id"])
        issues = baseline._strings(step["static_unresolved"])
        if identity in corrected_views:
            issues = [issue for issue in issues if issue != "replacement"]
        if identity in conflict_members:
            issues.append("implementation_conflict")
        status = "unresolved" if issues else "runtime_obligations_pending" if baseline._strings(step["transferred_issues"]) else step["status"]
        result.append({"id": identity, "status": status, "static_unresolved": [issue for issue in issues],
                       "base_status": step["status"], "base_static_unresolved": step["static_unresolved"],
                       "unique_view_replacement_corrected": identity in corrected_views,
                       "all_implementation_variants_blocked": identity in conflict_members})
    return result


def _compact_object_evidence(objects: dict[str, JsonValue], ranks: dict[str, int]) -> dict[str, JsonValue]:
    """参数为完整对象来源证明和固定 ordinal；返回绑定原策略的精确来源引用，避免逐边重复整份 source 字段；坏身份抛 KeyError。"""
    result = dict(objects)
    for category in ("provenance", "missing_refs", "quarantined_replacements", "static_replacement_false_flags"):
        compact: list[JsonValue] = []
        for item in order.rows(objects, category):
            row = {key: value for key, value in item.items() if key not in ("source", "consumer_source", "creator_source")}
            consumer = item.get("consumer") or item.get("id")
            if isinstance(consumer, str):
                row["source_ref"] = f"policy#/steps/{ranks[consumer] - 1}/source_reference"
            creator = item.get("requires")
            if isinstance(creator, str):
                row["creator_source_ref"] = f"policy#/steps/{ranks[creator] - 1}/source_reference"
            compact.append(row)
        result[category] = compact
    return result


def recursive_execution_units(graph: dict[str, set[str]], ranks: dict[str, int], components: list[list[str]],
                              definitions: tuple[Definition, ...]) -> dict[str, JsonValue]:
    """参数为原始名字图及精确 SCC；返回原子互递归组的商图，不删除原边或跳过成员；不支持的环保留阻断。

    仅唯一真源、未声明 replacement 的原生函数声明可使用 owner 授权的同根先创建后整体存在性核验。
    组内原边仍在主图，商图只把它们标为组内延后核验；缺组外前驱、任一成员失败必须全根回滚。
    """
    declarations = {definition.identity: definition for definition in definitions}
    membership = {name: name for name in graph}
    groups: list[JsonValue] = []
    blocked: list[JsonValue] = []
    for members in components:
        if any(name not in declarations or declarations[name].replacement for name in members):
            blocked.append([name for name in members])
            continue
        identity = "recursive-group:" + sha256("\n".join(members).encode()).hexdigest()[:16]
        for member in members:
            membership[member] = identity
        groups.append({"id": identity, "members": [name for name in members],
            "signatures": [declarations[name].signature for name in members],
            "approval_basis": "owner_authorized_same_root_mutually_recursive_declarations_then_whole_group_presence_check",
            "source_byte_rewrite_allowed": False, "member_skip_allowed": False,
            "creation_sequence": "stable_original_ordinal_not_random",
            "check_function_bodies": "transaction_local_off_only_during_group_restore_before_postcheck",
            "postcheck": "every_exact_signature_oid_catalog_source_and_external_dependencies_before_any_completion_marker",
            "runtime_validation_status": "not_run"})
    units: dict[str, set[str]] = {}
    unit_members: dict[str, list[str]] = {}
    for name, unit in membership.items():
        units.setdefault(unit, set())
        unit_members.setdefault(unit, []).append(name)
        for predecessor in graph[name]:
            if membership[predecessor] != unit:
                units[unit].add(membership[predecessor])
    unit_rank = {name: min(ranks[member] for member in members) for name, members in unit_members.items()}
    ordered, remaining = topological_order(units, unit_rank)
    return {"recursive_groups": groups, "unsupported_cycles": blocked,
        "execution_topological_order_possible": not remaining and not blocked,
        "execution_order": [name for name in ordered],
        "execution_units": [{"id": name, "members": [member for member in sorted(unit_members[name], key=ranks.__getitem__)],
            "requires": [predecessor for predecessor in sorted(units[name], key=unit_rank.__getitem__)]}
            for name in sorted(units, key=unit_rank.__getitem__)],
        "remaining_execution_cycle_components": [[name for name in members] for members in remaining]}


def _definitions(root: Path, steps: list[dict[str, JsonValue]]) -> tuple[tuple[Definition, ...], dict[str, JsonValue], dict[str, str]]:
    """参数为根及固定 v2 步骤；返回原生定义、owner 统计口径和操作类型全集；任何来源/声明漂移抛异常。"""
    raw = (root / _GENERATED).read_bytes()
    if sha256(raw).hexdigest() != _GENERATED_SHA:
        raise ValueError("Q60_BODY_ORDER_GENERATED_PIN_DRIFT")
    document: JsonValue = json.loads(raw)
    units = generated.load_generated_units(root, pgast.record(document))
    cache: dict[str, bytes] = {}
    first: dict[str, int] = {}
    for ordinal, step in enumerate(steps, 1):
        identity = step["object"]
        if isinstance(identity, str) and identity.startswith("function:dayu_platform.") and step["status"] in (
                "static_order_proven", "runtime_obligations_pending"):
            first.setdefault(identity.removeprefix("function:dayu_platform.").split("(", 1)[0], ordinal)
    backwards: list[tuple[int, int, str]] = []
    backwards_steps: set[int] = set()
    unknown: Counter[str] = Counter()
    definitions: list[Definition] = []
    operations: dict[str, str] = {}
    parsed = body_failures = 0
    for ordinal, step in enumerate(steps, 1):
        if step["object_type"] != "function" and step["status"] != "runtime_obligations_pending":
            continue
        identity = order.text_value(step["id"])
        source = units[identity][0] if identity in units else _selected_source(root, step, cache)
        tree = pgast.parse_statement(source)
        operation = next(iter(tree))
        operations[identity] = operation
        statement = audit.audit_statement(source)
        fragment_names = _fragment_names(statement)
        if step["status"] == "runtime_obligations_pending":
            parsed += 1
            body = statement.get("body")
            body_failures += isinstance(body, dict) and body.get("native_plpgsql_status") == "unparsed"
            for name in fragment_names:
                provider = first.get(name)
                if provider is None:
                    unknown[name] += 1
                elif provider > ordinal:
                    backwards.append((ordinal, provider, name))
                    backwards_steps.add(ordinal)
        if operation != "CreateFunctionStmt":
            continue
        native = pgast.record(tree[operation])
        name = ".".join(order.text_value(pgast.record(pgast.record(part)["String"])["sval"])
                        for part in pgast.array(native["funcname"]))
        signature = order.text_value(step["object"]).removeprefix("function:")
        declaration_calls = [".".join(baseline._strings(call["name_parts"]))
                             for call in order.rows(audit._sql_features(native), "calls")]
        body_result = pgast.record(statement["body"])
        fallback = body_result["native_plpgsql_status"] == "unparsed" or any(
            fragment["parse_status"] != "parsed" for fragment in order.rows(body_result, "sql_fragments"))
        calls = tuple((*_native_call_names(statement), *(_body_calls(native) if fallback else ()), *declaration_calls))
        bodies = "\n".join(_body_literals(native)).encode()
        declaration = {key: value for key, value in native.items() if key != "replace"}
        definitions.append(Definition(identity, signature, name, calls, fragment_names,
            pgast.record(step["source_reference"]), "replacement" in baseline._strings(step["static_unresolved"]),
            order.text_value(pgast.record(statement["body"])["native_plpgsql_status"]),
            sha256(bodies).hexdigest(), len(bodies),
            sha256(json.dumps(audit._semantic(declaration), sort_keys=True).encode()).hexdigest(),
            order.text_value(body_result["native_plpgsql_error"]) if body_result.get("native_plpgsql_error") is not None else None))
    comparison: dict[str, JsonValue] = {"pending_steps": sum(step["status"] == "runtime_obligations_pending" for step in steps),
        "parsed": parsed, "parse_failed": 0, "backwards_edge_count": len(backwards),
        "backwards_steps": len(backwards_steps), "distinct_later_names": len({row[2] for row in backwards}),
        "unknown_reference_names": len(unknown), "unknown_reference_occurrences": sum(unknown.values()),
        "worst_gap": list(max(((later - earlier, earlier, later, name) for earlier, later, name in backwards), default=())),
        "body_parser_failures_despite_successful_outer_parse": body_failures,
        "unknown_names": dict(sorted(unknown.items()))}
    return tuple(definitions), comparison, operations


def build_body_order(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回带名字边、候选消歧、拓扑或 SCC 的固定派生图；任何输入漂移抛异常，不连接数据库。"""
    raw = (root / policy._POLICY).read_bytes()
    if sha256(raw).hexdigest() != _POLICY_SHA:
        raise ValueError("Q60_BODY_ORDER_POLICY_PIN_DRIFT")
    current = policy.build_policy(root, root.parent)
    policy.validate_policy(raw, current)
    steps = order.rows(current, "steps")
    ranks = {order.text_value(step["id"]): ordinal for ordinal, step in enumerate(steps, 1)}
    graph = {order.text_value(step["id"]): set(baseline._strings(step["requires"])) for step in steps}
    original_edges = sum(len(required) for required in graph.values())
    definitions, comparison, operations = _definitions(root, steps)
    owner_naive = _owner_naive(steps, definitions)
    adjacency = source_adjacency_edges(steps)
    owner_source_ab = _owner_source_ab(steps, definitions, adjacency)
    owner_final = _owner_final_merge(root, steps, definitions, adjacency)
    for consumer, provider in adjacency:
        graph[consumer].remove(provider)
    objects = build_object_reference_edges(root)
    conflicts = implementation_conflicts(definitions)
    effective = _effective_steps(steps, order.rows(objects, "static_replacement_false_flags"), conflicts)
    object_edges_added = 0
    restored_object_pairs: set[tuple[str, str]] = set()
    for edge in order.rows(objects, "edges"):
        consumer, provider = order.text_value(edge["consumer"]), order.text_value(edge["requires"])
        if consumer not in graph or provider not in graph:
            raise ValueError("Q60_BODY_ORDER_OBJECT_EDGE_UNKNOWN_STEP")
        if provider not in graph[consumer]:
            object_edges_added += 1
        graph[consumer].add(provider)
        restored_object_pairs.add((consumer, provider))
    creators, quarantined = resolve_creators(definitions)
    simple: dict[str, list[Definition]] = {}
    for candidates in creators.values():
        for candidate in candidates:
            simple.setdefault(candidate.name.rsplit(".", 1)[-1], []).append(candidate)
    edges: list[JsonValue] = []
    self_references: list[JsonValue] = []
    ambiguous: dict[str, JsonValue] = {}
    external_calls: dict[str, list[str]] = {}
    for consumer in definitions:
        for name in sorted(set(consumer.calls)):
            candidates = creators.get(name, ()) if "." in name else tuple(simple.get(name, []))
            if not candidates:
                external_calls.setdefault(name, []).append(consumer.identity)
            if len(candidates) > 1:
                ambiguous[name] = [{"id": candidate.identity, "signature": candidate.signature} for candidate in candidates]
            for candidate in candidates:
                if candidate.identity == consumer.identity:
                    self_references.append({"id": consumer.identity, "name": name,
                        "basis": "same_statement_self_reference_no_predecessor_edge_post_create_binding_required"})
                    continue
                added = candidate.identity not in graph[consumer.identity]
                graph[consumer.identity].add(candidate.identity)
                edges.append({"consumer": consumer.identity, "provider": candidate.identity, "name": name,
                    "new_edge": added, "ambiguity": len(candidates) > 1, "basis": _SCOPE})
    successor_edges_added = 0
    for item in quarantined:
        entry = pgast.record(item)
        if isinstance(entry["canonical_creator"], str):
            successor_edges_added += entry["canonical_creator"] not in graph[order.text_value(entry["id"])]
            graph[order.text_value(entry["id"])].add(entry["canonical_creator"])
    settled, components = topological_order(graph, ranks)
    execution = recursive_execution_units(graph, ranks, components, definitions)
    references = {order.text_value(step["id"]): step["source_reference"] for step in steps}
    base_statuses = {order.text_value(step["id"]): step["status"] for step in steps}
    body_pairs = {(order.text_value(pgast.record(edge)["consumer"]), order.text_value(pgast.record(edge)["provider"]))
                  for edge in edges}
    body_only: dict[str, set[str]] = {name: set() for name in graph}
    for consumer, provider in body_pairs:
        body_only[consumer].add(provider)
    _, body_cycles = topological_order(body_only, ranks)
    cycle_rows: list[JsonValue] = []
    for members in components:
        member_set = set(members)
        cycle_rows.append({"members": [{"id": name, "original_ordinal": ranks[name], "source": references[name]} for name in members],
            "internal_edges": [{"consumer": name, "provider": required,
                "basis": "body_name_resolution" if (name, required) in body_pairs
                         else "native_object_reference" if (name, required) in restored_object_pairs
                         else "original_requires_or_controlled_successor_origin",
                "same_source_original_constraint": (name, required) not in body_pairs and
                    isinstance(references[name], dict) and isinstance(references[required], dict) and
                    pgast.record(references[name]).get("source") == pgast.record(references[required]).get("source")}
                for name in members for required in sorted(graph[name] & member_set, key=ranks.__getitem__)],
            "classification": "cycle_in_conservative_graph_not_proven_runtime_recursion"})
    result: dict[str, JsonValue] = {"format": "DAYU_Q60_BODY_ORDER_V2", "policy": {"path": policy._POLICY, "sha256": _POLICY_SHA},
        "cycle_algorithm": "iterative_Tarjan_all_strongly_connected_components_not_first_CycleError",
        "generator_pins": [{"path": path, "bytes": len((root / path).read_bytes()),
                            "sha256": sha256((root / path).read_bytes()).hexdigest()}
                           for path in ("utils/check_q60_body_order.py", "utils/q60_object_reference_edges.py",
                                        "utils/audit_q60_function_bodies.py")],
        "generated": {"path": _GENERATED, "sha256": _GENERATED_SHA}, "database_access": False, "sql_executed": False,
        "installable": False, "name_resolution_scope": _SCOPE, "comparison_with_owner": comparison,
        "owner_naive_comparison": owner_naive,
        "owner_source_adjacency_ab": owner_source_ab,
        "owner_final_merge_comparison": owner_final,
        "source_adjacency_edges_removed": [{"consumer": consumer, "provider": provider,
            "basis_removed": "same_source_selector_adjacency_is_not_dependency_evidence"} for consumer, provider in adjacency],
        "object_reference_edges_added": object_edges_added,
        "object_reference_evidence": _compact_object_evidence(objects, ranks),
        "source_adjacency_pairs_independently_proved_as_object_references": sum(pair in restored_object_pairs for pair in adjacency),
        "acl_owner_forward_creator_corrections": [
            {"consumer": item["consumer"], "creator": item["requires"], "kind": item["kind"],
             "object": item["reference"], "reason": item["reason"],
             "old_consumer_ordinal": ranks[order.text_value(item["consumer"])],
             "old_creator_ordinal": ranks[order.text_value(item["requires"])],
             "source": item["consumer_source"], "creator_source": item["creator_source"]}
            for item in order.rows(objects, "provenance")
            if item["reason"] in ("owner_target", "grant_target", "native_role_reference") and
               ranks[order.text_value(item["requires"])] > ranks[order.text_value(item["consumer"])]],
        "steps": [{"id": name, "original_ordinal": ranks[name], "requires": [required for required in sorted(graph[name], key=ranks.__getitem__)],
                   "source": references[name], "native_operation": operations.get(name)} for name in ranks],
        "canonical_function_creators": [{"id": candidate.identity, "name": candidate.name,
            "signature": candidate.signature, "source": candidate.source} for candidates in creators.values() for candidate in candidates],
        "creator_resolution": "native_CREATE_only_and_original_v2_replacement_quarantine_no_random_origin_choice",
        "creation_anchor_is_not_effective_implementation_selection": True,
        "function_implementation_conflicts": conflicts,
        "effective_step_overrides": [step for step in effective if step["status"] != step["base_status"] or
                                     step["static_unresolved"] != step["base_static_unresolved"]],
        "effective_policy_counts": baseline._counts(effective, "static_unresolved"),
        "view_replacement_correction_reason": "one native CREATE VIEW preceded only by ALTER OWNER; dependency ordering error, not duplicate definition",
        "quarantined_replacements": quarantined, "self_references": self_references,
        "body_edges": edges, "original_edges": original_edges, "total_edges": sum(len(required) for required in graph.values()),
        "external_call_preconditions": [{"name": name, "consumers": [consumer for consumer in consumers],
            "classification": "explicit_pg_catalog" if name.startswith("pg_catalog.") else "requires_actual_name_or_type_presence_not_assumed_builtin",
            "missing_diagnostic": "Q60_BODY_EXTERNAL_CALL_MISSING:" + name, "runtime_validation_status": "not_run"}
            for name, consumers in sorted(external_calls.items())],
        "callsite_extraction": "native_FuncCall_primary_with_explicit_conservative_lexer_fallback_for_unparsed_PL_bodies",
        "body_edges_added": sum(pgast.record(edge)["new_edge"] is True for edge in edges),
        "controlled_successor_edges_added": successor_edges_added,
        "remaining_ambiguous_names": len(ambiguous), "ambiguities": ambiguous,
        "registry_overloaded_names": {name: len(candidates) for name, candidates in creators.items() if len(candidates) > 1},
        "remaining_ambiguous_dayu_platform_names": sum(name.startswith("dayu_platform.") for name in ambiguous),
        "body_only_cycle_components": [[name for name in members] for members in body_cycles],
        "body_only_graph_acyclic": not body_cycles,
        "body_only_is_diagnostic_not_an_authorized_removal_of_original_requires": True,
        "topological_order_possible": len(settled) == len(graph), "topological_prefix": [name for name in settled],
        "unsettled": len(graph) - len(settled), "cycles": cycle_rows,
        "function_body_outer_parser_limits": "outer_parse_success_does_not_imply_all_PL_fragments_parsed; native lexer covers decoded bodies conservatively",
        "body_parser_recoveries": [{"id": definition.identity, "original_ordinal": ranks[definition.identity],
            "signature": definition.signature, "source": definition.source,
            "base_policy_status": base_statuses[definition.identity],
            "pending_in_base_policy": base_statuses[definition.identity] == "runtime_obligations_pending",
            "parser_error": definition.body_parser_error,
            "reason_class": "composite_or_row_field_binding_unavailable_offline" if "not a known variable" in (definition.body_parser_error or "")
                            else "native_PL_form_rejected_not_proven_runtime_failure",
            "remedy": "native_lexer_candidates_retained_in_requires_not_empty_dependency_set",
            "confidence": "conservative_syntactic_names_not_type_overload_or_dispatch_binding",
            "candidate_call_names": [name for name in sorted(set(definition.calls))],
            "runtime_binding_validation": "not_run_original_complete_body_validator_or_reject"}
            for definition in definitions if definition.body_parser_status == "unparsed"],
        "base_policy_counts_unchanged": current["after"]}
    result.update(execution)
    return result


def validate_body_order(raw: bytes, root: Path) -> dict[str, JsonValue]:
    """参数为候选图字节与根；返回从固定输入重算的图；任一边、来源、消歧、顺序或环漂移抛 ValueError。"""
    expected = build_body_order(root)
    if raw != order.render_order(expected).encode():
        raise ValueError("Q60_BODY_ORDER_MANIFEST_DRIFT")
    return expected


def main() -> None:
    """参数来自只读 CLI；返回无并输出全图或统计；任何输入或候选图漂移抛异常，不写数据库或产物。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-plan", action="store_true")
    arguments = parser.parse_args()
    if arguments.print_plan:
        print(order.render_order(build_body_order(ROOT)), end="")
    else:
        result = validate_body_order((ROOT / OUTPUT).read_bytes(), ROOT)
        print(json.dumps({key: result[key] for key in ("comparison_with_owner", "original_edges", "total_edges",
            "body_edges_added", "remaining_ambiguous_names", "topological_order_possible", "unsettled")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
