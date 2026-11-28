"""Q60 v4 原字节、pin 归并、严格漂移与冻结前层的离线回归。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_creation_policy_v3 as v3
from utils import check_q60_creation_policy_v4 as policy
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回禁止网络时从真实来源复算的策略；访问网络或来源漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ):
        return policy.build_policy(_ROOT, _ROOT.parent)


def test_assets_selectors_and_hashes(expected: dict[str, JsonValue]) -> None:
    """参数为独立期望；返回无；二十条切片边界、摘要或整资产失配抛断言。"""
    steps = {order.text_value(s["id"]): s for s in order.rows(expected, "steps")}
    for index, (identity, start, end, digest) in enumerate(policy._SLICES):
        path, size, asset_sha = policy._PINS[0 if index < 5 else 1]
        raw = (_ROOT / path).read_bytes()
        assert len(raw) == size and sha256(raw).hexdigest() == asset_sha
        assert 0 <= start < end <= size
        assert raw[start:end].endswith(b";") and raw[end:end + 1] == b"\n"
        assert sha256(raw[start:end]).hexdigest() == digest
        reference = v3._record(steps[identity]["source_reference"])
        assert reference == v3._source(path, size, asset_sha, [start, end], digest)
        assert steps[identity]["runtime_execution_authorized"] is False
        assert steps[identity]["validation_status"] == "not_run"


def test_pins_and_byte_order_merge(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；同源重复 pin、非重叠或旧 pin 漂移抛断言。"""
    old = baseline._pinned_document(_ROOT, v3._POLICY, policy._PREVIOUS_SHA)
    pins = order.rows(expected, "source_pins")
    assert len(pins) == 256
    assert len({p["path"] for p in pins if isinstance(p["path"], str)}) == len(pins)
    assert all(pin in pins for pin in order.rows(old, "source_pins"))
    byte_order = v3._record(expected["source_byte_order"])
    assert len(byte_order) == 140
    for path, size, digest in policy._PINS:
        assert pins.count({"path": path, "bytes": size, "sha256": digest}) == 1
        assert byte_order[path] == v3._byte_order(order.rows(expected, "steps"), path)
    assert len(baseline._strings(v3._record(byte_order[policy._SEAL])["ordered_steps"])) == 15
    pin: dict[str, JsonValue] = {"path": policy._SEAL, "bytes": 1, "sha256": "x"}
    assert policy._merge_pins([pin], [pin]) == [pin]
    with pytest.raises(ValueError, match="PIN_CONFLICT"):
        policy._merge_pins([pin], [{**pin, "bytes": 2}])


def test_insertion_edges_and_trigger_preservation(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；锚点、生产者、链或既有触发器变更抛断言。"""
    steps = order.rows(expected, "steps")
    ids = [order.text_value(s["id"]) for s in steps]
    first = ids.index("a153:s0001")
    assert ids[first - 1] == "a110:s0009"
    assert ids[first:first + 20] == [s[0] for s in policy._SLICES]
    assert ids[first + 20] == policy._ANCHOR
    by_id = dict(zip(ids, steps, strict=True))
    assert set(policy._TABLE_PARENTS) <= set(baseline._strings(by_id["a153:s0006"]["requires"]))
    for identity in ("a153:s0019", "a153:s0020"):
        assert "a015:p0011" in baseline._strings(by_id[identity]["requires"])
        assert "a153:s0018" in baseline._strings(by_id[identity]["requires"])
    assert "a153:s0018" in baseline._strings(by_id[policy._ANCHOR]["requires"])
    old = baseline._pinned_document(_ROOT, v3._POLICY, policy._PREVIOUS_SHA)
    for step in order.rows(old, "steps"):
        if order.text_value(step["id"]).startswith("a013:"):
            assert by_id[order.text_value(step["id"])] == step
    assert len(steps) == 6916
    assert policy._prove_order(steps) > 13776
    for field in ("installable", "live_acl_verified", "database_access", "sql_executed"):
        assert expected[field] is False


def test_canonical_disk_and_previous_pin(expected: dict[str, JsonValue], tmp_path: Path) -> None:
    """参数为期望与临时根；返回无；前层漂移或候选不规范而未拒绝抛断言。"""
    policy.validate_policy((_ROOT / policy._POLICY).read_bytes(), expected)
    assert sha256((_ROOT / v3._POLICY).read_bytes()).hexdigest() == policy._PREVIOUS_SHA
    destination = tmp_path / v3._POLICY
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / v3._POLICY).read_bytes() + b" ")
    with pytest.raises(ValueError, match="PIN_DRIFT"):
        policy.build_policy(tmp_path, tmp_path.parent)
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        policy.validate_policy(b'{"x":1,"x":2}', expected)
    with pytest.raises(ValueError, match="V4_DRIFT"):
        policy.validate_policy(order.render_order(expected).encode() + b" ", expected)
    with pytest.raises(ValueError, match="V4_DRIFT"):
        policy.validate_policy((_ROOT / v3._POLICY).read_bytes(), expected)


@pytest.mark.parametrize("field", ("requires", "source_reference", "status", "id"))
def test_step_mutations_rejected(expected: dict[str, JsonValue], field: str) -> None:
    """参数为期望和变异字段；返回无；任一字段漂移被接受抛断言。"""
    changed = deepcopy(expected)
    step = next(s for s in order.rows(changed, "steps") if s["id"] == "a153:s0006")
    step[field] = None
    with pytest.raises(ValueError, match="V4_DRIFT"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


@pytest.mark.parametrize("start,end,digest", ((-1, 532, "x"), (208, 999999, "x"), (208, 532, "x")))
def test_slice_failures(start: int, end: int, digest: str) -> None:
    """参数为破坏的范围与摘要；返回无；越界或切片漂移未拒绝抛断言。"""
    with pytest.raises(ValueError, match="SELECTOR_DRIFT|SLICE_DRIFT"):
        v3._verified_slice(_ROOT, policy._SOURCE, policy._PINS[0][2], start, end, digest)


def test_asset_failure(tmp_path: Path) -> None:
    """参数为临时根；返回无；整资产被改写后未拒绝抛断言。"""
    destination = tmp_path / policy._SOURCE
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / policy._SOURCE).read_bytes() + b" ")
    with pytest.raises(ValueError, match="ASSET_DRIFT"):
        policy._additions(tmp_path)


def test_cli(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为期望与输出捕获；返回无；只读 CLI 验真或规范输出失败抛断言。"""
    with patch.object(policy, "build_policy", return_value=expected), patch.object(sys, "argv", ["v4"]):
        policy.main()
    assert "6916 steps" in capsys.readouterr().out
    with patch.object(policy, "build_policy", return_value=expected), patch.object(sys, "argv", ["v4", "--print-policy"]):
        policy.main()
    assert capsys.readouterr().out == order.render_order(expected)


def test_b_edges_movement_and_unchanged_fields(expected: dict[str, JsonValue]) -> None:
    """参数为 v4；返回无；B 改边、位移、稳定性或其它既有字段漂移抛断言。"""
    old = baseline._pinned_document(_ROOT, v3._POLICY, policy._PREVIOUS_SHA)
    original = order.rows(old, "steps")
    working = deepcopy(original)
    evidence = policy._schema_edges(_ROOT, working)
    assert len(evidence) == 65
    consumers = {order.text_value(e["consumer"]) for e in evidence}
    assert {"a028:s0002", "a029:s0001", "a029:s0004", "a029:s0005"} <= consumers
    assert "a017:s0001" not in consumers
    reordered = policy._stable_topology(working)
    ids = [order.text_value(s["id"]) for s in reordered]
    assert len(reordered) == 6896
    assert sum(before["id"] != after["id"] for before, after in zip(original, reordered, strict=True)) == 2949
    assert ids[6136:6140] == ["a017:s0001", "a017:s0002", "a028:s0002", "a029:s0001"]
    policy._prove_order(reordered)
    by_id = {order.text_value(s["id"]): s for s in order.rows(expected, "steps")}
    changed = {order.text_value(s["id"]) for s in original if by_id[order.text_value(s["id"]) ] != s}
    assert changed == consumers | {policy._ANCHOR}
    for step in original:
        identity = order.text_value(step["id"])
        current = deepcopy(by_id[identity])
        assert set(baseline._strings(step["requires"])) <= set(baseline._strings(current["requires"]))
        current["requires"] = step["requires"]
        assert current == step
    assert baseline._counts(reordered, "static_unresolved") == old["after"]
    assert by_id["a017:s0001"]["requires"] == ["a000:s1901", v3._EXTERNAL]
    metadata = v3._record(v3._record(expected["v4_injection"])["schema_reordering"])
    assert metadata["changed_step_definitions"] == 65
    assert metadata["moved_v3_positions"] == 2949
    assert metadata["new_requires_edges"] == evidence


@pytest.mark.parametrize("fault", ("duplicate", "unknown", "cycle", "late"))
def test_graph_faults(fault: str) -> None:
    """参数为图故障类型；返回无；重复、缺失、环或后向依赖未拒绝抛断言。"""
    first: dict[str, JsonValue] = {"id": "first", "requires": [], "requires_real_0010_I": True}
    second: dict[str, JsonValue] = {"id": "second", "requires": ["first"], "requires_real_0010_I": True}
    steps = [first, second]
    if fault == "duplicate":
        steps.append(first)
    elif fault == "unknown":
        second["requires"] = ["missing"]
    elif fault == "cycle":
        first["requires"] = ["second"]
    else:
        steps.reverse()
    with pytest.raises(ValueError, match="Q60_ORDER_"):
        policy._prove_order(steps)
    if fault != "late":
        with pytest.raises(ValueError, match="Q60_ORDER_"):
            policy._stable_topology(steps)


@pytest.mark.parametrize("field", ("source_pins", "source_byte_order", "v4_injection", "steps"))
def test_global_mutations_rejected(expected: dict[str, JsonValue], field: str) -> None:
    """参数为期望和顶层字段；返回无；pin、排序或裁定证据漂移被接受抛断言。"""
    changed = deepcopy(expected)
    changed[field] = []
    with pytest.raises(ValueError, match="V4_DRIFT"):
        policy.validate_policy(order.render_order(changed).encode(), expected)
