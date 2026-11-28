"""显式回放冻结 Q60 v1 历史策略；不是当前顺序门禁，不执行 SQL 或签发运行期许可。"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_acl_resolution as acl
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "docs/plans/q60-formal-20261125/"
_BASE = _DIRECTORY + "install-order-v1.json"
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_ACL = _DIRECTORY + "install-order-acl-resolution-v1.json"
_ACL_SHA = "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"
_POLICY = _DIRECTORY + "creation-policy-v1.json"
_FORMAT = "DAYU_Q60_CREATION_POLICY_V1"
_TRANSFERRED = frozenset(("catalog", "body_dependencies"))
_NOT_RUN = "not_run"
_UNRESOLVED = "unresolved"
_PENDING = "runtime_obligations_pending"
_BEFORE = (
    "original_migration_lock", "single_root_transaction", "pinned_source_semantics",
    "exact_predecessors", "required_runtime_handlers",
)
_AFTER = ("immediate_step_post_check",)
_CATALOG_BEFORE = ("exact_catalog_expectation", "catalog_before_image")
_CATALOG_AFTER = (
    "exact_catalog_attributes", "oid_pair_identity", "exact_object_delta", "roles_targets_and_acl",
)
_BODY_BEFORE = ("complete_body_dependency_contract",)
_BODY_AFTER = ("resolve_all_body_dependencies",)


def _checks() -> dict[str, JsonValue]:
    """参数无；返回必须实际运行的阶段检查定义；无预期异常，不登记已实现 handler。"""
    descriptions = {
        "original_migration_lock": "核对原迁移锁及其单根事务见证，禁止自行替代或放宽锁身份。",
        "single_root_transaction": "全过程只有一个根事务；禁止中途提交、分根或以 savepoint 吞错。",
        "pinned_source_semantics": "执行前核对源、selector、摘要及原语义；不得替换 SQL 或收养漂移。",
        "exact_predecessors": "实际验证原 0010 real-I/M3 前驱及逐步 requires，静态边不是运行期证据。",
        "required_runtime_handlers": "每个必检必须有适配该步及原语义的实际 handler；缺失或不支持即拒绝并全根回滚。",
        "immediate_step_post_check": "每步完成后立即运行该步全部 post-check，成功前不得进入下一步。",
        "exact_catalog_expectation": "执行前具备独立、完整的本步创建阶段规范对象及属性预期；不得把后续 DCL 的最终 ACL 当成本步预期，禁止把观测值反写成预期。",
        "catalog_before_image": "记录本步前目录、权限及带 (classid,objid) 的对象集合，绑定原父状态。",
        "exact_catalog_attributes": "创建后立即逐项比较规范 DDL、owner、ACL、函数签名/prosrc/proconfig 等属性与源语义。",
        "oid_pair_identity": "对象身份只能使用 (classid,objid)；禁止只按 objid 比较跨目录 OID，禁止身份映射冲突。",
        "exact_object_delta": "核对本步规范对象全集及前后差集（含依赖子对象），不得多对象、少对象或修改无关旧对象。",
        "roles_targets_and_acl": "角色和权限目标必须真实存在（PUBLIC 按内建主体处理），核对本步阶段的精确 ACL，禁止权限扩张；DCL 步骤须执行其原 DCL 后读回，不得在创建后检查中提前执行后续 DCL。整套 DCL 未实际执行并读回前，不得声称 live_acl_verified。",
        "complete_body_dependency_contract": "执行前必须有正文完整依赖核验方案和对应 handler；动态 SQL、受控读取及调用不可默认为已证明。",
        "resolve_all_body_dependencies": "创建后立即核对原正文全部依赖；缺失、不明或未支持直接拒绝并全根回滚。不得仅依赖 pg_depend 或 CREATE 成功；PL/pgSQL 缺失依赖仍可能 CREATE 成功。不得为验证而无控制地调用有副作用的函数。",
    }
    before = frozenset((*_BEFORE, *_CATALOG_BEFORE, *_BODY_BEFORE))
    return {name: {
        "phase": "before_execution" if name in before else "after_execution",
        "required": True, "validation_status": _NOT_RUN, "handler_status": "not_attested",
        "failure": "reject_and_rollback_entire_root_transaction", "requirement": description,
    } for name, description in descriptions.items()}


def _failure_policy() -> dict[str, JsonValue]:
    """参数无；返回不可省略的失败及提交判据；无预期异常，不授予执行权限。"""
    return {
        "migration_lock": "original_root_transaction_witness_required",
        "root_transactions": 1, "commit_between_steps": False,
        "post_check_timing": "immediately_after_each_step_before_next_step",
        "oid_identity": ["classid", "objid"], "oid_identity_conflicts_allowed": False,
        "source_semantics_must_match": True, "extra_objects_allowed": False,
        "missing_objects_allowed": False, "roles_and_targets_must_exist": True,
        "body_dependency_missing_unknown_or_unsupported": "reject_and_rollback_entire_root_transaction",
        "missing_failed_or_unsupported_handler": "reject_and_rollback_entire_root_transaction",
        "any_failure": "rollback_entire_root_transaction_keep_original_heads_catalog_and_acl",
        "ddl_success_is_sufficient": False, "static_status_is_sufficient": False,
        "commit_requires": ["no_static_unresolved", "original_lock_and_predecessors_verified",
            "all_required_handlers_present_and_supported", "all_before_checks_actually_passed",
            "all_immediate_after_checks_actually_passed", "all_obligations_satisfied"],
    }


def _strings(value: JsonValue) -> list[str]:
    """参数为 JSON 列表；返回严格字符串序列；形状不符抛 ValueError。"""
    if not isinstance(value, list):
        raise ValueError("Q60_CREATION_STRING_LIST_REQUIRED")
    return [order.text_value(item) for item in value]


def _pinned_document(root: Path, path: str, digest: str) -> dict[str, JsonValue]:
    """参数为根、相对路径和固定摘要；返回无重复键对象；漂移或坏形状抛 ValueError，读取失败抛 OSError。"""
    raw = (root / path).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"Q60_CREATION_PIN_DRIFT:{path}")
    value: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(value, dict):
        raise ValueError("Q60_CREATION_DOCUMENT_REQUIRED")
    return value


def _source_orders(base: dict[str, JsonValue], root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为已固定 base 与两个来源根；返回所有原资产字节偏序；源、选择器漂移抛 ValueError/OSError。"""
    sources: dict[str, bytes] = {}
    for asset in order.rows(base, "assets"):
        path = order.text_value(asset["path"])
        raw = read_source(root, archive_root, path)
        if len(raw) != asset["bytes"] or sha256(raw).hexdigest() != asset["sha256"]:
            raise ValueError(f"Q60_CREATION_SOURCE_DRIFT:{path}")
        sources[path] = raw
    steps = order.rows(base, "steps")
    positions = {order.text_value(step["id"]): index for index, step in enumerate(steps)}
    by_source: dict[str, list[dict[str, JsonValue]]] = {}
    for step in steps:
        if "selector" in step:
            acl._unit(step, sources)
            by_source.setdefault(order.text_value(step["source"]), []).append(step)
    return {path: acl._byte_order(values, positions) for path, values in sorted(by_source.items())}


def _reference(step: dict[str, JsonValue], assets: dict[str, dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为固定步骤与资产索引；返回区分原字节、生成证据及外部前提的引用；缺失资产抛 KeyError。"""
    if "source" not in step:
        return {"kind": "external_frontier_or_barrier", "source": None, "selector": None, "sha256": None}
    path = order.text_value(step["source"])
    asset = assets[path]
    return {"kind": "original_byte_selector" if "selector" in step else "generated_preimage_evidence_only",
        "source": path, "selector": step.get("selector"), "sha256": step["sha256"],
        "asset_bytes": asset["bytes"], "asset_sha256": asset["sha256"]}


def _classify_step(step: dict[str, JsonValue], effective: dict[str, JsonValue],
                   base_index: int, acl_index: int, entry: dict[str, JsonValue] | None,
                   assets: dict[str, dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为原步、ACL 派生步及引用索引；返回仅转移 catalog/body 的分类；坏问题列表抛 ValueError。"""
    original = _strings(effective["unresolved"])
    transferred = [issue for issue in original if issue in _TRANSFERRED]
    remaining = [issue for issue in original if issue not in _TRANSFERRED]
    before: list[str] = list(_BEFORE)
    after: list[str] = list(_AFTER)
    if "catalog" in transferred:
        before.extend(_CATALOG_BEFORE)
        after.extend(_CATALOG_AFTER)
    if "body_dependencies" in transferred:
        before.extend(_BODY_BEFORE)
        after.extend(_BODY_AFTER)
    status = effective["status"]
    if status == _UNRESOLVED and not remaining:
        status = _PENDING
    basis: list[JsonValue] = [{
        "issue": issue,
        "category": "mandatory_runtime_obligation_not_validation" if issue in _TRANSFERRED else "unchanged_acl_effective_issue",
        "evidence": f"acl_proof#/effective_steps/{base_index}/unresolved",
    } for issue in original]
    if not basis:
        basis.append({"category": "unchanged_acl_effective_status",
                      "evidence": f"acl_proof#/effective_steps/{base_index}"})
    result: dict[str, JsonValue] = {
        "id": step["id"], "object": step["object"], "object_type": step["object_type"],
        "base_step_ref": f"base#/steps/{base_index}",
        "baseline_step_ref": f"acl_proof#/effective_steps/{base_index}",
        "source_reference": _reference(step, assets), "requires": step["requires"],
        "requires_real_0010_I": step["requires_real_0010_I"],
        "original_base_issues": step["unresolved"], "original_issues": effective["unresolved"],
        "baseline_status": effective["status"], "status": status,
        "static_unresolved": [issue for issue in remaining],
        "transferred_issues": [issue for issue in transferred], "static_basis": basis,
        "before_execution": [name for name in before], "after_execution": [name for name in after],
        "validation_status": _NOT_RUN, "runtime_execution_authorized": False,
        "failure_policy_ref": "#/failure_policy",
    }
    if entry is not None:
        result["acl_proof_ref"] = f"acl_proof#/entries/{acl_index}"
        result["acl_missing"] = entry["missing"]
        result["acl_parsed"] = isinstance(entry["parsed"], dict)
        result["acl_creation_chain_proven"] = entry["resolved_acl"]
    return result


def _counts(steps: list[dict[str, JsonValue]], issue_key: str) -> dict[str, JsonValue]:
    """参数为步骤与问题字段名；返回逐步与逐问题实际计数；形状错误抛 ValueError。"""
    issues: Counter[str] = Counter()
    for step in steps:
        issues.update(_strings(step[issue_key]))
    statuses = Counter(order.text_value(step["status"]) for step in steps)
    return {"unresolved": statuses[_UNRESOLVED], "static_order_proven": statuses["static_order_proven"],
        "runtime_obligations_pending": statuses[_PENDING],
        "external_evidence_required": statuses["external_evidence_required"],
        "issues": {name: count for name, count in sorted(issues.items())}}


def build_policy(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为工作树与归档根；返回从固定 ACL effective_steps 复算的策略；任何来源漂移抛 ValueError/OSError。"""
    base = _pinned_document(root, _BASE, _BASE_SHA)
    proof = _pinned_document(root, _ACL, _ACL_SHA)
    recomputed = acl.build_resolution(root, archive_root)
    acl.validate_resolution((root / _ACL).read_bytes(), recomputed)
    source_orders = _source_orders(base, root, archive_root)
    original_steps, effective = order.rows(base, "steps"), order.rows(proof, "effective_steps")
    if [step["id"] for step in original_steps] != [step["id"] for step in effective]:
        raise ValueError("Q60_CREATION_BASELINE_STEP_DRIFT")
    entries = {order.text_value(entry["id"]): (index, entry)
               for index, entry in enumerate(order.rows(proof, "entries"))}
    assets = {order.text_value(asset["path"]): asset for asset in order.rows(base, "assets")}
    steps: list[dict[str, JsonValue]] = []
    for index, (step, baseline) in enumerate(zip(original_steps, effective, strict=True)):
        entry_index, entry = entries.get(order.text_value(step["id"]), (-1, None))
        steps.append(_classify_step(step, baseline, index, entry_index, entry, assets))
    transferred: Counter[str] = Counter()
    for step in steps:
        transferred.update(_strings(step["transferred_issues"]))
    return {
        "format": _FORMAT, "scope": "catalog/body_dependencies phase policy only; all ACL and asset_order states preserved",
        "base": {"path": _BASE, "sha256": _BASE_SHA},
        "acl_proof": {"path": _ACL, "sha256": _ACL_SHA, "baseline": "effective_steps"},
        "sql_executed": False, "database_access": False, "installable": False,
        "live_acl_verified": False, "runtime_execution_authorized": False,
        "runtime_handlers_verified": False, "runtime_validation_status": _NOT_RUN,
        "runtime_verified_steps": 0, "runtime_verified_catalog": 0,
        "live_acl_note": "2062 条全部已解析；25 项是创建链/顺序/集合未证，不是无法解析。live_acl_verified=false 表示尚未实际执行整套 DCL 并读回 ACL。",
        "source_pins": proof["source_pins"], "authority_source_pins": proof["authority_source_pins"],
        "source_byte_order": source_orders,
        "source_byte_order_effect": "evidence only; never clear any baseline asset_order issue",
        "before": _counts(effective, "unresolved"), "after": _counts(steps, "static_unresolved"),
        "transferred_obligations": {name: count for name, count in sorted(transferred.items())},
        "failure_policy": _failure_policy(), "checks": _checks(), "steps": [step for step in steps],
    }


def validate_policy(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """参数为候选策略字节与源码重算结果；返回无；重复键、非规范编码或任何义务/状态漂移抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or document != expected or order.render_order(document).encode() != raw:
        raise ValueError("Q60_CREATION_POLICY_DRIFT")


def main() -> None:
    """参数来自只读 CLI；打印策略或核对指定产物；来源漂移/校验失败抛异常并非零退出，无数据库操作。"""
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
        before, after = expected["before"], expected["after"]
        assert isinstance(before, dict) and isinstance(after, dict)
        print(f"Q60_CREATION_POLICY: unresolved {before['unresolved']}->{after['unresolved']}; "
              "catalog/body obligations not_run; ACL/asset_order unchanged; no SQL/database; not installable")


if __name__ == "__main__":
    main()
