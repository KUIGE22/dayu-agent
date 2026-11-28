"""纯投影已核F0提供的对象；保留全部原件与边证据，不获取数据库权威或执行安装。"""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json

from dayu.investment.domain.evidence import JsonValue
from utils.check_q60_body_order import topological_order
from utils.q60_dependency_closure import build_dependency_closed_plan
from utils.q60_pg16_ast import array, record
from utils.check_q60_install_order import text_value

GRAPH_PATH = "docs/plans/q60-formal-20261125/body-order-f0-provided-v1.json"
POLICY_PATH = "docs/plans/q60-formal-20261125/install-order-f0-provided-v1.json"
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_VERIFICATION_FORMAT = "DAYU_Q60_F0_PROVIDED_VERIFICATION_V1"
_VERIFIED = "f0_provided_verified"
_CONFLICT = "f0_definition_conflict"
_ATOMIC_ISSUE = "f0_provided_atomic_group_requires_contract"
_IDENTITY_FIELDS = ("id", "object", "kind", "name", "p1_source", "f0_provenance", "baseline")
_VERIFICATION_FLAGS = ("definition_verified", "catalog_verified", "source_provenance_verified")


def _rows(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为JSON对象和必需数组键；返回严格对象数组；缺字段或坏形状抛ValueError。"""
    return [record(value) for value in array(document.get(key))]


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为身份数组；返回非空且无重复的文本元组；空身份、重复或坏形状抛ValueError。"""
    result = tuple(text_value(item) for item in array(value))
    if any(not identity for identity in result) or len(result) != len(set(result)):
        raise ValueError("Q60_F0_PROVIDED_DUPLICATE_OR_EMPTY_IDENTITY")
    return result


def _index(rows: list[dict[str, JsonValue]]) -> dict[str, dict[str, JsonValue]]:
    """参数为含id的记录；返回唯一身份索引；缺身份、空身份或重复抛ValueError。"""
    indexed: dict[str, dict[str, JsonValue]] = {}
    for row in rows:
        identity = text_value(row.get("id"))
        if not identity or identity in indexed:
            raise ValueError("Q60_F0_PROVIDED_DUPLICATE_OR_EMPTY_IDENTITY")
        indexed[identity] = row
    return indexed


def _sha(document: dict[str, JsonValue]) -> str:
    """参数为JSON文档；返回固定ASCII序列化摘要；不可序列化值抛异常，不提供权威签名。"""
    return sha256((json.dumps(document, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode()).hexdigest()


def _input_structure(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> tuple[
        dict[str, dict[str, JsonValue]], dict[str, dict[str, JsonValue]], dict[str, str]]:
    """参数为旧图与策略；返回原步、原单元及成员映射；原始边/商图/来源/覆盖不一致抛ValueError。

    原拓扑和覆盖由既有closure协议严格检查，不能通过投影修复坏输入或隐藏其它缺边。
    """
    steps = _index(_rows(policy, "steps"))
    raw = _index(_rows(graph, "steps"))
    if set(raw) != set(steps) or _FRONTIER not in steps:
        raise ValueError("Q60_F0_PROVIDED_SOURCE_MEMBER_COVERAGE_MISMATCH")
    units = _index(_rows(graph, "execution_units"))
    membership: dict[str, str] = {}
    for identity, unit in units.items():
        members = _strings(unit.get("members"))
        if not members:
            raise ValueError("Q60_F0_PROVIDED_EMPTY_UNIT")
        for member in members:
            if member not in steps or member in membership:
                raise ValueError("Q60_F0_PROVIDED_UNIT_MEMBER_SET_INVALID")
            membership[member] = identity
    if set(membership) != set(steps):
        raise ValueError("Q60_F0_PROVIDED_UNIT_MEMBER_SET_INVALID")
    if (membership[_FRONTIER] != _FRONTIER or _strings(units[_FRONTIER].get("members")) != (_FRONTIER,)
            or _strings(raw[_FRONTIER].get("requires"))):
        raise ValueError("Q60_F0_PROVIDED_REAL_I_FRONTIER_REQUIRED")
    for identity, step in steps.items():
        required = _strings(raw[identity].get("requires"))
        if set(required) - set(steps):
            raise ValueError("Q60_F0_PROVIDED_UNKNOWN_PREDECESSOR:" + identity)
        if set(required) != set(_strings(step.get("requires"))):
            raise ValueError("Q60_F0_PROVIDED_POLICY_RAW_EDGE_MISMATCH:" + identity)
        if record(step.get("source_reference")) != record(raw[identity].get("source")):
            raise ValueError("Q60_F0_PROVIDED_POLICY_RAW_SOURCE_MISMATCH:" + identity)
    for identity, unit in units.items():
        expected = {membership[required] for member in _strings(unit.get("members"))
                    for required in _strings(raw[member].get("requires")) if membership[required] != identity}
        if set(_strings(unit.get("requires"))) != expected:
            raise ValueError("Q60_F0_PROVIDED_UNIT_RAW_EDGE_MISMATCH:" + identity)
    build_dependency_closed_plan(graph, policy)
    _schedule(graph, raw, units, membership, {identity: ordinal for ordinal, identity in enumerate(steps)})
    return steps, units, membership


def _receipts(report: dict[str, JsonValue], steps: dict[str, dict[str, JsonValue]]) -> dict[str, dict[str, JsonValue]]:
    """参数为受信本地同根验证报告与原步；返回精确绑定的receipt索引；缺证据、错绑或假verified抛ValueError。

    本函数只核本地数据契约，不认证外部JSON，不产生authority；调用方必须在原强准入根现场生成报告。
    """
    digest = text_value(report.get("baseline_catalog_sha256"))
    if (report.get("format") != _VERIFICATION_FORMAT
            or any(report.get(flag) is not True for flag in ("strict_I_verified", "read_only", "catalog_unchanged"))
            or any(report.get(flag) is not False for flag in ("installable", "live_acl_verified"))
            or len(digest) != sha256().digest_size * 2 or any(character not in "0123456789abcdef" for character in digest)):
        raise ValueError("Q60_F0_PROVIDED_VERIFICATION_ENVELOPE_INVALID")
    candidates = _index(_rows(record(report.get("source_inventory")), "rows"))
    receipts = _index(_rows(report, "rows"))
    if set(receipts) != set(candidates) or set(receipts) - set(steps) or _FRONTIER in receipts:
        raise ValueError("Q60_F0_PROVIDED_RECEIPT_COVERAGE_MISMATCH")
    observed_counts = Counter(text_value(row.get("status")) for row in receipts.values())
    counts = record(report.get("counts"))
    expected_counts = {"candidates": len(candidates), "verified": observed_counts[_VERIFIED], "conflicts": observed_counts[_CONFLICT]}
    if counts != expected_counts or any(type(value) is not int for value in counts.values()):
        raise ValueError("Q60_F0_PROVIDED_RECEIPT_COUNTS_INVALID")
    for identity, receipt in receipts.items():
        candidate = candidates[identity]
        if (any(field not in receipt or field not in candidate or receipt[field] != candidate[field] for field in _IDENTITY_FIELDS)
                or receipt["object"] != steps[identity].get("object")
                or receipt["p1_source"] != steps[identity].get("source_reference")):
            raise ValueError("Q60_F0_PROVIDED_RECEIPT_SOURCE_MISMATCH:" + identity)
        status = receipt.get("status")
        if status not in (_VERIFIED, _CONFLICT):
            raise ValueError("Q60_F0_PROVIDED_RECEIPT_STATUS_INVALID:" + identity)
        if status == _VERIFIED:
            expected = record(receipt.get("expected"))
            observed = record(receipt.get("observed"))
            if (receipt["kind"] != "index" or receipt["kind"] != steps[identity].get("object_type")
                    or receipt["object"] != text_value(receipt["kind"]) + ":" + text_value(receipt["name"])
                    or any(receipt.get(flag) is not True for flag in _VERIFICATION_FLAGS)
                    or not expected or expected != observed
                    or not record(expected.get("definition")) or not record(expected.get("protected_catalog"))
                    or not record(receipt["f0_provenance"]) or not record(receipt["baseline"])):
                raise ValueError("Q60_F0_PROVIDED_VERIFIED_FACTS_REQUIRED:" + identity)
    return receipts


def _effective_steps(graph: dict[str, JsonValue], steps: dict[str, dict[str, JsonValue]]) -> dict[str, dict[str, JsonValue]]:
    """参数为旧图及原步；返回应用已有overlay的独立副本；未知/重复overlay或坏问题数组抛ValueError。"""
    result = deepcopy(steps)
    for identity, override in _index(_rows(graph, "effective_step_overrides")).items():
        if identity not in result:
            raise ValueError("Q60_F0_PROVIDED_OVERRIDE_IDENTITY_INVALID")
        result[identity]["static_unresolved"] = [issue for issue in _strings(override.get("static_unresolved"))]
        result[identity]["status"] = text_value(override.get("status"))
        if override.get("all_implementation_variants_blocked") is True:
            result[identity]["all_implementation_variants_blocked"] = True
    return result


def _decisions(receipts: dict[str, dict[str, JsonValue]], originals: dict[str, dict[str, JsonValue]],
               effective: dict[str, dict[str, JsonValue]], units: dict[str, dict[str, JsonValue]],
               membership: dict[str, str]) -> tuple[set[str], list[JsonValue]]:
    """参数为逐对象证据、原/有效步与原子单元；返回可排除身份和保留理由；坏问题形状抛ValueError。

    定义相等不能清旧issue或实现冲突；多成员原子组不允许根据单个对象证明缩减成员。
    """
    excluded: set[str] = set()
    retained: list[JsonValue] = []
    for identity, receipt in receipts.items():
        step = effective[identity]
        issues = set(_strings(originals[identity].get("static_unresolved"))) | set(_strings(step.get("static_unresolved")))
        if step.get("all_implementation_variants_blocked") is True:
            issues.add("implementation_conflict")
        if receipt["status"] == _CONFLICT:
            issues.add(_CONFLICT)
        elif len(_strings(units[membership[identity]].get("members"))) != 1:
            issues.add(_ATOMIC_ISSUE)
        if issues:
            step.update(static_unresolved=[issue for issue in sorted(issues)], status="unresolved")
            retained.append({"id": identity, "status": receipt["status"], "issues": step["static_unresolved"],
                "reason": "prior_issues_or_unapproved_atomic_projection" if receipt["status"] == _VERIFIED else _CONFLICT,
                "removed_from_active_execution": False})
        else:
            excluded.add(identity)
    return excluded, retained


def _redirect(required: tuple[str, ...], removed: set[str], rank: dict[str, int], consumer: str,
              layer: str, digest: str) -> tuple[list[JsonValue], list[JsonValue]]:
    """参数为原requires、排除集、稳定排序及逐边语境；返回只替换目标的边与审计；未知排序身份抛KeyError。"""
    redirected = {_FRONTIER if identity in removed else identity for identity in required}
    proof: list[JsonValue] = [{"layer": layer, "consumer": consumer, "original_requires": identity,
        "replacement_requires": _FRONTIER, "baseline_catalog_sha256": digest,
        "basis": "same_root_verified_F0_provider_not_P1_execution"}
        for identity in sorted(set(required) & removed, key=rank.__getitem__)]
    return [identity for identity in sorted(redirected, key=rank.__getitem__)], proof


def _schedule(graph: dict[str, JsonValue], raw: dict[str, dict[str, JsonValue]],
              units: dict[str, dict[str, JsonValue]], membership: dict[str, str],
              rank: dict[str, int]) -> dict[str, JsonValue]:
    """参数为旧组契约及active raw/unit图；返回重新确定的拓扑和全SCC；无授权环或商图环抛ValueError。"""
    raw_graph = {identity: set(_strings(row.get("requires"))) for identity, row in raw.items()}
    settled, cycles = topological_order(raw_graph, rank)
    unit_rank = {identity: min(rank[member] for member in _strings(unit.get("members"))) for identity, unit in units.items()}
    unit_graph = {identity: set(_strings(unit.get("requires"))) for identity, unit in units.items()}
    execution, unit_cycles = topological_order(unit_graph, unit_rank)
    groups = _index(_rows(graph, "recursive_groups"))
    unsupported: list[JsonValue] = []
    for members in cycles:
        unit_ids = {membership[member] for member in members}
        unit_id = next(iter(unit_ids)) if len(unit_ids) == 1 else ""
        if (unit_id not in groups or set(_strings(groups[unit_id].get("members"))) != set(members)
                or set(_strings(units[unit_id].get("members"))) != set(members)):
            unsupported.append([member for member in members])
    if unit_cycles or unsupported:
        raise ValueError("Q60_F0_PROVIDED_UNAUTHORIZED_CYCLE:" + json.dumps({"raw": unsupported, "units": unit_cycles}))
    return {"cycles": [[member for member in members] for members in cycles],
        "raw_topological_order": [identity for identity in settled], "topological_order_possible": len(settled) == len(raw),
        "execution_order": [identity for identity in execution], "execution_topological_order_possible": True,
        "unsupported_cycles": [], "remaining_execution_cycle_components": [],
        "recursive_groups": [row for identity, row in groups.items() if identity in units],
        "total_edges": sum(map(len, raw_graph.values()))}


def _policy_counts(steps: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为active策略步；返回仅active状态及静态问题计数；坏状态或问题数组抛ValueError，不计算运行成功数。"""
    statuses = Counter(text_value(step.get("status")) for step in steps)
    issues = Counter(issue for step in steps for issue in _strings(step.get("static_unresolved")))
    result: dict[str, JsonValue] = {status: count for status, count in sorted(statuses.items())}
    result["issues"] = {issue: count for issue, count in sorted(issues.items())}
    return result


def transform_f0_provided_order(graph: dict[str, JsonValue], policy: dict[str, JsonValue],
                                verified_report: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为原graph/policy及受信本地同强准入根生成的验证报告；返回独立新graph和active policy，不写盘或连接PG。

    只移除证据完整、无旧issue且不拆原子组的F0提供对象，原件及排除证据完整保留。全部下游边逐层改指原FRONTIER。
    报告不由本函数认证为外部authority，调用者不得接受外部自签flags；任何错绑、缺证据、坏图或未知环抛ValueError。
    不改源SQL，不把F0存在性或本次静态变换算成P1执行，不清其它阻断，不修改输入对象。
    """
    originals, original_units, membership = _input_structure(graph, policy)
    receipts = _receipts(verified_report, originals)
    effective = _effective_steps(graph, originals)
    excluded, retained = _decisions(receipts, originals, effective, original_units, membership)
    rank = {identity: ordinal for ordinal, identity in enumerate(originals)}
    unit_rank = {identity: min(rank[member] for member in _strings(unit.get("members"))) for identity, unit in original_units.items()}
    removed_units = {membership[identity] for identity in excluded}
    digest = text_value(verified_report["baseline_catalog_sha256"])
    proof: list[JsonValue] = []
    raw: dict[str, dict[str, JsonValue]] = {}
    for source in _rows(graph, "steps"):
        identity = text_value(source["id"])
        if identity not in excluded:
            row = deepcopy(source)
            row["requires"], evidence = _redirect(_strings(row.get("requires")), excluded, rank, identity, "raw", digest)
            raw[identity] = row
            proof.extend(evidence)
            effective[identity]["requires"], evidence = _redirect(_strings(originals[identity].get("requires")), excluded,
                                                                  rank, identity, "policy", digest)
            proof.extend(evidence)
    units: dict[str, dict[str, JsonValue]] = {}
    for identity, original_unit in original_units.items():
        if identity not in removed_units:
            unit = deepcopy(original_unit)
            unit["requires"], evidence = _redirect(_strings(unit.get("requires")), removed_units, unit_rank, identity, "unit", digest)
            units[identity] = unit
            proof.extend(evidence)
    schedule = _schedule(graph, raw, units, membership, rank)
    active = [step for identity, step in effective.items() if identity not in excluded]
    original_raw = _index(_rows(graph, "steps"))
    exclusions: list[JsonValue] = [{"id": identity, "step": deepcopy(originals[identity]),
        "raw_step": deepcopy(original_raw[identity]),
        "execution_unit": deepcopy(original_units[membership[identity]]), "verification": deepcopy(receipts[identity]),
        "status": _VERIFIED, "excluded_from_execution": True, "counts_as_p1_execution": False,
        "reason": "same_root_verified_F0_object_already_provides_definition_not_P1_SQL_execution_or_DROP",
        "catalog_object_dropped": False, "source_bytes_rewritten": False}
        for identity in sorted(excluded, key=rank.__getitem__)]
    counts: dict[str, JsonValue] = {"source_steps": len(originals), "active_steps": len(active), "excluded_steps": len(excluded),
        "source_execution_units": len(original_units), "active_execution_units": len(units),
        "definition_conflicts": sum(row["status"] == _CONFLICT for row in receipts.values()),
        "verified_but_retained": sum(record(row)["status"] == _VERIFIED for row in retained)}
    new_policy = deepcopy(policy)
    new_policy.update(format="DAYU_Q60_F0_PROVIDED_POLICY_V1", artifact_path=POLICY_PATH,
        source_steps=[deepcopy(step) for step in _rows(policy, "steps")], source_policy_counts=deepcopy(policy.get("after")),
        source_previous_policy=deepcopy(policy.get("previous_policy")),
        previous_policy={"path": None, "logical_source": "same_root_provider_pre_projection", "sha256": _sha(policy),
            "sealed_artifact": False, "declared_prior_output_path": record(graph.get("policy")).get("path")},
        steps=[step for step in active], excluded_f0_provided=deepcopy(exclusions), retained_f0_candidates=deepcopy(retained),
        f0_provided_counts=deepcopy(counts), execution_order=deepcopy(schedule["execution_order"]),
        execution_units=[deepcopy(unit) for unit in units.values()], execution_topological_order_possible=True,
        order_proof={"path": GRAPH_PATH, "scope": "active_requires_with_same_root_verified_F0_baseline_redirects"},
        installable=False, live_acl_verified=False, runtime_execution_authorized=False,
        runtime_validation_status="not_run", runtime_verified_steps=0)
    new_policy["after"] = _policy_counts(active)
    new_graph = deepcopy(graph)
    new_graph.update(deepcopy(schedule))
    new_graph.update(format="DAYU_Q60_F0_PROVIDED_BODY_ORDER_V1", artifact_path=GRAPH_PATH,
        source_previous_graph=deepcopy(graph.get("previous_graph")),
        previous_graph={"path": None, "logical_source": "same_root_provider_pre_projection", "sha256": _sha({key: value for key, value in graph.items()
            if key != "verified_artifact_sha256"}), "sealed_artifact": False,
            "declared_prior_output_path": graph.get("artifact_path")},
        policy={"path": POLICY_PATH, "sha256": _sha(new_policy)}, source_steps=[deepcopy(step) for step in _rows(policy, "steps")],
        source_raw_steps=[deepcopy(step) for step in _rows(graph, "steps")], source_effective_step_overrides=deepcopy(graph.get("effective_step_overrides")),
        steps=[row for row in raw.values()], execution_units=[unit for unit in units.values()], effective_step_overrides=[],
        effective_policy_counts=new_policy["after"], excluded_f0_provided=deepcopy(exclusions), retained_f0_candidates=deepcopy(retained),
        f0_provided_counts=deepcopy(counts), f0_provided_verification=deepcopy(verified_report),
        f0_provided_edge_redirects=proof, reference_creator_index_scope="complete_source_provenance_not_active_execution_schedule",
        transform_database_access=False, transform_sql_executed=False, installable=False, live_acl_verified=False)
    build_dependency_closed_plan(new_graph, new_policy)
    new_graph["verified_artifact_sha256"] = _sha({key: value for key, value in new_graph.items() if key != "verified_artifact_sha256"})
    return new_graph, new_policy
