"""Q60 静态安装顺序验收：固定来源、对象全集、真实 I 前提和不可篡改依赖；无数据库。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[3]
_PLAN = _ROOT / "docs/plans/q60-formal-20261125/install-order-v1.json"
_PLAN_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回真实固定来源重算计划；来源漂移抛 ValueError，意外导入夹具抛断言。"""
    before = set(sys.modules)
    result = order.from_sources(_ROOT, _ROOT.parent)
    assert not any(name.startswith("tests.integration.investment.") for name in set(sys.modules) - before)
    return result


def test_frozen_order_reproduces_without_database(expected: dict[str, JsonValue]) -> None:
    """参数为重算计划；返回无；字节身份、顺序与来源不符抛断言或校验异常。"""
    raw = _PLAN.read_bytes()
    assert sha256(raw).hexdigest() == _PLAN_SHA
    order.validate_order(raw, expected)
    assert raw == order.render_order(expected).encode()
    assert len(order.rows(expected, "assets")) == 252
    for key in ("installable", "complete_execution_order", "sql_executed", "database_access", "owner_extension_issued"):
        assert expected[key] is False


def test_objects_once_operations_complete_and_dependencies_earlier(expected: dict[str, JsonValue]) -> None:
    """参数为计划；返回无；对象、步骤重复或任何依赖不在前面抛断言。"""
    objects = order.rows(expected, "objects")
    keys = [order.text_value(row["id"]) for row in objects]
    assert len(keys) == len(set(keys))
    steps = order.rows(expected, "steps")
    by_id = {order.text_value(step["id"]): step for step in steps}
    assert len(by_id) == len(steps)
    seen: set[str] = set()
    for step in steps:
        dependencies = step["requires"]
        assert isinstance(dependencies, list)
        assert all(order.text_value(value) in seen for value in dependencies)
        assert step["requires_real_0010_I"] is True
        assert step["failure"] == expected["failure_policy"]
        seen.add(order.text_value(step["id"]))
    covered: set[str] = set()
    for entry in objects:
        operations = entry["operations"]
        assert isinstance(operations, list) and operations
        assert len(operations) == len(set(order.text_value(value) for value in operations))
        covered.update(order.text_value(value) for value in operations)
        assert all(order.text_value(value) in by_id for value in operations)
    assert covered == {identity for identity, step in by_id.items() if step["object"] is not None}


def test_every_single_predecessor_list_is_bound_to_source(expected: dict[str, JsonValue]) -> None:
    """参数为计划；返回无；逐项修改每一步的前驱必须失败，否则抛断言。"""
    for step in order.rows(expected, "steps"):
        predecessors = step["requires"]
        assert isinstance(predecessors, list)
        for position in range(max(1, len(predecessors))):
            forged = dict(step)
            changed = list(predecessors)
            if changed:
                changed[position] = "forged:predecessor"
            else:
                changed.append("forged:predecessor")
            forged["requires"] = changed
            with pytest.raises(ValueError, match="^Q60_ORDER_PREDECESSOR_DRIFT:"):
                order.assert_predecessors(forged, step)


@pytest.mark.parametrize("mutation", ["cycle", "missing_step", "duplicate_step", "duplicate_object", "missing_object", "forward_order", "I_frontier"])
def test_hostile_graphs_and_object_sets_fail(expected: dict[str, JsonValue], mutation: str) -> None:
    """参数为计划和篡改方式；返回无；图、全集或前沿未被拒绝时抛断言。"""
    forged = deepcopy(expected)
    steps = order.rows(forged, "steps")
    objects = order.rows(forged, "objects")
    error = "Q60_ORDER_"
    if mutation == "cycle":
        steps[0]["requires"] = [steps[-1]["id"]]
        error += "CYCLE"
    elif mutation == "missing_step":
        steps.pop()
        error += "STEP_SET_DRIFT"
    elif mutation == "duplicate_step":
        steps.append(steps[-1])
        error += "DUPLICATE_STEP"
    elif mutation == "duplicate_object":
        objects.append(objects[0])
        error += "DUPLICATE_OBJECT"
    elif mutation == "missing_object":
        objects.pop()
        error += "MANIFEST_DRIFT"
    elif mutation == "forward_order":
        steps[0], steps[1] = steps[1], steps[0]
        error += "PREDECESSOR_NOT_EARLIER"
    else:
        steps[-1]["requires_real_0010_I"] = False
        error += "PREDECESSOR_DRIFT"
    forged["steps"] = [row for row in steps]
    forged["objects"] = [row for row in objects]
    with pytest.raises(ValueError, match=error):
        order.validate_order(order.render_order(forged).encode(), expected)


def test_q60_roots_and_f0_conflict_declarations_are_explicit(expected: dict[str, JsonValue]) -> None:
    """参数为计划；返回无；三根表、冲突覆盖、声明缺口或前沿标注不符抛断言。"""
    objects = {order.text_value(row["id"]): row for row in order.rows(expected, "objects")}
    conflicts = expected["f0_platform_conflicts"]
    assert isinstance(conflicts, list)
    assert set(order.text_value(value) for value in conflicts) == {
        key for key, entry in objects.items() if entry["f0_extension"] is not None
    }
    for name in ("human_decision_briefs", "human_decision_brief_inputs", "human_decision_brief_precedence_traces"):
        entry = objects["table:dayu_platform." + name]
        declaration = entry["f0_extension"]
        assert isinstance(declaration, dict)
        assert declaration["kind"] == "table" and declaration["name"] == name
        assert declaration["status"] == "unresolved" and declaration["ddl_sha256"] is None
    assert "table:dayu_platform.agent_run_outcome_commits" not in objects
    frontier = expected["frontier_evidence"]
    assert isinstance(frontier, dict)
    assert frontier["public_head"] == "0010_agent_run_outcomes"
    assert frontier["m3_head"] == "0009_human_sessions"
    steps = order.rows(expected, "steps")
    assert any(step["object_type"] == "constraint" and len(step["requires"]) > 3
               for step in steps if isinstance(step["requires"], list))


def test_fragment_start_and_generated_objects_are_not_lost(expected: dict[str, JsonValue]) -> None:
    """参数为计划；返回无；395首定义被前导空白误排除或漏生成器时抛断言。"""
    steps = order.rows(expected, "steps")
    original = next(step for step in steps if "original395-native-order.sql" in str(step.get("source", "")))
    selector = original["selector"]
    assert isinstance(selector, list) and selector[0] == 355
    assert len([step for step in steps if str(step["id"]).startswith("generated:")]) == 13
    assert all(step["status"] == "unresolved" for step in steps if str(step["id"]).startswith("generated:"))


def test_gist_exclusions_require_extension_admission(expected: dict[str, JsonValue]) -> None:
    """参数为计划；返回无；两项 GiST 排他约束未绑定 extension 准入则抛断言。"""
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    extension = next(identity for identity, step in steps.items() if step["object_type"] == "extension")
    for identity in ("a015:p0564", "a015:p0584"):
        dependencies, unresolved = steps[identity]["requires"], steps[identity]["unresolved"]
        assert isinstance(dependencies, list) and isinstance(unresolved, list)
        assert extension in dependencies and "extension" in unresolved
        assert steps[identity]["status"] == "unresolved"


def test_changed_source_byte_fails_before_extraction(tmp_path: Path) -> None:
    """参数为临时根；返回无；真实文件单字节变化未被拒绝时抛断言，不改原资产。"""
    raw = b"CREATE TABLE dayu_platform.example (id uuid);"
    path = tmp_path / "example.sql"
    path.write_bytes(raw)
    document: dict[str, JsonValue] = {"assets": [{"path": "example.sql", "bytes": len(raw),
        "sha256": sha256(raw).hexdigest(), "classification": "sql_candidate_requires_projection_review",
        "sql_review_spans": []}], "fragments": []}
    assert len(order._units(document, tmp_path, tmp_path.parent)) == 1
    path.write_bytes(raw.replace(b"example", b"examplf"))
    with pytest.raises(ValueError, match="^Q60_SOURCE_DRIFT:example.sql$"):
        order._units(document, tmp_path, tmp_path.parent)


@pytest.mark.parametrize("sql", [
    b"CREATE FUNCTION dayu_platform.f(p_value character(64)) RETURNS void AS $$x$$ LANGUAGE sql;",
    b"CREATE FUNCTION dayu_platform.f(value pg_catalog.bpchar) RETURNS void AS $$x$$ LANGUAGE sql;",
    b"ALTER FUNCTION dayu_platform.f(character) OWNER TO owner;",
])
def test_function_identity_normalizes_names_aliases_and_typmods(sql: bytes) -> None:
    """参数为同一签名的合法语法；返回无；单个对象被拆为多个身份时抛断言。"""
    unit = order.Unit("example", "example.sql", 0, len(sql), sql, "candidate")
    assert order.describe(unit).key == "function:dayu_platform.f(pg_catalog.bpchar)"


def test_lexer_does_not_mine_fake_objects_from_bodies_or_comments() -> None:
    """参数无；返回无；注释、字面量或美元体泄露为静态依赖时抛断言。"""
    raw = b"/* outer /* nested */ */ DO $$ CREATE TABLE dayu_platform.fake(id int); $$; -- fake\n"
    unit = order.Unit("unknown", "example.sql", 0, len(raw), raw, "candidate")
    description = order.describe(unit)
    assert description.kind == "unresolved"
    assert not description.references and description.issues == ("unparsed",)


@pytest.mark.parametrize("raw", [b"/* open", b"DO $tag$ open", b"SELECT 'open"])
def test_lexer_rejects_unclosed_regions(raw: bytes) -> None:
    """参数为未闭合语句；返回无；词法器不拒绝时抛断言。"""
    with pytest.raises(ValueError, match="Q60_ORDER_UNCLOSED_"):
        order.tokens(raw)
