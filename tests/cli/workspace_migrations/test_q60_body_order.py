"""正文名字图的创建真源、完整原证据、保守重载与精确环检测；不使用数据库或隐式删除原边。"""

from copy import deepcopy
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_body_order as body_order
from utils import check_q60_install_order as order
from utils.q60_pg16_ast import array, parse_statement, record

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回从全部固定原文重建的正文图；网络连接、来源漂移或结构错误抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
            "socket.create_connection", side_effect=AssertionError("禁止网络")):
        return body_order.build_body_order(_ROOT)


def _definition(identity: str, signature: str, replacement: bool = False) -> body_order.Definition:
    """参数为测试声明身份、签名与隔离状态；返回明确的原生 CREATE 测试模型；无预期异常。"""
    digest = sha256(identity.encode()).hexdigest()
    return body_order.Definition(identity, signature, signature.split("(", 1)[0], (), (), {}, replacement, "parsed",
                                 digest, len(identity.encode()), digest, None)


def test_lexer_ignores_comments_literals_and_preserves_quoted_and_unicode_coordinates() -> None:
    """参数无；返回无；注释/字串误连边或 quoted 名字及 Unicode 坐标被破坏抛断言。"""
    text = '-- 中文 dayu_platform.fake()\nPERFORM "dayu_platform"."Mixed"(1); value:=\'wrong.call()\'; PERFORM real_call();'
    assert body_order.lexical_call_names(text) == ("dayu_platform.Mixed", "real_call")


def test_same_signature_replacement_is_quarantined_not_a_second_creator() -> None:
    """参数无；返回无；同签名后继成为第二创建真源或被静默删除时抛断言。"""
    original = _definition("original", "dayu_platform.helper(integer)")
    replacement = _definition("successor", original.signature, True)
    creators, blocked = body_order.resolve_creators((replacement, original))
    assert creators == {original.name: (original,)}
    assert len(blocked) == 1
    assert record(blocked[0])["canonical_creator"] == original.identity
    assert record(blocked[0])["unresolved_retained"] is True


def test_two_undeclared_origins_are_rejected_and_overloads_remain_ambiguous() -> None:
    """参数无；返回无；未声明同签名多真源被随机采纳，或不同签名被错误合并时抛断言。"""
    original = _definition("original", "dayu_platform.helper(integer)")
    with pytest.raises(ValueError, match="Q60_BODY_ORDER_MULTIPLE_UNDECLARED_ORIGINS"):
        body_order.resolve_creators((original, _definition("second", original.signature)))
    overloaded = _definition("overload", "dayu_platform.helper(text)")
    creators, blocked = body_order.resolve_creators((original, overloaded))
    assert len(creators[original.name]) == 2 and not blocked


def test_topology_places_all_predecessors_first_and_handles_long_chains() -> None:
    """参数无；返回无；顺序未按依赖、深链触发递归限制或虚报环时抛断言。"""
    graph = {f"node:{index}": {f"node:{index - 1}"} if index else set() for index in range(1500)}
    rank = {name: index for index, name in enumerate(reversed(graph))}
    ordered, cycles = body_order.topological_order(graph, rank)
    assert ordered == list(graph) and not cycles


def test_cycle_is_exact_scc_not_every_unsettled_downstream_step() -> None:
    """参数无；返回无；把只依赖环的消费者错误计入环、丢环或缺前驱静默跳过时抛断言。"""
    graph = {"root": set(), "first": {"second"}, "second": {"first"}, "downstream": {"first"}}
    ranks = {name: index for index, name in enumerate(graph)}
    ordered, cycles = body_order.topological_order(graph, ranks)
    assert ordered == ["root"] and cycles == [["first", "second"]]
    with pytest.raises(ValueError, match="Q60_BODY_ORDER_UNKNOWN_PREDECESSOR"):
        body_order.topological_order({"consumer": {"absent"}}, {"consumer": 1})


def test_tarjan_matches_independent_mutual_reachability_for_every_three_node_graph() -> None:
    """参数无；返回无；任意三节点图的 Tarjan SCC 与独立互达闭包不一致时抛断言，涵盖自环和多环。"""
    names = ("first", "second", "third")
    ranks = {name: index for index, name in enumerate(names)}
    for mask in range(1 << (len(names) * len(names))):
        graph = {name: {target for offset, target in enumerate(names)
                        if mask & (1 << (ranks[name] * len(names) + offset))} for name in names}
        reachable: dict[str, set[str]] = {}
        for source in names:
            reached: set[str] = set()
            pending = list(graph[source])
            while pending:
                target = pending.pop()
                if target not in reached:
                    reached.add(target)
                    pending.extend(graph[target] - reached)
            reachable[source] = reached
        expected_components = {frozenset(target for target in names if target in reachable[source] and source in reachable[target])
                               for source in names if source in reachable[source]}
        _, actual = body_order.topological_order(graph, ranks)
        assert {frozenset(component) for component in actual} == expected_components


def test_actual_owner_statistics_are_reproduced_without_claiming_complete_pl_body_parse(expected: dict[str, JsonValue]) -> None:
    """参数为真实固定图；返回无；与 owner 同口径不一致或隐瞒内层 PL 缺口时抛断言。"""
    comparison = record(expected["comparison_with_owner"])
    for key, value in {"pending_steps": 767, "parsed": 767, "parse_failed": 0,
                       "backwards_edge_count": 1707, "backwards_steps": 251,
                       "distinct_later_names": 250, "unknown_reference_names": 64,
                       "unknown_reference_occurrences": 1301}.items():
        assert comparison[key] == value
    assert comparison["worst_gap"] == [6217, 2, 6219, "parse_pg_retained_canonical_document_v1"]
    assert comparison["body_parser_failures_despite_successful_outer_parse"] == 80
    naive = record(expected["owner_naive_comparison"])
    assert naive["ambiguous_names"] == 499 and naive["ambiguous_total_candidates"] == 1000
    assert naive["body_candidate_attempts"] == 3579 and naive["total_unique_edges"] == 24190
    assert naive["owner_reverse_orientation_settled"] == 1105
    recoveries = order.rows(expected, "body_parser_recoveries")
    assert len(recoveries) == 82 and sum(item["pending_in_base_policy"] is True for item in recoveries) == 80
    assert all(item["parser_error"] for item in recoveries)
    empty_candidates = [item for item in recoveries if not array(item["candidate_call_names"])]
    assert [item["id"] for item in empty_candidates] == ["a122:s0020"]
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    no_calls = steps["a122:s0020"]
    raw = body_order._selected_source(_ROOT, {"source_reference": empty_candidates[0]["source"]}, {})
    native = record(parse_statement(raw)["CreateFunctionStmt"])
    body, = body_order._body_literals(native)
    assert body_order.lexical_call_names(body) == ()
    assert "allowed dayu_fill_control.producer_config_v1%ROWTYPE" in body
    assert "allowed.is_current:=NEW.is_current" in body
    assert "a122:s0002" in array(no_calls["requires"])
    assert empty_candidates[0]["runtime_binding_validation"] == "not_run_original_complete_body_validator_or_reject"
    assert all(item["confidence"] == "conservative_syntactic_names_not_type_overload_or_dispatch_binding" for item in recoveries)
    assert order.text_value(expected["cycle_algorithm"]).startswith("iterative_Tarjan")


def test_actual_uuid_create_and_owner_are_not_duplicate_definitions(expected: dict[str, JsonValue]) -> None:
    """参数为真实图；返回无；把实际 ALTER OWNER 当第二创建者或删除属性迁移步时抛断言。"""
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    assert steps["a000:s1383"]["native_operation"] == "CreateFunctionStmt"
    assert steps["a000:s1384"]["native_operation"] == "AlterOwnerStmt"
    creators = order.rows(expected, "canonical_function_creators")
    matches = [creator for creator in creators if creator["name"] == "dayu_platform._rr_t_uuid_2a898bc9"]
    assert len(matches) == 1 and matches[0]["id"] == "a000:s1383"
    assert "a000:s1383" in array(steps["a000:s1384"]["requires"])
    assert "a000:s1383" in array(steps["a004:s0008"]["requires"])


def test_remaining_ambiguities_are_real_overloads_and_every_cycle_has_original_sources(expected: dict[str, JsonValue]) -> None:
    """参数为真实图；返回无；版本未隔离、重载计数不实、环无来源或虚报可安装时抛断言。"""
    assert expected["remaining_ambiguous_names"] == 2
    assert expected["remaining_ambiguous_dayu_platform_names"] == 0
    assert expected["registry_overloaded_names"] == {
        "dayu_shadow_execution._admission_pre_e_native_v5": 11,
        "dayu_shadow_execution._buy_fill_key_native_v1": 2,
    }
    assert len(order.rows(expected, "quarantined_replacements")) == 7
    assert expected["installable"] is expected["topological_order_possible"] is False
    for cycle in order.rows(expected, "cycles"):
        members = order.rows(cycle, "members")
        assert len(members) >= 2 and all(isinstance(member["source"], dict) for member in members)
        assert cycle["classification"] == "cycle_in_conservative_graph_not_proven_runtime_recursion"


def test_all_source_adjacency_is_removed_and_owner_ab_numbers_are_reproduced(expected: dict[str, JsonValue]) -> None:
    """参数为真实新图；返回无；相邻证明未全删除、A/B计数不符或把首个graphlib见证误报全环时抛断言。"""
    assert len(order.rows(expected, "source_adjacency_edges_removed")) == 4165
    comparison = record(expected["owner_source_adjacency_ab"])
    assert record(comparison["keep_source_edges"])["requires_edges"] == 22398
    removed = record(comparison["drop_source_edges"])
    assert removed["requires_edges"] == 18270
    assert removed["source_edges_removed"] == 4165
    assert removed["cyclic_scc_count"] == 1
    assert removed["cyclic_components"] == [["a000:s1413", "a000:s1686", "a000:s1766"]]
    final = record(expected["owner_final_merge_comparison"])
    assert final["acl_creator_edges_added"] == 14 and final["requires_edges"] == 18284
    assert len(order.rows(final, "acl_creator_edges")) == 14


def test_recursive_group_quotient_is_a_complete_topology_without_skipping_members(expected: dict[str, JsonValue]) -> None:
    """参数为真实图；返回无；原子组漏成员、漏外部前驱、商图成环或冒称已运行时抛断言。"""
    assert expected["execution_topological_order_possible"] is True
    groups = order.rows(expected, "recursive_groups")
    assert len(groups) == 1
    assert groups[0]["members"] == ["a000:s1413", "a000:s1686", "a000:s1766"]
    assert groups[0]["runtime_validation_status"] == "not_run"
    units = {order.text_value(unit["id"]): unit for unit in order.rows(expected, "execution_units")}
    assert len(units) == 6887
    seen: set[str] = set()
    expanded: list[str] = []
    for identity in array(expected["execution_order"]):
        name = order.text_value(identity)
        assert name not in seen
        assert all(order.text_value(value) in seen for value in array(units[name]["requires"]))
        expanded.extend(order.text_value(value) for value in array(units[name]["members"]))
        seen.add(name)
    assert len(expanded) == len(set(expanded)) == 6889 and len(seen) == len(units)


def test_five_implementation_conflicts_block_every_variant_and_six_unique_views_are_corrected(expected: dict[str, JsonValue]) -> None:
    """参数为真实图；返回无；擅选最终实现、漏任一冲突版本或继续把唯一视图当重复时抛断言。"""
    conflicts = order.rows(expected, "function_implementation_conflicts")
    assert len(conflicts) == 5 and sum(len(order.rows(conflict, "members")) for conflict in conflicts) == 12
    assert all(conflict["effective_implementation_selected"] is None for conflict in conflicts)
    overrides = {order.text_value(step["id"]): step for step in order.rows(expected, "effective_step_overrides")}
    for conflict in conflicts:
        for member in order.rows(conflict, "members"):
            step = overrides[order.text_value(member["id"])]
            assert step["all_implementation_variants_blocked"] is True
            assert "implementation_conflict" in array(step["static_unresolved"])
    for index in range(1, 7):
        step = overrides[f"a152:s{index:04}"]
        assert step["unique_view_replacement_corrected"] is True
        assert "replacement" not in array(step["static_unresolved"])
    assert record(expected["base_policy_counts_unchanged"])["unresolved"] == 100
    assert record(expected["effective_policy_counts"])["unresolved"] == 99


def test_schema_and_all_sealed_owner_grants_have_native_creator_edges(expected: dict[str, JsonValue]) -> None:
    """参数为真实图；返回无；四schema授权、六视图owner或两多目标grant缺真实创建前驱时抛断言。"""
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    for identity in ("a028:s0002", "a120:s0002", "a123:s0003", "a127:s0003"):
        assert "a017:s0001" in array(steps[identity]["requires"])
    for index in range(1, 7):
        creator = f"a152:s{index:04}"
        assert creator in array(steps[f"a151:s{index:04}"]["requires"])
        for grant in ("a151:s0008", "a151:s0012"):
            assert creator in array(steps[grant]["requires"])


def test_candidate_edge_mutation_is_rejected(expected: dict[str, JsonValue]) -> None:
    """参数为真实期望图；返回无；删掉正文边后仍能通过重算校验时抛断言，不改任何原件。"""
    changed = deepcopy(expected)
    step = next(step for step in order.rows(changed, "steps") if step["id"] == "a004:s0008")
    step["requires"] = []
    with pytest.raises(ValueError, match="Q60_BODY_ORDER_MANIFEST_DRIFT"):
        body_order.validate_body_order(order.render_order(changed).encode(), _ROOT)
