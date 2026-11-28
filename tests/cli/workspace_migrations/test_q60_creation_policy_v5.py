"""Q60 v5 前层固定、规范字节与派生漂移的离线回归。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_creation_policy_v3 as v3
from utils import q60_creation_policy_baseline as baseline
from utils import check_q60_creation_policy_v4 as v4
from utils import check_q60_creation_policy_v5 as policy
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def expected() -> dict[str, JsonValue]:
    """参数无；返回禁用网络后独立复算的策略；网络访问或来源漂移抛异常。"""
    with patch("socket.socket", side_effect=AssertionError("禁止网络")), patch(
        "socket.create_connection", side_effect=AssertionError("禁止网络")
    ):
        return policy.build_policy(_ROOT, _ROOT.parent)


def test_canonical_and_drift(expected: dict[str, JsonValue], tmp_path: Path) -> None:
    """参数为独立期望与临时根；返回无；规范字节、重复键或前层漂移未拒绝抛断言。"""
    policy.validate_policy((_ROOT / policy._POLICY).read_bytes(), expected)
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        policy.validate_policy(b'{"x":1,"x":2}', expected)
    with pytest.raises(ValueError, match="V5_DRIFT"):
        policy.validate_policy(order.render_order(expected).encode() + b" ", expected)
    with pytest.raises(ValueError, match="V5_DRIFT"):
        policy.validate_policy((_ROOT / v4._POLICY).read_bytes(), expected)
    destination = tmp_path / v4._POLICY
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / v4._POLICY).read_bytes() + b" ")
    with pytest.raises(ValueError, match="PIN_DRIFT"):
        policy.build_policy(tmp_path, tmp_path.parent)


@pytest.mark.parametrize("field", ("source_pins", "source_byte_order", "steps", "previous_policy", "v5_injection", "order_proof"))
def test_global_drift(expected: dict[str, JsonValue], field: str) -> None:
    """参数为期望与变异字段；返回无；任一全局字段漂移被接受抛断言。"""
    changed = deepcopy(expected)
    changed[field] = []
    with pytest.raises(ValueError, match="V5_DRIFT"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


def test_original_bytes_and_runtime_boundary(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；原件摘要、逐句边界、来源契约或运行许可漂移抛断言。"""
    raw = (_ROOT / policy._SOURCE).read_bytes()
    assert len(raw) == 12842
    assert sha256(raw).hexdigest() == "51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4"
    assert sha256(raw[85:2582]).hexdigest() == "aec221f01483046d0298143b86e262c85185bdaf6cfa2f05cf63168b6807f9a4"
    by_id = {order.text_value(step["id"]): step for step in order.rows(expected, "steps")}
    for index, (start, end, digest) in enumerate(policy._SLICES):
        step = by_id[f"a154:s{index + 1:04d}"]
        assert raw[start:end].endswith(b";") and raw[end:end + 1] == b"\n"
        assert sha256(raw[start:end]).hexdigest() == digest
        assert step["source_reference"] == v3._source(policy._SOURCE, len(raw), sha256(raw).hexdigest(), [start, end], digest)
        assert step["runtime_execution_authorized"] is False
        assert step["validation_status"] == "not_run"
        assert set(v3._record(step["runtime_evidence"]).values()) == {"需实测"}
        assert v3._record(step["asset_order_resolution"])["requires_ref"] == f"v5_injection#/steps/{step['id']}/requires"
    for field in ("installable", "live_acl_verified", "database_access", "sql_executed"):
        assert expected[field] is False


def test_edges_positions_and_v4_preservation(expected: dict[str, JsonValue]) -> None:
    """参数为 v5；返回无；新增边、唯一旧改步、稳定顺序或历史字段漂移抛断言。"""
    old = baseline._pinned_document(_ROOT, v4._POLICY, policy._PREVIOUS_SHA)
    original = order.rows(old, "steps")
    steps = order.rows(expected, "steps")
    by_id = {order.text_value(step["id"]): step for step in steps}
    ids = [order.text_value(step["id"]) for step in steps]
    new_ids = [f"a154:s{index:04d}" for index in range(1, 11)]
    assert len(steps) == len(original) + 10 == 6926
    assert by_id[new_ids[0]]["requires"] == [
        "external:original-0010-real-I-and-M3-0009", "a017:s0002", "a015:p0050", "a015:p0023",
        "a015:p0454", "a015:p0079", "a015:p1883", "a017:s0017",
    ]
    for previous, current in zip(new_ids, new_ids[1:]):
        assert by_id[current]["requires"] == [previous]
    old_edges = {(order.text_value(step["id"]), parent) for step in original
                 for parent in baseline._strings(step["requires"])}
    new_edges = {(order.text_value(step["id"]), parent) for step in steps
                 for parent in baseline._strings(step["requires"])}
    assert old_edges <= new_edges
    assert len(new_edges - old_edges) == 18
    evidence = order.rows(v3._record(expected["v5_injection"]), "new_requires_edges")
    assert {(order.text_value(edge["consumer"]), order.text_value(edge["adds"])) for edge in evidence} == new_edges - old_edges
    changed = set[str]()
    for step in original:
        identity = order.text_value(step["id"])
        current = deepcopy(by_id[identity])
        if current != step:
            changed.add(identity)
            assert current["requires"] == [*baseline._strings(step["requires"]), new_ids[-1]]
            current["requires"] = step["requires"]
        assert current == step
    assert changed == {"a029:s0001"}
    assert [ids.index(identity) + 1 for identity in new_ids] == list(range(6487, 6497))
    assert ids.index("a029:s0001") + 1 == 6497
    assert ids.index("a017:s0017") < ids.index(new_ids[0])
    candidates = v3._inject(deepcopy(original), [("before", policy._ANCHOR, by_id[identity]) for identity in new_ids])
    next(step for step in candidates if step["id"] == policy._ANCHOR)["requires"] = by_id[policy._ANCHOR]["requires"]
    assert v4._stable_topology(candidates) == steps
    assert v4._stable_topology(steps) == steps
    assert v4._prove_order(steps) == order._number(v3._record(expected["order_proof"])["internal_edges"])
    metadata = v3._record(expected["v5_injection"])
    assert metadata["moved_v4_positions"] == 757
    assert metadata["changed_v4_sequence_ranks"] == 334
    assert metadata["asset_prefix"] == "a154"
    updated = {"format", "scope", "previous_policy", "before", "after", "steps", "order_proof",
               "source_pins", "source_byte_order", "v3_injection"}
    for key in old.keys() - updated:
        assert expected[key] == old[key]
    history = deepcopy(v3._record(expected["v3_injection"]))
    history["excluded"] = v3._record(old["v3_injection"])["excluded"]
    assert history == old["v3_injection"]


def test_pin_and_byte_order_increment(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；pin 增量、路径增量或任一同源字节序证明失配抛断言。"""
    old = baseline._pinned_document(_ROOT, v4._POLICY, policy._PREVIOUS_SHA)
    pins = order.rows(expected, "source_pins")
    old_pins = order.rows(old, "source_pins")
    assert len(pins) == len(old_pins) + 1 == 257
    assert pins == [*old_pins, {"path": policy._SOURCE, "bytes": 12842, "sha256": policy._ASSET_SHA}]
    assert len({order.text_value(pin["path"]) for pin in pins}) == len(pins)
    byte_order = v3._record(expected["source_byte_order"])
    assert len(byte_order) == len(v3._record(old["source_byte_order"])) + 1 == 141
    assert byte_order.keys() - v3._record(old["source_byte_order"]).keys() == {policy._SOURCE}
    for path, proof in byte_order.items():
        assert proof == v3._byte_order(order.rows(expected, "steps"), path)
    assert v3._record(byte_order[policy._SOURCE])["ordered_steps"] == [f"a154:s{index:04d}" for index in range(1, 11)]


@pytest.mark.parametrize("field", ("requires", "id", "source_reference", "runtime_evidence"))
@pytest.mark.parametrize("identity", ("a154:s0001", "a029:s0001", "a017:s0017"))
def test_step_drift(expected: dict[str, JsonValue], field: str, identity: str) -> None:
    """参数为期望、字段和步骤 ID；返回无；新旧步骤任一字段漂移被接受抛断言。"""
    changed = deepcopy(expected)
    next(step for step in order.rows(changed, "steps") if step["id"] == identity)[field] = None
    with pytest.raises(ValueError, match="V5_DRIFT"):
        policy.validate_policy(order.render_order(changed).encode(), expected)


def test_prefix_collision_and_source_drift(tmp_path: Path) -> None:
    """参数为临时根；返回无；碰撞未避让或来源漂移未拒绝抛断言。"""
    assert policy._asset_prefix([]) == "a154"
    assert policy._asset_prefix([{"id": "a154:s9999"}, {"id": "a155:p0001"}]) == "a156"
    destination = tmp_path / policy._SOURCE
    destination.parent.mkdir(parents=True)
    destination.write_bytes((_ROOT / policy._SOURCE).read_bytes() + b" ")
    with pytest.raises(ValueError, match="ASSET_DRIFT"):
        policy._additions(tmp_path, "a154")
    for start, end, digest in ((-1, 1152, "x"), (85, 99999, "x"), (85, 1152, "x")):
        with pytest.raises(ValueError, match="SELECTOR_DRIFT|SLICE_DRIFT"):
            v3._verified_slice(_ROOT, policy._SOURCE, policy._ASSET_SHA, start, end, digest)


def test_cycle_and_unknown_dependency_rejected(expected: dict[str, JsonValue]) -> None:
    """参数为策略；返回无；新链成环或依赖未知节点未拒绝抛断言。"""
    for parent in ("a029:s0001", "missing"):
        steps = deepcopy(order.rows(expected, "steps"))
        next(step for step in steps if step["id"] == "a154:s0001")["requires"] = [parent]
        with pytest.raises(ValueError, match="Q60_ORDER_"):
            v4._stable_topology(steps)


def test_cli(expected: dict[str, JsonValue], capsys: pytest.CaptureFixture[str]) -> None:
    """参数为期望与输出捕获；返回无；只读验真与规范输出不一致抛断言。"""
    with patch.object(policy, "build_policy", return_value=expected), patch.object(sys, "argv", ["v5"]):
        policy.main()
    assert "6926 steps" in capsys.readouterr().out
    with patch.object(policy, "build_policy", return_value=expected), patch.object(sys, "argv", ["v5", "--print-policy"]):
        policy.main()
    assert capsys.readouterr().out == order.render_order(expected)
