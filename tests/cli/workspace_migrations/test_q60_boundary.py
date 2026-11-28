"""S4 固定逐项账、缺证拒绝与边界变异测试；不把检查器单测当正式安装验收。"""

from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from dayu.investment.storage.q60_formal.boundary import (
    COMMON_CHECKS, CATEGORY_CHECKS, GUARD_CHAIN, Category, Evidence, ExtensionDelivery,
    Obligation, Routine, Status, assess, verify_extension_delivery, verify_guard_trace,
    verify_population, verify_wildcard_closure,
)
from utils import q60_boundary_audit as audit
from dayu.investment.domain.evidence import JsonValue

_SHA = "a" * 64
_OTHER = "b" * 64


def _obligation() -> Obligation:
    """参数无；返回测试义务；构造异常传播。"""
    return Obligation("id", Category.DCL, _SHA, "A", "s.f()", COMMON_CHECKS | CATEGORY_CHECKS[Category.DCL],
                      Status.SIGNOFF, "缺真实PG")


def _routine(oid: int = 1, signature: str = "s.f(integer)") -> Routine:
    """参数为OID/完整签名；返回例程快照；无预期异常。"""
    return Routine(oid, signature, "owner", "f", "integer", False, "", "", _SHA)


def _evidence() -> Evidence:
    """参数无；返回测试完整索引；不是正式签发；构造异常传播。"""
    o = _obligation()
    return Evidence(o.identity, o.category, o.source_sha256, _SHA, _SHA,
                    tuple((key, _SHA) for key in sorted(o.required)))


def test_exact_six_groups_and_saved_report() -> None:
    """参数无；返回无；逐ID、统计或离线证据表漂移抛断言。"""
    items = audit.audit()
    assert Counter(item.obligation.category for item in items) == {category: count for category, _, _, count in audit.GROUPS}
    assert len(items) == 118
    assert all(item.obligation.pending != Status.RELEASE for item in items)
    assert all("第3条A" in item.obligation.ruling for item in items
               if item.obligation.category == Category.GENERATED)
    assert sum(item.obligation.pending == Status.EXTERNAL for item in items) == 25
    content = audit.render(items)
    assert content == (audit.ROOT / audit.OUTPUT).read_text()
    assert "25 external_precondition" in content and "30不是" in content
    assert all(identity in content for identity in GUARD_CHAIN)
    assert "uuid-ossp" in content and "btree_gist" in content


def test_missing_partial_and_complete_evidence() -> None:
    """参数无；返回无；缺证误放行抛断言。"""
    obligation = _obligation()
    evidence = _evidence()
    assert assess(obligation, None, environment_sha256=_SHA, manifest_sha256=_SHA) == Status.SIGNOFF
    assert assess(obligation, replace(evidence, checks=evidence.checks[:-1]),
                  environment_sha256=_SHA, manifest_sha256=_SHA) == Status.SIGNOFF
    assert assess(obligation, evidence, environment_sha256=_SHA, manifest_sha256=_SHA) == Status.RELEASE
    assert assess(replace(obligation, pending=Status.EXTERNAL), None,
                  environment_sha256=_SHA, manifest_sha256=_SHA) == Status.EXTERNAL


@pytest.mark.parametrize("field", ("identity", "category", "source_sha256", "environment_sha256", "manifest_sha256"))
def test_wrong_evidence_binding(field: str) -> None:
    """参数为错绑定字段；返回无；漏拒绝抛断言。"""
    evidence = _evidence()
    if field == "category":
        mutated = replace(evidence, category=Category.CONTROL)
    elif field == "identity":
        mutated = replace(evidence, identity="other")
    elif field == "source_sha256":
        mutated = replace(evidence, source_sha256=_OTHER)
    elif field == "environment_sha256":
        mutated = replace(evidence, environment_sha256=_OTHER)
    else:
        mutated = replace(evidence, manifest_sha256=_OTHER)
    with pytest.raises(ValueError, match="BINDING"):
        assess(_obligation(), mutated, environment_sha256=_SHA, manifest_sha256=_SHA)


def test_invalid_indices() -> None:
    """参数无；返回无；坏摘要、重复/空检查、未知检查、预置许可漏拒绝抛断言。"""
    with pytest.raises(ValueError, match="DIGEST"):
        replace(_obligation(), source_sha256="A" * 64)
    for changes in ({"pending": Status.RELEASE}, {"required": frozenset()}, {"identity": ""}):
        with pytest.raises(ValueError):
            if "pending" in changes:
                replace(_obligation(), pending=Status.RELEASE)
            elif "required" in changes:
                replace(_obligation(), required=frozenset())
            else:
                replace(_obligation(), identity="")
    for checks in ((), (("x", _SHA), ("x", _SHA)), (("", _SHA),)):
        with pytest.raises(ValueError):
            replace(_evidence(), checks=checks)
    with pytest.raises(ValueError, match="UNKNOWN_CHECK"):
        assess(_obligation(), replace(_evidence(), checks=(("unknown", _SHA),)),
               environment_sha256=_SHA, manifest_sha256=_SHA)


@pytest.mark.parametrize("fault", ("empty", "duplicate", "extra", "owner", "signature", "acl"))
def test_population_drift(fault: str) -> None:
    """参数为全集变异；返回无；漏拒绝额外对象/重载/权限抛断言。"""
    base = _routine()
    actual = (base,)
    if fault == "empty":
        actual = ()
    elif fault == "duplicate":
        actual += actual
    elif fault == "extra":
        actual += (_routine(2, "s.f(text)"),)
    elif fault == "owner":
        actual = (replace(base, owner="unexpected"),)
    elif fault == "signature":
        actual = (replace(base, signature="s.f(text)"),)
    else:
        actual = (replace(base, acl="PUBLIC=X"),)
    with pytest.raises(ValueError, match="POPULATION"):
        verify_population(actual, (base,))
    verify_population((base,), (base,))


def test_wildcard_closure() -> None:
    """参数无；返回无；错时点全集/替换/漏后续revoke抛断言。"""
    base, later = _routine(), _routine(2, "s.f(text)")
    verify_wildcard_closure((base,), (base,), (base, later), frozenset((later.signature,)))
    for before, after, final, revokes in (
        ((base,), (base,), (base, later), frozenset()),
        ((base,), (base, later), (base, later), frozenset()),
        ((base,), (replace(base, oid=3),), (base,), frozenset()),
        ((base,), (base,), (later,), frozenset()),
    ):
        with pytest.raises(ValueError):
            verify_wildcard_closure(before, after, final, revokes)


@pytest.mark.parametrize("fault", ("missing", "duplicate", "reverse", "gap", "images", "preimage"))
def test_guard_exact_adjacency(fault: str) -> None:
    """参数为顺序/前像变异；返回无；跨版本跳跃或DO不紧邻漏拒绝抛断言。"""
    before = (_SHA,) * 3
    after = (_SHA,) * 4
    verify_guard_trace(GUARD_CHAIN, before, after)
    trace = GUARD_CHAIN
    if fault == "missing":
        trace = trace[:-1]
    elif fault == "duplicate":
        trace += trace[:1]
    elif fault == "reverse":
        trace = tuple(reversed(trace))
    elif fault == "gap":
        trace = trace[:2] + ("unrelated",) + trace[2:]
    elif fault == "images":
        before = before[:-1]
    else:
        before = (_OTHER,) + before[1:]
    with pytest.raises(ValueError, match="GUARD"):
        verify_guard_trace(trace, before, after)


def test_extension_exact_delivery() -> None:
    """参数无；返回无；部署方字段缺失/漂移漏拒绝抛断言。"""
    expected = ExtensionDelivery("btree_gist", "1.7", "public", "deploy", _SHA, (("member", _SHA),), _SHA, _SHA)
    verify_extension_delivery(expected, expected)
    for actual in (replace(expected, version="wrong"), replace(expected, schema="wrong"),
                   replace(expected, owner="wrong"), replace(expected, package_sha256=_OTHER),
                   replace(expected, members=(("unexpected", _SHA),)), replace(expected, acl_sha256=_OTHER)):
        with pytest.raises(ValueError, match="EXTENSION_DRIFT"):
            verify_extension_delivery(actual, expected)
    for members in ((), (("member", _SHA), ("member", _SHA)), (("", _SHA),)):
        with pytest.raises(ValueError):
            replace(expected, members=members)


def test_input_and_selector_drift(tmp_path: Path) -> None:
    """参数为隔离目录；返回无；原件字节/selector漂移、重复键或缺章节漏拒绝抛断言。"""
    destination = tmp_path / audit.BASE
    destination.mkdir(parents=True)
    first = next(iter(audit.PINS))
    (destination / first).write_text("{}")
    with pytest.raises(ValueError, match="INPUT_DRIFT"):
        audit.audit(tmp_path)
    with pytest.raises(ValueError, match="DUPLICATE"):
        audit._document(b'{"x":1,"x":2}')
    with pytest.raises(ValueError, match="PREWORK_DUPLICATE"):
        audit._headings("### id — x\na\n### id — y\nb\n")
    (tmp_path / "x").write_bytes(b"SELECT 1;")
    reference = {"source": "x", "asset_bytes": 9, "asset_sha256": sha256(b"SELECT 1;").hexdigest(),
                 "selector": [0, 9], "sha256": sha256(b"SELECT 1;").hexdigest()}
    digest, _ = audit._selection(tmp_path, reference, None)
    assert digest == reference["sha256"]
    (tmp_path / "x").write_bytes(b"SELECT 2;")
    with pytest.raises(ValueError, match="ASSET_DRIFT"):
        audit._selection(tmp_path, reference, None)


def test_dependency_edges_cannot_be_replaced_by_prework_claims() -> None:
    """参数无；返回无；前置材料删边、改身份或增加边漏拒绝抛断言。"""
    graph: dict[str, JsonValue] = {
        "external_preconditions": [{"consumer": "id", "name": "s.f(integer)"}],
        "reference_scope_unresolved": [], "deferred_presence_blockers": [], "deferred_presence_requirements": [],
    }
    audit._verify_dependency(graph, graph, "id")
    mutations: tuple[list[JsonValue], ...] = ([], [{"consumer": "id", "name": "s.f(text)"}],
                                             [{"consumer": "id", "name": "s.f(integer)"},
                                              {"consumer": "id", "name": "extra"}])
    for edges in mutations:
        chapter: dict[str, JsonValue] = {"external_preconditions": edges}
        with pytest.raises(ValueError, match="DEPENDENCY_DRIFT"):
            audit._verify_dependency(chapter, graph, "id")
