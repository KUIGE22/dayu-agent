"""S5 只读裁决：不移除候选包阻断，不把零块预检当作安装验收。"""

from collections import Counter
from hashlib import sha256
import json

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.bundle import BundleManifest, OriginalBlock
from dayu.investment.storage.q60_formal.executor import _validate_sources
from utils.q60_bundle_build import ROOT, build_bundle, summary
from utils.q60_boundary_audit import audit


def executable_subset(bundle: BundleManifest) -> tuple[OriginalBlock, ...]:
    """参数为原候选包；返回无未决项且依赖闭合的块；非法映射由包校验抛异常。

    发布级阻断尚存时没有获签发的子包；禁止删除 blocker 后送入正式执行器。
    """
    bundle.to_bytes()
    if bundle.blockers:
        return ()
    selected = {block.block_id: block for block in bundle.blocks if block.sql and not block.blockers}
    while True:
        rejected = {edge.consumer_block for edge in bundle.edges
                    if edge.consumer_block in selected and edge.provider_block not in selected}
        if not rejected:
            return tuple(block for block in bundle.blocks if block.block_id in selected)
        selected = {key: block for key, block in selected.items() if key not in rejected}


def preflight(bundle: BundleManifest) -> dict[str, JsonValue]:
    """参数为固定候选包；返回真实拒绝及许可结果；预检意外放行抛 AssertionError。"""
    digest = sha256(bundle.to_bytes()).hexdigest()
    try:
        _validate_sources(bundle, ROOT, digest)
    except ValueError as error:
        rejection = str(error)
    else:
        raise AssertionError("未签发包不应通过正式来源预检")
    obligations = audit()
    categories = Counter(row.obligation.category.value + ":" + row.obligation.pending.value for row in obligations)
    codes = Counter(blocker.code for blocker in bundle.blockers)
    report = summary(bundle)
    report.update({
        "status": "BLOCKED", "rejection": rejection,
        "subset_size": len(executable_subset(bundle)), "executed_blocks": 0,
        "successful_blocks": 0, "first_failure_ordinal": None,
        "first_failure_id": None, "first_failure_object": None,
        "first_failure_sqlstate": None, "first_failure_message": rejection,
        "boundary_counts": dict(categories), "blocker_codes": dict(codes),
        "live_acl_verified": False,
    })
    return report


def main() -> None:
    """参数无；输出离线阻断结果；原件漂移或包意外放行传播异常。"""
    print(json.dumps(preflight(build_bundle()), ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
