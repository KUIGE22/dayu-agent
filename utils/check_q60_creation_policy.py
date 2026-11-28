"""当前 Q60 顺序门禁：依赖图证明静态顺序，逐步运行期义务不得省略，不签发安装许可。"""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import q60_creation_policy_baseline as previous
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[1]
_PREVIOUS_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v2.json"
_FORMAT = "DAYU_Q60_CREATION_POLICY_V2"
_ASSET_ORDER = "asset_order"
_UNRESOLVED = "unresolved"
_PENDING = "runtime_obligations_pending"
_STATIC = "static_order_proven"
_NOT_RUN = "not_run"
_PREDECESSOR_CHECK = "completed_requires_before_each_step"


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """取得独立可变的 JSON 记录边界。

    Args:
        value: 待检查的 JSON 值。
    Returns:
        原记录，不执行隐式类型转换。
    Raises:
        ValueError: 输入不是记录。
    """
    if not isinstance(value, dict):
        raise ValueError("Q60_CREATION_V2_RECORD_REQUIRED")
    return value


def _derive_step(step: dict[str, JsonValue], index: int) -> dict[str, JsonValue]:
    """只删除已获裁定的静态顺序问题，保留其它问题与原证据。

    Args:
        step: 已按固定摘要和源码复算通过的 v1 步骤。
        index: 该步骤在固定 v1 中的索引。
    Returns:
        v2 步骤；所有实际验证仍未运行，原 requires 与 ACL 完整保留。
    Raises:
        ValueError: 问题、检查或状态形状不符。
    """
    result = deepcopy(step)
    issues = previous._strings(step["static_unresolved"])
    remaining = [issue for issue in issues if issue != _ASSET_ORDER]
    result["previous_policy_ref"] = f"previous_policy#/steps/{index}"
    result["previous_policy_status"] = step["status"]
    result["static_unresolved"] = [issue for issue in remaining]
    if step["status"] == _UNRESOLVED and not remaining:
        result["status"] = _PENDING if previous._strings(step["transferred_issues"]) else _STATIC
    result["before_execution"] = [*previous._strings(step["before_execution"]), _PREDECESSOR_CHECK]
    result["asset_order_resolution"] = {
        "removed_static_issue": _ASSET_ORDER in issues,
        "basis": "validate_order_requires_graph_and_topological_sequence",
        "source_byte_order_is_proof": False,
        "requires_ref": f"base#/steps/{index}/requires",
        "runtime_validation_status": _NOT_RUN,
    }
    basis = order.rows(result, "static_basis")
    for evidence in basis:
        if evidence.get("issue") == _ASSET_ORDER:
            evidence["category"] = "static_requires_graph_proven_runtime_execution_not_run"
            evidence["evidence"] = f"base#/steps/{index}/requires"
    return result


def build_policy(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """从独立固定 v1 原件及真实来源复算 v2；不读取数据库或改写旧产物。

    Args:
        root: 当前仓库根目录。
        archive_root: 原 SQL 资产归档根目录。
    Returns:
        仅解除 asset_order 的新策略，所有运行字段均为 not_run，installable 为假。
    Raises:
        ValueError: 原件摘要、来源、图、实际拓扑序或原策略与复算结果不符。
        OSError: 固定原件或来源不可读取。
    """
    original = previous._pinned_document(root, previous._POLICY, _PREVIOUS_SHA)
    recomputed = previous.build_policy(root, archive_root)
    previous.validate_policy((root / previous._POLICY).read_bytes(), recomputed)
    base = previous._pinned_document(root, previous._BASE, previous._BASE_SHA)
    # v1 的来源复算已独立核验原图；再次真实核拓扑，绝不从 SQL 字节偏移推导前驱。
    order.validate_order((root / previous._BASE).read_bytes(), base)
    result = deepcopy(original)
    steps = [_derive_step(step, index) for index, step in enumerate(order.rows(original, "steps"))]
    result.update({
        "format": _FORMAT,
        "scope": "owner asset_order ruling only; ACL creation chains unchanged; runtime not_run",
        "previous_policy": {"path": previous._POLICY, "sha256": _PREVIOUS_SHA, "baseline": "steps"},
        "before": deepcopy(original["after"]),
        "after": previous._counts(steps, "static_unresolved"),
        "source_byte_order_effect": "source identity evidence only; never a dependency or execution proof",
        "order_proof": {
            "validator": "utils.check_q60_install_order.validate_order",
            "basis": "pinned_requires_graph_and_actual_topological_sequence",
            "source_byte_order_used": False,
            "runtime_validation_status": _NOT_RUN,
        },
        "steps": [step for step in steps],
    })
    checks = _record(result["checks"])
    checks[_PREDECESSOR_CHECK] = {
        "phase": "before_execution", "required": True, "validation_status": _NOT_RUN,
        "handler_status": "not_attested",
        "failure": "reject_and_rollback_entire_root_transaction",
        "requirement": "每步全部 requires 必须已在同根 completed；物理对象存在不是执行证据。",
    }
    failure = _record(result["failure_policy"])
    failure["predecessor_not_completed"] = "55000 Q60_ORDER_PREDECESSOR_NOT_EXECUTED:<predecessor_id>"
    failure["native_missing_dependency"] = {
        "sqlstates": ["42704", "42P01", "42883"],
        "diagnostic": "Q60_ORDER_EDGE_MISSING:<identity>",
        "preserve_native_sqlstate_and_message": True, "rollback_entire_root_transaction": True,
    }
    return result


def validate_policy(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """检查候选 v2 与独立复算结果及规范编码完全一致。

    Args:
        raw: 待验产物原字节。
        expected: 从固定原件和来源重新构造的 v2。
    Returns:
        无；不会把候选数据作为期望值。
    Raises:
        ValueError: 重复键、非规范编码或字段、问题、前驱、状态任意漂移。
    """
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or document != expected or order.render_order(document).encode() != raw:
        raise ValueError("Q60_CREATION_POLICY_V2_DRIFT")


def main() -> None:
    """运行只读 CLI，打印或核对新产物，不执行安装。

    Args:
        无；参数由命令行提供，包括 root、archive-root、policy 和 print-policy。
    Returns:
        无；成功时输出规范产物或复算计数。
    Raises:
        ValueError: 任一来源、原件、图或候选策略失配。
        OSError: 文件不可读取。
    """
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
        before, after = _record(expected["before"]), _record(expected["after"])
        print(f"Q60_CREATION_POLICY: unresolved {before['unresolved']}->{after['unresolved']}; "
              "requires graph validated; ACL 25 unresolved; all runtime not_run; not installable")


if __name__ == "__main__":
    main()
