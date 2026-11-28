"""Q60 四份裁定的 v4 原字节派生层；只做静态生成与验真，不签发安装许可。

A 保留 O08 schema 和完整表保护链，C 复用 quant 表创建者装配两条授权。
D 不产生变更：a013 与 receipt 触发器的表和名称不同，全部保留，不做去重。
B 的稳定排序只补保守 schema 完成约束，不宣称业务依赖或实库验收完成。
"""

import argparse
from copy import deepcopy
import heapq
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_creation_policy_v3 as v3
from utils import check_q60_install_order as order
from utils import q60_creation_policy_baseline as baseline

_ROOT = Path(__file__).resolve().parents[1]
_PREVIOUS_SHA = "9a891a34fdd36bd5034ace9653c40e379bf67628a0cc640141c31942a08de249"
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v4.json"
_ORIGIN = "v4_injected_original_bytes"
_SOURCE = "docs/plans/shadow-execution-owner-20261114/staged-o08-policy-source.sql"
_SEAL = "docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql"
_PINS = (
    (_SOURCE, 38484, "110ef7b04d7ed22bdd9fea12fca559a6e7c90e6e3f1d867ce54e59cdf3f83465"),
    (_SEAL, 11320, "0997a01f2be5e1cb6468c3b38f7b6468ecb923cd903a02beeb65dcea9a2dfb60"),
)
_ANCHOR = "a110:s0010"
_SCHEMA = "a017:s0001"
_SCHEMA_READY = "a017:s0002"
_NAMESPACE = b"dayu_shadow_execution"
_SCHEMA_SLICE_COUNT = 5
_EXPECTED_B_EDGES = 65
_EXPECTED_B_MOVED = 2949
_TABLE_CREATE = "a153:s0006"
_REVIEWER_ROLE = "a153:s0002"
_PROTECTION_COMPLETE = "a153:s0018"
_QUANT_GRANTS = ("a153:s0019", "a153:s0020")
_SCHEMA_ACL = ("a153:s0004", "a153:s0005")
_TABLE_PARENTS = ("a015:p0011", "a015:p0185", "a015:p0004", "a015:p0105")
# 切片摘要与范围固定于裁定原件，绝不从候选 JSON 或待验切片自签。
_SLICES = (
    ("a153:s0001", 208, 532, "d1e4c0e3191219a95bcf3fa4754abd2456bd33414a9ea20a1b6af3616bbcdc29"),
    ("a153:s0002", 534, 658, "a2ddf37b9608c67a3f14c2e767f9ee75eb67068f5b97eda1b70b4f9316d977aa"),
    ("a153:s0003", 659, 696, "4ebaef2b0efe8bca29969c0d3e71e3ae776c13bbc0c0004c3362414b29113c60"),
    ("a153:s0004", 697, 821, "b831152a2bbb9e0e4d5a2c852c3baf39735c3b07e40fefdd560000bb0b908b9c"),
    ("a153:s0005", 822, 931, "5e2f7d50265f1314193f56497dd07208daa3f2ec504464895d85205af097ac00"),
    ("a153:s0006", 92, 1185, "8a78a0ec36459f2b94c8411dc801d570bf2c17289f4971c80944a1f7ce7a1dab"),
    ("a153:s0007", 1186, 1264, "3ec4f730370a38c72a26ddfaf5f819b59bc66cf154b4b619fa95efdb3e41f384"),
    ("a153:s0008", 1265, 1342, "c62196c6fabd6b2fe54cd799cbd556b725c0b4f7ea93b6c658b113efa686ff2b"),
    ("a153:s0009", 1343, 1616, "167d34777bf7772832964a6cc0d0c30d3da8c4875cc47b26e077dc459eb126dd"),
    ("a153:s0010", 1617, 1755, "e4e742d233fe15c8152a463d993763415690e34029fef6bdb2ece5a2c8c94445"),
    ("a153:s0011", 1756, 1851, "cb1843667d5dd10ca49ab08a6cdc6cdc8700a2dec0ea456163636508b2b626a0"),
    ("a153:s0012", 1853, 2090, "526ef5e1e722c7e3309f7749cc14e2f8f0ec3b82c022544d830b5b311abb0654"),
    ("a153:s0013", 2091, 2190, "0ab29921841d106e5d187b5913572636cc4c457c92caefae6798341e3f626d38"),
    ("a153:s0014", 2191, 2344, "fa74a02f7c97b32e7015b9a92f526c4b04c724369204abf7cc08b88569de264b"),
    ("a153:s0015", 2345, 2536, "090f2dcef298fa428b7d9ca83b091577b94bb2ebc78c4c01342cec0cb7ed7e28"),
    ("a153:s0016", 2537, 2728, "f7c86dcefdc4b14cecfc312a5b96f00bcebf777ba56047c7912228ba228f3d24"),
    ("a153:s0017", 2729, 2832, "ce24aea6dab0ed47f583cc3f034892b7a763cab160a7db6a9914f8ac42f5fda3"),
    ("a153:s0018", 2833, 2938, "f905370b5b07c19bd2c3fdae9d92e9115466055a274b287b977293a53d2592fc"),
    ("a153:s0019", 11111, 11203, "f291db1515c64ebf3766b9d06b7a5fd29756d19bfe394839f36761127e9b2c20"),
    ("a153:s0020", 11204, 11319, "0d4565aad5e57223f9783c6ac05096a6dde582c0703624e526d27488f3a0c85f"),
)


def _additions(root: Path) -> list[dict[str, JsonValue]]:
    """参数为仓库根；返回二十条固定原文步；资产、范围、摘要失配抛 ValueError/OSError。"""
    result: list[dict[str, JsonValue]] = []
    for index, (identity, start, end, digest) in enumerate(_SLICES):
        path, size, asset_sha = _PINS[0 if index < _SCHEMA_SLICE_COUNT else 1]
        raw = v3._verified_slice(root, path, asset_sha, start, end, digest)
        if (root / path).stat().st_size != size:
            raise ValueError(f"Q60_CREATION_V4_ASSET_SIZE:{path}")
        description = order.describe(order.Unit(identity, path, start, end, raw, "candidate"))
        requires = [v3._EXTERNAL]
        if result:
            requires.append(order.text_value(result[-1]["id"]))
        if index == 0:
            requires.append("a110:s0009")
        if identity == _TABLE_CREATE:
            requires.extend(_TABLE_PARENTS)
        if identity in _QUANT_GRANTS:
            requires.extend(("a015:p0011", _PROTECTION_COMPLETE))
        # reviewer 是本链显式创建角色；其它 ACL 角色由原 0010 真实外部前沿供给。
        if identity in _SCHEMA_ACL:
            requires.append(_REVIEWER_ROLE)
        source = v3._source(path, size, asset_sha, [start, end], digest)
        pending = description.creates or description.kind == "unresolved"
        step = v3._step(identity, description.key, description.kind, source,
                        sorted(set(requires)), pending)
        step["origin"] = _ORIGIN
        # 模板只复用字段契约；本层证据引用必须指向本层，不能冒称 v3 已签发。
        v3._record(step["asset_order_resolution"])["requires_ref"] = f"v4_injection#/steps/{identity}/requires"
        for basis in order.rows(step, "static_basis"):
            basis["evidence"] = f"v4_injection#/steps/{identity}"
        step["runtime_evidence"] = {
            "owner": "需实测", "raw_acl": "需实测", "effective_acl": "需实测",
            "oid": "需实测", "catalog_rows": "需实测",
        }
        result.append(step)
    return result


def _merge_pins(pins: list[dict[str, JsonValue]],
                additions: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
    """参数为既有与新增 pin；返回按路径合并排序的 pin；同路径内容冲突抛 ValueError。"""
    merged: dict[str, dict[str, JsonValue]] = {}
    for pin in [*pins, *additions]:
        path = order.text_value(pin["path"])
        if path in merged and merged[path] != pin:
            raise ValueError(f"Q60_CREATION_V4_PIN_CONFLICT:{path}")
        merged[path] = pin
    return [merged[path] for path in sorted(merged)]


def _prove_order(steps: list[dict[str, JsonValue]]) -> int:
    """参数为实际步序；返回内部边数；借原顺序校验器拒绝缺边、环或后向依赖。"""
    projection: dict[str, JsonValue] = {"steps": [step for step in steps], "objects": []}
    order.validate_order(order.render_order(projection).encode(), projection)
    return v3._prove_order(steps)


def _stable_topology(steps: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
    """参数为补边后的原步序；返回以原位置为优先级的拓扑序；重复、未知前驱或环抛 ValueError。"""
    # 既有校验器先检查图全集、重复边与环；本层只改变就绪节点的优先级。
    order._depends_graph(steps)
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    outgoing: dict[str, list[str]] = {identity: [] for identity in positions}
    degrees: dict[str, int] = {}
    for step in steps:
        identity = order.text_value(step["id"])
        dependencies = baseline._strings(step["requires"])
        degrees[identity] = len(dependencies)
        for dependency in dependencies:
            outgoing[dependency].append(identity)
    ready = [positions[identity] for identity, degree in degrees.items() if degree == 0]
    heapq.heapify(ready)
    result: list[dict[str, JsonValue]] = []
    while ready:
        step = steps[heapq.heappop(ready)]
        result.append(step)
        for successor in outgoing[order.text_value(step["id"])]:
            degrees[successor] -= 1
            if degrees[successor] == 0:
                heapq.heappush(ready, positions[successor])
    return result


def _schema_edges(root: Path, steps: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
    """参数为仓库根与 v3 原步骤；返回逐条来源补边证据并原地补边；摘要或候选数漂移抛 ValueError/OSError。"""
    boundary = next(index for index, step in enumerate(steps) if step["id"] == _SCHEMA)
    evidence: list[dict[str, JsonValue]] = []
    for step in steps[:boundary]:
        reference = v3._record(step["source_reference"])
        if reference["kind"] != "original_byte_selector":
            continue
        start, end = v3._selector(reference["selector"])
        raw = v3._verified_slice(root, order.text_value(reference["source"]),
                                 order.text_value(reference["asset_sha256"]), start, end,
                                 order.text_value(reference["sha256"]))
        if _NAMESPACE not in raw:
            continue
        requires = baseline._strings(step["requires"])
        if _SCHEMA_READY in requires:
            raise ValueError("Q60_CREATION_V4_EDGE_EXISTS")
        step["requires"] = v3._values(sorted([*requires, _SCHEMA_READY]))
        evidence.append({
            "consumer": step["id"], "adds": _SCHEMA_READY,
            "source_reference": deepcopy(reference),
            "intent": "原切片提及 dayu_shadow_execution；保守等待 schema 与 PUBLIC REVOKE 完成，不冒称立即绑定或业务依赖闭合",
        })
    if len(evidence) != _EXPECTED_B_EDGES:
        raise ValueError(f"Q60_CREATION_V4_CANDIDATES_DRIFT:{len(evidence)}")
    return evidence


def build_policy(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为仓库与归档根；返回独立复算的 v4；原件、来源、图或字节序失配抛 ValueError/OSError。"""
    original = baseline._pinned_document(root, v3._POLICY, _PREVIOUS_SHA)
    v3.validate_policy((root / v3._POLICY).read_bytes(), v3.build_policy(root, archive_root))
    result = deepcopy(original)
    steps = order.rows(result, "steps")
    edge_evidence = _schema_edges(root, steps)
    reordered = _stable_topology(steps)
    old_positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    moved = sum(old_positions[order.text_value(step["id"])] != index for index, step in enumerate(reordered))
    if moved != _EXPECTED_B_MOVED:
        raise ValueError(f"Q60_CREATION_V4_MOVEMENT_DRIFT:{moved}")
    _prove_order(reordered)
    steps = reordered
    additions = _additions(root)
    steps = v3._inject(steps, [("before", _ANCHOR, step) for step in additions])
    consumer = next(step for step in steps if step["id"] == _ANCHOR)
    consumer["requires"] = v3._values(sorted([*baseline._strings(consumer["requires"]), _PROTECTION_COMPLETE]))
    edges = _prove_order(steps)
    result.update({
        "format": "DAYU_Q60_CREATION_POLICY_V4",
        "scope": "four rulings: O08 original schema/protection and two quant grants; no trigger deduplication; not installable",
        "previous_policy": {"path": v3._POLICY, "sha256": _PREVIOUS_SHA, "baseline": "steps"},
        "before": deepcopy(original["after"]),
        "after": baseline._counts(steps, "static_unresolved"),
        "steps": [step for step in steps],
        "order_proof": {
            "validator": "utils.check_q60_install_order.validate_order",
            "basis": "pinned_requires_graph_and_actual_topological_sequence",
            "internal_edges": edges, "source_byte_order_used": False,
            "runtime_validation_status": v3._NOT_RUN,
        },
    })
    byte_order = v3._record(result["source_byte_order"])
    for path in (*byte_order, _SOURCE, _SEAL):
        byte_order[path] = v3._byte_order(steps, path)
    new_pins: list[dict[str, JsonValue]] = [
        {"path": path, "bytes": size, "sha256": digest} for path, size, digest in _PINS
    ]
    result["source_pins"] = [pin for pin in _merge_pins(order.rows(result, "source_pins"), new_pins)]
    # v3 的注入清单仍是历史事实；只更新派生产物中的排除项，O15 DDL 本任务未纳入。
    injection = v3._record(result["v3_injection"])
    injection["excluded"] = [{
        "object": "dayu_shadow_execution.settlement_delegation_receipts_v1",
        "asset": "docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql",
        "signal": "ddl_not_in_scope", "reason": "schema 顺序修复不提供 O15 表与完整 writer 依赖闭包",
    }]
    result["v4_injection"] = {
        "specification": "docs/plans/q60-original-bytes-install-20261126/ruling-index.md",
        "injected_step_ids": [step["id"] for step in additions],
        "new_source_pins": v3._values([_SOURCE, _SEAL]),
        "schema_reordering": {
            "priority": "v3_original_list_index", "new_requires_edges": [entry for entry in edge_evidence],
            "changed_step_definitions": len(edge_evidence), "moved_v3_positions": moved,
            "movement_basis": "B only, before A+C insertion; v3 zero-based original indices",
        },
        "trigger_ruling": "D 不产生任何变更；表和名称不同，全部保留原字节，不去重",
        "remaining_scope": "O08 writer/approvals/genesis、O15 DDL/writer、RESTRICTIVE 策略与完整权限链未纳入",
    }
    return result


def validate_policy(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """参数为候选原字节与独立期望；返回无；重复键、非规范编码或任何派生漂移抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or document != expected or order.render_order(document).encode() != raw:
        raise ValueError("Q60_CREATION_POLICY_V4_DRIFT")


def main() -> None:
    """参数来自 CLI 的根、归档、候选路径和打印标志；返回无；读取或验真失败抛 OSError/ValueError。"""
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
        print(f"Q60_CREATION_POLICY_V4: {len(order.rows(expected, 'steps'))} steps; all runtime not_run; not installable")


if __name__ == "__main__":
    main()
