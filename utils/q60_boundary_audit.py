"""离线复算 S4 六类裁定、原字节与逐项缺证账；不连接 PG、不执行生成器或 SQL。"""

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.boundary import (
    CATEGORY_CHECKS, COMMON_CHECKS, Category, Obligation, Status,
)
from utils.build_q60_formal_inputs import read_source
from utils.check_q60_install_order import rows, text_value
from utils.q60_pg16_ast import array, record

ROOT = Path(__file__).resolve().parents[1]
BASE = "docs/plans/q60-formal-20261125/"
DECISIONS = "docs/plans/q60-owner-decisions-20261126/"
OUTPUT = "docs/plans/q60-original-bytes-install-20261126/boundary-evidence.md"
PINS = {
    "dependency-closed-run-v5.json": "5ec10de3bf14d1a9aa8d3dffbbea84ce504d00f9ed40da1e82ea3c02ef61cbef",
    "dependency-closed-run-v6.json": "ecceed31ebbac60547a525162006757117ae2006ebbeacef1f4b70e8110c4c16",
    "body-order-f0-provided-v1.json": "c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680",
    "install-order-f0-provided-v1.json": "21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8",
    "generated-selectors-v1.json": "c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c",
}
GROUPS = (
    (Category.GENERATED, "generated", "generated", 13),
    (Category.CONTROL, "unparsed", "group-1-unparsed", 45),
    (Category.CONFLICT, "implementation_conflict", "group-2-implementation-conflicts", 12),
    (Category.EXTENSION, "extension", "extension", 4),
    (Category.DCL, "acl", "cross-migration-acl", 5),
    (Category.DEPENDENCY, "", "remaining-blockers", 39),
)
RULING_NUMBERS = {Category.CONTROL: 1, Category.CONFLICT: 2, Category.GENERATED: 3,
                  Category.EXTENSION: 4, Category.DCL: 5, Category.DEPENDENCY: 6}
_EXTERNAL_DELIVERY = (
    "部署方须交付名称、精确版本、PG/包摘要、schema、owner、完整成员/签名/扩展归属、"
    "raw及有效ACL/grantor/option、角色成员、独立交付回执；Q60不执行CREATE/UPDATE EXTENSION"
)
_REQUIREMENTS: dict[Category, str] = {
    Category.GENERATED: "预生成SQL双重独立语义核验；spec/generator/bundle/CREATE+OWNER+REVOKE摘要；编码/NULL/字段顺序正反例",
    Category.CONTROL: "固定原文；精确允许目录差集；callee闭包、角色属性/成员、实际前后像；复杂手术单独签发",
    Category.CONFLICT: "基线优先；后继必要性单组签发；消费者闭包；原writer不变；guard DO紧邻/ABI/触发器配对",
    Category.EXTENSION: _EXTERNAL_DELIVERY + "；两排他约束验opclass/operator绑定；P1完整屏障",
    Category.DCL: "原DCL不改；创建来源/完整签名/OID/owner；原执行时全集；后建函数明确revoke；最终raw/有效ACL",
    Category.DEPENDENCY: "提供方名称/完整签名、原路径、包版本摘要、owner/ACL；消费时绑定；动态有限全集或延期角色可达",
}


@dataclass(frozen=True)
class AuditRow:
    """离线原件核验结果与保守义务；不是 PG 验收回执。"""

    obligation: Obligation
    source: str
    selector: str
    details: str
    prework: str


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为解码键值；返回不重复对象；重复键抛 ValueError。"""
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Q60_BOUNDARY_DUPLICATE_KEY")
        result[key] = value
    return result


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为原始 JSON；返回对象；编码/形状/重复键错误传播。"""
    return record(json.loads(raw, object_pairs_hook=_unique))


def _issues(row: dict[str, JsonValue]) -> frozenset[str]:
    """参数为 blocked 项；返回全部问题标签；错误结构抛 ValueError。"""
    return frozenset(text_value(tag) for item in rows(row, "static_issues") for tag in array(item["issues"]))


def _headings(text: str) -> dict[str, str]:
    """参数为前置材料；返回原 ID 到逐条章节；重复 ID 抛 ValueError。"""
    result: dict[str, str] = {}
    for match in re.finditer(r"^### ([^\s]+) — [^\n]+\n(.*?)(?=^### |^## |\Z)", text, re.M | re.S):
        identity = match[1]
        if identity in result:
            raise ValueError("Q60_BOUNDARY_PREWORK_DUPLICATE")
        result[identity] = match[0]
    return result


def _selection(root: Path, reference: dict[str, JsonValue], generated: dict[str, JsonValue] | None) -> tuple[str, str]:
    """参数为根、原来源及可选生成规格；返回摘要和区间；字节或规格漂移抛 ValueError。"""
    path = text_value(reference["source"])
    raw = read_source(root, root.parent, path)
    if len(raw) != reference["asset_bytes"] or sha256(raw).hexdigest() != reference["asset_sha256"]:
        raise ValueError("Q60_BOUNDARY_ASSET_DRIFT:" + path)
    expected = text_value(reference["sha256"])
    if generated is not None:
        spec = record(generated["specification"])
        selector = array(spec["source_byte_selector"])
        expected_spec = text_value(spec["entry_sha256"])
        bundle = record(record(generated["generation"])["bundle_pin"])
        if bundle["sha256"] != expected or [action["kind"] for action in rows(generated, "actions")] != [
                "CREATE FUNCTION", "ALTER OWNER", "REVOKE"]:
            raise ValueError("Q60_BOUNDARY_GENERATED_ACTIONS")
    else:
        selector = array(reference["selector"])
        expected_spec = expected
    if len(selector) != 2:
        raise ValueError("Q60_BOUNDARY_SELECTOR")
    start, end = selector
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("Q60_BOUNDARY_SELECTOR")
    if sha256(raw[start:end]).hexdigest() != expected_spec:
        raise ValueError("Q60_BOUNDARY_SOURCE_DRIFT")
    return expected, f"[{start},{end})" + (" JSON规格，SQL待独立签发" if generated else "")


def _verify_dependency(chapter: dict[str, JsonValue], graph: dict[str, JsonValue], identity: str) -> None:
    """参数为前置章节、固定图及ID；返回无；任一引用边被增删或改写抛 ValueError。"""
    for key in ("external_preconditions", "reference_scope_unresolved", "deferred_presence_blockers",
                "deferred_presence_requirements"):
        expected = [row for row in rows(graph, key) if row.get("consumer") == identity]
        if chapter.get(key, []) != expected:
            raise ValueError("Q60_BOUNDARY_DEPENDENCY_DRIFT:" + identity)


def audit(root: Path = ROOT) -> tuple[AuditRow, ...]:
    """参数为工作树根；返回六类118条核验账；输入pin、逐ID或计数不一致抛 ValueError。"""
    documents: dict[str, dict[str, JsonValue]] = {}
    for name, digest in PINS.items():
        raw = (root / BASE / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Q60_BOUNDARY_INPUT_DRIFT:" + name)
        documents[name] = _document(raw)
    v5, v6 = (documents[f"dependency-closed-run-v{version}.json"] for version in (5, 6))
    if v5["blocked"] != v6["blocked"]:
        raise ValueError("Q60_BOUNDARY_REPORT_DIFFERENCE")
    policy = {text_value(step["id"]): step for step in rows(documents["install-order-f0-provided-v1.json"], "steps")}
    generated = {text_value(unit["id"]): unit for unit in rows(documents["generated-selectors-v1.json"], "units")}
    generator = record(documents["generated-selectors-v1.json"]["generator"])
    generator_raw = (root / text_value(generator["path"])).read_bytes()
    if len(generator_raw) != generator["bytes"] or sha256(generator_raw).hexdigest() != generator["sha256"]:
        raise ValueError("Q60_BOUNDARY_GENERATOR_DRIFT")
    result: list[AuditRow] = []
    other_tags = frozenset(tag for _, tag, _, _ in GROUPS if tag)
    for category, tag, filename, count in GROUPS:
        prework_path = DECISIONS + "prework/" + filename + ".md"
        headings = _headings((root / prework_path).read_text())
        selected = [row for row in rows(v6, "blocked")
                    if (tag in _issues(row) if tag else not _issues(row) & other_tags)]
        if len(selected) != count or {text_value(row["id"]) for row in selected} != headings.keys():
            raise ValueError("Q60_BOUNDARY_COVERAGE:" + filename)
        for row in selected:
            identity = text_value(row["id"])
            step = policy[identity]
            reference = record(step["source_reference"])
            if identity == "barrier:p1-complete":
                source_sha = PINS["body-order-f0-provided-v1.json"]
                selector = "无SQL；绑定完整P1屏障图摘要"
                source_path = BASE + "body-order-f0-provided-v1.json"
                target = "barrier:p1-complete"
            else:
                source_sha, selector = _selection(root, reference, generated.get(identity))
                source_path = text_value(reference["source"])
                target = text_value(step["object"])
            chapter = headings[identity]
            pending = Status.SIGNOFF
            if (category == Category.EXTENSION and identity == "a015:p0002"
                    or identity == "a100:s0003"
                    or category == Category.DEPENDENCY and "external_precondition" in _issues(row)
                    and identity not in ("a108:s0002", "a042:s0002")):
                pending = Status.EXTERNAL
            # 不猜测运行通过：全部前置材料均明确声明真实 PG 尚未核实。
            disposition = re.search(r"^- 处置：(.*?)$", chapter, re.M)
            embedded = re.search(r"```json\n(.*?)\n```", chapter, re.S)
            detail = disposition[1] if disposition else ""
            if embedded and category == Category.DEPENDENCY:
                dependency = _document(embedded[1].encode())
                _verify_dependency(dependency, documents["body-order-f0-provided-v1.json"], identity)
                detail = text_value(dependency["triage"]) + "；"
            blocker = detail + "缺逐项独立签发及真实PG正例/错语义负例/整根恢复、原锁F0/0010/I/M3准入与保护面证据"
            obligation = Obligation(identity, category, source_sha,
                                    DECISIONS + "rulings.md；第" + str(RULING_NUMBERS[category]) + "条A",
                                    target, COMMON_CHECKS | CATEGORY_CHECKS[category], pending, blocker)
            details = chapter
            if category == Category.DCL:
                match = re.search(r"```json\n(.*?)\n```", chapter, re.S)
                if match is None:
                    raise ValueError("Q60_BOUNDARY_ACL_PREWORK")
                details = text_value(_document(match[1].encode())["original_sql"])
                if sha256(details.encode()).hexdigest() != source_sha:
                    raise ValueError("Q60_BOUNDARY_ACL_SOURCE_DRIFT")
            result.append(AuditRow(obligation, source_path, selector, details, prework_path))
    return tuple(result)


def _cell(text: str) -> str:
    """参数为单元格；返回安全单行 Markdown；无预期异常。"""
    return text.replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def render(items: tuple[AuditRow, ...], root: Path = ROOT) -> str:
    """参数为核验账及根；返回逐项证据表；读取材料失败传播；不写磁盘。"""
    lines = [
        "# Q60 S4 裁定边界证据清单",
        "",
        "此表由 `python -m utils.q60_boundary_audit` 离线复算；原片段/生成规格字节已核，P1屏障绑定图摘要；静态可读不等于已验收。",
        "installable=false；live_acl_verified=false。离线入口不执行SQL；未改固定SQL/F0/ACL/writers、分派或历史pins。",
        "本表不是安装签发：当前全部条目缺真实原前沿验收；专属PG测试在合成目录执行两条原通配DCL，验证边界检查器拒绝能力。",
        "",
        "## 六类状态（可解除 / 需外部交付 / 待签发）",
        "",
        "| 类别 | 总数 | 可解除 | 需外部交付 | 待签发 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for category, _, _, count in GROUPS:
        counter = Counter(item.obligation.pending for item in items if item.obligation.category == category)
        lines.append(f"| {category.value} | {count} | 0 | {counter[Status.EXTERNAL]} | {counter[Status.SIGNOFF]} |")
    lines += [
        "",
        "## 计数口径与来源",
        "",
        "任务38写39依赖含30外部前置；原裁定README/prework与固定v5/v6逐ID均为25 external_precondition、"
        "11 reference_scope_unresolved、3 deferred_presence_unavailable。30不是此39项中可复算的互斥计数，保留口径阻断。",
        "其中a108:s0002/a042:s0002有已知本地DO候选，不一律改成external=true；"
        "其余23项先列外部待交付/确认，不声称已穷尽本地生产者。",
        "扩展4标签中只有a015:p0002是扩展交付，另外两条是排他约束、一个是P1屏障。"
        "a100:s0003虽属控制类，uuid-ossp仍列部署交付，不漏掉实际扩展。",
        "",
        "| 固定输入 | SHA-256 |",
        "| --- | --- |",
    ]
    lines += [f"| {name} | `{digest}` |" for name, digest in PINS.items()]
    lines += ["", "以下材料摘要绑定本次离线账；历史运行body_order摘要不替换为当前图摘要。", ""]
    for path in (DECISIONS + "rulings.md",) + tuple(DECISIONS + "prework/" + name + ".md" for _, _, name, _ in GROUPS):
        lines.append(f"- `{path}`：`{sha256((root / path).read_bytes()).hexdigest()}`")
    lines += [
        "", "## 部署扩展交付合同", "",
        "| 名称 | schema | 版本/owner/成员/ACL/包摘要 |", "| --- | --- | --- |",
        "| btree_gist | public | 全部待部署方交付；含GiST opclass/operator/family/support函数绑定 |",
        "| uuid-ossp | dayu_ineligible_identity | 全部待部署方交付；含uuid_generate_v5(uuid,text)扩展归属 |",
        "", _EXTERNAL_DELIVERY + "。a132:s0004允许的精确成员ACL转移须列入交付契约，其它转移未授权。",
        "", "## 逐项证据", "",
        "共同所需：固定原件；真实原锁/F0/0010/I/M3；正例、错语义负例、整根恢复；owner/有效ACL；"
        "writer不变、保护表零写尝试。每条的来源与完整前置设计可从链接读回。", "",
        "| ID | 类别 | 裁定依据 | 目标/完整签名 | 原来源与selector；SQL SHA-256 | 所需证据 | 当前状态 | 阻塞原因 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        o = item.obligation
        lines.append("| " + " | ".join(_cell(value) for value in (
            o.identity, o.category.value,
            f"[第{RULING_NUMBERS[o.category]}条A](../q60-owner-decisions-20261126/rulings.md)；"
            f"[{item.prework.split('/')[-1]}](../q60-owner-decisions-20261126/prework/{item.prework.split('/')[-1]})",
            o.target, f"{item.source} {item.selector}；{o.source_sha256}", _REQUIREMENTS[o.category],
            o.pending.value, o.blocker)) + " |")
    lines += ["", "## 五条原DCL的签名、时点全集与owner账", ""]
    for item in items:
        if item.obligation.category != Category.DCL:
            continue
        lines += [f"### {item.obligation.identity}", "", "```sql", item.details.strip(), "```", "",
                  "签名/目标以上述原DCL为准；实际OID、owner及执行时全集：未取得真实前沿证据。"
                  "两个helper须证明a108:s0001/a042:s0001真实DO创建来源；UUID须核扩展成员及受授角色来源。"
                  "ALL FUNCTIONS须在该DCL紧前枚举全部重载并封存完整定义/owner/config/raw ACL，"
                  "执行后及最终再枚举；后建函数逐签名显式revoke与最终有效权限缺一继续阻断。", ""]
    lines += ["## guard与DO邻接验收", "",
              "固定链：a083:s0012 → a086:s0032 → a086:s0033 → a097:s0030 → a097:s0031 → a113:s0030 → a113:s0031。",
              "三组DO/替换必须在完整动作日志中紧邻；每次前像等于严格前一版本后像；"
              "指纹涵盖正文/ABI/owner/config/ACL/ALWAYS触发器及pairing绑定。当前真实日志/前后像未签发。",
              "复杂目录手术a102:s0008/a108:s0001/a114:s0018继续逐项签发允许差集；"
              "受限角色、断言、安装DO也不可因静态候选可读而放行。",
              "", "## 39依赖逐边原始证据（含外部、动态与延期）", "",
              "以下逐边保留原字段；external_preconditions合计71条引用边、33个(kind,name)身份，"
              "名称线索不是完整重载绑定证明，不能以任一边数冒充30条外部交付。"]
    chapters = _headings((root / DECISIONS / "prework/remaining-blockers.md").read_text())
    for item in items:
        if item.obligation.category == Category.DEPENDENCY:
            chapter = chapters[item.obligation.identity]
            embedded = re.search(r"```json\n(.*?)\n```", chapter, re.S)
            if embedded is None:
                raise ValueError("Q60_BOUNDARY_DEPENDENCY_PREWORK")
            source = _document(embedded[1].encode())
            evidence: dict[str, JsonValue] = {"id": item.obligation.identity}
            for key in ("external_preconditions", "reference_scope_unresolved", "deferred_presence_blockers",
                        "deferred_presence_requirements", "triage"):
                if key in source:
                    evidence[key] = source[key]
            lines += [f"### {item.obligation.identity}", "", "```json",
                      json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")), "```", ""]
    return "\n".join(lines) + "\n"


def main() -> None:
    """参数来自命令行；默认输出证据表，--write只允许写指定新清单；输入漂移/写入错误传播。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    content = render(audit())
    if args.write:
        (ROOT / OUTPUT).write_text(content)
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
