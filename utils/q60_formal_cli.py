"""Q60 原文执行器的离线发布预检入口；未接入 S4 检查器前不开放数据库安装命令。"""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.storage.q60_formal.executor import _validate_sources
from dayu.investment.storage.q60_formal.identity import load_expected, record
from utils.q60_bundle_build import ROOT, build_bundle, summary


def main(argv: list[str] | None = None) -> int:
    """参数为命令行参数；返回预检退出码；文件、摘要或来源异常传播，不读取数据库凭据。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args(argv)
    manifest = build_bundle(args.root)
    expected = load_expected(args.expected, args.expected_sha256)
    report = summary(manifest)
    report["manifest_sha256"] = sha256(manifest.to_bytes()).hexdigest()
    report["expected_sha256"] = expected.sha256
    report["database_execution"] = False
    report["installable"] = False
    report["live_acl_verified"] = False
    if record(json.loads(expected.payload)).get("source_sha256") != args.manifest_sha256:
        raise ValueError("Q60_EXECUTOR_EXPECTED_SOURCE_DRIFT")
    if report["manifest_sha256"] != args.manifest_sha256:
        raise ValueError("Q60_EXECUTOR_MANIFEST_DRIFT")
    if manifest.blockers:
        report["status"] = "blocked_unresolved_bundle"
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return 1
    _validate_sources(manifest, args.root, args.manifest_sha256)
    report["status"] = "source_verified_requires_S4_checks"
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
