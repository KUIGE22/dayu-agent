"""I2 当前来源重放与49项静态结算；保留 v1–v5 字节和全部运行未验义务。"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_pending_obligations as previous
from utils import q60_body_calls as calls
from utils import q60_body_pg_analysis_2 as scalar
from utils import q60_body_relational as relational
from utils import q60_obligations_v6_pins as pins
from utils.q60_body_contract import SourceSpan
from utils.q60_pg16_ast import array, record
from utils.q60_post_create import compile_function_source
from utils.run_q60_dependency_closed import _unit_source
from utils.check_q60_install_order import tokens

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = Path("docs/plans/q60-formal-20261125")
REPORT = _DIRECTORY / "runtime-obligations-v6.json"
_BASELINE = Path("docs/plans/q60-body-verifier-20261126/i0-2-report.md")
_TOTAL = 49
_INTEGER_NAMES = frozenset(("pg_catalog.bool", "pg_catalog.int2", "pg_catalog.int4", "pg_catalog.int8"))


def _sources(root: Path) -> tuple[tuple[str, bytes], ...]:
    """参数为仓库根；返回固定 v6 停止后49份 SQL 原字节；缺项/坏来源抛异常，不连接 PG。"""
    runtime = record(json.loads((root / _DIRECTORY / "dependency-closed-run-v6.json").read_bytes()))
    graph = record(json.loads((root / _DIRECTORY / "body-order-f0-provided-v1.json").read_bytes()))
    order = record(json.loads((root / _DIRECTORY / "install-order-f0-provided-v1.json").read_bytes()))
    steps = {str(record(row)["id"]): record(row) for row in array(order["steps"])}
    result: list[tuple[str, bytes]] = []
    for value in array(runtime["not_run_after_stop_units"]):
        members = tuple(str(v) for v in array(record(value)["members"]))
        for identity in members:
            step = steps[identity]
            if step["object_type"] != "function":
                continue
            source, _ = _unit_source(root, graph, step, members, steps)
            if tokens(source)[:2] == ("create", "function") and compile_function_source(source).language == "sql":
                result.append((identity, source))
    if len(result) != _TOTAL or len({identity for identity, _ in result}) != _TOTAL:
        raise ValueError("Q60_I2_SOURCE_SET_DRIFT")
    return tuple(result)


def static_settlement(root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为仓库根；重新核对49份原文和现有语义门禁，返回静态结算；摘要/集合漂移抛 ValueError。"""
    baseline = dict(re.findall(r"\| (a\d+:s\d+) \|[^\n]*?`([0-9a-f]{64})`", (root / _BASELINE).read_text()))
    rows: list[JsonValue] = []
    counts: Counter[str] = Counter()
    for identity, source in _sources(root):
        digest = sha256(source).hexdigest()
        if baseline.get(identity) != digest:
            raise ValueError("Q60_I2_ORIGINAL_SHA_DRIFT:" + identity)
        specification = compile_function_source(source)
        body = specification.body.encode()
        start = source.index(body)
        span = SourceSpan(start, start + len(body))
        category = "JSONB字面量"
        accepted = True
        reason = "I0-2 原字节和显式 JSONB 字面量闭域保持不变"
        source_gate = ""
        try:
            scalar.source_nodes(source, span)
        except ValueError as error:
            accepted = False
            source_gate = str(error)
            category = ("FuncCall" if "源节点 FuncCall" in source_gate else
                "关系/重写/RLS或多语句" if "关系/重写/RLS" in source_gate else source_gate)
            if specification.returns_set:
                reason = "语义未实现：SETOF/TABLE 返回描述"
            elif specification.result not in _INTEGER_NAMES:
                reason = "语义未实现：非整数/布尔单标量返回 " + specification.result
            elif any(value not in _INTEGER_NAMES for value in specification.input_types):
                reason = "语义未实现：非闭域输入 " + ",".join(specification.input_types)
            else:
                reason = "语义未实现：" + source_gate
        probe = ""
        try:
            if category == "FuncCall":
                calls.source_nodes(source, span, allow_user_calls=True)
            elif category == "关系/重写/RLS或多语句":
                relational.source_nodes(source, span)
        except ValueError as error:
            probe = str(error)
        counts[category] += 1
        rows.append({"id": identity, "sha256": digest, "category": category,
            "accepted_static": accepted, "reason": reason, "original_source_gate": source_gate,
            "i2_source_gate": probe, "sql_executed": False,
            "provenance_status": "not_required" if accepted else "not_executed_not_claimed_certified"})
    return {"scope": "static_only_no_original_SQL_or_predecessors_executed", "total": len(rows),
        "source_sha_equal": len(rows), "cumulative_static_pass": sum(record(row)["accepted_static"] is True for row in rows),
        "call_unlocked": 0, "relation_unlocked": 0, "categories": dict(counts), "rows": rows}


def build_report(root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为根；按独立固定 pins 重算 v5 义务并增加 I2 来源和静态结算；漂移拒绝，不自签、不读数据库。"""
    for path, (size, digest) in pins.SOURCE_PINS.items():
        raw = (root / path).read_bytes()
        if (len(raw), sha256(raw).hexdigest()) != (size, digest):
            raise ValueError("Q60_OBLIGATION_INPUT_DRIFT:" + path)
    report = previous.validate_report((root / previous._V5_REPORT).read_bytes(), root)
    report = dict(report)
    report["format"] = "DAYU_Q60_RUNTIME_OBLIGATIONS_V6"
    report["historical_snapshots"] = array(report["historical_snapshots"]) + [{
        "path": previous._V5_REPORT, "sha256": previous.v5_pins.REPORT_SHA256,
        "validation_scope": "historical_pinned_snapshot_and_v5_source_replay"}]
    report["input_pins"] = array(report["input_pins"]) + [
        {"path": path, "bytes": size, "sha256": digest} for path, (size, digest) in sorted(pins.SOURCE_PINS.items())]
    report["i2_static_settlement"] = static_settlement(root)
    report["source_update_scope"] = "task28 I2 正文入口认证用户前驱；保留原语义检查、全部767义务及运行未验状态"
    report["i2_source_changes"] = [
        {"path": path, "old": {"bytes": old[0], "sha256": old[1]},
         "new": {"bytes": pins.SOURCE_PINS[path][0], "sha256": pins.SOURCE_PINS[path][1]},
         "reason": "仅增加真实登记来源；完整树/ABI/权限/重写/回滚检查不放宽"}
        for path, old in sorted(pins.PREDECESSOR_PINS.items())]
    return report


def validate_report(raw: bytes, root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为报告字节和根；返回独立重算结果；报告摘要或规范字节不一致抛 ValueError。"""
    if sha256(raw).hexdigest() != pins.REPORT_SHA256:
        raise ValueError("Q60_OBLIGATION_REPORT_PIN_DRIFT")
    expected = build_report(root)
    if raw != previous.order.render_order(expected).encode():
        raise ValueError("Q60_OBLIGATION_REPORT_DRIFT")
    return expected


def main(argv: list[str] | None = None) -> int:
    """参数为可选命令行参数；打印计数或完整报告，返回零；任何来源/报告漂移抛异常，不写文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-report", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.print_report:
        print(previous.order.render_order(build_report()), end="")
    else:
        report = validate_report((_ROOT / REPORT).read_bytes())
        print(json.dumps({"counts": report["counts"], "static": record(report["i2_static_settlement"])["cumulative_static_pass"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
