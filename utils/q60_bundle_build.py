"""离线生成 Q60 原文候选包及全覆盖账；不连接数据库、不改旧图、不签发安装许可。"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
import json
from pathlib import Path
import re

from pglast.parser import ParseError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.q60_formal.bundle import (
    AssetPin, Blocker, BoundaryEvidence, BundleManifest, ByteRange, CoverageRange,
    Disposition, EdgeMapping, MemberMapping, ObjectCandidate, OriginalBlock, UnitMapping,
)
from utils import audit_q60_unparsed_surgery as surgery
from utils import q60_generated_selectors as generated
from utils.build_q60_formal_inputs import read_source
from utils.check_q60_install_order import rows, text_value, tokens
from utils.q60_pg16_ast import array, parse_statement, record

ROOT = Path(__file__).resolve().parents[1]
BASE = "docs/plans/q60-formal-20261125/"
GRAPH = BASE + "body-order-f0-provided-v1.json"
POLICY = BASE + "install-order-f0-provided-v1.json"
GRAPH_SHA = "c0a52a055903988b4011626b1a0f734f605f47bdf6a983916e282a80f6104680"
POLICY_SHA = "21a2166bcc9c3b5166137431469ffdeb60553d9bb2c39055be31e0aaa9573bd8"
UNIT_COUNT = 6898
MEMBER_COUNT = 6900
GENERATED_COUNT = 13
GENERATED_ACTION_COUNT = 39
GENERATED_ACTIONS_PER_UNIT = 3
FORMAT = "DAYU_Q60_ORIGINAL_BYTES_CANDIDATE_V1"
_OWNER_NODES = frozenset(("AlterOwnerStmt",))
_ACL_NODES = frozenset(("GrantStmt", "GrantRoleStmt", "AlterDefaultPrivilegesStmt"))
_CHECKPOINT_NODES = frozenset(("DoStmt", "CreateRoleStmt", "CreateExtensionStmt", "SelectStmt"))
_DECISIONS = "docs/plans/q60-owner-decisions-20261126/"
_CONFLICTS = BASE + "implementation-conflicts-v2.json"


@dataclass(frozen=True, slots=True)
class _Member:
    """离线构建期间的固定来源成员与边界分类。"""

    identity: str
    unit: str
    selector: ByteRange | None
    sql: bytes
    native: str
    object_kind: str
    object_identity: str
    disposition: Disposition
    reason: str
    issues: tuple[str, ...]


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为 JSON 键值对；返回唯一键对象；转义后重复键抛 ValueError。"""
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Q60_BUNDLE_DUPLICATE_KEY:" + key)
        result[key] = value
    return result


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为 UTF-8 JSON；返回对象；编码、重复键或非对象抛异常。"""
    return record(json.loads(raw, object_pairs_hook=_unique))


def _pin(path: str, raw: bytes) -> AssetPin:
    """参数为路径及全字节；返回来源身份；无预期异常。"""
    return AssetPin(path, len(raw), sha256(raw).hexdigest())


def _strings(value: JsonValue) -> tuple[str, ...]:
    """参数为文本数组；返回严格文本元组；错误类型抛 ValueError。"""
    return tuple(text_value(item) for item in array(value))


def _index(document: dict[str, JsonValue], key: str) -> dict[str, dict[str, JsonValue]]:
    """参数为对象和数组键；返回唯一 ID 索引；重复或空 ID 抛 ValueError。"""
    result: dict[str, dict[str, JsonValue]] = {}
    for row in rows(document, key):
        identity = text_value(row["id"])
        if not identity or identity in result:
            raise ValueError("Q60_BUNDLE_DUPLICATE_ID:" + identity)
        result[identity] = row
    return result


def _selection(reference: dict[str, JsonValue], sources: dict[str, bytes], root: Path) -> ByteRange:
    """参数为固定来源、已读缓存和根；返回核验的原字节区间；任一文件或区间漂移抛 ValueError。"""
    path = text_value(reference["source"])
    if path not in sources:
        sources[path] = read_source(root, root.parent, path)
    raw = sources[path]
    if len(raw) != reference["asset_bytes"] or sha256(raw).hexdigest() != reference["asset_sha256"]:
        raise ValueError("Q60_BUNDLE_ASSET_DRIFT:" + path)
    selector = array(reference["selector"])
    if len(selector) != 2:
        raise ValueError("Q60_BUNDLE_SELECTOR_INVALID")
    start, end = selector
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("Q60_BUNDLE_SELECTOR_INVALID")
    digest = sha256(raw[start:end]).hexdigest()
    if digest != reference["sha256"]:
        raise ValueError("Q60_BUNDLE_SELECTOR_DRIFT:" + path)
    return ByteRange(path, start, end, digest)


def _membership(graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> dict[str, str]:
    """参数为封存图和策略；返回全成员唯一归属；缺项、重复、原边/来源/商图不一致抛 ValueError。"""
    steps, raw, units = _index(policy, "steps"), _index(graph, "steps"), _index(graph, "execution_units")
    result: dict[str, str] = {}
    for identity, unit in units.items():
        members = _strings(unit["members"])
        if not members:
            raise ValueError("Q60_BUNDLE_EMPTY_UNIT")
        for member in members:
            if member in result or member not in steps or member not in raw:
                raise ValueError("Q60_BUNDLE_MEMBER_COVERAGE")
            result[member] = identity
            if (steps[member]["source_reference"] != raw[member]["source"]
                    or set(_strings(steps[member]["requires"])) != set(_strings(raw[member]["requires"]))):
                raise ValueError("Q60_BUNDLE_RAW_POLICY_MISMATCH:" + member)
    if len(units) != UNIT_COUNT or len(result) != MEMBER_COUNT or set(result) != set(steps) or set(raw) != set(steps):
        raise ValueError("Q60_BUNDLE_MEMBER_COVERAGE")
    for identity, unit in units.items():
        expected: set[str] = set()
        for member in _strings(unit["members"]):
            for parent in _strings(steps[member]["requires"]):
                if parent not in result:
                    raise ValueError("Q60_BUNDLE_UNKNOWN_EDGE:" + parent)
                if result[parent] != identity:
                    expected.add(result[parent])
        if expected != set(_strings(unit["requires"])):
            raise ValueError("Q60_BUNDLE_QUOTIENT_MISMATCH")
    return result


def _versions(conflicts: dict[str, JsonValue]) -> tuple[dict[str, tuple[Disposition, str]], tuple[dict[str, JsonValue], ...]]:
    """参数为封存选版旁证；返回按 A 裁定的成员归属和逐组账；坏结构抛 ValueError，不自动签发后继。"""
    choices: dict[str, tuple[Disposition, str]] = {}
    evidence: list[dict[str, JsonValue]] = []
    for group in rows(conflicts, "groups"):
        name = text_value(group["group"])
        baseline = group["baseline_default_step_id"]
        for member in rows(group, "members"):
            identity = text_value(member["step_id"])
            if name == "bounded_brief_guard":
                disposition, reason = Disposition.BLOCKED, "conditional_guard_chain_requires_adjacent_before_images"
            elif baseline is None:
                disposition, reason = Disposition.BLOCKED, "no_provable_baseline_selected"
            elif identity == baseline:
                disposition, reason = Disposition.EXECUTE, "owner_A_baseline_candidate_consumers_not_yet_accepted"
            else:
                disposition, reason = Disposition.UNSELECTED, "owner_A_successor_requires_separate_group_issue"
            choices[identity] = disposition, reason
        evidence.append({"group": name, "baseline": baseline, "object": group["object"],
                         "members": [member["step_id"] for member in rows(group, "members")],
                         "source_evidence": group,
                         "guard_upgrade_contract": conflicts["barrier_contract"] if name == "bounded_brief_guard" else None,
                         "decision": "owner_A_baseline_first_guard_conditions_preserved"})
    return choices, tuple(evidence)


def _members(graph: dict[str, JsonValue], policy: dict[str, JsonValue], membership: dict[str, str],
             sources: dict[str, bytes], root: Path, loaded: dict[str, tuple[bytes, ...]],
             choices: dict[str, tuple[Disposition, str]]) -> tuple[_Member, ...]:
    """参数为核验输入及生成原文；返回全部来源成员；未知来源、原文不是完整语句或生成缺项抛异常。"""
    raw_steps = _index(graph, "steps")
    result: list[_Member] = []
    for step in rows(policy, "steps"):
        identity = text_value(step["id"])
        reference = record(step["source_reference"])
        kind = text_value(reference["kind"])
        selector: ByteRange | None = None
        sql = b""
        native = raw_steps[identity]["native_operation"]
        object_kind = text_value(step["object_type"])
        object_identity = text_value(step.get("object") or identity)
        disposition, reason = choices.get(identity, (Disposition.EXECUTE, "fixed_original_selector_candidate"))
        if kind == "original_byte_selector":
            selector = _selection(reference, sources, root)
            sql = sources[selector.source][selector.start:selector.end]
            # 原生外层解析只核完整语句边界，不恢复已退出的函数正文语义门禁。
            tree = parse_statement(sql)
            native = next(iter(tree))
            if native == "CreateExtensionStmt":
                disposition, reason = Disposition.BLOCKED, "owner_A_extension_is_unverified_deployment_precondition_not_Q60_DDL"
                object_kind = "extension"
                object_identity = "extension:" + text_value(record(tree[native])["extname"])
            elif native == "CreateRoleStmt":
                object_kind = "role"
                object_identity = "role:" + text_value(record(tree[native])["role"])
            elif native == "TransactionStmt":
                raise ValueError("Q60_BUNDLE_TRANSACTION_IN_SELECTED_BYTES:" + identity)
        elif kind == "generated_preimage_evidence_only":
            sql = b"".join(loaded[identity])
            if sha256(sql).hexdigest() != reference["sha256"]:
                raise ValueError("Q60_BUNDLE_GENERATED_DRIFT")
            native = "GeneratedBundle"
        elif kind == "external_frontier_or_barrier":
            disposition, reason = Disposition.ASSERTION, "same_root_admission" if identity.startswith("external:") else "P1_acceptance"
            native = "Assertion"
        else:
            raise ValueError("Q60_BUNDLE_UNKNOWN_SOURCE_KIND:" + kind)
        issues = _strings(step.get("static_unresolved", []))
        result.append(_Member(identity, membership[identity], selector, sql, text_value(native),
                              object_kind, object_identity,
                              disposition, reason, issues))
    return tuple(result)


def _candidate_index(members: tuple[_Member, ...]) -> dict[str, ObjectCandidate]:
    """参数为全部成员；返回对象候选及完整 owner/ACL 来源；缺签名留原身份供阻断，无预期异常。"""
    grouped: dict[str, list[_Member]] = defaultdict(list)
    for member in members:
        grouped[member.object_identity].append(member)
    return {identity: ObjectCandidate(group[0].object_kind, identity,
                tuple(item.identity for item in group if item.native.startswith("Create") or item.native == "GeneratedBundle"),
                tuple(item.identity for item in group if item.native in _OWNER_NODES or
                      (item.native == "AlterTableStmt" and b"OWNER TO" in item.sql.upper()) or item.native == "GeneratedBundle"),
                tuple(item.identity for item in group if item.native in _ACL_NODES or item.native == "GeneratedBundle"))
            for identity, group in grouped.items()}


def _checkpoint(member: _Member, recursive: set[str]) -> bool:
    """参数为成员和原子递归成员集；返回是否必须独立边界；无预期异常。"""
    return (member.native in _CHECKPOINT_NODES or member.identity in recursive
            or member.disposition != Disposition.EXECUTE or bool(member.issues)
            or b"ALL FUNCTIONS IN SCHEMA" in member.sql.upper()
            or member.native == "GeneratedBundle")


def _block_groups(members: tuple[_Member, ...], graph: dict[str, JsonValue]) -> tuple[tuple[_Member, ...], ...]:
    """参数为成员与旧原子组；返回连续来源区域和必要检查点块；重叠区间或跨来源递归抛 ValueError。"""
    recursive = {name for unit in rows(graph, "execution_units") if len(array(unit["members"])) > 1
                 for name in _strings(unit["members"])}
    by_source: dict[str, list[_Member]] = defaultdict(list)
    for member in members:
        by_source[member.selector.source if member.selector else member.identity].append(member)
    groups: list[tuple[_Member, ...]] = []
    for path in sorted(by_source):
        current: list[_Member] = []
        for member in sorted(by_source[path], key=_member_position):
            if current and (member.selector is None or current[-1].selector is None
                            or _checkpoint(member, recursive) or _checkpoint(current[-1], recursive)
                            or current[-1].selector.end != member.selector.start):
                groups.append(tuple(current))
                current = []
            current.append(member)
        if current:
            groups.append(tuple(current))
    # 递归三成员可有非连续原文段；合并为单个宏块，不把函数内部拆开。
    for unit in rows(graph, "execution_units"):
        names = set(_strings(unit["members"]))
        if len(names) > 1:
            selected = tuple(member for group in groups for member in group if member.identity in names)
            if {member.identity for member in selected} != names:
                raise ValueError("Q60_BUNDLE_RECURSIVE_COVERAGE")
            groups = [group for group in groups if not any(member.identity in names for member in group)]
            groups.append(tuple(sorted(selected, key=_member_position)))
    return tuple(groups)


def _member_position(member: _Member) -> tuple[str, int]:
    """参数为成员；返回原文件字节次序键；无预期异常。"""
    return (member.selector.source, member.selector.start) if member.selector else (member.identity, 0)


def _refine_groups(groups: tuple[tuple[_Member, ...], ...], graph: dict[str, JsonValue]
                   ) -> tuple[tuple[_Member, ...], ...]:
    """参数为原文组和历史边；返回无商图环的完整语句块；真正跨原子单元环抛 ValueError。"""
    while True:
        positions = {member.identity: index for index, group in enumerate(groups) for member in group}
        dependencies: dict[int, set[int]] = {index: set() for index in range(len(groups))}
        for step in rows(graph, "steps"):
            consumer = positions[text_value(step["id"])]
            dependencies[consumer].update(positions[name] for name in _strings(step["requires"])
                                          if positions[name] != consumer)
        try:
            tuple(TopologicalSorter(dependencies).static_order())
            return groups
        except CycleError as error:
            # 只沿完整 selector 的旧原子单元边界细分；递归宏块不得拆散。
            cycle: list[int] = error.args[1]
            split = {index for index in cycle if len({member.unit for member in groups[index]}) > 1}
            if not split:
                raise ValueError("Q60_BUNDLE_CROSS_ASSET_ATOMIC_CYCLE") from error
            refined: list[tuple[_Member, ...]] = []
            for index, group in enumerate(groups):
                if index not in split:
                    refined.append(group)
                    continue
                by_unit: dict[str, list[_Member]] = defaultdict(list)
                for member in group:
                    by_unit[member.unit].append(member)
                refined.extend(tuple(unit) for unit in by_unit.values())
            groups = tuple(refined)


def _make_blocks(groups: tuple[tuple[_Member, ...], ...], candidates: dict[str, ObjectCandidate]
                 ) -> tuple[tuple[OriginalBlock, ...], dict[str, MemberMapping]]:
    """参数为完整 selector 组和对象候选；返回稳定内容块与逐成员映射；重复覆盖抛 ValueError。"""
    blocks: list[OriginalBlock] = []
    mappings: dict[str, MemberMapping] = {}
    for group in groups:
        ids = tuple(member.identity for member in group)
        selectors = tuple(member.selector if member.selector is not None else
                          ByteRange("derived:" + member.identity, 0, len(member.sql), sha256(member.sql).hexdigest())
                          for member in group if member.selector is not None or member.sql)
        digest = sha256("\n".join(ids + tuple(item.sha256 for item in selectors)).encode()).hexdigest()
        block_id = ids[0].split(":", 1)[0] + ":" + digest
        blockers = [Blocker(block_id, "ORIGINAL_PUBLICATION_PATH_UNSEALED",
                            "旧图仅作覆盖来源；原发布调用阶段与完整依赖顺序尚未独立封存。"),
                    Blocker(block_id, "EXPECTED_CATALOG_CANDIDATE_ONLY",
                            "对象/owner/ACL 为来源候选；全目录 N/U/D 与自动伴生对象须 S2 独立封存。")]
        for member in group:
            if member.disposition in (Disposition.BLOCKED, Disposition.UNSELECTED, Disposition.EXTERNAL):
                blockers.append(Blocker(member.identity, member.disposition.value, member.reason))
            for issue in member.issues:
                if issue != "generated":
                    blockers.append(Blocker(member.identity, "SOURCE_OBLIGATION:" + issue,
                                            "保留历史问题出处；新策略所需精确边界证据尚未签发。"))
        executable = [member for member in group if member.disposition in (Disposition.EXECUTE, Disposition.BLOCKED)
                      and member.native != "CreateExtensionStmt"]
        sql = b"".join(member.sql for member in executable)
        seen_objects = tuple(dict.fromkeys(member.object_identity for member in group))
        blocks.append(OriginalBlock(block_id, ids, selectors, sql.decode(), sha256(sql).hexdigest(),
                      tuple(candidates[identity] for identity in seen_objects),
                      tuple(member.identity for member in group if member not in executable), tuple(blockers)))
        ordinal = 0
        for member in group:
            action_count = GENERATED_ACTIONS_PER_UNIT if member.native == "GeneratedBundle" else int(bool(member.sql))
            actions = tuple(range(ordinal + 1, ordinal + action_count + 1)) if member in executable else ()
            ordinal += action_count if member in executable else 0
            if member.identity in mappings:
                raise ValueError("Q60_BUNDLE_DUPLICATE_MAPPING")
            member_selector = member.selector
            if member.native == "GeneratedBundle":
                member_selector = ByteRange("derived:" + member.identity, 0, len(member.sql), sha256(member.sql).hexdigest())
            mappings[member.identity] = MemberMapping(member.identity, block_id, member.disposition,
                                                     member_selector, actions, member.reason)
    return tuple(blocks), mappings


def _coverage(members: tuple[_Member, ...], sources: dict[str, bytes], excluded: tuple[CoverageRange, ...]
              ) -> tuple[tuple[CoverageRange, ...], tuple[Blocker, ...]]:
    """参数为全部原区间、来源及 F0 排除；返回无洞无重叠全文件账和未选字节阻断；重叠抛 ValueError。"""
    selected: dict[str, list[CoverageRange]] = defaultdict(list)
    for member in members:
        if member.selector:
            selected[member.selector.source].append(CoverageRange(member.selector, (member.identity,), member.disposition, member.reason))
    for item in excluded:
        selected[item.selector.source].append(item)
    result: list[CoverageRange] = []
    blockers: list[Blocker] = []
    for path, raw in sorted(sources.items()):
        cursor = 0
        for item in sorted(selected[path], key=_coverage_position):
            if item.selector.start < cursor:
                raise ValueError("Q60_BUNDLE_OVERLAPPING_SELECTORS:" + path)
            if cursor < item.selector.start:
                result.append(_gap(path, raw, cursor, item.selector.start, blockers))
            result.append(item)
            cursor = item.selector.end
        if cursor < len(raw):
            result.append(_gap(path, raw, cursor, len(raw), blockers))
    return tuple(result), tuple(blockers)


def _coverage_position(item: CoverageRange) -> int:
    """参数为覆盖区间；返回字节起点用于稳定排序；无预期异常。"""
    return item.selector.start


def _gap(path: str, raw: bytes, start: int, end: int, blockers: list[Blocker]) -> CoverageRange:
    """参数为未选区间与阻断收集器；返回明确排除或阻断；不猜未知 SQL 的审批，无预期异常。"""
    selector = ByteRange(path, start, end, sha256(raw[start:end]).hexdigest())
    text = raw[start:end]
    # 空白与注释可以排除；其它未选原文即便含已知诊断名也不能静默收养为获批排除。
    if path.endswith(".json"):
        return CoverageRange(selector, (), Disposition.EXCLUDED, "unselected_generation_specification_not_SQL")
    if not tokens(text):
        return CoverageRange(selector, (), Disposition.EXCLUDED, "unselected_whitespace_or_comment")
    reason = "outside_fixed_active_selectors_requires_exact_exclusion_review"
    blockers.append(Blocker(f"{path}:{start}:{end}", "UNSELECTED_SOURCE_RANGE", reason))
    return CoverageRange(selector, (), Disposition.BLOCKED, reason)


def _controls(members: tuple[_Member, ...]) -> tuple[dict[str, JsonValue], ...]:
    """参数为全部原文成员；返回逐控制语句的候选差集；解析失败显式留阻断，绝不执行 DO。"""
    result: list[dict[str, JsonValue]] = []
    for member in members:
        if member.native not in _CHECKPOINT_NODES and "unparsed" not in member.issues:
            continue
        model: dict[str, JsonValue] = {"native_node": member.native, "source_sql": member.sql.decode(),
            "exact_allowed_catalog_delta": None, "status": "blocking_unresolved"}
        if member.native == "DoStmt":
            label = re.search(rb"\bDO\s+\$([a-z_]+)\$", member.sql, re.I)
            try:
                model["static_difference_recipe"] = surgery.model_source(member.sql, label[1].decode() if label else "")
            except (ValueError, ParseError) as error:
                model["static_model_failure"] = str(error)
        result.append({"id": member.identity, **model})
    return tuple(result)


def _additional_exclusions(manifest: dict[str, JsonValue], fixed_generated: dict[str, JsonValue],
                           sources: dict[str, bytes], root: Path) -> tuple[CoverageRange, ...]:
    """参数为固定资产/生成规格与来源；返回 P1 已批排除和非 SQL 规格覆盖；原 pin 漂移抛异常。"""
    result: list[CoverageRange] = []
    assets = {text_value(row["path"]): row for row in rows(manifest, "assets")}
    p1_paths = [path for path in sources if path.endswith("/p1.sql")]
    if len(p1_paths) != 1:
        raise ValueError("Q60_BUNDLE_P1_SOURCE_AMBIGUOUS")
    path = p1_paths[0]
    for row in rows(manifest, "p1_blocks"):
        reason = text_value(row["disposition"])
        if not reason.startswith("exclude_"):
            continue
        span = record(row["selector"])
        asset = assets[path]
        selector = _selection({"source": path, "asset_bytes": asset["bytes"], "asset_sha256": asset["sha256"],
                               "selector": [span["start"], span["end"]], "sha256": span["sha256"]}, sources, root)
        result.append(CoverageRange(selector, (), Disposition.BASELINE, reason + ":" + text_value(row["subject"])))
    for unit in rows(fixed_generated, "units"):
        path = text_value(unit["source"])
        asset = assets[path]
        spec = record(unit["specification"])
        selector = _selection({"source": path, "asset_bytes": asset["bytes"], "asset_sha256": asset["sha256"],
                               "selector": spec["source_byte_selector"], "sha256": spec["entry_sha256"]}, sources, root)
        result.append(CoverageRange(selector, (text_value(unit["id"]),), Disposition.EXCLUDED,
                                   "generation_specification_only_SQL_is_in_derived_bundle"))
    return tuple(result)


def build_bundle(root: Path = ROOT) -> BundleManifest:
    """参数为冻结工作树；返回完整离线候选包；pin 漂移、映射不完整或双核不等抛异常，不写文件。"""
    inputs: dict[str, bytes] = {path: (root / path).read_bytes() for path in (GRAPH, POLICY)}
    if sha256(inputs[GRAPH]).hexdigest() != GRAPH_SHA or sha256(inputs[POLICY]).hexdigest() != POLICY_SHA:
        raise ValueError("Q60_BUNDLE_COVERAGE_INPUT_DRIFT")
    graph, policy = _document(inputs[GRAPH]), _document(inputs[POLICY])
    for key in ("input_manifest", "generated"):
        pin = record(graph[key])
        path = text_value(pin["path"])
        inputs[path] = (root / path).read_bytes()
        if sha256(inputs[path]).hexdigest() != pin["sha256"]:
            raise ValueError("Q60_BUNDLE_REFERENCED_INPUT_DRIFT:" + path)
    for path in (_CONFLICTS, _DECISIONS + "rulings.md", _DECISIONS + "ruling-original-bytes-install.md",
                 "docs/plans/q60-original-bytes-install-20261126/design.md",
                 "utils/q60_bundle_build.py", "utils/audit_q60_unparsed_surgery.py",
                 "utils/q60_pg16_ast.py", "dayu/investment/storage/q60_formal/bundle.py"):
        inputs[path] = (root / path).read_bytes()
    membership = _membership(graph, policy)
    fixed_generated = _document(inputs[text_value(record(graph["generated"])["path"])])
    first = generated.load_generated_units(root, fixed_generated)
    second = generated.load_generated_units(root, fixed_generated)
    if first != second or len(first) != GENERATED_COUNT or sum(len(value) for value in first.values()) != GENERATED_ACTION_COUNT:
        raise ValueError("Q60_BUNDLE_GENERATED_DUAL_MISMATCH")
    choices, selections = _versions(_document(inputs[_CONFLICTS]))
    sources: dict[str, bytes] = {}
    members = _members(graph, policy, membership, sources, root, first, choices)
    input_manifest = _document(inputs[text_value(record(graph["input_manifest"])["path"])])
    excluded = list(_additional_exclusions(input_manifest, fixed_generated, sources, root))
    for row in rows(graph, "excluded_f0_provided"):
        selector = _selection(record(record(row["step"])["source_reference"]), sources, root)
        excluded.append(CoverageRange(selector, (text_value(row["id"]),), Disposition.BASELINE,
                                      "EXCLUDED_F0_same_root_definition_must_be_reverified_not_executed"))
    coverage, gap_blockers = _coverage(members, sources, tuple(excluded))
    groups = _refine_groups(_block_groups(members, graph), graph)
    blocks, mapping = _make_blocks(groups, _candidate_index(members))
    unit_map = tuple(UnitMapping(text_value(unit["id"]), tuple(mapping[name] for name in _strings(unit["members"])))
                     for unit in rows(graph, "execution_units"))
    edges = tuple(EdgeMapping(member, parent, mapping[member].block_id, mapping[parent].block_id,
                             mapping[member].block_id == mapping[parent].block_id)
                  for member, step in _index(graph, "steps").items() for parent in _strings(step["requires"]))
    external = tuple({"category": key, "source_row": row, "status": "blocking_unresolved"}
                     for key in ("external_preconditions", "external_call_preconditions", "reference_scope_unresolved",
                                 "deferred_presence_requirements", "deferred_presence_blockers") for row in rows(graph, key)) + tuple(
        {"category": "deployment_extension", "consumer": member.identity,
         "identity": member.object_identity, "original_sql": member.sql.decode(),
         "required_exact_package_version_schema_owner_members_acl": None, "status": "blocking_unresolved"}
        for member in members if member.native == "CreateExtensionStmt")
    controls = _controls(members)
    blockers = tuple(item for block in blocks for item in block.blockers) + gap_blockers + tuple(
        Blocker(text_value(item["category"]) + ":" + str(index), "EXTERNAL_OR_DYNAMIC_BOUNDARY_UNSEALED",
                "逐项原图证据见 boundaries.external；候选引用尚无正式签名、来源及权限验收。")
        for index, item in enumerate(external)) + tuple(
        Blocker(text_value(item["id"]), "CONTROL_EXACT_DELTA_UNSEALED", "逐项静态差集见 boundaries.controls；运行前像/后像未独立封存。")
        for item in controls) + (Blocker("task34:6938", "COUNT_DEFINITION_UNRESOLVED",
        "任务另写6938但设计定义6898单元/6900成员/39生成动作；不得猜测6938的集合或以其替代逐ID覆盖。"),)
    for path, raw in inputs.items():
        if (root / path).read_bytes() != raw:
            raise ValueError("Q60_BUNDLE_INPUT_CHANGED_DURING_BUILD:" + path)
    for path, raw in sources.items():
        if read_source(root, root.parent, path) != raw:
            raise ValueError("Q60_BUNDLE_SOURCE_CHANGED_DURING_BUILD:" + path)
    inactive_assets = tuple({"source_pin": row, "disposition": "diagnostic_excluded",
                             "reason": "no_active_source_member_not_in_original_bytes_bundle",
                             "source_read_or_execution_claimed": False}
                            for row in rows(input_manifest, "assets") if text_value(row["path"]) not in sources)
    boundaries = BoundaryEvidence(external, selections, controls,
        {"manifest": fixed_generated, "independent_generations_equal": True,
         "unit_count": len(first), "action_count": sum(len(value) for value in first.values()),
         "action_map": [{"member": name, "block_id": mapping[name].block_id,
                         "actions": [action for action in rows(row, "actions")]}
                        for row in rows(fixed_generated, "units") for name in (text_value(row["id"]),)]}, inactive_assets)
    return BundleManifest(FORMAT, tuple(_pin(path, raw) for path, raw in sorted(inputs.items())),
                          tuple(_pin(path, raw) for path, raw in sorted(sources.items())), blocks, unit_map,
                          coverage, edges, boundaries, blockers)


def summary(manifest: BundleManifest) -> dict[str, JsonValue]:
    """参数为离线包；返回计数和发布摘要；序列化失败抛 ValueError。"""
    return {"blocks": len(manifest.blocks), "units": len(manifest.unit_map),
            "sql_candidate_blocks": sum(bool(block.sql) for block in manifest.blocks),
            "non_sql_mapping_blocks": sum(not block.sql for block in manifest.blocks),
            "members": sum(len(unit.members) for unit in manifest.unit_map), "assets": len(manifest.assets),
            "blockers": len(manifest.blockers), "generated_units": GENERATED_COUNT,
            "generated_actions": GENERATED_ACTION_COUNT, "installable": manifest.installable,
            "manifest_sha256": sha256(manifest.to_bytes()).hexdigest()}


def main(argv: list[str] | None = None) -> int:
    """参数为 CLI 参数；返回零并输出完整包或双核摘要；任何漂移或独立构建不等抛 ValueError。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="只输出双核和覆盖计数；默认 stdout 输出完整发布候选")
    args = parser.parse_args(argv)
    first, second = build_bundle(), build_bundle()
    if first.to_bytes() != second.to_bytes():
        raise ValueError("Q60_BUNDLE_INDEPENDENT_BUILD_MISMATCH")
    if args.summary:
        print(json.dumps({**summary(first), "independent_builds_equal": True}, sort_keys=True))
    else:
        print(first.to_bytes().decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
