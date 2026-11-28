"""Q60 R3 的 O15 表块派生策略；仅离线复算，不签发安装许可。"""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_creation_policy_v3 as v3
from utils import check_q60_creation_policy_v4 as v4
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline

_ROOT = Path(__file__).resolve().parents[1]
_PREVIOUS_SHA = "bfb97b2c46dbf8e1c46a1465e74426fa8343f3cd97bb90f13e0855cff2625f63"
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v5.json"
_SOURCE = "docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql"
_ASSET_BYTES = 12842
_ASSET_SHA = "51fbcf06d288e537beef2768f1d066c6315f6fe7cbf2eef18e78723a78b570c4"
_ANCHOR = "a029:s0001"
_FIRST_ASSET_NUMBER = 154
_PARENTS = (
    v3._EXTERNAL, "a017:s0002", "a015:p0050", "a015:p0023",
    "a015:p0454", "a015:p0079", "a015:p1883", "a017:s0017",
)
# 边界与摘要固定于 R3 原文，不从候选策略中反推。
_SLICES = (
    (85, 1152, "3a47be4719f3df53824c54d9ee49574ad00ce26e20c6cb4e12639310a4a9e25e"),
    (1153, 1247, "25a80732187f74a217a3218022b7f73144fb4be9e06130216528bebe63fcf857"),
    (1248, 1341, "c153c9614ae49198646c89d8a4d3032a3539a362a92241a8c4b72f1ed4c79a27"),
    (1342, 1616, "38aff7d2a20cfbb8a873524c6ed356b66b647dca6ca08d89a645c0771ef6da1c"),
    (1617, 1796, "c184261bfa7a5bc8761640c0dbce5e622fd6ce39aec18ad2da5148dc61eac4b7"),
    (1797, 1908, "454dd7e07e366be308884933d1db6f3179a51c3055612fa6ccaaff73ef118bc5"),
    (1909, 2118, "60dd635e3f1a8f3ae6c0bd355f1deb85f35470b4a305c34a4314328b473bffcc"),
    (2119, 2328, "1a2f92645c0d989be8c3be6947a6f04d27f6a93de3fd68b0328649e7a490ab56"),
    (2329, 2454, "14483521b4809d7008e983af39ad5872b73b81f18f10657e55a89012ce520deb"),
    (2455, 2582, "a216ce70c94115b3b8b241d95e1a72eb9f26ec58a6ee8f9ad09cc952aabf4c6f"),
)


def _asset_prefix(steps: list[dict[str, JsonValue]]) -> str:
    """参数为既有步骤；返回从 a154 起首个未占用前缀；步骤 ID 非文本时抛 ValueError。"""
    occupied = {order.text_value(step["id"]).partition(":")[0] for step in steps}
    number = _FIRST_ASSET_NUMBER
    while f"a{number:03d}" in occupied:
        number += 1
    return f"a{number:03d}"


def _additions(root: Path, prefix: str) -> list[dict[str, JsonValue]]:
    """参数为仓库根与空闲前缀；返回十条逐句原文步；资产或切片失配抛 ValueError，读取失败抛 OSError。"""
    result: list[dict[str, JsonValue]] = []
    for index, (start, end, digest) in enumerate(_SLICES):
        identity = f"{prefix}:s{index + 1:04d}"
        raw = v3._verified_slice(root, _SOURCE, _ASSET_SHA, start, end, digest)
        if (root / _SOURCE).stat().st_size != _ASSET_BYTES:
            raise ValueError("Q60_CREATION_V5_ASSET_SIZE")
        description = order.describe(order.Unit(identity, _SOURCE, start, end, raw, "candidate"))
        requires: list[str] = list(_PARENTS) if not result else [order.text_value(result[-1]["id"])]
        step = v3._step(identity, description.key, description.kind,
                        v3._source(_SOURCE, _ASSET_BYTES, _ASSET_SHA, [start, end], digest),
                        requires, description.creates or description.kind == "unresolved")
        step["origin"] = "v5_injected_original_bytes"
        v3._record(step["asset_order_resolution"])["requires_ref"] = f"v5_injection#/steps/{identity}/requires"
        for basis in order.rows(step, "static_basis"):
            basis["evidence"] = f"v5_injection#/steps/{identity}"
        step["runtime_evidence"] = {
            "owner": "需实测", "raw_acl": "需实测", "effective_acl": "需实测",
            "oid": "需实测", "catalog_rows": "需实测",
        }
        result.append(step)
    return result


def build_policy(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为仓库与归档根；返回固定 v4 上的 v5；前层漂移抛 ValueError，读取失败抛 OSError。"""
    original = baseline._pinned_document(root, v4._POLICY, _PREVIOUS_SHA)
    v4.validate_policy((root / v4._POLICY).read_bytes(), v4.build_policy(root, archive_root))
    result = deepcopy(original)
    old_steps = order.rows(original, "steps")
    prefix = _asset_prefix(old_steps)
    additions = _additions(root, prefix)
    # 候选优先级锚定旧消费者之前；实际位置由完整前驱图决定。
    candidates = v3._inject(order.rows(result, "steps"), [("before", _ANCHOR, step) for step in additions])
    consumer = next(step for step in candidates if step["id"] == _ANCHOR)
    consumer["requires"] = v3._values([*baseline._strings(consumer["requires"]),
                                      order.text_value(additions[-1]["id"])])
    steps = v4._stable_topology(candidates)
    edges = v4._prove_order(steps)
    byte_order = v3._record(result["source_byte_order"])
    if _SOURCE in byte_order or any(pin["path"] == _SOURCE for pin in order.rows(result, "source_pins")):
        raise ValueError("Q60_CREATION_V5_SOURCE_ALREADY_PRESENT")
    for path in (*byte_order, _SOURCE):
        byte_order[path] = v3._byte_order(steps, path)
    result["source_pins"] = [*order.rows(result, "source_pins"),
                             {"path": _SOURCE, "bytes": _ASSET_BYTES, "sha256": _ASSET_SHA}]
    positions = {order.text_value(step["id"]): index + 1 for index, step in enumerate(steps)}
    old_ids = {order.text_value(step["id"]) for step in old_steps}
    old_sequence = [order.text_value(step["id"]) for step in steps if order.text_value(step["id"]) in old_ids]
    new_edges: list[dict[str, JsonValue]] = [
        {"consumer": step["id"], "adds": parent}
        for step in additions for parent in baseline._strings(step["requires"])
    ]
    new_edges.append({"consumer": _ANCHOR, "adds": additions[-1]["id"]})
    injection: dict[str, JsonValue] = {
        "specification": "docs/plans/q60-original-bytes-install-20261126/ruling-o15-table-assembly.md",
        "asset_prefix": prefix, "injected_step_ids": [step["id"] for step in additions],
        "new_source_pins": [_SOURCE], "new_requires_edges": [entry for entry in new_edges],
        "changed_old_step_definitions": 1,
        "priority": "v4_list_with_T1_to_T10_before_a029:s0001",
        "positions_one_based": {identity: positions[identity] for identity in
                                [*(order.text_value(step["id"]) for step in additions), _ANCHOR]},
        "moved_v4_positions": sum(positions[order.text_value(step["id"])] != index + 1
                                  for index, step in enumerate(old_steps)),
        "changed_v4_sequence_ranks": sum(step["id"] != identity
                                         for step, identity in zip(old_steps, old_sequence, strict=True)),
        "remaining_scope": "delegate writer 及完整业务/权限链未闭合；owner/ACL/OID/目录行需实测",
    }
    updates: dict[str, JsonValue] = {
        "format": "DAYU_Q60_CREATION_POLICY_V5",
        "scope": "R3 O15 table assembly only; delegate writer excluded; not installable",
        "previous_policy": {"path": v4._POLICY, "sha256": _PREVIOUS_SHA, "baseline": "steps"},
        "before": deepcopy(original["after"]),
        "after": baseline._counts(steps, "static_unresolved"),
        "steps": [step for step in steps],
        "order_proof": {
            "validator": "utils.check_q60_install_order.validate_order",
            "basis": "pinned_requires_graph_and_actual_topological_sequence",
            "internal_edges": edges, "source_byte_order_used": False,
            "runtime_validation_status": v3._NOT_RUN,
        },
        "v5_injection": injection,
    }
    result.update(updates)
    # 派生排除项只收窄当前范围；历史 v4_injection 保留冻结时的原始陈述。
    v3._record(result["v3_injection"])["excluded"] = [{
        "object": "dayu_shadow_execution.delegate_settlement_continuation_v1",
        "asset": _SOURCE, "signal": "ddl_not_in_scope",
        "reason": "仅纳入表块；delegate writer 及完整权限/业务链未闭合",
    }]
    return result


def validate_policy(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """参数为候选字节与独立期望；返回无；重复键、非规范字节或任意字段漂移抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or document != expected or order.render_order(document).encode() != raw:
        raise ValueError("Q60_CREATION_POLICY_V5_DRIFT")


def main() -> None:
    """参数来自 CLI 的根、归档、候选路径与打印标志；返回无；读取失败或漂移抛 OSError/ValueError。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--archive-root", type=Path, default=_ROOT.parent)
    parser.add_argument("--policy", type=Path, default=_ROOT / _POLICY)
    parser.add_argument("--print-policy", action="store_true")
    arguments = parser.parse_args()
    expected = build_policy(arguments.root, arguments.archive_root)
    if arguments.print_policy:
        print(order.render_order(expected), end="")
    else:
        validate_policy(arguments.policy.read_bytes(), expected)
        print(f"Q60_CREATION_POLICY_V5: {len(order.rows(expected, 'steps'))} steps; all runtime not_run; not installable")


if __name__ == "__main__":
    main()
