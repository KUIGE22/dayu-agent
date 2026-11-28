"""Q60 阶段策略纯单元测试：只转移 catalog/body，不伪清 ACL、顺序或运行期验证。"""

from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_acl_resolution as acl
from utils import q60_creation_policy_baseline as policy
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[3]
_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回从真实固定来源重算的策略；漂移抛异常，网络或数据库导入抛断言。"""
    before = set(sys.modules)
    with patch("socket.socket", side_effect=AssertionError("不允许网络/数据库")), patch(
        "socket.create_connection", side_effect=AssertionError("不允许网络/数据库")
    ):
        result = policy.build_policy(_ROOT, _ROOT.parent)
    assert not any(name.startswith(("psycopg", "sqlalchemy", "tests.integration."))
                   for name in set(sys.modules) - before)
    return result


def test_real_counts_use_acl_effective_baseline_only(expected: dict[str, JsonValue]) -> None:
    """参数为真实策略；返回无；误用 3578 基线或擅自清理 ACL/顺序时抛断言。"""
    assert expected["before"] == {
        "unresolved": 1541, "static_order_proven": 5347, "runtime_obligations_pending": 0,
        "external_evidence_required": 1,
        "issues": {"acl": 25, "asset_order": 1084, "body_dependencies": 772, "catalog": 794,
                   "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45},
    }
    assert expected["after"] == {
        "unresolved": 1126, "static_order_proven": 5347, "runtime_obligations_pending": 415,
        "external_evidence_required": 1,
        "issues": {"acl": 25, "asset_order": 1084, "extension": 4, "generated": 13,
                   "replacement": 13, "unparsed": 45},
    }
    assert expected["transferred_obligations"] == {"catalog": 794, "body_dependencies": 772}
    assert len(order.rows(expected, "steps")) == 6889


def test_frozen_proofs_are_unchanged_and_referenced(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；固定产物身份、源清单或基线引用不符时抛断言。"""
    assert sha256((_ROOT / policy._BASE).read_bytes()).hexdigest() == policy._BASE_SHA
    assert sha256((_ROOT / policy._ACL).read_bytes()).hexdigest() == policy._ACL_SHA
    assert expected["acl_proof"] == {
        "path": policy._ACL, "sha256": policy._ACL_SHA, "baseline": "effective_steps",
    }
    raw = order.render_order(expected).encode()
    policy.validate_policy(raw, expected)


def test_on_disk_policy_is_independently_pinned_and_reproducible(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；新产物身份漂移、单字节变化或与来源不一致时抛断言。"""
    raw = (_ROOT / policy._POLICY).read_bytes()
    assert sha256(raw).hexdigest() == _POLICY_SHA
    policy.validate_policy(raw, expected)
    changed = raw + b" "
    assert sha256(changed).hexdigest() != _POLICY_SHA
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_DRIFT$"):
        policy.validate_policy(changed, expected)


def test_every_step_preserves_original_issues_and_exact_reference(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；逐项身份、源、前驱或转移集合不符时抛断言。"""
    base = policy._pinned_document(_ROOT, policy._BASE, policy._BASE_SHA)
    proof = policy._pinned_document(_ROOT, policy._ACL, policy._ACL_SHA)
    steps = order.rows(expected, "steps")
    for index, (step, original, effective) in enumerate(zip(
        steps, order.rows(base, "steps"), order.rows(proof, "effective_steps"), strict=True
    )):
        assert step["id"] == original["id"] == effective["id"]
        assert step["original_issues"] == effective["unresolved"]
        assert step["original_base_issues"] == original["unresolved"]
        assert step["baseline_status"] == effective["status"]
        assert step["baseline_step_ref"] == f"acl_proof#/effective_steps/{index}"
        assert step["base_step_ref"] == f"base#/steps/{index}"
        assert step["requires"] == original["requires"]
        original_issues = set(policy._strings(effective["unresolved"]))
        assert set(policy._strings(step["static_unresolved"])) == original_issues - policy._TRANSFERRED
        assert set(policy._strings(step["transferred_issues"])) == original_issues & policy._TRANSFERRED
        reference = step["source_reference"]
        assert isinstance(reference, dict)
        if "source" in original:
            assert reference["source"] == original["source"]
            assert reference["sha256"] == original["sha256"]
            assert reference["selector"] == original.get("selector")
        assert step["validation_status"] == "not_run"
        assert step["runtime_execution_authorized"] is False


def test_transferred_issues_have_before_and_immediate_after_checks(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；移除问题却未登记前后硬检查，或引用未知检查时抛断言。"""
    checks = expected["checks"]
    assert isinstance(checks, dict)
    for step in order.rows(expected, "steps"):
        transferred = policy._strings(step["transferred_issues"])
        before, after = policy._strings(step["before_execution"]), policy._strings(step["after_execution"])
        assert set(policy._BEFORE) <= set(before) and set(policy._AFTER) <= set(after)
        if "catalog" in transferred:
            assert set(policy._CATALOG_BEFORE) <= set(before)
            assert set(policy._CATALOG_AFTER) <= set(after)
        if "body_dependencies" in transferred:
            assert set(policy._BODY_BEFORE) <= set(before)
            assert set(policy._BODY_AFTER) <= set(after)
        for phase, names in (("before_execution", before), ("after_execution", after)):
            assert len(set(names)) == len(names)
            for name in names:
                check = checks[name]
                assert isinstance(check, dict)
                assert check["phase"] == phase and check["required"] is True
                assert check["validation_status"] == "not_run"
                assert check["handler_status"] == "not_attested"
                assert check["failure"] == "reject_and_rollback_entire_root_transaction"


def test_all_25_acl_gaps_keep_their_status_and_missing_reasons(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；把可解析的创建链/顺序/集合缺口清零或改成已验证时抛断言。"""
    proof = policy._pinned_document(_ROOT, policy._ACL, policy._ACL_SHA)
    by_id = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    entries = order.rows(proof, "entries")
    assert len(entries) == 2062 and all(isinstance(entry["parsed"], dict) for entry in entries)
    unresolved = [entry for entry in entries if entry["resolved_acl"] is False]
    assert len(unresolved) == 25
    for entry in unresolved:
        step = by_id[order.text_value(entry["id"])]
        assert step["acl_missing"] == entry["missing"]
        assert step["acl_missing"]
        assert step["acl_parsed"] is True
        assert step["acl_creation_chain_proven"] is False
        assert "acl" in policy._strings(step["static_unresolved"])
        assert step["status"] == step["baseline_status"] == "unresolved"
    assert expected["live_acl_verified"] is False


def test_all_asset_order_evidence_uses_offsets_without_resolving_issues(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；漏验任一资产、按编号排序或清除顺序问题时抛断言。"""
    orders = expected["source_byte_order"]
    assert isinstance(orders, dict) and len(orders) == 136
    base = policy._pinned_document(_ROOT, policy._BASE, policy._BASE_SHA)
    steps = order.rows(base, "steps")
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    by_source: dict[str, list[dict[str, JsonValue]]] = {}
    for step in steps:
        if "selector" in step:
            by_source.setdefault(order.text_value(step["source"]), []).append(step)
    assert set(orders) == set(by_source)
    for path, values in by_source.items():
        assert orders[path] == acl._byte_order(values, positions)
        proof = orders[path]
        assert isinstance(proof, dict) and proof["verified"] is True
    for step in order.rows(expected, "steps"):
        assert ("asset_order" in policy._strings(step["original_issues"])) == (
            "asset_order" in policy._strings(step["static_unresolved"]))


def test_byte_offset_counterexample_and_overlap_remain_unproven() -> None:
    """参数无；返回无；按名称伪证顺序或容忍重叠时抛断言。"""
    first: dict[str, JsonValue] = {"id": "z99", "selector": [0, 10], "sha256": "first"}
    second: dict[str, JsonValue] = {"id": "a01", "selector": [10, 20], "sha256": "second"}
    proof = acl._byte_order([second, first], {"z99": 0, "a01": 1})
    assert proof["verified"] is True and proof["ordered_steps"] == ["z99", "a01"]
    assert acl._byte_order([first, second], {"z99": 1, "a01": 0})["verified"] is False
    second["selector"] = [9, 20]
    assert acl._byte_order([first, second], {"z99": 0, "a01": 1})["verified"] is False


def test_no_runtime_or_catalog_coverage_is_claimed(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；缺 handler 未 fail closed，或虚报执行/794覆盖时抛断言。"""
    for key in ("sql_executed", "database_access", "installable", "live_acl_verified",
                "runtime_execution_authorized", "runtime_handlers_verified"):
        assert expected[key] is False
    assert expected["runtime_validation_status"] == "not_run"
    assert expected["runtime_verified_steps"] == expected["runtime_verified_catalog"] == 0
    failure = expected["failure_policy"]
    assert failure == policy._failure_policy()
    assert isinstance(failure, dict)
    assert failure["missing_failed_or_unsupported_handler"] == "reject_and_rollback_entire_root_transaction"
    assert failure["ddl_success_is_sufficient"] is failure["static_status_is_sufficient"] is False
    checks = expected["checks"]
    assert isinstance(checks, dict)
    dependency_check = checks["resolve_all_body_dependencies"]
    assert isinstance(dependency_check, dict)
    assert "缺失依赖仍可能 CREATE 成功" in order.text_value(dependency_check["requirement"])
    catalog_check, acl_check = checks["exact_catalog_expectation"], checks["roles_targets_and_acl"]
    assert isinstance(catalog_check, dict) and isinstance(acl_check, dict)
    assert "不得把后续 DCL 的最终 ACL 当成本步预期" in order.text_value(catalog_check["requirement"])
    assert "不得在创建后检查中提前执行后续 DCL" in order.text_value(acl_check["requirement"])


@pytest.mark.parametrize("field", [
    "failure_policy", "checks", "source_byte_order", "before", "after", "transferred_obligations",
    "acl_proof", "runtime_handlers_verified", "runtime_verified_catalog", "live_acl_verified",
])
def test_policy_tampering_fails(expected: dict[str, JsonValue], field: str) -> None:
    """参数为真实策略和篡改字段；返回无；任一顶层漂移未被拒绝时抛断言。"""
    changed = dict(expected)
    changed[field] = "forged"
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_DRIFT$"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


@pytest.mark.parametrize("field", [
    "before_execution", "after_execution", "original_issues", "static_unresolved", "status",
    "validation_status", "source_reference", "static_basis", "requires", "failure_policy_ref",
])
def test_per_step_omission_or_relabel_fails(expected: dict[str, JsonValue], field: str) -> None:
    """参数为策略和步骤字段；返回无；清理未证项或删除运行期义务未被拒绝时抛断言。"""
    changed = dict(expected)
    steps = [dict(step) for step in order.rows(expected, "steps")]
    next(step for step in steps if step["transferred_issues"])[field] = []
    changed["steps"] = [step for step in steps]
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_DRIFT$"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


def test_missing_or_duplicate_steps_and_duplicate_keys_fail(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；缺步、重复步、重复 JSON 键或非规范字节未被拒绝时抛断言。"""
    steps = order.rows(expected, "steps")
    for invalid in (steps[:-1], [*steps, steps[-1]]):
        changed = dict(expected)
        changed["steps"] = [step for step in invalid]
        with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_DRIFT$"):
            policy.validate_policy(order.render_order(changed).encode(), expected)
    with pytest.raises(ValueError, match="^Q60_ORDER_DUPLICATE_KEY$"):
        policy.validate_policy(b'{"format":1,"format":2}', expected)
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_DRIFT$"):
        policy.validate_policy(json.dumps(expected).encode(), expected)


def test_fixed_proof_drift_rejected_before_rebuild(tmp_path: Path) -> None:
    """参数为临时根；返回无；任一固定证据被篡改后仍被接受时抛断言，不改真实产物。"""
    for name, digest in ((policy._BASE, policy._BASE_SHA), (policy._ACL, policy._ACL_SHA)):
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"forged")
        with pytest.raises(ValueError, match="^Q60_CREATION_PIN_DRIFT:"):
            policy._pinned_document(tmp_path, name, digest)


def test_cli_only_prints_or_validates_without_write(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为真实策略和输出捕获；返回无；CLI 隐式写出、打印漂移或验证不拒绝时抛断言。"""
    with patch.object(policy, "build_policy", return_value=expected), patch.object(
        sys, "argv", ["creation-policy", "--print-policy"]
    ), patch.object(Path, "write_bytes", side_effect=AssertionError("禁止写文件")), patch.object(
        Path, "write_text", side_effect=AssertionError("禁止写文件")
    ):
        policy.main()
    printed = capsys.readouterr().out
    policy.validate_policy(printed.encode(), expected)
    with patch.object(policy, "build_policy", return_value=expected), patch.object(
        Path, "read_bytes", return_value=printed.encode()
    ), patch.object(sys, "argv", ["creation-policy"]):
        policy.main()
    assert "1541->1126" in capsys.readouterr().out


def test_generated_evidence_does_not_invent_byte_selector(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；生成器预像被冒充原 SQL 字节或被标为可执行时抛断言。"""
    generated = [step for step in order.rows(expected, "steps")
                 if order.text_value(step["id"]).startswith("generated:")]
    assert len(generated) == 13
    for step in generated:
        source = step["source_reference"]
        assert isinstance(source, dict)
        assert source["kind"] == "generated_preimage_evidence_only" and source["selector"] is None
        assert "generated" in policy._strings(step["static_unresolved"])
        assert step["status"] == "unresolved"
