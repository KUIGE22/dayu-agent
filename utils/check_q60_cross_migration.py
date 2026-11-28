"""只读登记 Q60 未闭合的 ACL 前置；保留原缺口，不将对象存在冒充来源或权限证明。"""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source, sql_spans

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "docs/plans/q60-formal-20261125/cross-migration-preconditions-v1.json"
_PROOF = "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
_PROOF_SHA = "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_COST_SOURCE = "../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-functions.sql"


def _excluded_creators(root: Path, base: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为根与固定资产清单；返回成本来源完整 CREATE 的原字节证据；漂移抛 ValueError/OSError，不授权安装。"""
    asset = next(asset for asset in order.rows(base, "assets") if asset["path"] == _COST_SOURCE)
    raw = read_source(root, root.parent, _COST_SOURCE)
    if len(raw) != asset["bytes"] or sha256(raw).hexdigest() != asset["sha256"]:
        raise ValueError("Q60_CROSS_MIGRATION_SOURCE_DRIFT:" + _COST_SOURCE)
    result: dict[str, JsonValue] = {}
    for span in sql_spans(raw):
        unit = order.Unit("candidate", _COST_SOURCE, span.start, span.end, raw[span.start:span.end], "evidence_only")
        description = order.describe(unit)
        if description.creates and description.kind == "function":
            result[description.key] = {"source": _COST_SOURCE, "asset_bytes": len(raw),
                "asset_sha256": asset["sha256"], "selector": [span.start, span.end],
                "sha256": sha256(unit.raw).hexdigest(), "installation_authorized": False}
    return result


def _document(root: Path, name: str, digest: str) -> dict[str, JsonValue]:
    """参数为根、清单路径与独立摘要；返回固定对象；字节漂移、重复键或形状错误抛 ValueError。"""
    raw = (root / name).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Q60_CROSS_MIGRATION_SOURCE_DRIFT:" + name)
    value: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(value, dict):
        raise ValueError("Q60_CROSS_MIGRATION_DOCUMENT_REQUIRED")
    return value


def build_manifest(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回全部未解决 ACL 的前置计划；固定来源漂移或形状错误抛异常，不访问数据库。"""
    proof = _document(root, _PROOF, _PROOF_SHA)
    base = _document(root, _BASE, _BASE_SHA)
    excluded = _excluded_creators(root, base)
    steps = {order.text_value(step["id"]): step for step in order.rows(base, "steps")}
    objects = {order.text_value(step["id"]): step["object"] for step in order.rows(base, "steps")}
    entries: list[JsonValue] = []
    for entry in order.rows(proof, "entries"):
        if entry["resolved_acl"] is True:
            continue
        step = steps[order.text_value(entry["id"])]
        targets: list[JsonValue] = []
        for target in order.rows(entry, "object_proofs"):
            if target["verified"] is True:
                continue
            identity = order.text_value(target["object"])
            kind, signature = identity.split(":", 1)
            candidates = target["later_candidates"]
            if not isinstance(candidates, list):
                raise ValueError("Q60_CROSS_MIGRATION_CANDIDATES_REQUIRED")
            creators = [objects[order.text_value(candidate)] for candidate in candidates]
            mode = ("closed_target_set_required" if kind == "function_wildcard" else
                    "requires_graph_revision" if candidates else
                    "external_migration_required" if identity in excluded else "creator_evidence_required")
            targets.append({"identity": identity, "probe": "to_regprocedure" if kind == "function" else
                            "to_regnamespace" if kind == "schema" else
                            "closed_set_not_available" if kind == "function_wildcard" else "to_regclass",
                            "signature": signature, "decision": mode,
                            "candidate_steps": candidates, "candidate_objects": creators,
                            "excluded_source_creator": excluded.get(identity),
                            "external_installer_authority": None,
                            "presence_is_authority_proof": False, "validation_status": "not_run"})
        entries.append({"id": entry["id"], "source": step["source"], "selector": step["selector"],
                        "sql_sha256": step["sha256"], "original_missing": entry["missing"],
                        "unresolved_retained": True, "targets": targets,
                        "role_and_other_acl_obligations_retained": True})
    return {"format": "DAYU_Q60_CROSS_MIGRATION_PRECONDITIONS_V1",
            "base": {"path": _BASE, "sha256": _BASE_SHA},
            "acl_proof": {"path": _PROOF, "sha256": _PROOF_SHA},
            "decision": "b: explicit external prerequisites; internal later creators require a new graph",
            "self_contained": False, "installable": False, "live_acl_verified": False,
            "unresolved_acl": len(entries), "unresolved_removed": 0,
            "failure_policy": {"missing_object": "Q60_CROSS_MIGRATION_PRECONDITION_MISSING:<step>:<identity>",
                               "unbounded_target_set": "Q60_CROSS_MIGRATION_CLOSED_SET_REQUIRED:<step>",
                               "any_failure": "rollback_entire_root_transaction",
                               "presence_does_not_clear_unresolved": True},
            "source_interpretation": {
                "sealed_objects": "six views are already declared by a152:s0001..0006, after a151 ACL; not missing tables",
                "provider_objects": "excluded CREATE bodies are in cost-provider-functions.sql; staged O31 checks prerequisites, not their CREATE provider",
                "external_installation": "formal upstream installer and authority evidence still required; no diagnostic bootstrap"},
            "entries": entries}


def validate_manifest(raw: bytes, root: Path) -> dict[str, JsonValue]:
    """参数为候选清单字节和根；返回源码重算清单；任何字段、诊断、顺序或规范编码漂移抛 ValueError。"""
    expected = build_manifest(root)
    if raw != order.render_order(expected).encode():
        raise ValueError("Q60_CROSS_MIGRATION_MANIFEST_DRIFT")
    return expected


def main() -> None:
    """参数取自只读 CLI；返回无并打印或校验清单；来源或清单漂移抛异常，绝不执行 SQL。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-manifest", action="store_true")
    arguments = parser.parse_args()
    if arguments.print_manifest:
        print(order.render_order(build_manifest(ROOT)), end="")
    else:
        result = validate_manifest((ROOT / MANIFEST).read_bytes(), ROOT)
        print(f"Q60_CROSS_MIGRATION: unresolved_acl={result['unresolved_acl']} retained; "
              "self_contained=false; installable=false; no SQL/database")


if __name__ == "__main__":
    main()
