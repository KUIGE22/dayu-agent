"""provider 后继图的纯名字/类别/ACL前置测试；真实源只作静态证据，合成baseline不代表实际I。"""

from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_provider_order_v2 as provider
from utils import q60_provider_inputs_v2 as inputs
from utils.q60_pg16_ast import record
from utils.q60_reference_inventory import StatementSource, inventory_references

_ROOT = Path(__file__).resolve().parents[3]
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v2.json"
_MANIFEST = "docs/plans/q60-formal-20261125/formal-input-manifest-v2.json"
_PROOF = "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
_EXPECTED_PROVIDERS = {
    "a010:s0015": "provider-input-v2:c14", "a010:s0016": "provider-input-v2:c15",
    "a010:s0017": "provider-input-v2:c16", "a010:s0018": "provider-input-v2:c17",
    "a010:s0020": "provider-input-v2:c19", "a010:s0021": "provider-input-v2:c20",
}
_FIXTURE_ROLES = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_FUNCTION = "dayu_fixture.f(pg_catalog.uuid)"
_ROLE = "dayu_fixture_caller"
_NEW_CREATOR = "synthetic:create"


@pytest.fixture(scope="module", autouse=True)
def no_network_or_database() -> Iterator[None]:
    """参数无；全模块及fixture禁止socket/PG连接并产出无值；连接尝试抛AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("provider order纯测试禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("provider order纯测试禁止网络")
    ), patch("psycopg.connect", side_effect=AssertionError("provider order纯测试禁止PG")):
        yield


@pytest.fixture(scope="module")
def documents() -> tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]]:
    """参数无；返回独立固定的新manifest/旧policy/旧ACLproof；文件或摘要漂移抛异常/断言。"""
    pins = ((_MANIFEST, "592621e7747ea645caf534667ebaf825e4d59e7550d11b02b47250ed9f02a240"),
            (_POLICY, "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"),
            (_PROOF, "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"))
    loaded: list[dict[str, JsonValue]] = []
    for path, digest in pins:
        raw = (_ROOT / path).read_bytes()
        assert sha256(raw).hexdigest() == digest
        loaded.append(record(json.loads(raw)))
    return loaded[0], loaded[1], loaded[2]


@pytest.fixture(scope="module")
def registry(documents: tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]]) -> dict[tuple[str, str], set[str]]:
    """参数为固定原件；返回native inventory实际识别的六个CREATE，不把OWNER注册为创建者；错配抛断言。"""
    manifest, _, _ = documents
    operations = inputs._rows(record(manifest["provider_input"]), "new_operations")
    statements = tuple(StatementSource(inputs._text(row["id"]), inputs._text(row["original_sql"]).encode(), record(row["source_reference"])) for row in operations)
    inventory = inventory_references(statements)
    creators = inputs._rows(inventory, "creators")
    assert {inputs._text(row["step_id"]) for row in creators} == set(_EXPECTED_PROVIDERS.values())
    assert len(creators) == 6
    result: dict[tuple[str, str], set[str]] = {}
    for creator in creators:
        assert creator["kind"] == "function"
        result.setdefault((inputs._text(creator["kind"]), inputs._text(creator["name"])), set()).add(inputs._text(creator["step_id"]))
    return result


def test_real_provider_registry_contains_creates_not_owner_operations(
    documents: tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]],
    registry: dict[tuple[str, str], set[str]],
) -> None:
    """参数为真实源与native注册表；每份精确签名只返回其CREATE，OWNER不作为provider，返回无；误选抛断言。"""
    manifest, _, _ = documents
    operations = inputs._rows(record(manifest["provider_input"]), "new_operations")
    owners = {inputs._text(row["id"]) for row in operations if row["native_node"] == "AlterOwnerStmt"}
    for row in operations:
        signature = inputs._text(row["signature"])
        found = provider._providers("function", signature, registry)
        expected = inputs._text(row["id"]).replace(":o", ":c")
        assert found == {expected} and not found & owners
        assert provider._providers("relation", signature, registry) == set()


def test_function_name_keeps_all_overloads_and_implementations_without_selecting_owner() -> None:
    """参数无；名字候选保留全部重载/同签名CREATE而不择版本或收OWNER，返回无；误折叠或泛型匹配抛断言。"""
    registry = {("function", _FUNCTION): {"create:uuid:first", "create:uuid:second"},
                ("function", "dayu_fixture.f(pg_catalog.int8)"): {"create:int8"},
                ("function_owner", _FUNCTION): {"owner:uuid"}, ("relation", "dayu_fixture.f"): {"create:table"}}
    assert provider._providers("function", _FUNCTION, registry) == {"create:uuid:first", "create:uuid:second"}
    assert provider._providers("function", "dayu_fixture.f(pg_catalog.text)", registry) == set()
    assert provider._providers("function_name", "dayu_fixture.f", registry) == {"create:uuid:first", "create:uuid:second", "create:int8"}
    assert provider._providers("function_name", "dayu_fixture.further", registry) == set()
    assert provider._providers("qualified_object", "dayu_fixture.f", registry) >= {"create:uuid:first", "create:uuid:second", "create:int8", "create:table"}


@pytest.mark.parametrize("kind,name,expected", (
    ("function", _FUNCTION, True), ("relation", _FUNCTION, False),
    ("function_name", "dayu_fixture.f", True), ("function", "dayu_fixture.f", False),
    ("function", "dayu_fixture.f(pg_catalog.int8)", False),
    ("role", _ROLE, True), ("schema", _ROLE, False),
    ("qualified_object", "dayu_fixture.f", True), ("qualified_object", "dayu_fixture.absent", False),
))
def test_baseline_presence_preserves_exact_kind_and_signature(kind: str, name: str, expected: bool) -> None:
    """参数为身份与预期；合成baseline只核精确kind/签名或明确候选名，不代表真实I，返回无；跨kind偷换抛断言。"""
    actual = {("function", _FUNCTION), ("function_name", "dayu_fixture.f"), ("role", _ROLE)}
    assert provider._baseline_present(kind, name, actual) is expected


@pytest.mark.parametrize("kind,name,expected", (
    ("role", "dayu_fixture_caller", True), ("schema", "dayu_fixture", True),
    ("role", "postgres", False), ("schema", "pg_catalog", False),
    ("relation", "dayu_fixture.rows", True), ("function", _FUNCTION, True),
    ("relation", "public.dayu_fixture", False), ("function_name", "pg_catalog.now", False),
    ("relation", "dayu_fixture", False), ("type", "dayu_fixture.row_type", True),
))
def test_dayu_scope_only_admits_declared_prefix_and_qualified_object_ranges(kind: str, name: str, expected: bool) -> None:
    """参数为语法身份与scope预期；只测试范围划分而非授权，返回无；漏/扩范围抛断言。"""
    assert provider._is_dayu(kind, name) is expected


def test_original_twenty_five_acl_proofs_resolve_exactly_six_provider_targets(
    documents: tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue]],
    registry: dict[tuple[str, str], set[str]],
) -> None:
    """参数为固定原manifest/policy/proof与六CREATE；核原25中六目标精确对应且live始终false，返回无；假ACL验收抛断言。"""
    _, original_policy, proof = documents
    steps = deepcopy([step for step in inputs._rows(original_policy, "steps") if "acl" in provider.baseline._strings(step["static_unresolved"])])
    original_steps = deepcopy(steps)
    proof_rows = {inputs._text(row["id"]): row for row in inputs._rows(proof, "entries")}
    actual = {("role", name) for name in _FIXTURE_ROLES}
    rows = [record(value) for value in provider._acl_resolution(_ROOT, steps, registry, actual, set(_EXPECTED_PROVIDERS.values()))]
    resolved = {inputs._text(row["id"]): row for row in rows if row["resolved_acl_creator_prerequisite"] is True}
    assert len(rows) == len(steps) == 25 and set(resolved) == set(_EXPECTED_PROVIDERS)
    for identity, create_id in _EXPECTED_PROVIDERS.items():
        row = resolved[identity]
        assert row["directly_resolved_by_provider_v2"] is True and row["creator_candidates"] == [create_id]
        parsed = record(proof_rows[identity]["parsed"])
        assert parsed["object_type"] == "function" and parsed["operation"] == "revoke"
        targets = provider.baseline._strings(parsed["targets"])
        assert len(targets) == 1 and provider._providers("function", targets[0], registry) == {create_id}
    for step, original in zip(steps, original_steps):
        expected = [issue for issue in provider.baseline._strings(original["static_unresolved"]) if issue != "acl"] if step["id"] in resolved else original["static_unresolved"]
        assert step["static_unresolved"] == expected
        assert step["source_reference"] == original["source_reference"]
    assert all(row["live_acl_verified"] is False for row in rows)
    assert all(row["remaining"] == [] for row in resolved.values())


def _minimal_case(category: str, targets: tuple[str, ...], roles: tuple[str, ...]) -> tuple[list[dict[str, JsonValue]], dict[str, JsonValue]]:
    """参数为合成ACL目标类型/对象/角色；返回仅数据变换用step与patched proof，非原SQL/真实I，形状错误交被测函数拒绝。"""
    steps: list[dict[str, JsonValue]] = [{"id": "synthetic:acl", "static_unresolved": ["acl", "reference_scope_unresolved"], "status": "unresolved"}]
    proof: dict[str, JsonValue] = {"entries": [{"id": "synthetic:acl", "missing": [{"reason": "synthetic_original_gap"}],
        "parsed": {"object_type": category, "targets": [target for target in targets], "target_roles": [role for role in roles]}}]}
    return steps, proof


@pytest.mark.parametrize("category,targets,roles,expected_reason", (
    ("function", (_FUNCTION,), ("dayu_unknown_role",), "missing_role_provider"),
    ("function", ("dayu_fixture.absent()",), (_ROLE,), "missing_object_provider"),
    ("function_wildcard", ("dayu_fixture.*",), (_ROLE,), "wildcard_catalog_not_authorized"),
    ("function", (_FUNCTION, "dayu_fixture.absent()"), (_ROLE,), "missing_object_provider"),
))
def test_unknown_roles_targets_and_wildcards_stay_blocked_even_with_overlapping_provider_evidence(
    category: str, targets: tuple[str, ...], roles: tuple[str, ...], expected_reason: str,
) -> None:
    """参数为未闭合目标；即使另有新provider/同名baseline也不能清ACL或标实验通过，返回无；误消原因抛断言。"""
    steps, proof = _minimal_case(category, targets, roles)
    registry = {("function", _FUNCTION): {_NEW_CREATOR}, ("function_wildcard", "dayu_fixture.*"): {"synthetic:wildcard"}}
    actual = {("role", _ROLE), ("function_wildcard", "dayu_fixture.*")}
    with patch.object(provider, "_pinned", return_value=proof):
        rows = [record(value) for value in provider._acl_resolution(_ROOT, steps, registry, actual, {_NEW_CREATOR})]
    row = rows[0]
    assert row["resolved_acl_creator_prerequisite"] is row["directly_resolved_by_provider_v2"] is row["live_acl_verified"] is False
    assert steps[0]["static_unresolved"] == ["acl", "reference_scope_unresolved"]
    assert expected_reason in {inputs._text(item["reason"]) for item in inputs._rows(row, "remaining")}


def test_multiple_missing_reasons_survive_and_resolving_one_does_not_clear_the_other() -> None:
    """参数无；未知目标与未知角色同时保留，补目标后仍拒绝未知角色，返回无；把重叠原因当全ACL通过抛断言。"""
    steps, proof = _minimal_case("function", (_FUNCTION,), ("dayu_unknown_role",))
    with patch.object(provider, "_pinned", return_value=proof):
        rows = [record(value) for value in provider._acl_resolution(_ROOT, steps, {}, set(), {_NEW_CREATOR})]
    assert {inputs._text(item["reason"]) for item in inputs._rows(rows[0], "remaining")} == {"missing_object_provider", "missing_role_provider"}
    with patch.object(provider, "_pinned", return_value=proof):
        rows = [record(value) for value in provider._acl_resolution(_ROOT, steps, {("function", _FUNCTION): {_NEW_CREATOR}}, set(), {_NEW_CREATOR})]
    assert [item["reason"] for item in inputs._rows(rows[0], "remaining")] == ["missing_role_provider"]
    assert steps[0]["static_unresolved"] == ["acl", "reference_scope_unresolved"]
    assert rows[0]["live_acl_verified"] is rows[0]["directly_resolved_by_provider_v2"] is False


@pytest.mark.parametrize("via_creator", (True, False))
def test_resolving_creator_presence_only_removes_acl_not_other_issues_or_live_verification(via_creator: bool) -> None:
    """参数为provider或合成baseline路径；只清creator/role前置，不清其它issue或冒称liveACL，返回无；超范围放行抛断言。"""
    steps, proof = _minimal_case("function", (_FUNCTION,), (_ROLE, "public"))
    registry = {("function", _FUNCTION): {_NEW_CREATOR}} if via_creator else {}
    actual = {("role", _ROLE)} | (set() if via_creator else {("function", _FUNCTION)})
    with patch.object(provider, "_pinned", return_value=proof):
        rows = [record(value) for value in provider._acl_resolution(_ROOT, steps, registry, actual, {_NEW_CREATOR})]
    assert rows[0]["resolved_acl_creator_prerequisite"] is True
    assert rows[0]["directly_resolved_by_provider_v2"] is via_creator
    assert rows[0]["live_acl_verified"] is False and rows[0]["remaining"] == []
    assert steps[0]["static_unresolved"] == ["reference_scope_unresolved"]
    assert steps[0]["status"] == "unresolved"


def test_table_acl_uses_relation_provider_not_same_named_function() -> None:
    """参数无；table类别只能由relation创建者满足，不能用同名函数冒充，返回无；类型混淆放行抛断言。"""
    steps, proof = _minimal_case("table", ("dayu_fixture.rows",), (_ROLE,))
    with patch.object(provider, "_pinned", return_value=proof):
        blocked = [record(value) for value in provider._acl_resolution(_ROOT, steps, {("function", "dayu_fixture.rows"): {_NEW_CREATOR}}, {("role", _ROLE)}, {_NEW_CREATOR})]
        assert blocked[0]["resolved_acl_creator_prerequisite"] is False
        resolved = [record(value) for value in provider._acl_resolution(_ROOT, steps, {("relation", "dayu_fixture.rows"): {_NEW_CREATOR}}, {("role", _ROLE)}, {_NEW_CREATOR})]
    assert resolved[0]["resolved_acl_creator_prerequisite"] is True and resolved[0]["live_acl_verified"] is False


def test_unavailable_nodes_propagate_multiple_roots_without_mutating_edges() -> None:
    """参数无；多根经交汇节点向消费者传播且保留原图，返回无；反向污染或丢失受牵连节点抛断言。"""
    graph = {"root_a": set(), "root_b": set(), "left": {"root_a"}, "right": {"root_b"},
             "join": {"left", "right"}, "later": {"join"}, "clean": set(), "clean_child": {"clean"}}
    original = deepcopy(graph)
    blocked = {"root_a", "root_b"}
    assert provider._unavailable_nodes(graph, blocked) == {"root_a", "root_b", "left", "right", "join", "later"}
    assert graph == original and blocked == {"root_a", "root_b"}


@pytest.mark.parametrize("blocked,expected", (
    ((), ()),
    (("cycle_a",), ("cycle_a", "cycle_b", "consumer")),
    (("consumer",), ("consumer",)),
    (("self",), ("self",)),
))
def test_unavailable_cycles_terminate_and_only_propagate_from_blocked_roots(
    blocked: tuple[str, ...], expected: tuple[str, ...],
) -> None:
    """参数为循环图阻断根及预期；空根、双向环、自环均终止且方向正确，返回无；误把环本身当可运行证明抛断言。"""
    graph = {"cycle_a": {"cycle_b"}, "cycle_b": {"cycle_a"}, "consumer": {"cycle_b"}, "self": {"self"}}
    assert provider._unavailable_nodes(graph, set(blocked)) == set(expected)


def test_hard_and_deferred_readiness_propagate_to_a_fixed_point_without_adding_create_edges() -> None:
    """参数无；hard/deferred交替传播后直接metadata gate使实际闭包排除全部不可用节点，返回无；中途漏传播抛断言。"""
    hard = {"blocked": set(), "provider": {"blocked"}, "metadata": set(),
            "hard_consumer": {"metadata"}, "later_metadata": set(), "safe": set()}
    deferred = {"metadata": {"provider"}, "later_metadata": {"hard_consumer"}}
    original = deepcopy(hard)
    blocked = {"blocked"}
    hard_unavailable = provider._unavailable_nodes(hard, blocked)
    readiness = {identity: required | deferred.get(identity, set()) for identity, required in hard.items()}
    unavailable = provider._unavailable_nodes(readiness, blocked)
    assert hard_unavailable == {"blocked", "provider"}
    assert unavailable == {"blocked", "provider", "metadata", "hard_consumer", "later_metadata"}
    gates = {identity for identity, candidates in deferred.items() if candidates & unavailable and identity not in hard_unavailable}
    assert gates == {"metadata", "later_metadata"}
    assert provider._unavailable_nodes(hard, blocked | gates) == unavailable
    assert hard == original and hard["metadata"] == hard["later_metadata"] == set()


@pytest.mark.parametrize("graph,blocked", (
    ({"known": {"unknown"}}, ()),
    ({"known": set()}, ("unknown",)),
    ({}, ("unknown",)),
))
def test_unavailable_unknown_provider_or_blocked_root_never_disappears(
    graph: dict[str, set[str]], blocked: tuple[str, ...],
) -> None:
    """参数为含未知前驱或未知阻断根的图；即使空阻断集也须拒绝未知边，返回无；静默丢节点抛断言。"""
    with pytest.raises(KeyError, match="unknown"):
        provider._unavailable_nodes(graph, set(blocked))
