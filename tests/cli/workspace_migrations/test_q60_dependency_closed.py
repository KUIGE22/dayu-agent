"""依赖封闭执行计划的纯测试：多根归因、批次完整性、坏图拒绝及固定真实图分区。"""

from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_body_order as body_order
from utils import check_q60_creation_policy as creation
from utils import check_q60_install_order as order
from utils.q60_dependency_closure import build_dependency_closed_plan
from utils.q60_pg16_ast import array, record

_ROOT = Path(__file__).resolve().parents[3]
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_POLICY_SHA = "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
_COUNTS = {"execution_units": 6887, "eligible": 6304, "blocked": 99, "tainted": 484}


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """禁止每项测试访问网络或数据库。

    Args:
        无。
    Yields:
        无值，仅启用网络拒绝边界。
    Raises:
        AssertionError: 被测纯规划器尝试建立连接。
    """
    with patch("socket.socket", side_effect=AssertionError("依赖闭包纯测试禁止网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("依赖闭包纯测试禁止网络/数据库")
    ):
        yield


def _case(specifications: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """构造显式 requires 的合成测试图，不附加来源顺序依赖。

    Args:
        specifications: 按拓扑列出的步骤身份、前驱和静态问题。
    Returns:
        原子单步图和对应基础策略；不伪装成已签发的真实发行数据。
    Raises:
        无；坏图由被测入口拒绝。
    """
    units: list[JsonValue] = []
    steps: list[JsonValue] = []
    identities: list[JsonValue] = []
    for identity, required, issues in specifications:
        units.append({"id": identity, "members": [identity], "requires": [name for name in required]})
        steps.append({"id": identity, "static_unresolved": [issue for issue in issues],
            "status": "unresolved" if issues else "runtime_obligations_pending"})
        identities.append(identity)
    graph: dict[str, JsonValue] = {
        "format": "DAYU_Q60_BODY_ORDER_V2", "execution_units": units, "execution_order": identities,
        "execution_topological_order_possible": True, "effective_step_overrides": [],
    }
    return graph, {"steps": steps}


def _strings(value: JsonValue) -> tuple[str, ...]:
    """在测试期望边界读取严格身份数组。

    Args:
        value: 实际 JSON 数组。
    Returns:
        不做类型隐式转换的身份元组。
    Raises:
        ValueError: 数组或字符串形状错误。
    """
    return tuple(order.text_value(item) for item in array(value))


def _indexed(plan: dict[str, JsonValue], key: str) -> dict[str, dict[str, JsonValue]]:
    """按实际输出身份索引分区记录。

    Args:
        plan: 实际计划。
        key: blocked 或 tainted 分区键。
    Returns:
        记录身份到原记录的映射。
    Raises:
        ValueError: 输出记录形状非法。
    """
    return {order.text_value(row["id"]): row for row in order.rows(plan, key)}


def _reachable_roots(identity: str, units: dict[str, dict[str, JsonValue]], blocked: set[str]) -> set[str]:
    """独立反向遍历 requires 求所有阻断祖先，不使用被测传播状态或拓扑算法。

    Args:
        identity: 待核查的执行单元。
        units: 原图全部执行单元。
        blocked: 从成员静态问题独立判定的阻断单元全集。
    Returns:
        包括自身在内实际可达的全部静态阻断根。
    Raises:
        KeyError: 输入存在未知前驱，不能静默忽略。
    """
    pending = [identity]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current not in visited:
            visited.add(current)
            pending.extend(_strings(units[current]["requires"]))
    return visited & blocked


def test_transitive_multiple_roots_are_complete_deduplicated_and_topologically_ordered() -> None:
    """参数无；返回无；多路径丢根、重复归因或按字典序而非执行序排列根时抛断言。"""
    graph, policy = _case((
        (_FRONTIER, (), ()), ("z-root", (_FRONTIER,), ("unparsed",)),
        ("a-root", (_FRONTIER,), ("acl",)), ("left", ("z-root",), ()),
        ("right", ("z-root", "a-root"), ()), ("join", ("left", "right"), ()),
        ("clean", (_FRONTIER,), ()),
    ))
    plan = build_dependency_closed_plan(graph, policy)
    assert plan["eligible_order"] == [_FRONTIER, "clean"]
    assert _indexed(plan, "tainted")["join"]["blocked_by"] == ["z-root", "a-root"]
    assert _indexed(plan, "tainted")["left"]["blocked_by"] == ["z-root"]
    assert plan["counts"] == {"execution_units": 7, "eligible": 2, "blocked": 2, "tainted": 3}
    assert plan["execution_order"] == graph["execution_order"]


def test_blocked_unit_preserves_its_own_root_and_inherited_roots_for_descendants() -> None:
    """参数无；返回无；已有静态阻断覆盖其祖先根、导致下游归因不全时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("first", (_FRONTIER,), ("acl",)),
        ("second", ("first",), ("generated",)), ("consumer", ("second",), ())))
    plan = build_dependency_closed_plan(graph, policy)
    assert _indexed(plan, "blocked")["second"]["blocked_by"] == ["first", "second"]
    assert _indexed(plan, "tainted")["consumer"]["blocked_by"] == ["first", "second"]
    assert _indexed(plan, "blocked")["second"]["static_issues"] == [{"member": "second", "issues": ["generated"]}]


def test_source_adjacency_without_requires_is_not_a_blocker_or_a_prefix_stop() -> None:
    """参数无；返回无；先出现的同源阻断被错误传播给无依赖后步或截断整个顺序时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("blocked", (_FRONTIER,), ("replacement",)),
        ("adjacent-clean", (_FRONTIER,), ()), ("independent-clean", (), ())))
    steps = order.rows(policy, "steps")
    steps[1]["source_reference"] = {"source": "same.sql", "selector": [0, 10]}
    steps[2]["source_reference"] = {"source": "same.sql", "selector": [10, 20]}
    plan = build_dependency_closed_plan(graph, policy)
    assert plan["eligible_order"] == [_FRONTIER, "adjacent-clean", "independent-clean"]
    assert not plan["tainted"]


def test_effective_overrides_release_false_view_flag_but_block_implementation_anchor() -> None:
    """参数无；返回无；忽略有效覆盖、偷改基础策略或将未裁定实现锚点放行时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("view", (_FRONTIER,), ("replacement",)),
        ("anchor", (_FRONTIER,), ()), ("consumer", ("anchor",), ())))
    graph["effective_step_overrides"] = [
        {"id": "view", "static_unresolved": [], "status": "runtime_obligations_pending"},
        {"id": "anchor", "static_unresolved": ["implementation_conflict"], "status": "unresolved"},
    ]
    before_graph, before_policy = deepcopy(graph), deepcopy(policy)
    plan = build_dependency_closed_plan(graph, policy)
    assert plan["eligible_order"] == [_FRONTIER, "view"]
    assert _indexed(plan, "blocked")["anchor"]["static_issues"] == [{"member": "anchor", "issues": ["implementation_conflict"]}]
    assert _indexed(plan, "tainted")["consumer"]["blocked_by"] == ["anchor"]
    assert graph == before_graph and policy == before_policy


@pytest.mark.parametrize("blocked_member", ("member-first", "member-middle", "member-last"))
def test_one_blocked_member_blocks_whole_atomic_batch_and_all_dependents(blocked_member: str) -> None:
    """参数为批次任一阻断成员；返回无；只看首成员、漏成员或单独放行同批成员时抛断言。"""
    names = ("member-first", "member-middle", "member-last")
    graph, policy = _case(((_FRONTIER, (), ()),
        *((name, (_FRONTIER,), ("generated",) if name == blocked_member else ()) for name in names),
        ("consumer", ("atomic-batch",), ())))
    graph["execution_units"] = [
        {"id": _FRONTIER, "members": [_FRONTIER], "requires": []},
        {"id": "atomic-batch", "members": [name for name in names], "requires": [_FRONTIER]},
        {"id": "consumer", "members": ["consumer"], "requires": ["atomic-batch"]},
    ]
    graph["execution_order"] = [_FRONTIER, "atomic-batch", "consumer"]
    plan = build_dependency_closed_plan(graph, policy)
    batch = _indexed(plan, "blocked")["atomic-batch"]
    assert batch["members"] == [name for name in names]
    assert batch["static_issues"] == [{"member": blocked_member, "issues": ["generated"]}]
    assert batch["blocked_by"] == ["atomic-batch"]
    assert _indexed(plan, "tainted")["consumer"]["blocked_by"] == ["atomic-batch"]
    assert plan["eligible_order"] == [_FRONTIER]
    assert plan["counts"] == {"execution_units": 3, "eligible": 1, "blocked": 1, "tainted": 1}


@pytest.mark.parametrize("fault", ("unknown", "cycle", "self-cycle", "not-earlier", "duplicate-requires"))
def test_unknown_predecessor_cycle_or_invalid_execution_order_fails_closed(fault: str) -> None:
    """参数为前驱/环/顺序故障；返回无；未知边、自环、真实环或非拓扑序被接受时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("first", (_FRONTIER,), ()), ("second", ("first",), ())))
    units = order.rows(graph, "execution_units")
    if fault == "unknown":
        units[1]["requires"] = ["undeclared-unit"]
    elif fault == "cycle":
        units[1]["requires"] = ["second"]
    elif fault == "self-cycle":
        units[1]["requires"] = ["first"]
    elif fault == "not-earlier":
        graph["execution_order"] = [_FRONTIER, "second", "first"]
    else:
        units[1]["requires"] = [_FRONTIER, _FRONTIER]
    with pytest.raises(ValueError, match="^Q60_CLOSURE_"):
        build_dependency_closed_plan(graph, policy)


@pytest.mark.parametrize("fault", ("duplicate-unit", "duplicate-member", "cross-unit-duplicate", "missing-member", "unknown-member", "empty-batch", "duplicate-policy-step"))
def test_member_partition_cannot_duplicate_omit_or_invent_any_member(fault: str) -> None:
    """参数为成员覆盖故障；返回无；重复、漏项、空批或伪造成员被接受时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("first", (_FRONTIER,), ()), ("second", ("first",), ())))
    units = order.rows(graph, "execution_units")
    if fault == "duplicate-unit":
        units[2]["id"] = "first"
    elif fault == "duplicate-member":
        units[1]["members"] = ["first", "first"]
    elif fault == "cross-unit-duplicate":
        units[2]["members"] = ["first"]
    elif fault == "missing-member":
        graph["execution_units"] = [units[0], units[1]]
        graph["execution_order"] = [_FRONTIER, "first"]
    elif fault == "unknown-member":
        units[2]["members"] = ["invented-member"]
    elif fault == "empty-batch":
        units[2]["members"] = []
    else:
        steps = array(policy["steps"])
        steps.append(deepcopy(steps[-1]))
    with pytest.raises(ValueError, match="^Q60_CLOSURE_"):
        build_dependency_closed_plan(graph, policy)


@pytest.mark.parametrize("fault", ("topology-false", "truthy-not-bool", "missing-order-unit", "extra-order-unit", "duplicate-order-unit"))
def test_topology_claim_and_complete_execution_order_are_mandatory(fault: str) -> None:
    """参数为拓扑声明或执行全集故障；返回无；未证拓扑、重复或删增执行单元被接受时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), ("first", (_FRONTIER,), ())))
    if fault == "topology-false":
        graph["execution_topological_order_possible"] = False
    elif fault == "truthy-not-bool":
        graph["execution_topological_order_possible"] = 1
    elif fault == "missing-order-unit":
        graph["execution_order"] = [_FRONTIER]
    elif fault == "extra-order-unit":
        graph["execution_order"] = [_FRONTIER, "first", "unknown"]
    else:
        graph["execution_order"] = [_FRONTIER, "first", "first"]
    with pytest.raises(ValueError, match="^Q60_CLOSURE_"):
        build_dependency_closed_plan(graph, policy)


@pytest.mark.parametrize("fault", ("unknown", "duplicate"))
def test_effective_overrides_cannot_invent_or_repeat_step_identity(fault: str) -> None:
    """参数为覆盖身份故障；返回无；额外或重复override被静默接受时抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()),))
    override: dict[str, JsonValue] = {"id": "unknown" if fault == "unknown" else _FRONTIER,
        "static_unresolved": [], "status": "runtime_obligations_pending"}
    graph["effective_step_overrides"] = [override] if fault == "unknown" else [override, deepcopy(override)]
    with pytest.raises(ValueError, match="^Q60_CLOSURE_OVERRIDE_IDENTITY_INVALID$"):
        build_dependency_closed_plan(graph, policy)


def test_deep_transitive_chain_does_not_depend_on_python_recursion_limit() -> None:
    """参数无；返回无；1500级依赖链递归溢出、漏传播或只处理直接消费者时抛断言。"""
    specifications = tuple((f"chain:{index}", (f"chain:{index - 1}",) if index else (),
                            ("unparsed",) if index == 0 else ()) for index in range(1500))
    graph, policy = _case(specifications)
    plan = build_dependency_closed_plan(graph, policy)
    assert plan["counts"] == {"execution_units": 1500, "eligible": 0, "blocked": 1, "tainted": 1499}
    assert _indexed(plan, "tainted")["chain:1499"]["blocked_by"] == ["chain:0"]


@pytest.fixture(scope="module")
def real_inputs() -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """核验真实 body V2 原图及固定基础策略，禁止网络并保留原 JSON 字节。

    Args:
        无。
    Returns:
        经独立来源重放的 body 图与基础 policy。
    Raises:
        AssertionError: 尝试连接或固定 JSON 被改写。
        ValueError: 原图或基础策略漂移。
    """
    graph_path, policy_path = _ROOT / body_order.OUTPUT, _ROOT / creation._POLICY
    original_graph, original_policy = graph_path.read_bytes(), policy_path.read_bytes()
    assert sha256(original_policy).hexdigest() == _POLICY_SHA
    with patch("socket.socket", side_effect=AssertionError("真实图纯测试禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("真实图纯测试禁止网络")
    ):
        graph = body_order.validate_body_order(original_graph, _ROOT)
        policy = creation.build_policy(_ROOT, _ROOT.parent)
        creation.validate_policy(original_policy, policy)
    assert graph_path.read_bytes() == original_graph and policy_path.read_bytes() == original_policy
    return graph, policy


def test_real_graph_partition_is_exact_disjoint_and_complete(real_inputs: tuple[dict[str, JsonValue], dict[str, JsonValue]]) -> None:
    """参数为真实已核图/策略；返回无；6887分区、frontier、执行序或成员全集不精确时抛断言。"""
    graph, policy = real_inputs
    before_graph, before_policy = deepcopy(graph), deepcopy(policy)
    plan = build_dependency_closed_plan(graph, policy)
    assert plan["counts"] == _COUNTS
    eligible = set(_strings(plan["eligible_order"]))
    blocked, tainted = set(_indexed(plan, "blocked")), set(_indexed(plan, "tainted"))
    execution_order = _strings(graph["execution_order"])
    assert not eligible & blocked and not eligible & tainted and not blocked & tainted
    assert eligible | blocked | tainted == set(execution_order)
    assert len(eligible) + len(blocked) + len(tainted) == 6887
    assert plan["eligible_order"] == [identity for identity in execution_order if identity in eligible]
    assert _strings(plan["eligible_order"])[0] == _FRONTIER and _FRONTIER in eligible
    assert plan["execution_order"] == graph["execution_order"]
    members = [name for unit in order.rows(graph, "execution_units") for name in _strings(unit["members"])]
    assert len(members) == len(set(members)) == len(order.rows(policy, "steps")) == 6889
    assert graph == before_graph and policy == before_policy


def test_real_eligible_requires_are_closed_and_root_attribution_matches_independent_reachability(
    real_inputs: tuple[dict[str, JsonValue], dict[str, JsonValue]],
) -> None:
    """参数为真实已核图/策略；返回无；任一eligible漏前驱或484项归因与独立可达性不一致时抛断言。"""
    graph, policy = real_inputs
    plan = build_dependency_closed_plan(graph, policy)
    units = {order.text_value(unit["id"]): unit for unit in order.rows(graph, "execution_units")}
    issues = {order.text_value(step["id"]): _strings(step["static_unresolved"]) for step in order.rows(policy, "steps")}
    for override in order.rows(graph, "effective_step_overrides"):
        issues[order.text_value(override["id"])] = _strings(override["static_unresolved"])
    expected_blocked = {identity for identity, unit in units.items() if any(issues[name] for name in _strings(unit["members"]))}
    assert expected_blocked == set(_indexed(plan, "blocked"))
    eligible = set(_strings(plan["eligible_order"]))
    positions = {identity: index for index, identity in enumerate(_strings(plan["eligible_order"]))}
    for identity in eligible:
        for predecessor in _strings(units[identity]["requires"]):
            assert predecessor in eligible and positions[predecessor] < positions[identity]
    ranks = {identity: index for index, identity in enumerate(_strings(graph["execution_order"]), 1)}
    for category in ("blocked", "tainted"):
        for entry in order.rows(plan, category):
            identity = order.text_value(entry["id"])
            roots = _reachable_roots(identity, units, expected_blocked)
            assert roots and entry["blocked_by"] == sorted(roots, key=ranks.__getitem__)
            assert entry["requires"] == units[identity]["requires"]
            assert entry["members"] == units[identity]["members"]
            assert entry["execution_ordinal"] == ranks[identity]
            if category == "blocked":
                assert entry["static_issues"] == [{"member": name, "issues": [issue for issue in issues[name]]}
                    for name in _strings(units[identity]["members"]) if issues[name]]


def test_plan_metadata_never_claims_runtime_installation_or_live_acl(
    real_inputs: tuple[dict[str, JsonValue], dict[str, JsonValue]],
) -> None:
    """参数为真实图/策略；返回无；静态eligible被冒称安装/ACL实证或阻断记录假运行时抛断言。"""
    plan = build_dependency_closed_plan(*real_inputs)
    assert plan["installable"] is False and plan["live_acl_verified"] is False
    assert plan["execution_kind"] == "dependency_closed_subgraph"
    assert plan["closure_scope"] == "declared_requires_not_overload_or_dispatch_proof"
    for category, reason in (("blocked", "static_unresolved"), ("tainted", "transitive_dependency_on_blocked_unit")):
        for entry in order.rows(plan, category):
            assert entry["validation_status"] == "not_run" and entry["reason"] == reason
