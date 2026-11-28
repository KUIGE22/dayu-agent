"""验证 v3 原文增量层只接入 7 条原字节步骤；冻结的 v2、既有 pins 与两个许可字段不得被改写。"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_creation_policy as v2
from utils import check_q60_creation_policy_v3 as policy
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline

_ROOT = Path(__file__).resolve().parents[3]
_V2_SHA = "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
_NOT_RUN = "not_run"
_ORIGIN = "v3_injected_original_bytes"
_INJECTED = ("a014:s0001", "a016:s0001", "a012:s0061", "a012:s0062",
             "a012:s0063", "a012:s0064", "a012:s0065")
# 注入位置按最终 steps 下标固定，防止后续改动悄悄挪动插入点。
_POSITIONS = {
    "a014:s0001": 150, "a013:s0001": 151,
    "a016:s0001": 161, "a013:s0005": 162,
    "a012:s0061": 175, "a012:s0062": 176, "a012:s0063": 177,
    "a012:s0064": 178, "a012:s0065": 179, "a012:s0116": 180,
}
_COUNTS = {
    "unresolved": 100, "static_order_proven": 6025, "runtime_obligations_pending": 770,
    "external_evidence_required": 1,
    "issues": {"acl": 25, "extension": 4, "generated": 13, "replacement": 13, "unparsed": 45},
}
# 6896 步内全部非 external 前驱边数；任何一步改边都会改变这个总数。
_INTERNAL_EDGES = 13776


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """在禁止网络的环境中从固定 v2 原件复算 v3，并确认冻结的 v2 未被改动。

    Args:
        无。
    Returns:
        来源复算的 v3，不从候选文件读取期望值。
    Raises:
        AssertionError: 访问网络或 v2 原件被改写。
        ValueError: 来源、摘要、锚点、边或字节序漂移。
    """
    original = (_ROOT / v2._POLICY).read_bytes()
    assert sha256(original).hexdigest() == _V2_SHA
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ):
        result = policy.build_policy(_ROOT, _ROOT.parent)
    assert (_ROOT / v2._POLICY).read_bytes() == original
    return result


def test_only_seven_original_byte_steps_are_injected(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；注入数量、ID 或位置不符时抛断言。"""
    steps = order.rows(expected, "steps")
    assert len(steps) == 6896
    assert baseline._strings(policy._record(expected["v3_injection"])["injected_step_ids"]) == list(_INJECTED)
    ids = [order.text_value(step["id"]) for step in steps]
    assert len(set(ids)) == len(ids)
    for step_id, position in _POSITIONS.items():
        assert ids[position] == step_id
    # 守卫必须紧邻其消费者之前；五条切片必须在既有首个切片之前且保持原字节升序。
    assert ids[150:152] == ["a014:s0001", "a013:s0001"]
    assert ids[161:163] == ["a016:s0001", "a013:s0005"]
    assert ids[175:181] == [*_INJECTED[2:], "a012:s0116"]


def test_injected_steps_keep_the_precedent_shape(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；新步骤缺字段、被标成就绪或绕过前驱时抛断言。"""
    injected = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")
                if step.get("origin") == _ORIGIN}
    assert set(injected) == set(_INJECTED)
    precedent = baseline._strings(injected["a014:s0001"]["before_execution"])
    assert precedent == list(policy._FULL_BEFORE)
    for step_id, step in injected.items():
        assert step["validation_status"] == _NOT_RUN
        assert step["runtime_execution_authorized"] is False
        assert step["requires_real_0010_I"] is True
        assert step["static_unresolved"] == []
        # 原依赖问题必须原样保留，只允许 static_unresolved 与 status 反映本次注入。
        assert baseline._strings(step["original_issues"]) == baseline._strings(step["original_base_issues"])
        assert "asset_order" in baseline._strings(step["original_issues"])
        assert step["previous_policy_ref"] is None
        assert policy._EXTERNAL in baseline._strings(step["requires"])
        # 只有 CREATE FUNCTION 携带逐对象运行期义务，ALTER 与 REVOKE 只需前驱。
        if step_id in ("a014:s0001", "a016:s0001", "a012:s0061"):
            assert step["status"] == policy._PENDING
            assert baseline._strings(step["transferred_issues"]) == ["body_dependencies", "catalog"]
        else:
            assert step["status"] == policy._STATIC
            assert step["transferred_issues"] == []


def test_guard_assets_match_declared_digest_and_selector(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；守卫资产摘要或 selector 边界不符时抛断言。"""
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    for guard in policy._GUARDS:
        step = steps[order.text_value(guard["id"])]
        reference = policy._record(step["source_reference"])
        asset_bytes = order._number(guard["bytes"])
        assert reference["kind"] == "original_byte_selector"
        assert reference["source"] == guard["path"]
        assert order._number(reference["asset_bytes"]) == asset_bytes
        assert policy._selector(reference["selector"]) == [0, asset_bytes - 1]
        raw = (_ROOT / order.text_value(guard["path"])).read_bytes()
        assert len(raw) == asset_bytes
        assert sha256(raw).hexdigest() == guard["asset_sha256"]
        assert sha256(raw[: asset_bytes - 1]).hexdigest() == guard["sha256"]
        assert step["object"] == guard["object"]


def test_content_slices_match_declared_bytes(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；切片边界、摘要或区间重叠不符时抛断言。"""
    raw = (_ROOT / policy._KNOWLEDGE).read_bytes()
    assert len(raw) == policy._KNOWLEDGE_ASSET_BYTES
    assert sha256(raw).hexdigest() == policy._KNOWLEDGE_ASSET_SHA
    previous_end = 0
    steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    for step_id, start, end, digest in policy._SLICES:
        assert previous_end <= start, "切片区间必须互不重叠"
        previous_end = end
        assert sha256(raw[start:end]).hexdigest() == digest
        reference = policy._record(steps[step_id]["source_reference"])
        assert reference["source"] == policy._KNOWLEDGE
        assert policy._selector(reference["selector"]) == [start, end]
        assert reference["sha256"] == digest
        assert order._number(reference["asset_bytes"]) == policy._KNOWLEDGE_ASSET_BYTES
    # 前两条作用在同一函数签名上（CREATE 与 ALTER OWNER），其余三条沿用 grant 口径。
    for step_id, _, _, _ in policy._SLICES[:policy._SIGNATURE_STATEMENTS]:
        assert steps[step_id]["object"] == policy._CONTENT_OBJECT
        assert steps[step_id]["object_type"] == "function"
    for step_id, _, _, _ in policy._SLICES[policy._SIGNATURE_STATEMENTS:]:
        assert steps[step_id]["object"] == f"grant:{step_id}"
        assert steps[step_id]["object_type"] == "grant"


def test_requires_edges_are_added_without_touching_v2(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；边缺失、重复或既有步骤被额外改写时抛断言。"""
    old = baseline._pinned_document(_ROOT, v2._POLICY, _V2_SHA)
    old_steps = {order.text_value(step["id"]): step for step in order.rows(old, "steps")}
    new_steps = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    for consumer, provider in policy._EDGES:
        assert provider in baseline._strings(new_steps[consumer]["requires"])
    changed = {step_id for step_id, step in old_steps.items() if new_steps[step_id] != step}
    assert changed == {consumer for consumer, _ in policy._EDGES}
    for step_id in changed:
        before = baseline._strings(old_steps[step_id]["requires"])
        after = baseline._strings(new_steps[step_id]["requires"])
        assert after == sorted([*before, *[p for c, p in policy._EDGES if c == step_id]])
    assert set(old_steps) <= set(new_steps)


def test_source_byte_order_is_recomputed_and_ordered(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；三处字节序缺条目、乱序或摘要未重算时抛断言。"""
    entries = policy._record(expected["source_byte_order"])
    assert len(entries) == 138
    knowledge = policy._record(entries[policy._KNOWLEDGE])
    assert knowledge["verified"] is True
    ordered = baseline._strings(knowledge["ordered_steps"])
    assert len(ordered) == 15
    # 五条新切片排在既有首个切片之前，其余既有条目相对次序不变。
    assert ordered[:6] == [*_INJECTED[2:], "a012:s0116"]
    offset = {step_id: (start, end) for step_id, start, end, _ in policy._SLICES}
    offsets = [offset[step_id][0] for step_id in ordered if step_id in offset]
    assert offsets == sorted(offsets)
    for guard in policy._GUARDS:
        entry = policy._record(entries[order.text_value(guard["path"])])
        assert entry["verified"] is True
        assert baseline._strings(entry["ordered_steps"]) == [order.text_value(guard["id"])]
        assert order.text_value(entry["basis"]).startswith("strict original byte offsets")


def test_source_pins_add_only_two_guard_assets(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；pin 数量、排序、摘要或既有 pin 被改时抛断言。"""
    old = baseline._pinned_document(_ROOT, v2._POLICY, _V2_SHA)
    old_pins = [dict(pin) for pin in order.rows(old, "source_pins")]
    pins = [dict(pin) for pin in order.rows(expected, "source_pins")]
    assert len(pins) == 254
    paths = [order.text_value(pin["path"]) for pin in pins]
    assert paths == sorted(paths)
    assert len(set(paths)) == len(paths)
    old_by_path = {order.text_value(pin["path"]): pin for pin in old_pins}
    for path, pin in old_by_path.items():
        assert pin in pins
    added = {path: pin for path, pin in zip(paths, pins, strict=True) if path not in old_by_path}
    assert set(added) == {order.text_value(guard["path"]) for guard in policy._GUARDS}
    for guard in policy._GUARDS:
        pin = added[order.text_value(guard["path"])]
        assert order._number(pin["bytes"]) == order._number(guard["bytes"])
        assert pin["sha256"] == guard["asset_sha256"]


def test_tables_stay_out_of_the_step_sequence(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；两张被阻断的表混入步序或阻断原因丢失时抛断言。"""
    # external 与 barrier 伪步骤的 object 为 null，不携带对象名。
    objects = [value for step in order.rows(expected, "steps")
               for value in [step["object"]] if isinstance(value, str)]
    for table in ("dayu_o08_policy_source", "seal_receipts_v1", "settlement_delegation_receipts_v1"):
        assert not any(table in value for value in objects)
    excluded = policy._record(expected["v3_injection"])["excluded"]
    assert isinstance(excluded, list)
    signals = [order.text_value(policy._record(item)["signal"]) for item in excluded]
    assert signals == ["missing_schema", "schema_step_inversion"]
    for table in ("seal_receipts_v1", "settlement_delegation_receipts_v1"):
        assert table not in "".join(objects)


def test_document_shape_and_licence_flags(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；格式、计数或两个许可字段被放宽时抛断言。"""
    old = baseline._pinned_document(_ROOT, v2._POLICY, _V2_SHA)
    assert expected["format"] == "DAYU_Q60_CREATION_POLICY_V3"
    assert expected["previous_policy"] == {"path": v2._POLICY, "sha256": _V2_SHA, "baseline": "steps"}
    assert expected["before"] == old["after"]
    assert expected["after"] == _COUNTS
    assert order.text_value(expected["scope"]).startswith("owner original-byte delta")
    proof = policy._record(expected["order_proof"])
    assert proof["validator"] == "utils.check_q60_install_order.validate_order"
    assert proof["source_byte_order_used"] is False
    assert proof["runtime_validation_status"] == _NOT_RUN
    check = policy._record(proof["v3_injection_check"])
    assert check["internal_edges"] == _INTERNAL_EDGES
    assert check["runtime_validation_status"] == _NOT_RUN
    for key in ("sql_executed", "database_access", "installable", "live_acl_verified",
                "runtime_handlers_verified", "runtime_execution_authorized"):
        assert expected[key] is False
    assert expected["runtime_validation_status"] == _NOT_RUN
    assert expected["runtime_verified_steps"] == expected["runtime_verified_catalog"] == 0
    checks = policy._record(expected["checks"])
    assert _ORIGIN in checks
    for value in checks.values():
        assert policy._record(value)["validation_status"] == _NOT_RUN


def test_every_internal_requires_resolves_strictly_earlier(expected: dict[str, JsonValue]) -> None:
    """参数为来源重算策略；返回无；任一内部前驱不早于自身时抛断言。"""
    steps = order.rows(expected, "steps")
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    for index, step in enumerate(steps):
        for dependency in baseline._strings(step["requires"]):
            if dependency.startswith("external:"):
                continue
            assert dependency in positions
            assert positions[dependency] < index


def test_policy_on_disk_is_reproducible(expected: dict[str, JsonValue]) -> None:
    """参数为独立来源期望；返回无；候选字节、规范编码或冻结 v2 漂移时抛断言。"""
    raw = (_ROOT / policy._POLICY).read_bytes()
    policy.validate_policy(raw, expected)
    assert raw == order.render_order(expected).encode()
    assert sha256((_ROOT / v2._POLICY).read_bytes()).hexdigest() == _V2_SHA


@pytest.mark.parametrize("fault", ("selector", "slice_sha", "requires", "anchor", "duplicate",
                                   "status", "format", "omit", "pins", "byte_order"))
def test_tampering_is_rejected(expected: dict[str, JsonValue], fault: str) -> None:
    """参数为独立期望与篡改类型；返回无；任一篡改被接受时抛断言。"""
    changed = deepcopy(expected)
    steps = order.rows(changed, "steps")
    by_id = {order.text_value(step["id"]): step for step in steps}
    if fault == "selector":
        reference = policy._record(by_id["a014:s0001"]["source_reference"])
        reference["selector"] = [0, order._number(reference["asset_bytes"])]
    elif fault == "slice_sha":
        reference = policy._record(by_id["a012:s0063"]["source_reference"])
        reference["sha256"] = "0" * 64
    elif fault == "requires":
        by_id["a013:s0002"]["requires"] = ["a015:p0080", policy._EXTERNAL]
    elif fault == "anchor":
        steps.insert(steps.index(by_id["a012:s0061"]), steps.pop(steps.index(by_id["a012:s0064"])))
    elif fault == "duplicate":
        steps.append(deepcopy(by_id["a012:s0065"]))
    elif fault == "status":
        by_id["a014:s0001"]["validation_status"] = "ran"
    elif fault == "format":
        changed["format"] = "DAYU_Q60_CREATION_POLICY_V2"
    elif fault == "omit":
        steps.remove(by_id["a016:s0001"])
    elif fault == "pins":
        changed["source_pins"] = [pin for pin in order.rows(changed, "source_pins")
                                  if order.text_value(pin["path"]) != policy._GUARDS[0]["path"]]
    else:
        entries = policy._record(changed["source_byte_order"])
        entries[policy._KNOWLEDGE] = {**policy._record(entries[policy._KNOWLEDGE]),
                                      "verified": False}
    changed["steps"] = [step for step in steps]
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_V3_DRIFT$"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


def test_duplicate_keys_and_noncanonical_bytes_are_rejected(expected: dict[str, JsonValue]) -> None:
    """参数为独立期望；返回无；重复键或非规范编码被接受时抛断言。"""
    with pytest.raises(ValueError, match="^Q60_ORDER_DUPLICATE_KEY$"):
        policy.validate_policy(b'{"format":1,"format":2}', expected)
    with pytest.raises(ValueError, match="^Q60_CREATION_POLICY_V3_DRIFT$"):
        policy.validate_policy(order.render_order(expected).encode() + b" ", expected)


def test_wrong_v2_pin_rejected_before_source_recomputation(tmp_path: Path) -> None:
    """参数为测试目录；返回无；v2 漂移未在来源复算前拒绝时抛断言。"""
    destination = tmp_path / v2._POLICY
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / v2._POLICY).read_bytes() + b" ")
    with pytest.raises(ValueError, match="^Q60_CREATION_PIN_DRIFT:"):
        policy.build_policy(tmp_path, tmp_path.parent)


def test_readonly_cli(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为独立期望与输出捕获；返回无；只读 CLI 验证或打印结果不符时抛断言。"""
    with patch.object(policy, "build_policy", return_value=expected), patch.object(
        sys, "argv", ["policy-v3"]
    ):
        policy.main()
    assert "unresolved 100->100" in capsys.readouterr().out
    with patch.object(policy, "build_policy", return_value=expected), patch.object(
        sys, "argv", ["policy-v3", "--print-policy"]
    ):
        policy.main()
    parsed: JsonValue = json.loads(capsys.readouterr().out)
    assert parsed == expected


def test_default_module_entrypoint_uses_v3_and_leaves_both_policies_untouched() -> None:
    """参数无；返回无；真实默认命令未用 v3、输出旧计数或改动冻结产物时抛断言。"""
    paths = (_ROOT / v2._POLICY, _ROOT / policy._POLICY)
    before = tuple(path.read_bytes() for path in paths)
    result = subprocess.run([sys.executable, "-m", "utils.check_q60_creation_policy_v3"], cwd=_ROOT,
                            capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Q60_CREATION_POLICY_V3: unresolved 100->100;")
    assert "injected 7 original-byte steps" in result.stdout
    assert "all runtime not_run" in result.stdout and "not installable" in result.stdout
    assert policy._POLICY.endswith("creation-policy-v3.json")
    assert tuple(path.read_bytes() for path in paths) == before
