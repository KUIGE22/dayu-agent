"""独立重放转换规则，验证 P-REAL 草案与源文件的差异恰好等于声明的变更。

与 `workspace/tmp/preal_transform.py` 不共享任何代码：规则在此处重新声明，
因此本脚本检查的是「磁盘上的文件」是否符合「声明的规则」，而不是生成器
是否自洽。

参数：无。
返回：无。全部检查通过时退出码 0，否则打印失败项并退出码 1。
异常：源文件或输出文件缺失时抛出。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import TypeAlias, cast

JsonValue: TypeAlias = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]

ROOT = Path(__file__).resolve().parents[4]
SRC_DIR = ROOT / "docs/plans/shadow-execution-owner-20261114"
OUT_DIR = ROOT / "docs/reviews/g3-profile-mutual-recognition-20261123/preal-install"

HEADER_LINES = 5

FILES = (
    ("staged-o20-b1-recovery-registration.sql", "preal-o20-recovery-registration.sql"),
    ("staged-o20-recovery-event-evidence.sql", "preal-o20-recovery-event-evidence.sql"),
    ("staged-o20-q32-binding-reader.sql", "preal-o20-q32-binding-reader.sql"),
    ("staged-o20-consume-locks.sql", "preal-o20-consume-locks.sql"),
    ("staged-o20-consume-send-authority.sql", "preal-o20-consume-send-authority.sql"),
    ("staged-o20-consumed-send-intent-binding.sql", "preal-o20-consumed-send-intent-binding.sql"),
    ("staged-o20-consume-dispatch-codec.sql", "preal-o20-consume-dispatch-codec.sql"),
    ("staged-o20-host-projection-consume-guard.sql", "preal-o20-host-projection-consume-guard.sql"),
    ("staged-o30-consumed-research-result.sql", "preal-o30-consumed-research-result.sql"),
)

INSTALL_ORDER = (
    "preal-o20-recovery-registration.sql",
    "preal-o20-recovery-event-evidence.sql",
    "preal-o20-consumed-send-intent-binding.sql",
    "preal-o20-q32-binding-reader.sql",
    "preal-o20-consume-locks.sql",
    "preal-o20-consume-dispatch-codec.sql",
    "preal-o20-consume-send-authority.sql",
    "preal-o20-host-projection-consume-guard.sql",
    "preal-o30-consumed-research-result.sql",
)

WHOLE_LINE = (
    (
        "-- B1 只在独占合成数据库的安装事务中执行。",
        "-- P-REAL 只在独占生产数据库的安装事务中执行。",
    ),
    (
        "-- Staged O20 recovery evidence. Install transactionally after B1 registration.",
        "-- O20 recovery evidence. Install transactionally after P-REAL registration.",
    ),
    (
        "-- Owner-only lock and read boundary for staged O20 consumption.",
        "-- Owner-only lock and read boundary for O20 consumption.",
    ),
    (
        "-- Owner-only staged four-write primitive. Install after the lock, binding and C9 assets.",
        "-- Owner-only four-write primitive. Install after the lock, binding and C9 assets.",
    ),
    (
        "-- Install transactionally after the original Q30, B1 registration and staged recovery event reader.",
        "-- Install transactionally after the original Q30, P-REAL registration and recovery event reader.",
    ),
    ("    PRIMARY KEY (singleton),", "    PRIMARY KEY (tenant_id),"),
)

DROPPED_LINES = (
    "    singleton boolean NOT NULL CHECK (singleton IS TRUE),",
    "    UNIQUE (installation_id),",
)

SUBSTRINGS = (
    ("l.singleton AND ", ""),
    (
        "t.tgrelid='dayu_platform.agent_research_invocations'::regclass",
        "t.tgrelid=to_regclass('dayu_platform.agent_research_invocations')",
    ),
    ("PERFORM l.singleton FROM", "PERFORM l.tenant_id FROM"),
    ("GRANT UPDATE (singleton) ON", "GRANT UPDATE (tenant_id) ON"),
    (
        "CHECK (profile = 'ISOLATED_B1_FIXTURE_ONLY')",
        "CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$')",
    ),
    (
        "l.profile = 'ISOLATED_B1_FIXTURE_ONLY'",
        "l.profile ~ '^DAYU_PRODUCTION_V[0-9]+$'",
    ),
    ("staged_o20_b1", "o20_f_runtime"),
    ("staged_o20_host_relay", "o20_host_relay"),
    ("staged_o20_job_recovery", "o20_job_recovery"),
    ("B1_INSTALL_PREDECESSOR_INVALID", "PREAL_INSTALL_PREDECESSOR_INVALID"),
    ("B1_INSTALL_ACL_INVALID", "PREAL_INSTALL_ACL_INVALID"),
    ("B1_SCOPE_DENIED", "PREAL_SCOPE_DENIED"),
    ("B1_TX_MODE", "PREAL_TX_MODE"),
    ("B1_SOURCE_INTEGRITY", "PREAL_SOURCE_INTEGRITY"),
    ("B1_INPUT_INVALID", "PREAL_INPUT_INVALID"),
    ("B1_IMMUTABLE", "PREAL_IMMUTABLE"),
)

FORBIDDEN = (
    "staged_o20_b1",
    "staged_o20_host_relay",
    "staged_o20_job_recovery",
    "ISOLATED_B1_FIXTURE_ONLY",
    "B1_SCOPE_DENIED",
    "B1_TX_MODE",
    "B1_SOURCE_INTEGRITY",
    "B1_INPUT_INVALID",
    "B1_IMMUTABLE",
    "B1_INSTALL_ACL_INVALID",
    "B1_INSTALL_PREDECESSOR_INVALID",
    "singleton",
)

KEPT = (
    "staged_o20_consumed_send_intent_bindings_v1",
    "staged_o20_no_send_guards_v1",
    "staged_q30_dispatch_v1",
)

HEX64 = re.compile(r"[0-9a-f]{64}")


def _expected_body(src_text: str) -> str:
    """按声明规则计算源文件应转换成的目标正文。

    参数:
        src_text: 源文件全文。
    返回:
        期望的目标文件正文（不含文件头）。
    异常:
        无。
    """
    out: list[str] = []
    for line in src_text.split("\n"):
        if line in DROPPED_LINES:
            continue
        for src, dst in WHOLE_LINE:
            if line == src:
                line = dst
        for src, dst in SUBSTRINGS:
            line = line.replace(src, dst)
        out.append(line)
    return "\n".join(out)


def _source_substitutions(src_text: str) -> dict[str, int]:
    """独立统计清单约定的子串替换与整行删除次数。

    参数:
        src_text: 源 SQL 全文。
    返回:
        非零规则计数；键与 manifest.substitutions 一致，整行替换由正文比对验证。
    异常:
        无。
    """
    counts: dict[str, int] = {}
    dropped = sum(line in DROPPED_LINES for line in src_text.split("\n"))
    if dropped:
        counts["<dropped>"] = dropped
    for source, replacement in SUBSTRINGS:
        count = src_text.count(source)
        if count:
            counts[f"{source} -> {replacement}"] = count
    return counts


def _manifest_files() -> dict[str, dict[str, JsonValue]]:
    """读取清单并按输出文件名索引条目。

    参数:
        无。
    返回:
        资产名称到清单条目的映射。
    异常:
        ValueError: JSON、清单格式、资产集合或安装顺序失配。
        OSError: 清单不可读取。
    """
    raw = cast(JsonValue, json.loads((OUT_DIR / "manifest.json").read_text(encoding="utf-8")))
    if not isinstance(raw, dict):
        raise ValueError("manifest 须为 JSON 对象")
    manifest = raw
    if manifest.get("status") != "DRAFT_NOT_ISSUED":
        raise ValueError("manifest.status 不是 DRAFT_NOT_ISSUED")
    install_order = manifest.get("install_order")
    if not isinstance(install_order, list) or install_order != list(INSTALL_ORDER):
        raise ValueError("manifest.install_order 与声明的依赖顺序不符")
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise ValueError("manifest.files 须为数组")

    by_output: dict[str, dict[str, JsonValue]] = {}
    for raw_entry in entries:
        if not isinstance(raw_entry, dict):
            raise ValueError("manifest.files 的条目须为对象")
        entry = raw_entry
        name = entry.get("output")
        if not isinstance(name, str) or name in by_output:
            raise ValueError("manifest.files 的输出名称失效或重复")
        by_output[name] = entry
    if set(by_output) != {out_name for _, out_name in FILES}:
        raise ValueError("manifest.files 与声明的资产集合不符")
    return by_output


def main() -> int:
    """执行全部静态检查。

    参数：无。
    返回：进程退出码，0 表示全部通过。
    异常：
        FileNotFoundError: 输入文件缺失。
    """
    try:
        entries = _manifest_files()
    except ValueError as error:
        print(f"失败: {error}")
        return 1

    failures: list[str] = []
    bodies: list[str] = []

    for src_name, out_name in FILES:
        source = (SRC_DIR / src_name).read_bytes()
        output = (OUT_DIR / out_name).read_bytes()
        src_text = source.decode("utf-8")
        out_text = output.decode("utf-8")
        source_sha256 = hashlib.sha256(source).hexdigest()
        entry = entries[out_name]
        if entry.get("source") != src_name or entry.get("source_sha256") != source_sha256:
            failures.append(f"{out_name}: 来源名称或摘要与 manifest 不符")
        if entry.get("output_sha256") != hashlib.sha256(output).hexdigest():
            failures.append(f"{out_name}: 输出摘要与 manifest 不符")
        if entry.get("source_lines") != len(src_text.split("\n")):
            failures.append(f"{out_name}: 来源行数与 manifest 不符")
        if entry.get("substitutions") != _source_substitutions(src_text):
            failures.append(f"{out_name}: 转换计数与 manifest 不符")

        out_parts = out_text.split("\n")
        if len(out_parts) <= HEADER_LINES:
            failures.append(f"{out_name}: 输出文件过短，无正文")
            continue
        header = out_parts[:HEADER_LINES]
        body = "\n".join(out_parts[HEADER_LINES:])
        if entry.get("output_body_lines") != len(body.split("\n")):
            failures.append(f"{out_name}: 输出正文行数与 manifest 不符")
        bodies.append(body)
        if header[2] != f"-- source-sha256: {source_sha256}":
            failures.append(f"{out_name}: 文件头来源摘要与实际来源不符")


        if header[1] != f"-- source: docs/plans/shadow-execution-owner-20261114/{src_name}":
            failures.append(f"{out_name}: 文件头 source 行不符")

        expected = _expected_body(src_text)
        if body != expected:
            # 定位首个不一致行，便于人工核对
            exp_lines = expected.split("\n")
            got_lines = body.split("\n")
            where = "长度不同"
            for i, (a, b) in enumerate(zip(exp_lines, got_lines)):
                if a != b:
                    where = f"第 {i} 行\n  期望: {a!r}\n  实际: {b!r}"
                    break
            failures.append(f"{out_name}: 正文与声明规则不一致（{where}）")

        for token in FORBIDDEN:
            if token in body:
                failures.append(f"{out_name}: 残留禁止标识 {token!r}")

        for digest in HEX64.findall(src_text):
            if body.count(digest) != src_text.count(digest):
                failures.append(f"{out_name}: 摘要常量 {digest[:12]}… 发生变动")

    all_body = "\n".join(bodies)
    for token in KEPT:
        if all_body.count(token) == 0:
            failures.append(f"保留标识 {token!r} 在整包中消失，疑为误改")

    print(f"已校验文件数: {len(bodies)}")
    if failures:
        print(f"失败 {len(failures)} 项:")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
