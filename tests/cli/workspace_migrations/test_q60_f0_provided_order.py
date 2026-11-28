"""F0执行计划投影的纯测试；合成验证数据只测契约，不伪装为真实PG或独立authority。"""

from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_f0_provided_order as projection
from utils.q60_dependency_closure import build_dependency_closed_plan
from utils.q60_pg16_ast import array, record
from utils.check_q60_install_order import text_value

_ROOT = Path(__file__).resolve().parents[3]
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_CANDIDATE = "f0:index"
_NAME = "dayu_platform.ix_fixture"
_BASELINE_SHA = "1" * sha256().digest_size * 2
_Spec = tuple[str, tuple[str, ...], tuple[str, ...]]


@pytest.fixture(autouse=True)
def no_network_or_writes() -> Iterator[None]:
    """参数无；禁止被测过程网络和Path写盘并产出无值；越界尝试抛AssertionError。"""
    with patch("socket.socket", side_effect=AssertionError("F0投影禁止网络/PG")), patch(
        "socket.create_connection", side_effect=AssertionError("F0投影禁止网络/PG")
    ), patch.object(Path, "write_bytes", side_effect=AssertionError("F0投影禁止写盘")), patch.object(
        Path, "write_text", side_effect=AssertionError("F0投影禁止写盘")
    ):
        yield


def _source(identity: str) -> dict[str, JsonValue]:
    """参数为合成原步身份；返回不可执行的单元测试来源；无预期异常，不代表真实发行来源。"""
    return {"source": "synthetic/" + identity, "selector": [0, 1], "sha256": sha256(identity.encode()).hexdigest()}


def _case(specifications: tuple[_Spec, ...] = ()) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数为可选原步/前驱/问题；返回完整合成raw/unit/policy图；测试构造错误由被测入口拒绝。"""
    if not specifications:
        specifications = ((_FRONTIER, (), ()), (_CANDIDATE, (_FRONTIER,), ()),
            ("independent", (_FRONTIER,), ()), ("consumer", (_CANDIDATE, "independent"), ()),
            ("downstream", ("consumer",), ()))
    policy_steps: list[JsonValue] = []
    raw_steps: list[JsonValue] = []
    units: list[JsonValue] = []
    for identity, required, issues in specifications:
        source = _source(identity)
        policy_steps.append({"id": identity, "object": "index:" + _NAME if identity == _CANDIDATE else "index:dayu_fixture." + identity,
            "object_type": "index", "requires": [name for name in required], "source_reference": source,
            "static_unresolved": [issue for issue in issues], "status": "unresolved" if issues else "static_order_proven",
            "validation_status": "not_run", "runtime_execution_authorized": False})
        raw_steps.append({"id": identity, "requires": [name for name in required], "source": deepcopy(source)})
        units.append({"id": identity, "members": [identity], "requires": [name for name in required]})
    graph: dict[str, JsonValue] = {"format": "SYNTHETIC_BODY_ORDER", "artifact_path": "never-sealed-body.json",
        "policy": {"path": "never-sealed-policy.json"}, "previous_graph": {"path": "historical-body.json", "sha256": "2" * 64},
        "steps": raw_steps, "execution_units": units, "execution_order": [identity for identity, _, _ in specifications],
        "execution_topological_order_possible": True, "effective_step_overrides": [], "recursive_groups": [],
        "reference_creator_index": [{"kind": "index", "name": _NAME, "candidates": [_CANDIDATE]}]}
    policy: dict[str, JsonValue] = {"steps": policy_steps, "previous_policy": {"path": "historical-policy.json", "sha256": "3" * 64},
        "after": {"static_order_proven": len(specifications)}, "source_pins": [{"path": "synthetic", "sha256": "4" * 64}],
        "installable": False, "live_acl_verified": False, "runtime_verified_steps": 0}
    return graph, policy


def _index(document: dict[str, JsonValue], key: str = "steps") -> dict[str, dict[str, JsonValue]]:
    """参数为输出文档与记录数组键；返回严格身份索引；坏形状抛ValueError。"""
    return {text_value(row["id"]): row for row in (record(value) for value in array(document[key]))}


def _report(policy: dict[str, JsonValue], identities: tuple[str, ...] = (_CANDIDATE,)) -> dict[str, JsonValue]:
    """参数为原策略及合成候选身份；返回只供纯测试的同形receipt数据；不产生真实PG验证或authority。"""
    steps = _index(policy)
    candidates: list[JsonValue] = []
    receipts: list[JsonValue] = []
    for identity in identities:
        step = steps[identity]
        source = record(step["source_reference"])
        kind, name = text_value(step["object"]).split(":", 1)
        candidate: dict[str, JsonValue] = {"id": identity, "object": step["object"], "kind": kind, "name": name,
            "p1_source": deepcopy(source), "f0_provenance": {"test_fixture_only": True, "execution_chain": ["synthetic:F0"]},
            "baseline": {"oid": 12345, "kind": kind, "name": name}, "candidate_present": True,
            "definition_verified": False, "runtime_removed": False}
        facts: dict[str, JsonValue] = {"definition": {"method": "btree", "ordered_keys": ["fixture"]},
            "protected_catalog": {"index": {"oid": 12345, "owner": 10}}}
        receipt: dict[str, JsonValue] = {**deepcopy(candidate), "status": "f0_provided_verified", "definition_verified": True,
            "catalog_verified": True, "source_provenance_verified": True, "strict_I_verified": True,
            "expected": deepcopy(facts), "observed": deepcopy(facts)}
        candidates.append(candidate)
        receipts.append(receipt)
    return {"format": "DAYU_Q60_F0_PROVIDED_VERIFICATION_V1", "strict_I_verified": True,
        "source_inventory": {"rows": candidates}, "rows": receipts,
        "counts": {"candidates": len(identities), "verified": len(identities), "conflicts": 0},
        "read_only": True, "catalog_unchanged": True, "baseline_catalog_sha256": _BASELINE_SHA,
        "installable": False, "live_acl_verified": False}


def test_verified_singleton_is_only_excluded_from_execution_and_keeps_complete_sources() -> None:
    """参数无；全原件和OID保留、active精确减一且不冒执行/DROP，返回无；丢源或假运行抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    originals = deepcopy((graph, policy, report))
    result, active = projection.transform_f0_provided_order(graph, policy, report)
    assert (graph, policy, report) == originals
    assert _CANDIDATE not in _index(result) and _CANDIDATE not in _index(active)
    assert _CANDIDATE not in _index(result, "execution_units") and _CANDIDATE not in array(result["execution_order"])
    assert result["source_steps"] == active["source_steps"] == policy["steps"]
    assert result["source_raw_steps"] == graph["steps"]
    excluded = _index(result, "excluded_f0_provided")[_CANDIDATE]
    assert excluded["step"] == _index(policy)[_CANDIDATE]
    assert excluded["raw_step"] == _index(graph)[_CANDIDATE]
    assert excluded["execution_unit"] == _index(graph, "execution_units")[_CANDIDATE]
    assert excluded["excluded_from_execution"] is True
    assert excluded["counts_as_p1_execution"] is excluded["catalog_object_dropped"] is excluded["source_bytes_rewritten"] is False
    assert excluded["verification"] == _index(report, "rows")[_CANDIDATE]
    assert record(record(excluded["verification"])["baseline"])["oid"] == 12345
    assert result["excluded_f0_provided"] == active["excluded_f0_provided"]
    assert result["f0_provided_verification"] == report
    assert active["source_pins"] == policy["source_pins"]
    assert result["artifact_path"] == projection.GRAPH_PATH and active["artifact_path"] == projection.POLICY_PATH
    assert result["installable"] is active["installable"] is result["live_acl_verified"] is active["live_acl_verified"] is False
    assert active["runtime_verified_steps"] == 0 and active["runtime_validation_status"] == "not_run"
    assert result["transform_database_access"] is result["transform_sql_executed"] is False


def test_every_redirect_is_explicit_and_all_other_edges_are_unchanged() -> None:
    """参数无；逐raw/policy/unit边改指F0前沿且不删其它边，返回无；丢边、假sourceprev或证据遗漏抛断言。"""
    graph, policy = _case()
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    assert _index(result)["consumer"]["requires"] == [_FRONTIER, "independent"]
    assert _index(active)["consumer"]["requires"] == [_FRONTIER, "independent"]
    assert _index(result, "execution_units")["consumer"]["requires"] == [_FRONTIER, "independent"]
    for identity, row in _index(result).items():
        required = set(projection._strings(_index(graph)[identity]["requires"]))
        expected = (required - {_CANDIDATE}) | ({_FRONTIER} if _CANDIDATE in required else set())
        assert set(projection._strings(row["requires"])) == expected
    redirects = [record(row) for row in array(result["f0_provided_edge_redirects"])]
    assert len(redirects) == 3 and {text_value(row["layer"]) for row in redirects} == {"raw", "policy", "unit"}
    assert all(row["consumer"] == "consumer" and row["original_requires"] == _CANDIDATE
        and row["replacement_requires"] == _FRONTIER and row["baseline_catalog_sha256"] == _BASELINE_SHA for row in redirects)
    assert build_dependency_closed_plan(result, active)["eligible_order"] == [_FRONTIER, "independent", "consumer", "downstream"]


@pytest.mark.parametrize("issue", ("implementation_conflict", "replacement", "generated", "unparsed", "acl", "extension", "external_precondition"))
def test_definition_equality_cannot_clear_any_original_static_issue(issue: str) -> None:
    """参数为原阻断；即使定义核验相等也保留blocked及后代tainted，返回无；按相等清问题抛断言。"""
    graph, policy = _case(((_FRONTIER, (), ()), (_CANDIDATE, (_FRONTIER,), (issue,)), ("consumer", (_CANDIDATE,), ())))
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    assert result["excluded_f0_provided"] == []
    assert _index(active)[_CANDIDATE]["static_unresolved"] == [issue]
    plan = build_dependency_closed_plan(result, active)
    assert _CANDIDATE in _index(plan, "blocked") and "consumer" in _index(plan, "tainted")
    assert _index(plan, "tainted")["consumer"]["blocked_by"] == [_CANDIDATE]
    assert _index(result)["consumer"]["requires"] == [_CANDIDATE]


def test_overlay_cannot_hide_candidate_original_issue_or_implementation_conflict() -> None:
    """参数无；已有overlay清空候选问题不能用于本片排除，返回无；借overlay移出冲突实现抛断言。"""
    graph, policy = _case()
    _index(policy)[_CANDIDATE].update(static_unresolved=["unparsed"])
    graph["effective_step_overrides"] = [{"id": _CANDIDATE, "static_unresolved": [],
        "status": "static_order_proven", "all_implementation_variants_blocked": True}]
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    assert result["excluded_f0_provided"] == []
    assert set(projection._strings(_index(active)[_CANDIDATE]["static_unresolved"])) == {"unparsed", "implementation_conflict"}


@pytest.mark.parametrize("kind", ("index", "function", "unsupported"))
def test_unmatched_or_unsupported_definition_stays_blocked_and_taints_dependents(kind: str) -> None:
    """参数为实际支持或未知类型；conflict一律保留并传播阻断，返回无；把未等价当F0提供抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    for row in (record(array(record(report["source_inventory"])["rows"])[0]), record(array(report["rows"])[0])):
        row["kind"] = kind
    receipt = record(array(report["rows"])[0])
    receipt.update(status="f0_definition_conflict", definition_verified=False, catalog_verified=False,
                   source_provenance_verified=False, expected={}, observed={})
    report["counts"] = {"candidates": 1, "verified": 0, "conflicts": 1}
    result, active = projection.transform_f0_provided_order(graph, policy, report)
    assert _CANDIDATE in _index(active) and result["excluded_f0_provided"] == []
    assert _index(active)[_CANDIDATE]["static_unresolved"] == ["f0_definition_conflict"]
    plan = build_dependency_closed_plan(result, active)
    assert {text_value(record(row)["id"]) for row in array(plan["tainted"])} == {"consumer", "downstream"}
    assert _index(plan, "tainted")["downstream"]["blocked_by"] == [_CANDIDATE]


@pytest.mark.parametrize("flag", ("strict_I_verified", "read_only", "catalog_unchanged"))
def test_unverified_or_changed_catalog_envelope_cannot_project(flag: str) -> None:
    """参数为根验证标志；缺失或为假拒绝整个变换，返回无；弱根报告被接纳抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    report[flag] = False
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


@pytest.mark.parametrize("flag", ("installable", "live_acl_verified"))
def test_report_cannot_grant_installation_authority(flag: str) -> None:
    """参数为越权标志；外部数据不能借纯变换授予安装，返回无；误接纳抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    report[flag] = True
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


@pytest.mark.parametrize("flag", ("definition_verified", "catalog_verified", "source_provenance_verified"))
def test_individual_verified_flags_are_all_mandatory(flag: str) -> None:
    """参数为逐对象证据标志；任何单项未核不得移除，返回无；只凭候选presence抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    record(array(report["rows"])[0])[flag] = False
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


@pytest.mark.parametrize("field", ("expected", "observed", "f0_provenance", "baseline"))
def test_full_verified_facts_and_provenance_cannot_be_empty(field: str) -> None:
    """参数为完整证据字段；缺证据即拒绝，不只看flags，返回无；空证明通过抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    record(array(report["rows"])[0])[field] = {}
    if field in ("f0_provenance", "baseline"):
        record(array(record(report["source_inventory"])["rows"])[0])[field] = {}
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


def test_definition_and_full_catalog_expected_observed_must_match() -> None:
    """参数无；完整目录或定义不等即使flags全真仍拒绝，返回无；只看名字或存在性抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    record(record(record(array(report["rows"])[0])["observed"])["definition"])["method"] = "hash"
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


@pytest.mark.parametrize("field", ("id", "object", "kind", "name", "p1_source", "f0_provenance", "baseline"))
def test_receipt_must_bind_exactly_to_original_inventory_and_source(field: str) -> None:
    """参数为逐对象身份字段；receipt错绑库存或source必须拒绝，返回无；别对象证明串用抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    record(array(report["rows"])[0])[field] = "wrong"
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


def test_even_matching_fabricated_inventory_and_receipt_cannot_replace_p1_source() -> None:
    """参数无；库存及receipt同时换源仍须匹配原policy，返回无；同名不同原件通过抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    for row in (record(array(record(report["source_inventory"])["rows"])[0]), record(array(report["rows"])[0])):
        row["p1_source"] = _source("not-original")
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


@pytest.mark.parametrize("mode", ("missing_receipt", "duplicate_receipt", "extra_receipt", "wrong_counts", "unknown_status", "bad_digest"))
def test_incomplete_or_ambiguous_reports_fail_closed(mode: str) -> None:
    """参数为缺项/重复/计数/状态反例；不完整报告拒绝且不改输入，返回无；静默遗漏抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    if mode == "missing_receipt":
        report["rows"] = []
    elif mode in ("duplicate_receipt", "extra_receipt"):
        additional = deepcopy(record(array(report["rows"])[0]))
        if mode == "extra_receipt":
            additional["id"] = "unknown"
        array(report["rows"]).append(additional)
    elif mode == "wrong_counts":
        record(report["counts"])["verified"] = True
    elif mode == "unknown_status":
        record(array(report["rows"])[0])["status"] = "candidate_present"
    else:
        report["baseline_catalog_sha256"] = "not-a-digest"
    before = deepcopy((graph, policy, report))
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)
    assert (graph, policy, report) == before


@pytest.mark.parametrize("mode", ("raw_unknown", "raw_lost_edge", "unit_lost_edge", "missing_member", "duplicate_member", "wrong_source", "bad_order", "false_topology"))
def test_bad_input_graph_cannot_be_hidden_by_projection(mode: str) -> None:
    """参数为坏图反例；投影前既有边/成员/来源/拓扑硬条件不放宽，返回无；丢图通过抛断言。"""
    graph, policy = _case()
    report = _report(policy)
    if mode == "raw_unknown":
        _index(graph)["consumer"]["requires"] = ["missing"]
        _index(policy)["consumer"]["requires"] = ["missing"]
    elif mode == "raw_lost_edge":
        _index(graph)["consumer"]["requires"] = ["independent"]
    elif mode == "unit_lost_edge":
        _index(graph, "execution_units")["consumer"]["requires"] = ["independent"]
    elif mode == "missing_member":
        graph["execution_units"] = [row for row in array(graph["execution_units"]) if record(row)["id"] != _CANDIDATE]
    elif mode == "duplicate_member":
        _index(graph, "execution_units")["consumer"]["members"] = ["consumer", _CANDIDATE]
    elif mode == "wrong_source":
        _index(graph)[_CANDIDATE]["source"] = _source("wrong")
    elif mode == "bad_order":
        graph["execution_order"] = list(reversed(array(graph["execution_order"])))
    else:
        graph["execution_topological_order_possible"] = False
    with pytest.raises(ValueError):
        projection.transform_f0_provided_order(graph, policy, report)


def _atomic_case() -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """参数无；返回已有明确原子组契约的合成SCC；无预期异常，不授权真实SQL递归实现。"""
    graph, policy = _case(((_FRONTIER, (), ()), (_CANDIDATE, (_FRONTIER, "partner"), ()),
        ("partner", (_FRONTIER, _CANDIDATE), ()), ("consumer", (_CANDIDATE,), ())))
    group = {"id": "atomic:test", "members": [_CANDIDATE, "partner"], "requires": [_FRONTIER]}
    graph["execution_units"] = [_index(graph, "execution_units")[_FRONTIER], group,
        {"id": "consumer", "members": ["consumer"], "requires": ["atomic:test"]}]
    graph["execution_order"] = [_FRONTIER, "atomic:test", "consumer"]
    graph["recursive_groups"] = [{"id": "atomic:test", "members": [_CANDIDATE, "partner"], "approval_basis": "unit_test_only"}]
    return graph, policy


def test_partial_atomic_member_cannot_be_excluded_and_whole_group_stays_blocked() -> None:
    """参数无；单对象证明不得缩减原子组，同组成员完整保留并阻断，返回无；跳批次成员抛断言。"""
    graph, policy = _atomic_case()
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    assert result["excluded_f0_provided"] == [] and set(_index(active)) == set(_index(policy))
    assert _index(result, "execution_units")["atomic:test"]["members"] == [_CANDIDATE, "partner"]
    plan = build_dependency_closed_plan(result, active)
    assert _index(plan, "blocked")["atomic:test"]["members"] == [_CANDIDATE, "partner"]
    assert _index(plan, "tainted")["consumer"]["blocked_by"] == ["atomic:test"]


def test_unauthorized_self_cycle_cannot_be_hidden_by_excluding_its_only_step() -> None:
    """参数无；商图省去self边也不能掩盖未授权raw环，返回无；按排除消掉坏输入抛断言。"""
    graph, policy = _case()
    for document in (graph, policy):
        _index(document)[_CANDIDATE]["requires"] = [_FRONTIER, _CANDIDATE]
    with pytest.raises(ValueError, match="UNAUTHORIZED_CYCLE"):
        projection.transform_f0_provided_order(graph, policy, _report(policy))


def test_authorized_raw_scc_is_preserved_with_exact_deterministic_unit_order() -> None:
    """参数无；未排除其它成员时保留完整raw SCC和稳定商图序，返回无；随机破环或丢边抛断言。"""
    graph, policy = _atomic_case()
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy, ()))
    assert result["execution_order"] == [_FRONTIER, "atomic:test", "consumer"]
    assert result["cycles"] == [[_CANDIDATE, "partner"]] and result["topological_order_possible"] is False
    assert result["execution_topological_order_possible"] is True
    assert _index(result)[_CANDIDATE]["requires"] == [_FRONTIER, "partner"]
    assert _index(result)["partner"]["requires"] == [_FRONTIER, _CANDIDATE]
    assert set(_index(active)) == set(_index(policy))


def test_logical_input_hashes_never_impersonate_declared_historical_file_pins() -> None:
    """参数无；内存源只记录logical摘要而不冒充旧文件pin，返回无；伪造历史路径摘要配对抛断言。"""
    graph, policy = _case()
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    for row, declared in ((record(result["previous_graph"]), graph["artifact_path"]),
                          (record(active["previous_policy"]), record(graph["policy"])["path"])):
        assert row["path"] is None and row["sealed_artifact"] is False
        assert row["logical_source"] == "same_root_provider_pre_projection" and row["declared_prior_output_path"] == declared
        assert len(text_value(row["sha256"])) == sha256().digest_size * 2
    assert result["source_previous_graph"] == graph["previous_graph"]
    assert active["source_previous_policy"] == policy["previous_policy"]


def test_output_catalog_policy_and_input_are_not_mutably_aliased() -> None:
    """参数无；修改一个返回文档不污染输入或另一个策略，返回无；共享可变unit或源证据抛断言。"""
    graph, policy = _case()
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy))
    _index(result, "execution_units")["consumer"]["requires"] = []
    assert _index(active, "execution_units")["consumer"]["requires"] == [_FRONTIER, "independent"]
    assert _index(graph, "execution_units")["consumer"]["requires"] == [_CANDIDATE, "independent"]
    record(array(result["source_steps"])[0])["status"] = "mutated"
    assert record(array(active["source_steps"])[0])["status"] == "static_order_proven"


def test_repeated_projection_is_deterministic_even_if_candidate_rows_are_reversed() -> None:
    """参数无；独立候选顺序不得改变输出拓扑，返回无；使用随机排序或不稳定集合抛断言。"""
    graph, policy = _case()
    report = _report(policy, (_CANDIDATE, "independent"))
    first_graph, first_policy = projection.transform_f0_provided_order(graph, policy, report)
    second_graph, second_policy = projection.transform_f0_provided_order(graph, policy, deepcopy(report))
    assert first_graph == second_graph and first_policy == second_policy
    report["rows"] = list(reversed(array(report["rows"])))
    record(report["source_inventory"])["rows"] = list(reversed(array(record(report["source_inventory"])["rows"])))
    third_graph, third_policy = projection.transform_f0_provided_order(graph, policy, report)
    assert first_graph["execution_order"] == third_graph["execution_order"]
    assert first_policy["execution_order"] == third_policy["execution_order"]
    assert first_graph["f0_provided_edge_redirects"] == third_graph["f0_provided_edge_redirects"]


def test_frozen_real_graph_projection_partition_uses_only_active_members() -> None:
    """参数无；以真实封存图和明确合成receipt测6901→6900投影及完整分区，返回无；不表示真实F0校验已通过。"""
    directory = _ROOT / "docs/plans/q60-formal-20261125"
    graph_raw = (directory / "body-order-native-check-v1.json").read_bytes()
    policy_raw = (directory / "install-order-native-check-v1.json").read_bytes()
    graph = record(json.loads(graph_raw))
    policy = record(json.loads(policy_raw))
    source = _index(policy)["a015:p2443"]
    assert source["object"] == "index:dayu_platform.ix_q1_outcome_readback" and source["static_unresolved"] == []
    assert record(source["source_reference"])["sha256"] == "df3d2e5cec6991ba4636b61cf4a307c619dacc4f3df93f04af0c798d8970d131"
    result, active = projection.transform_f0_provided_order(graph, policy, _report(policy, ("a015:p2443",)))
    assert len(array(result["source_steps"])) == len(array(active["source_steps"])) == 6901
    assert len(array(result["steps"])) == len(array(active["steps"])) == 6900
    assert len(array(result["excluded_f0_provided"])) == 1 and len(array(result["execution_units"])) == 6898
    plan = build_dependency_closed_plan(result, active)
    assert plan["counts"] == {"execution_units": 6898, "eligible": 6221, "blocked": 118, "tainted": 559}
    assert set(_index(active)) == {member for row in array(result["execution_units"]) for member in projection._strings(record(row)["members"])}
    assert result["f0_provided_verification"] == _report(policy, ("a015:p2443",))
    assert (directory / "body-order-native-check-v1.json").read_bytes() == graph_raw
    assert (directory / "install-order-native-check-v1.json").read_bytes() == policy_raw
