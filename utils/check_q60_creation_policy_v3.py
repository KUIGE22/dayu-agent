"""Q60 原文增量策略：把 2 个 knowledge 守卫函数的独立资产与 knowledge-functions.sql 的 5 条语句切片接入冻结的 v2。

本层只做三件事：登记两个新资产、登记一段已有资产的新切片、补上消费者缺失的 requires 边。
它不重排既有 6889 步，不改任何既有 pin，不启动数据库，不签发安装许可：
`installable` 与 `live_acl_verified` 原样继承 v2 的 false。

两张表的 DDL（`staged-o08-policy-seal.sql`、`staged-o15-settlement-delegation.sql`）不在本层步序内，
阻断原因逐条记录在 `v3_injection.excluded`。
"""

import argparse
from collections.abc import Iterable
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_acl_resolution as acl
from utils import check_q60_creation_policy as v2
from utils import q60_creation_policy_baseline as baseline
from utils import check_q60_install_order as order

_ROOT = Path(__file__).resolve().parents[1]
_PREVIOUS_SHA = "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"
_POLICY = "docs/plans/q60-formal-20261125/creation-policy-v3.json"
_SPECIFICATION = "docs/plans/q60-original-bytes-install-20261126/delta-knowledge-guards-and-tables.md"
_FORMAT = "DAYU_Q60_CREATION_POLICY_V3"
_ARCHIVE = "../full88-knowledge-SQL-performance-and-install-fix-20261024/"
_EXTERNAL = "external:original-0010-real-I-and-M3-0009"
_ORIGIN = "v3_injected_original_bytes"
_NOT_RUN = "not_run"
_PENDING = "runtime_obligations_pending"
_STATIC = "static_order_proven"
_ASSET_ORDER = "asset_order"
_BODY = "body_dependencies"
_CATALOG = "catalog"
_FULL_BEFORE = (
    "original_migration_lock",
    "single_root_transaction",
    "pinned_source_semantics",
    "exact_predecessors",
    "required_runtime_handlers",
    "exact_catalog_expectation",
    "catalog_before_image",
    "complete_body_dependency_contract",
    "completed_requires_before_each_step",
)
_SHORT_BEFORE = (
    "original_migration_lock",
    "single_root_transaction",
    "pinned_source_semantics",
    "exact_predecessors",
    "required_runtime_handlers",
    "completed_requires_before_each_step",
)
_FULL_AFTER = (
    "immediate_step_post_check",
    "exact_catalog_attributes",
    "oid_pair_identity",
    "exact_object_delta",
    "roles_targets_and_acl",
    "resolve_all_body_dependencies",
)
_SHORT_AFTER = ("immediate_step_post_check",)

# 两个守卫函数是独立资产，各自只有一条 CREATE FUNCTION，没有 ALTER / REVOKE。
_GUARDS = (
    {
        "id": "a014:s0001",
        "anchor": "a013:s0001",
        "object": "function:dayu_platform.guard_settlement_knowledge_exact_one_v1()",
        "path": _ARCHIVE + "guard_settlement_knowledge_exact_one_v1.sql",
        "bytes": 30927,
        "asset_sha256": "968d1b29d51039abf9062d695dd1d9ae70079fcf135fe67b16b1de51fc53b7df",
        "sha256": "f606060ab0d4af1fcd25466ad826b4eabc2c6391f8208e0d29b8e8146c98c8ae",
    },
    {
        "id": "a016:s0001",
        "anchor": "a013:s0005",
        "object": "function:dayu_platform.guard_cost_resolution_knowledge_exact_one_v1()",
        "path": _ARCHIVE + "guard_cost_resolution_knowledge_exact_one_v1.sql",
        "bytes": 31528,
        "asset_sha256": "2f5fb165d7417ea472092db770e1d6890c8e352e37933e3f5f707863a5bb05be",
        "sha256": "a7fb95fed6cc3fed6eaded7dafa9b08c53496e3f94a2fa285ea5b5f6954a6177",
    },
)

# knowledge-functions.sql 里本函数是 CREATE / ALTER OWNER 加三条 REVOKE，共五条语句。
_KNOWLEDGE = _ARCHIVE + "knowledge-functions.sql"
_KNOWLEDGE_ASSET_BYTES = 178803
_KNOWLEDGE_ASSET_SHA = "a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171"
_CONTENT_OBJECT = (
    "function:dayu_platform.knowledge_cost_content_preimage_v1("
    "dayu_platform.model_invocation_cost_resolutions)"
)
_CONTENT_TABLE = "a015:p0054"
_SLICES = (
    ("a012:s0061", 38847, 39637, "91b706d6fef16b62d75e37117311d592d36240fcdefed734e7879d62f592465a"),
    ("a012:s0062", 39810, 39961, "b1ecf774e6eee0e14bf1ff447616003dcb732308cd1f8b57985979f1cde36828"),
    ("a012:s0063", 39963, 40107, "2c90cb33b5f66470329bd934a6207af6d950353d082ae14eafc32ac3534f8c29"),
    ("a012:s0064", 40109, 40264, "9db879cd2546922f8b647f0815ea93ff0bb71779b13a6554a89fa3bcc20801b1"),
    ("a012:s0065", 40266, 40423, "7c3419303099095ebdb23a136d3024b619252c663c1f508ab36805bd52ab2f99"),
)
_CONTENT_ANCHOR = "a012:s0116"
# 该函数族五条语句中，前两条作用于函数签名本身（CREATE FUNCTION、ALTER FUNCTION ... OWNER TO）。
_SIGNATURE_STATEMENTS = 2

# 消费者现有的 requires 缺这几条边，正是这些对象在依赖图里表现为无供给的成因。
_EDGES = (
    ("a013:s0001", "a014:s0001"),
    ("a013:s0002", "a014:s0001"),
    ("a013:s0005", "a016:s0001"),
    ("a013:s0006", "a016:s0001"),
    ("a082:s0001", "a012:s0065"),
)

_EXCLUDED = (
    {
        "object": "dayu_o08_policy_source.seal_receipts_v1",
        "asset": "docs/plans/shadow-execution-owner-20261114/staged-o08-policy-seal.sql",
        "signal": "missing_schema",
        "reason": "dayu_o08_policy_source 在 v2 的 6889 步内零命中，该文件自身也不 CREATE SCHEMA，整文件块第 2 行即报 3F000",
    },
    {
        "object": "dayu_shadow_execution.settlement_delegation_receipts_v1",
        "asset": "docs/plans/shadow-execution-owner-20261114/staged-o15-settlement-delegation.sql",
        "signal": "schema_step_inversion",
        "reason": "schema 由 a017:s0001 在 step 6449 创建，消费方 a029:s0001 在 step 3503；解需重排既有步序并重算 order_proof",
    },
)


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
        raise ValueError("Q60_CREATION_V3_RECORD_REQUIRED")
    return value


def _digest(raw: bytes) -> str:
    """返回原字节的 sha256 小写十六进制摘要。

    Args:
        raw: 任意字节。
    Returns:
        64 字符十六进制摘要。
    """
    return hashlib.sha256(raw).hexdigest()


def _verified_slice(root: Path, path: str, asset_sha256: str, start: int, end: int,
                    slice_sha256: str) -> bytes:
    """按原字节读取资产并逐层核对整文件摘要与半开切片摘要。

    Args:
        root: 当前仓库根目录；pin 路径相对它解析。
        path: 资产相对路径。
        asset_sha256: 整文件期望摘要。
        start: 切片起始字节（含）。
        end: 切片结束字节（不含）。
        slice_sha256: 切片期望摘要。
    Returns:
        切片原字节。
    Raises:
        ValueError: 整文件摘要或切片摘要与登记值不符。
        OSError: 资产不可读取。
    """
    raw = (root / path).read_bytes()
    if _digest(raw) != asset_sha256:
        raise ValueError(f"Q60_CREATION_V3_ASSET_DRIFT:{path}")
    if not 0 <= start < end <= len(raw):
        raise ValueError(f"Q60_CREATION_V3_SELECTOR_DRIFT:{path}:{start}:{end}")
    piece = raw[start:end]
    if _digest(piece) != slice_sha256:
        raise ValueError(f"Q60_CREATION_V3_SLICE_DRIFT:{path}:{start}:{end}")
    return piece


def _values(items: Iterable[str]) -> list[JsonValue]:
    """把字符串序列拓宽成 JSON 值列表。

    `JsonValue` 的列表成员不变，`list[str]` 不能直接充当 `list[JsonValue]`，
    这里显式逐项拓宽，避免用 cast 绕过类型检查。

    Args:
        items: 字符串序列。
    Returns:
        逐项拓宽后的 JSON 值列表。
    """
    result: list[JsonValue] = []
    result.extend(items)
    return result


def _source(path: str, asset_bytes: int, asset_sha256: str, selector: list[int],
            sha256: str) -> dict[str, JsonValue]:
    """按跨工作树 original_byte_selector 的既有形状组装来源引用。

    Args:
        path: 资产相对路径。
        asset_bytes: 整文件字节数。
        asset_sha256: 整文件 sha256。
        selector: 半开字节区间。
        sha256: 切片 sha256。
    Returns:
        可直接写入 step 的 source_reference。
    """
    return {
        "asset_bytes": asset_bytes,
        "asset_sha256": asset_sha256,
        "kind": "original_byte_selector",
        "selector": [value for value in selector],
        "sha256": sha256,
        "source": path,
    }


def _step(step_id: str, object_value: str, object_type: str, source: dict[str, JsonValue],
          requires: list[str], pending: bool) -> dict[str, JsonValue]:
    """组装一条注入步；字段集与 v2 既有步骤一致，只额外标注来源层。

    Args:
        step_id: 新步骤 ID。
        object_value: 目标对象的规范身份。
        object_type: 对象种类。
        source: 来源引用。
        requires: 前驱 ID 列表。
        pending: 是否为仍需逐对象运行期义务的步骤（建对象）而非纯顺序步骤（ALTER / DCL）。
    Returns:
        v3 步骤记录；`validation_status` 恒为 not_run。
    """
    issues = [_ASSET_ORDER, _BODY, _CATALOG] if pending else [_ASSET_ORDER]
    evidence = f"v3_injection#/steps/{step_id}"
    basis: list[dict[str, JsonValue]] = [{
        "category": "static_requires_graph_proven_runtime_execution_not_run",
        "evidence": f"{evidence}/requires",
        "issue": _ASSET_ORDER,
    }]
    if pending:
        basis.extend({"category": "mandatory_runtime_obligation_not_validation",
                      "evidence": evidence, "issue": issue} for issue in (_BODY, _CATALOG))
    return {
        "after_execution": _values(_FULL_AFTER if pending else _SHORT_AFTER),
        "asset_order_resolution": {
            "basis": "validate_order_requires_graph_and_topological_sequence",
            "removed_static_issue": True,
            "requires_ref": f"{evidence}/requires",
            "runtime_validation_status": _NOT_RUN,
            "source_byte_order_is_proof": False,
        },
        "base_step_ref": None,
        "baseline_status": None,
        "baseline_step_ref": None,
        "before_execution": _values(_FULL_BEFORE if pending else _SHORT_BEFORE),
        "failure_policy_ref": "#/failure_policy",
        "id": step_id,
        "object": object_value,
        "object_type": object_type,
        "origin": _ORIGIN,
        "original_base_issues": _values(issues),
        "original_issues": _values(issues),
        "previous_policy_ref": None,
        "previous_policy_status": None,
        "requires": _values(requires),
        "requires_real_0010_I": True,
        "runtime_execution_authorized": False,
        "source_reference": source,
        "static_basis": [item for item in basis],
        "static_unresolved": [],
        "status": _PENDING if pending else _STATIC,
        "transferred_issues": _values((_BODY, _CATALOG) if pending else ()),
        "validation_status": _NOT_RUN,
    }


def _guard_steps(root: Path) -> list[tuple[str, str, dict[str, JsonValue]]]:
    """按先例 a011:s0001 的形状构造两个守卫函数步骤，并核对各自的独立资产。

    Args:
        root: 当前仓库根目录。
    Returns:
        (侧别, 锚点步骤 ID, 新步骤) 三元组，按装配顺序，均排在消费者之前。
    Raises:
        ValueError: 资产摘要不符或语句切片越界。
    """
    result: list[tuple[str, str, dict[str, JsonValue]]] = []
    for guard in _GUARDS:
        path = order.text_value(guard["path"])
        asset_bytes = order._number(guard["bytes"])
        asset_sha256 = order.text_value(guard["asset_sha256"])
        sha256 = order.text_value(guard["sha256"])
        # 单函数资产沿用先例口径：selector 上界等于字节数减一，去掉文件末尾换行。
        selector = [0, asset_bytes - 1]
        _verified_slice(root, path, asset_sha256, selector[0], selector[1], sha256)
        source = _source(path, asset_bytes, asset_sha256, selector, sha256)
        result.append(("before", order.text_value(guard["anchor"]), _step(
            order.text_value(guard["id"]), order.text_value(guard["object"]),
            "function", source, [_EXTERNAL], True)))
    return result


def _content_steps(root: Path) -> list[tuple[str, str, dict[str, JsonValue]]]:
    """构造 knowledge-functions.sql 的五条语句切片，逐条核验切片摘要。

    Args:
        root: 当前仓库根目录。
    Returns:
        (侧别, 锚点步骤 ID, 新步骤) 三元组；首条排在既有首个切片之前，其余紧随上一条。
    Raises:
        ValueError: 资产摘要、切片摘要或区间不符。
    """
    result: list[tuple[str, str, dict[str, JsonValue]]] = []
    requires = [_CONTENT_TABLE, _EXTERNAL]
    for index, (step_id, start, end, sha256) in enumerate(_SLICES):
        _verified_slice(root, _KNOWLEDGE, _KNOWLEDGE_ASSET_SHA, start, end, sha256)
        source = _source(_KNOWLEDGE, _KNOWLEDGE_ASSET_BYTES, _KNOWLEDGE_ASSET_SHA,
                         [start, end], sha256)
        # 前两条是 CREATE 与 ALTER OWNER，作用于同一函数；其余三条 REVOKE 按既有口径记作 grant。
        # 只有 CREATE 携带逐一对象的运行期义务，ALTER 与 REVOKE 只需前驱顺序。
        function = index < _SIGNATURE_STATEMENTS
        result.append(("before" if index == 0 else "after",
                       _CONTENT_ANCHOR if index == 0 else _SLICES[index - 1][0],
                       _step(step_id, _CONTENT_OBJECT if function else f"grant:{step_id}",
                             "function" if function else "grant",
                             source, list(requires), index == 0)))
        requires = [step_id, _CONTENT_TABLE, _EXTERNAL]
    return result


def _inject(steps: list[dict[str, JsonValue]],
            additions: list[tuple[str, str, dict[str, JsonValue]]]
            ) -> list[dict[str, JsonValue]]:
    """按给定顺序把新步骤插到锚点的指定一侧，既有步骤的相对次序完全不变。

    锚点既可以是既有步骤，也可以是前面刚插入的注入步骤（如 REVOKE 紧随其 ALTER），
    因此必须顺序展开，不能先按锚点分组再一次性插入。侧别不可省：同一锚点前插两次
    会得到相反次序，而链式切片恰恰要求"紧随上一条"。

    Args:
        steps: v2 的步骤列表。
        additions: (侧别, 锚点步骤 ID, 新步骤) 三元组，侧别取 ``before`` 或 ``after``。
    Returns:
        注入后的步骤列表。
    Raises:
        ValueError: 侧别非法、锚点不存在，或新步骤 ID 与既有或彼此的 ID 冲突。
    """
    injected = [order.text_value(step["id"]) for _, _, step in additions]
    if len(set(injected)) != len(injected):
        raise ValueError("Q60_CREATION_V3_STEP_ID_COLLISION")
    present = {order.text_value(step["id"]) for step in steps}
    if present & set(injected):
        raise ValueError("Q60_CREATION_V3_STEP_ID_COLLISION")
    result = [step for step in steps]
    for side, anchor, step in additions:
        if side not in ("before", "after"):
            raise ValueError(f"Q60_CREATION_V3_SIDE_INVALID:{side}")
        index = next((position for position, existing in enumerate(result)
                      if order.text_value(existing["id"]) == anchor), None)
        if index is None:
            raise ValueError(f"Q60_CREATION_V3_ANCHOR_MISSING:{anchor}")
        result.insert(index if side == "before" else index + 1, step)
    return result


def _add_edges(steps: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
    """为指定消费者补上缺失的 requires 边，其余字段一律不动。

    Args:
        steps: 已注入新步骤的列表。
    Returns:
        补边后的列表。
    Raises:
        ValueError: 消费者不存在或该边已存在。
    """
    by_id = {order.text_value(step["id"]): step for step in steps}
    for consumer, provider in _EDGES:
        step = by_id.get(consumer)
        if step is None:
            raise ValueError(f"Q60_CREATION_V3_CONSUMER_MISSING:{consumer}")
        requires = baseline._strings(step["requires"])
        if provider in requires:
            raise ValueError(f"Q60_CREATION_V3_EDGE_EXISTS:{consumer}:{provider}")
        step["requires"] = [value for value in sorted([*requires, provider])]
    return steps


def _pin_path(pin: dict[str, JsonValue]) -> str:
    """取 source_pin 的资产路径，供按路径稳定排序。

    Args:
        pin: 单条 pin 记录。
    Returns:
        资产相对路径。
    Raises:
        ValueError: 路径字段不是字符串。
    """
    return order.text_value(pin["path"])


def _prove_order(steps: list[dict[str, JsonValue]]) -> int:
    """证明每条非外部 requires 都解析到严格更早的实际步骤序号。

    Args:
        steps: 最终步骤列表。
    Returns:
        校验通过的内部边数量。
    Raises:
        ValueError: 边指向不存在的步骤，或指向不早于自身的步骤。
    """
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    edges = 0
    for index, step in enumerate(steps):
        for dependency in baseline._strings(step["requires"]):
            if dependency.startswith("external:"):
                continue
            if dependency not in positions:
                raise ValueError(f"Q60_CREATION_V3_ORDER_MISSING:{dependency}")
            if positions[dependency] >= index:
                raise ValueError(
                    f"Q60_CREATION_V3_ORDER_LATE:{order.text_value(step['id'])}:{dependency}")
            edges += 1
    return edges


def _selector(value: JsonValue) -> list[int]:
    """把 source_reference 的 selector 转成两个非负整数。

    Args:
        value: selector 原值。
    Returns:
        半开区间 `[start, end)`。
    Raises:
        ValueError: 不是两元素整数列表。
    """
    if not isinstance(value, list):
        raise ValueError("Q60_CREATION_V3_SELECTOR_REQUIRED")
    numbers = [order._number(item) for item in value]
    if len(numbers) != 2:
        raise ValueError("Q60_CREATION_V3_SELECTOR_REQUIRED")
    return numbers


def _entries(steps: list[dict[str, JsonValue]], path: str) -> list[dict[str, JsonValue]]:
    """挑出某资产的全部步骤，转成 acl 字节序校验所需的 {id, selector, sha256} 形状。

    Args:
        steps: 最终步骤列表。
        path: 资产相对路径。
    Returns:
        该资产的步骤条目，顺序不保证。
    """
    result: list[dict[str, JsonValue]] = []
    for step in steps:
        reference = _record(step["source_reference"])
        # external/barrier 伪步骤没有原字节，source 为 null，不参与任何资产的字节序。
        if not isinstance(reference["source"], str) or reference["source"] != path:
            continue
        result.append({
            "id": order.text_value(step["id"]),
            "selector": [value for value in _selector(reference["selector"])],
            "sha256": order.text_value(reference["sha256"]),
        })
    return result


def _byte_order(steps: list[dict[str, JsonValue]], path: str) -> dict[str, JsonValue]:
    """复算单个资产的字节序证明，复用既有 ACL 模块的排序、非重叠与摘要口径。

    Args:
        steps: 最终步骤列表。
        path: 资产相对路径。
    Returns:
        与该资产原有条目同形状的 source_byte_order 记录。
    Raises:
        ValueError: 字节序或非重叠校验未通过。
    """
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    entry = acl._byte_order(_entries(steps, path), positions)
    if entry["verified"] is not True:
        raise ValueError(f"Q60_CREATION_V3_BYTE_ORDER:{path}")
    return entry


def build_policy(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """在独立固定 v2 之上注入原文增量；不读取数据库，不改写旧产物。

    Args:
        root: 当前仓库根目录。
        archive_root: 原 SQL 资产归档根目录；本层只用 root 下的相对 pin 路径取字节。
    Returns:
        v3 策略；`installable` 与 `live_acl_verified` 原样继承 v2 的假值。
    Raises:
        ValueError: v2 原件摘要、复算结果、来源字节、锚点、边或最终字节序任一处不符。
        OSError: 固定原件或资产不可读取。
    """
    original = baseline._pinned_document(root, v2._POLICY, _PREVIOUS_SHA)
    recomputed = v2.build_policy(root, archive_root)
    v2.validate_policy((root / v2._POLICY).read_bytes(), recomputed)
    result = deepcopy(original)
    steps = _inject(order.rows(result, "steps"),
                    [*_guard_steps(root), *_content_steps(root)])
    steps = _add_edges(steps)
    edges = _prove_order(steps)
    update: dict[str, JsonValue] = {
        "format": _FORMAT,
        "scope": ("owner original-byte delta: two knowledge guard function assets and five "
                  "statement slices of knowledge-functions.sql; ACL creation chains unchanged; "
                  "runtime not_run; not installable"),
        "previous_policy": {"path": v2._POLICY, "sha256": _PREVIOUS_SHA, "baseline": "steps"},
        "before": deepcopy(original["after"]),
        "after": baseline._counts(steps, "static_unresolved"),
        "order_proof": {
            "validator": "utils.check_q60_install_order.validate_order",
            "basis": "pinned_requires_graph_and_actual_topological_sequence",
            "source_byte_order_used": False,
            "runtime_validation_status": _NOT_RUN,
            "v3_injection_check": {
                "validator": "utils.check_q60_creation_policy_v3._prove_order",
                "basis": "every_non_external_requires_resolves_to_strictly_earlier_index",
                "internal_edges": edges,
                "runtime_validation_status": _NOT_RUN,
            },
        },
        "steps": [step for step in steps],
    }
    result.update(update)
    byte_order = _record(result["source_byte_order"])
    for path in (_KNOWLEDGE, _GUARDS[0]["path"], _GUARDS[1]["path"]):
        byte_order[order.text_value(path)] = _byte_order(steps, order.text_value(path))
    pins: list[dict[str, JsonValue]] = [
        {"bytes": order._number(pin["bytes"]), "path": order.text_value(pin["path"]),
         "sha256": order.text_value(pin["sha256"])}
        for pin in order.rows(result, "source_pins")
    ]
    for guard in _GUARDS:
        pins.append({"bytes": order._number(guard["bytes"]),
                     "path": order.text_value(guard["path"]),
                     "sha256": order.text_value(guard["asset_sha256"])})
    result["source_pins"] = [pin for pin in sorted(pins, key=_pin_path)]
    result["v3_injection"] = {
        "specification": _SPECIFICATION,
        "injected_step_ids": [order.text_value(step["id"]) for step in steps
                              if step.get("origin") == _ORIGIN],
        "new_source_pins": [order.text_value(guard["path"]) for guard in _GUARDS],
        "new_requires_edges": [{"consumer": consumer, "adds": provider}
                               for consumer, provider in _EDGES],
        "excluded": [dict(item) for item in _EXCLUDED],
    }
    checks = _record(result["checks"])
    checks[_ORIGIN] = {
        "phase": "before_execution", "required": True, "validation_status": _NOT_RUN,
        "handler_status": "not_attested",
        "requirement": "注入步骤的原字节按登记 selector 逐条重算摘要；两条表的 DDL 未进入本层步序。",
    }
    return result


def validate_policy(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """检查候选 v3 与独立复算结果及规范编码完全一致。

    Args:
        raw: 待验产物原字节。
        expected: 从固定 v2 和真实资产字节重新构造的 v3。
    Returns:
        无；不会把候选数据作为期望值。
    Raises:
        ValueError: 重复键、非规范编码或任一步骤、边、字节序、pin 漂移。
    """
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or document != expected or order.render_order(document).encode() != raw:
        raise ValueError("Q60_CREATION_POLICY_V3_DRIFT")


def main() -> None:
    """运行只读 CLI，打印或核对 v3 产物，不执行安装。

    Args:
        无；参数由命令行提供，包括 root、archive-root、policy 和 print-policy。
    Returns:
        无；成功时输出规范产物或复算计数。
    Raises:
        ValueError: 任一来源、原件、锚点、边或候选策略失配。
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
        injected = baseline._strings(_record(expected["v3_injection"])["injected_step_ids"])
        print(f"Q60_CREATION_POLICY_V3: unresolved {before['unresolved']}->{after['unresolved']}; "
              f"requires graph validated; injected {len(injected)} original-byte steps; "
              "all runtime not_run; not installable")


if __name__ == "__main__":
    main()
