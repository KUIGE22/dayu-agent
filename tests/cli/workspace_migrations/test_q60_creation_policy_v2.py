"""验证 owner 顺序侧片只移除 asset_order；旧字节、ACL 和未运行状态不得被改写。"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import q60_creation_policy_baseline as previous
from utils import check_q60_creation_policy as policy
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[3]
_OLD_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_NOT_RUN = "not_run"
_COUNTS = {
    "unresolved": 100, "static_order_proven": 6021, "runtime_obligations_pending": 767,
    "external_evidence_required": 1,
    "issues": {"acl": 25, "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45},
}


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """在禁止网络的环境中从固定旧原件复算新策略，并确认真实拓扑验证器被调用。

    Args:
        无。
    Returns:
        来源复算的 v2，不从候选 v2 读取期望值。
    Raises:
        AssertionError: 访问网络、未调用拓扑验证器或旧字节被修改。
        ValueError: 来源、摘要或图漂移。
    """
    original = (_ROOT / previous._POLICY).read_bytes()
    assert sha256(original).hexdigest() == _OLD_SHA
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ), patch.object(order, "validate_order", wraps=order.validate_order) as validator:
        result = policy.build_policy(_ROOT, _ROOT.parent)
    assert validator.call_count >= 1
    assert (_ROOT / previous._POLICY).read_bytes() == original
    return result


def test_real_counts_remove_only_static_asset_order(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；计数、移除范围或运行义务漂移时抛断言。"""
    old = previous._pinned_document(_ROOT, previous._POLICY, _OLD_SHA)
    assert expected["before"] == old["after"]
    assert expected["after"] == _COUNTS
    assert expected["transferred_obligations"] == {"body_dependencies": 772, "catalog": 794}
    assert len(order.rows(expected, "steps")) == 6889
    assert expected["format"] == "DAYU_Q60_CREATION_POLICY_V2"
    assert expected["previous_policy"] == {"path": previous._POLICY, "sha256": _OLD_SHA, "baseline": "steps"}


def test_every_step_preserves_acl_sources_and_requires(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；旧问题、ACL或前驱被宽松改写时抛断言。"""
    old = previous._pinned_document(_ROOT, previous._POLICY, _OLD_SHA)
    acl_count = 0
    for current, prior in zip(order.rows(expected, "steps"), order.rows(old, "steps"), strict=True):
        for key in ("id", "object", "object_type", "requires", "requires_real_0010_I", "source_reference",
                    "original_base_issues", "original_issues", "transferred_issues", "after_execution"):
            assert current[key] == prior[key]
        assert current["static_unresolved"] == [issue for issue in previous._strings(prior["static_unresolved"])
                                                if issue != "asset_order"]
        assert current["validation_status"] == _NOT_RUN
        assert current["runtime_execution_authorized"] is False
        if "acl" in previous._strings(prior["static_unresolved"]):
            acl_count += 1
            assert current["status"] == prior["status"] == "unresolved"
            for key in ("acl_missing", "acl_parsed", "acl_creation_chain_proven", "acl_proof_ref"):
                assert current[key] == prior[key]
    assert acl_count == 25


def test_source_byte_order_is_never_runtime_or_topological_evidence(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；把字节序或静态状态当运行通过时抛断言。"""
    proof = policy._record(expected["order_proof"])
    assert proof["validator"] == "utils.check_q60_install_order.validate_order"
    assert proof["source_byte_order_used"] is False
    assert proof["runtime_validation_status"] == _NOT_RUN
    for step in order.rows(expected, "steps"):
        resolution = policy._record(step["asset_order_resolution"])
        assert resolution["source_byte_order_is_proof"] is False
        assert resolution["runtime_validation_status"] == _NOT_RUN
        assert "completed_requires_before_each_step" in previous._strings(step["before_execution"])
    checks = policy._record(expected["checks"])
    for check in checks.values():
        assert policy._record(check)["validation_status"] == _NOT_RUN
    for key in ("sql_executed", "database_access", "installable", "live_acl_verified",
                "runtime_handlers_verified", "runtime_execution_authorized"):
        assert expected[key] is False
    assert expected["runtime_validation_status"] == _NOT_RUN
    assert expected["runtime_verified_steps"] == expected["runtime_verified_catalog"] == 0


def test_policy_on_disk_is_reproducible(expected: dict[str, JsonValue]) -> None:
    """参数为独立来源期望；返回无；候选字节、规范编码或旧固定证明漂移时抛断言。"""
    raw = (_ROOT / policy._POLICY).read_bytes()
    policy.validate_policy(raw, expected)
    assert raw == order.render_order(expected).encode()
    for relative, digest in ((previous._POLICY, _OLD_SHA), (previous._BASE, previous._BASE_SHA),
                             (previous._ACL, previous._ACL_SHA)):
        assert sha256((_ROOT / relative).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("fault", ("acl", "requires", "asset_order", "not_run", "omit", "duplicate", "format"))
def test_policy_tampering_is_rejected(expected: dict[str, JsonValue], fault: str) -> None:
    """参数为独立期望与篡改类型；返回无；问题、前驱、全集或状态篡改被接受时抛断言。"""
    changed = deepcopy(expected)
    steps = order.rows(changed, "steps")
    if fault == "acl":
        target = next(step for step in steps if "acl" in previous._strings(step["static_unresolved"]))
        target["static_unresolved"] = []
    elif fault == "requires":
        steps[1]["requires"] = []
    elif fault == "asset_order":
        steps[1]["static_unresolved"] = ["asset_order"]
    elif fault == "not_run":
        steps[1]["validation_status"] = "ran"
    elif fault == "omit":
        steps.pop()
    elif fault == "duplicate":
        steps.append(deepcopy(steps[-1]))
    else:
        changed["format"] = "DAYU_Q60_CREATION_POLICY_V1"
    changed["steps"] = [step for step in steps]
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_V2_DRIFT$"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


@pytest.mark.parametrize("fault", ("cycle", "unknown", "not_earlier"))
def test_real_topological_validator_rejects_invalid_graph(fault: str) -> None:
    """参数为图故障；返回无；真实 validate_order 未拒绝环、未知节点或非拓扑执行序时抛断言。"""
    base = previous._pinned_document(_ROOT, previous._BASE, previous._BASE_SHA)
    steps = order.rows(base, "steps")
    if fault == "cycle":
        steps[0]["requires"] = [steps[1]["id"]]
    elif fault == "unknown":
        steps[1]["requires"] = ["undeclared:predecessor"]
    else:
        steps[0], steps[1] = steps[1], steps[0]
    base["steps"] = [step for step in steps]
    with pytest.raises(ValueError, match="^Q60_ORDER_"):
        order.validate_order(order.render_order(base).encode(), base)


def test_duplicate_keys_and_noncanonical_bytes_are_rejected(expected: dict[str, JsonValue]) -> None:
    """参数为独立期望；返回无；重复键、非规范字节被接受时抛断言。"""
    with pytest.raises(ValueError, match="^Q60_ORDER_DUPLICATE_KEY$"):
        policy.validate_policy(b'{"format":1,"format":2}', expected)
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_V2_DRIFT$"):
        policy.validate_policy(order.render_order(expected).encode() + b" ", expected)


def test_wrong_v1_pin_rejected_before_source_recomputation(tmp_path: Path) -> None:
    """参数为测试目录；返回无；旧策略漂移未在来源复算前拒绝时抛断言。"""
    destination = tmp_path / previous._POLICY
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / previous._POLICY).read_bytes() + b" ")
    with pytest.raises(ValueError, match="^Q60_CREATION_PIN_DRIFT:"):
        policy.build_policy(tmp_path, tmp_path.parent)


def test_readonly_cli(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为独立期望与输出捕获；返回无；只读 CLI 验证或打印结果不符时抛断言。"""
    with patch.object(policy, "build_policy", return_value=expected), patch.object(sys, "argv", ["policy-v2"]):
        policy.main()
    assert "1126->100" in capsys.readouterr().out
    with patch.object(policy, "build_policy", return_value=expected), patch.object(
        sys, "argv", ["policy-v2", "--print-policy"]
    ):
        policy.main()
    parsed: JsonValue = json.loads(capsys.readouterr().out)
    assert parsed == expected


def test_default_module_entrypoint_uses_current_policy_not_historical_baseline() -> None:
    """参数无；返回无；真实默认命令未使用 v2、输出旧计数或改动冻结产物时抛断言，子进程超时传播异常。"""
    paths = (_ROOT / previous._POLICY, _ROOT / policy._POLICY)
    before = tuple(path.read_bytes() for path in paths)
    result = subprocess.run([sys.executable, "-m", "utils.check_q60_creation_policy"], cwd=_ROOT,
                            capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Q60_CREATION_POLICY: unresolved 1126->100;")
    assert "ACL 25 unresolved" in result.stdout and "all runtime not_run" in result.stdout
    assert "not installable" in result.stdout and "1541->1126" not in result.stdout
    assert policy._POLICY.endswith("creation-policy-v2.json")
    assert tuple(path.read_bytes() for path in paths) == before
