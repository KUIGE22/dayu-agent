"""纯静态核对 Q60 实现冲突与 owner 条件升级裁定；保留历史 v1，不执行 SQL 或伪造正式验收。"""

import argparse
from collections.abc import Sequence
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path

from dayu.investment.domain.evidence import JsonValue
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source, sql_spans

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "docs/plans/q60-formal-20261125/"
_POLICY = _DIRECTORY + "creation-policy-v2.json"
_BASE = _DIRECTORY + "install-order-v1.json"
_REPORT = _DIRECTORY + "implementation-conflicts-v2.json"
_HISTORICAL_REPORT = _DIRECTORY + "implementation-conflicts-v1.json"
_HISTORICAL_PINS: dict[str, tuple[int, str]] = {
    _HISTORICAL_REPORT: (663072, "3c4097a7d814029e1661f92c52fe8056f4ad5633cd3dba57d5ff8d72a2efaf63"),
    _DIRECTORY + "implementation-conflicts-README.md": (8178, "cef1f055d32d17e95b7fb906f1af05fcff1331aaef5a2627d82a6ef6c952a861"),
}
_ORDER_SOURCE = "utils/check_q60_install_order.py"
_CONFLICT = "Q60_FUNCTION_IMPLEMENTATION_CONFLICT"
_PINS: dict[str, tuple[int, str]] = {
    _POLICY: (12115748, "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"),
    _BASE: (7135814, "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"),
    _ORDER_SOURCE: (35808, "33c640234e36044840c59a1a72a3e62da29682fa1ea977b01dc7ea05e9826887"),
    "utils/build_q60_formal_inputs.py": (34264, "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"),
    "utils/q60_pg16_ast.py": (2223, "9a600bde9509ede871e2e75d880a38571fa6188fc12deba18ab1e28446b630e5"),
}
_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bounded_brief_guard", ("a083:s0012", "a086:s0033", "a097:s0031", "a113:s0031")),
    ("o44_economic_planner", ("a000:s1860", "a025:s0001")),
    ("o44_projection_append", ("a000:s1863", "a025:s0004")),
    ("retained_nested_checker", ("a000:s1436", "a006:s0007")),
    ("execute_request", ("a021:s0001", "a119:s0006")),
)
_GUARD_NOTES: dict[str, str] = {
    "a083:s0012": "四元tenant/input/version/hash定位input并直接FOR UPDATE；仅调用bounded v1。builder要求安全事件>0、knowledge=0、continuation/open/billing/assessment=0；创建时间有限且介于sealed_at与clock_timestamp。",
    "a086:s0033": "初读input不加锁；knowledge>0新增eligible v2入口，先由eligible locker锁完整policy/experiment/outcome/input范围；否则重读input FOR UPDATE走bounded。eligible builder要求knowledge及安全事件>0、open/continuation=0。",
    "a097:s0031": "优先(knowledge,safety)=(0,0)新增threshold v3 locker+builder；其次knowledge>0且to_regprocedure可见eligible builder才走v2；否则bounded。threshold builder要求knowledge/incident/safety/open/continuation/billing/assessment全零。函数存在探测不是有效实现权威。",
    "a113:s0031": "最高优先input.version=2，复用eligible locker但调用P09 v4 builder；其后保留threshold、可见eligible、bounded路由。P09要求version=2、knowledge/safety>0、open/continuation=0，outcome另要求cost_set_state=SEALED及expected_forward_snapshot_count>0。",
}
_NOTES: dict[str, tuple[str, ...]] = {
    "bounded_brief_guard": (
        "四版共同仅允许TG_OP=INSERT且CURRENT_USER为F-owner；同一tenant/input/version/hash查询INTO STRICT。两个TG_TABLE_NAME分支分别要求NEW全行JSON等于builder的trace或brief，缺行/多行转23514。",
        "四版本体均未显式核对TG_TABLE_SCHEMA/TG_WHEN/TG_LEVEL；不能把函数源码当已验证trigger绑定信封。schema支持是委托builder/codec事实，不是guard直接放行任意schema。",
        "eligible/threshold locker要求input SEALED,row_version=1、policy SEALED FOR SHARE、experiment FROZEN/EVALUATED FOR UPDATE、outcome SEALED,row_version=2 FOR UPDATE，再锁相同input完整行。bounded直接行锁不等于这些范围锁。",
        "builder还读取各自registry/profile、policy与gate等证据；helper原文附在delegated_sources，不能将入口路由谓词误称充分接受条件。无raw lease ABI；依赖当前F-owner/trigger及委托锁，不新增运行权限。",
    ),
    "o44_economic_planner": (
        "原版seed=text COLLATE C：retained encoder bytea先convert_from UTF8再convert_to；后继seed=bytea直接用于manifest/root/commit hash，并新增p_kind IS NULL拒绝。不是相同prosrc，也不在此裁定编码结果等价。",
        "两版均按传入portfolio复合行和operation/manifest/time计算返回shadow_projection_receipts，不直接SELECT业务表或执行INSERT/UPDATE/DELETE；调用encoder/hash/UUID函数，未在本体校验Job lease或actor。函数IMMUTABLE SECURITY DEFINER声明不证明依赖运行期绑定正确。",
    ),
    "o44_projection_append": (
        "两版真实读取并锁tenant/portfolio/version的Q15行；均读取同scope receipts、LOT/RESERVATION及effect bundle事实。原版ECONOMIC重放用旧prior修改本地p后重建，匹配即提前RETURN oldr；新版本用replay_portfolio保留锁定当前头。",
        "后继先统计scope内ECONOMIC人口，要求head ordinal+1；沿真实head的authority ordinal/root/commit FOR UPDATE倒查至genesis，核经济三元组/确定性UUID/回执hash/前驱与创世空prior，重放必须winning_member_found；原版是ORDER BY economic_commit_ordinal正向遍历且重放绕开此遍历。",
        "后继新增subject_kind NULL拒绝；LOT/RESERVATION首写和重放前要求经济锚点operation_kind/created_at匹配、manifest非空且business manifest hash一致。正文读/拒绝行为有实质变化，不能把同签名当同实现。",
        "两版直接写shadow_projection_receipts的INSERT..ON CONFLICT..DO NOTHING尾段逐字节相同（另附tail摘要）；不更新Q15或直接写资金/订单表。上游读取/返回路径改变，严禁称整函或整个ledger writer字节未变。这里没有raw lease参数或新增lease授权。",
    ),
    "retained_nested_checker": (
        "原版仅接受schema_version=1及四schema：nav-weight-programme-declaration、risk-t1-fallback-policy、human-brief-policy、shadow-settlement-continuation；后继新增shadow-threshold-policy和C排序精确schema_name检查，调用_rr_t_shadow_threshold_policy_body_v1。未知schema仍23514。",
        "都是JSON schema/body验证分派，主体无业务表读取或DML/Job lease；新增callee必须另证来源/绑定。参数json与pg_catalog.json为源码拼写差异，后继显式COST100/NOT LEAKPROOF，options顺序亦不同；保留完整native ABI，未由本工具宣称目录OID/隐式默认相同。",
    ),
    "execute_request": (
        "原版在execute内联_assert_application与Job→attempt→lease FOR UPDATE，核tenant/job/attempt/fence/raw token SHA、current_attempt、leased、released_at；比对request hash/payload/fingerprint/deadline/idempotency/schema、active definition精确profile，再_authorize_request_actor鲜活授权。",
        "后继把上述准入原逻辑提到_admit_execution_claim_v1并先调用取回q；同样用attempt.lease_expires_at而非历史lease.expires_at、au.checked_at核过期/取消/状态/deadline。不是删除lease校验，也不是无凭证读取。新增helper依赖必须在运行期验证；delegated_sources附其原native CREATE。",
        "两版随后核producer真实owner/volatility/strict/security/result/proconfig及拒绝app/PUBLIC EXECUTE，再调用_produce_proposal_effects_v1并_validate_commit_v1。两版execute主体无直接DML；写入发生于producer委托，纯源码不证明生产caller/producer已安装或授权完成。",
    ),
}
_HELPER_NAMES = frozenset((
    "_build_bounded_brief_pause_v1", "_lock_eligible_brief_pause_input_v2", "_build_eligible_brief_pause_v2",
    "_lock_threshold_brief_pause_input_v3", "_build_threshold_brief_pause_v3", "_build_p09_brief_pause_v4",
    "_admit_execution_claim_v1",
))
_BUILDER_BUG = b"if description.creates and operations:"
_WRITE_MARKER = "INSERT INTO dayu_platform.shadow_projection_receipts ("
_GUARD_ABI_SHA = "0d8e37c2d787d9f1434321f6b29f406b0be7f5c759100cdfa85485cbf719e0de"
_GUARD_BODY_SHA = (
    "ab95d7105eb005e4c201776b9546372ef27655f4b6672c35d992c297277ecef8",
    "3572734cce01e62b89061e04b9d3ae138d5622e02f945bc6b6cbea3a8d14f88a",
    "28834de07fbba4fbbb051c180c689ffda208d04d9c7464f43ed9c17555f87838",
    "f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e",
)
_GUARD_VERIFY: tuple[tuple[str, str, tuple[int, ...], str], ...] = (
    ("a086:s0032", "1b4724fe161d53d90493c66387b9578036bd6c7fe7a5a6954153895dad067385", (0,), "ELIGIBLE_BRIEF_PAUSE_PREDECESSOR_REQUIRED"),
    ("a097:s0030", "c7c457521b20bd7d0ebcc799745c3f6e67ef2bebaa1835ae6d794134aff47b47", (0, 1), "THRESHOLD_BRIEF_PAUSE_PREDECESSOR_REQUIRED"),
    ("a113:s0030", "ab80a922ab297ce58c1330b008870b622485265fc23ae39e2a2deac29e45b3d9", (2,), "P09_BRIEF_PAUSE_PREDECESSOR_REQUIRED"),
)


def _text(value: JsonValue) -> str:
    """参数为JSON值；返回严格字符串；非字符串抛ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_CONFLICT_TEXT_REQUIRED")
    return value


def _rows(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为JSON对象与数组键；返回严格对象列表；缺键或形状错误抛KeyError/ValueError。"""
    return [pgast.record(value) for value in pgast.array(document[key])]


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为JSON键值对；返回无重复键对象；重复键抛ValueError。"""
    result: dict[str, JsonValue] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Q60_CONFLICT_DUPLICATE_KEY")
        result[name] = value
    return result


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为UTF8 JSON字节；返回拒重复键对象；解码或形状错误抛异常。"""
    return pgast.record(json.loads(raw, object_pairs_hook=_unique))


def _pinned(root: Path, path: str) -> bytes:
    """参数为根目录和独立固定路径；返回核过size/SHA的字节；漂移或缺文件抛异常。"""
    raw = (root / path).read_bytes()
    size, digest = _PINS[path]
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise ValueError("Q60_CONFLICT_INPUT_PIN_MISMATCH:" + path)
    return raw


def _clean(value: JsonValue) -> JsonValue:
    """参数为原生AST；返回只去location元数据的完整树；无预期异常。"""
    if isinstance(value, dict):
        return {name: _clean(child) for name, child in value.items() if name != "location"}
    if isinstance(value, list):
        return [_clean(child) for child in value]
    return value


def _selected(root: Path, step: dict[str, JsonValue]) -> tuple[bytes, dict[str, JsonValue]]:
    """参数为根和冻结step；返回核全源/半开字节selector/SHA的SQL与来源；漂移/越界抛ValueError。"""
    reference = pgast.record(step["source_reference"])
    if reference["kind"] != "original_byte_selector":
        raise ValueError("Q60_CONFLICT_ORIGINAL_SELECTOR_REQUIRED")
    source = read_source(root, root.parent, _text(reference["source"]))
    if len(source) != reference["asset_bytes"] or sha256(source).hexdigest() != reference["asset_sha256"]:
        raise ValueError("Q60_CONFLICT_SOURCE_PIN_MISMATCH")
    selector = pgast.array(reference["selector"])
    if len(selector) != 2:
        raise ValueError("Q60_CONFLICT_SELECTOR_INVALID")
    start, end = selector
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
        raise ValueError("Q60_CONFLICT_SELECTOR_INVALID")
    raw = source[start:end]
    if sha256(raw).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_CONFLICT_SELECTOR_PIN_MISMATCH")
    return raw, {**reference, "start_line": source[:start].count(b"\n") + 1,
                 "end_line": source[:end].count(b"\n") + 1}


def inspect_function(raw: bytes) -> dict[str, JsonValue]:
    """参数为唯一CREATE FUNCTION原SQL；返回完整声明ABI及精确AS正文/hash；非函数/多体等抛异常。

    仅移除location/replace与AS正文；参数名、mode、默认值、返回类型及每个声明选项全部保留。
    不补猜测的目录默认值，也不解析运行时overload或确认owner/ACL。
    """
    statement = pgast.parse_statement(raw)
    if set(statement) != {"CreateFunctionStmt"}:
        raise ValueError("Q60_CONFLICT_NATIVE_FUNCTION_REQUIRED")
    native = pgast.record(statement["CreateFunctionStmt"])
    options: list[JsonValue] = []
    bodies: list[str] = []
    for option in pgast.array(native["options"]):
        definition = pgast.record(pgast.record(option)["DefElem"])
        if definition["defname"] == "as":
            items = pgast.array(pgast.record(pgast.record(definition["arg"])["List"])["items"])
            bodies.extend(_text(pgast.record(pgast.record(item)["String"])["sval"]) for item in items)
        else:
            options.append(_clean(option))
    if len(bodies) != 1 or "sql_body" in native:
        raise ValueError("Q60_CONFLICT_SINGLE_AS_BODY_REQUIRED")
    body = bodies[0]
    abi = {name: _clean(value) for name, value in native.items() if name not in ("options", "replace")}
    abi["options"] = options
    names: list[JsonValue] = [_text(pgast.record(pgast.record(part)["String"])["sval"]) for part in pgast.array(native["funcname"])]
    return {"native_node": "CreateFunctionStmt", "name_parts": names, "native_abi": abi,
            "replace_keyword": native.get("replace", False), "prosrc": body,
            "prosrc_bytes": len(body.encode()), "prosrc_sha256": sha256(body.encode()).hexdigest(),
            "native_abi_sha256": sha256(render_report(abi).encode()).hexdigest(),
            "runtime_binding_not_verified": True, "catalog_owner_acl_verified": False}


def _function(root: Path, step: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为根与冻结函数step；返回有全源/ABI/正文证据的记录；来源/类型错误抛异常。"""
    raw, reference = _selected(root, step)
    result = inspect_function(raw)
    names = pgast.array(result["name_parts"])
    if len(names) != 2 or not _text(step["object"]).startswith("function:" + ".".join(_text(name) for name in names) + "("):
        raise ValueError("Q60_CONFLICT_NATIVE_TARGET_MISMATCH")
    return {**result, "step_id": step["id"], "object": step["object"], "source_reference": reference,
            "policy_status": step["status"], "policy_static_unresolved": step["static_unresolved"]}


def _abi_changes(before: JsonValue, after: JsonValue, pointer: str = "") -> list[JsonValue]:
    """参数为两份ABI和JSON指针；返回精确递归差异；无预期异常。"""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict) and set(before) == set(after):
        return [change for name in sorted(before) for change in _abi_changes(
            before[name], after[name], pointer + "/" + name.replace("~", "~0").replace("/", "~1"))]
    return [{"pointer": pointer, "before": before, "after": after,
             "meaning": "native_source_declaration_difference_not_catalog_equivalence_decision"}]


def _group(root: Path, name: str, identities: tuple[str, ...], steps: dict[str, dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为根、组名、全部成员和step索引；返回全员阻断的比较；成员冲突证据不足抛异常。"""
    members = [_function(root, steps[identity]) for identity in identities]
    if len({_text(member["object"]) for member in members}) != 1 or len({_text(member["prosrc_sha256"]) for member in members}) != len(members):
        raise ValueError("Q60_CONFLICT_GROUP_IDENTITY_INVALID")
    comparisons: list[JsonValue] = []
    for before, after in zip(members, members[1:]):
        comparisons.append({"before": before["step_id"], "after": after["step_id"],
            "native_abi_changes": _abi_changes(before["native_abi"], after["native_abi"]),
            "prosrc_diff": "\n".join(unified_diff(_text(before["prosrc"]).splitlines(), _text(after["prosrc"]).splitlines(),
                                                 fromfile=_text(before["step_id"]), tofile=_text(after["step_id"])))})
    for member in members:
        identity = _text(member["step_id"])
        member.update({"status": "blocked", "diagnostic": _CONFLICT, "effective_implementation_selected": False,
                       "runtime_validation_status": "not_run"})
        if identity in _GUARD_NOTES:
            member["route_scope_state_difference"] = _GUARD_NOTES[identity]
    result: dict[str, JsonValue] = {"group": name, "object": members[0]["object"], "members": [member for member in members],
        "comparisons": comparisons, "semantic_evidence": list(_NOTES[name]), "status": "blocked",
        "diagnostic": _CONFLICT, "effective_implementation": None, "origin_anchor_is_effective_selection": False,
        "comparison_order_is_install_order": False}
    if name == "o44_projection_append":
        tails: list[str] = []
        for member in members:
            body = _text(member["prosrc"])
            if body.count(_WRITE_MARKER) != 1:
                raise ValueError("Q60_CONFLICT_WRITE_TAIL_BOUNDARY_INVALID")
            tails.append(body[body.index(_WRITE_MARKER):])
        if tails[0] != tails[1]:
            raise ValueError("Q60_CONFLICT_WRITE_TAIL_DRIFT")
        result["identical_insert_tail"] = {"boundary": _WRITE_MARKER, "bytes": len(tails[0].encode()),
            "sha256": sha256(tails[0].encode()).hexdigest(), "whole_function_unchanged": False}
    return result


def _sealed(root: Path, steps: dict[str, dict[str, JsonValue]], base: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为根、冻结step索引和原图；返回六个原生CREATE与先ALTER证据；身份/计数错误抛异常。"""
    objects = {_text(item["id"]): item for item in _rows(base, "objects")}
    result: list[JsonValue] = []
    for number in range(1, 7):
        identity = "a152:s" + str(number).zfill(4)
        step = steps[identity]
        operations = pgast.array(objects[_text(step["object"])]["operations"])
        evidence: list[JsonValue] = []
        creators: list[str] = []
        for operation in operations:
            original = steps[_text(operation)]
            raw, reference = _selected(root, original)
            native = pgast.parse_statement(raw)
            if set(native) == {"ViewStmt"}:
                view = pgast.record(native["ViewStmt"])
                relation = pgast.record(view["view"])
                target = _text(relation["schemaname"]) + "." + _text(relation["relname"])
                if original["object"] != "view:" + target or view.get("replace", False):
                    raise ValueError("Q60_CONFLICT_SEALED_VIEW_IDENTITY_INVALID")
                creators.append(_text(operation))
            elif set(native) == {"AlterTableStmt"}:
                alteration = pgast.record(native["AlterTableStmt"])
                relation = pgast.record(alteration["relation"])
                target = _text(relation["schemaname"]) + "." + _text(relation["relname"])
                commands = _rows(alteration, "cmds")
                if alteration["objtype"] != "OBJECT_VIEW" or original["object"] != "view:" + target or any(
                    pgast.record(command["AlterTableCmd"])["subtype"] != "AT_ChangeOwner" for command in commands
                ):
                    raise ValueError("Q60_CONFLICT_SEALED_ALTER_IDENTITY_INVALID")
            else:
                raise ValueError("Q60_CONFLICT_SEALED_OPERATION_UNEXPECTED")
            evidence.append({"step_id": operation, "native_node": next(iter(native)), "native_statement": _clean(native),
                             "source_reference": reference})
        if creators != [identity] or len(evidence) != 2 or pgast.record(evidence[0])["native_node"] != "AlterTableStmt":
            raise ValueError("Q60_CONFLICT_SEALED_CREATE_COUNT_INVALID")
        result.append({"step_id": identity, "object": step["object"], "native_create_count": len(creators),
            "native_create_steps": [creator for creator in creators], "operations_in_original_collector_order": evidence,
            "replacement_false_positive": True, "policy_static_unresolved_retained": step["static_unresolved"],
            "runtime_validation_status": "not_run", "source_previous_is_creator_proof": False,
            "correction": "以同对象先前native CREATE识别重复创建/替换，不以任意operations非空判断；为ALTER/ACL补向真实creator的对象边，并独立复核拓扑。此报告不改旧v2 replacement计数。"})
    return result


def _build_historical_report(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回全来源固定的冲突/误标静态报告；缺源、pin/AST/闭包漂移抛异常。

    只读声明来源，不访问数据库、不导入测试夹具、不裁定effective实现、不改变原图及其100个阻断。
    """
    inputs = {path: _pinned(root, path) for path in _PINS}
    policy = _document(inputs[_POLICY])
    base = _document(inputs[_BASE])
    steps = {_text(step["id"]): step for step in _rows(policy, "steps")}
    unresolved_count = sum(step["status"] == "unresolved" for step in steps.values())
    if unresolved_count != 100:
        raise ValueError("Q60_CONFLICT_FROZEN_POLICY_COUNT_MISMATCH")
    groups: list[JsonValue] = [_group(root, name, identities, steps) for name, identities in _GROUPS]
    expected_members = {identity for _, identities in _GROUPS for identity in identities}
    objects = {_text(steps[identity]["object"]) for identity in expected_members}
    actual_members: set[str] = set()
    helpers: list[JsonValue] = []
    for identity, step in steps.items():
        if step["object_type"] != "function":
            continue
        target = _text(step["object"])
        if target in objects:
            raw, _ = _selected(root, step)
            if "CreateFunctionStmt" in pgast.parse_statement(raw):
                actual_members.add(identity)
        if target.split("(", 1)[0].rsplit(".", 1)[-1] in _HELPER_NAMES:
            raw, _ = _selected(root, step)
            if "CreateFunctionStmt" in pgast.parse_statement(raw):
                helpers.append(_function(root, step))
    if actual_members != expected_members or len(helpers) != len(_HELPER_NAMES):
        raise ValueError("Q60_CONFLICT_CREATE_CLOSURE_MISMATCH")
    bug = inputs[_ORDER_SOURCE]
    if bug.count(_BUILDER_BUG) != 1:
        raise ValueError("Q60_CONFLICT_BUILDER_EVIDENCE_DRIFT")
    start = bug.index(_BUILDER_BUG)
    return {"format": "q60-implementation-conflicts-v1", "database_access": False, "sql_executed": False,
        "installable": False, "runtime_binding_not_verified": True, "runtime_validation_status": "not_run",
        "effective_implementation_selected": False, "group_count": len(groups), "blocked_step_count": len(expected_members),
        "blocked_steps": [identity for identity in sorted(expected_members)], "groups": groups, "delegated_sources": helpers,
        "source_pins": {path: {"bytes": size, "sha256": digest} for path, (size, digest) in _PINS.items()},
        "policy_counts_unchanged": policy["after"], "original_v2_unresolved_count": unresolved_count,
        "new_conflict_barriers_are_separate_from_frozen_v2": True,
        "barrier_contract": {"diagnostic": _CONFLICT, "applies_to": "all_12_creates_including_origin_anchors_not_only_7_successors",
            "graph_installed_by_this_tool": False, "required_before_execution": True,
            "release": "owner逐组签发精确effective实现及允许差集/顺序；核前后像、权限/调用绑定、真实PG与回滚证据；来源锚点或测试中使用过不代替裁定。"},
        "sealed_views": _sealed(root, steps, base),
        "replacement_misclassification_source": {"path": _ORDER_SOURCE, "line": bug[:start].count(b"\n") + 1,
            "byte_selector": [start, start + len(_BUILDER_BUG)], "excerpt": _BUILDER_BUG.decode(),
            "sha256": sha256(_BUILDER_BUG).hexdigest(), "mechanism": "非空operations包括ALTER OWNER，因此首次native CREATE VIEW被误当replacement；不是已存在旧CREATE的证据。"}}


def _do_body(raw: bytes) -> str:
    """参数为唯一原DO字节；返回native AST的完整AS正文；非DO/多正文抛ValueError。"""
    native = pgast.parse_statement(raw)
    if set(native) != {"DoStmt"}:
        raise ValueError("Q60_CONFLICT_VERIFY_DO_REQUIRED")
    bodies: list[str] = []
    for option in _rows(pgast.record(native["DoStmt"]), "args"):
        definition = pgast.record(option["DefElem"])
        if definition["defname"] == "as":
            bodies.append(_text(pgast.record(pgast.record(definition["arg"])["String"])["sval"]))
    if len(bodies) != 1:
        raise ValueError("Q60_CONFLICT_VERIFY_DO_BODY_REQUIRED")
    return bodies[0]


def _guard_chain(root: Path, group: dict[str, JsonValue], steps: dict[str, dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为根、原guard组与step索引；返回含原DO/CREATE和严格邻接前驱的条件裁定；漂移抛异常。"""
    chain: list[JsonValue] = []
    sequence: list[JsonValue] = []
    for index, member in enumerate(_rows(group, "members")):
        identity = _text(member["step_id"])
        raw, reference = _selected(root, steps[identity])
        if member["native_abi_sha256"] != _GUARD_ABI_SHA or member["prosrc_sha256"] != _GUARD_BODY_SHA[index]:
            raise ValueError(_CONFLICT)
        verification: JsonValue = None
        source_allowed: list[JsonValue] = []
        if index:
            verify_id, verify_sha, allowed_indices, error = _GUARD_VERIFY[index - 1]
            verify_raw, verify_reference = _selected(root, steps[verify_id])
            if sha256(verify_raw).hexdigest() != verify_sha:
                raise ValueError(_CONFLICT)
            body = _do_body(verify_raw)
            source_allowed = [_GUARD_BODY_SHA[position] for position in allowed_indices]
            if any((_GUARD_BODY_SHA[position] in body) != (position in allowed_indices) for position in range(len(_GUARD_BODY_SHA))):
                raise ValueError(_CONFLICT)
            for clause in ("to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()')", "p.oid=guard_oid", "p.prosrc", error):
                if clause not in body:
                    raise ValueError(_CONFLICT)
            verification = {"step_id": verify_id, "source_reference": verify_reference, "sql": verify_raw.decode(),
                "sha256": verify_sha, "native_node": "DoStmt", "original_error": error,
                "original_sqlstate": "55000", "must_execute_original_sql": True}
            sequence.append(verify_id)
        sequence.append(identity)
        chain.append({"create_step_id": identity, "create_source_reference": reference, "create_sql": raw.decode(),
            "create_sha256": sha256(raw).hexdigest(), "prosrc_sha256": member["prosrc_sha256"],
            "native_abi_sha256": member["native_abi_sha256"], "authorized_predecessor_prosrc_sha256": [_GUARD_BODY_SHA[index - 1]] if index else [],
            "source_do_accepted_predecessor_prosrc_sha256": source_allowed, "verify_do": verification,
            "requires_original_do": bool(index), "predecessor_must_be_absent": index == 0,
            "allowed_abi_delta": [], "status": "conditionally_authorized_not_run"})
    terminal = _rows(group, "members")[-1]
    return {"steps": chain, "required_action_sequence": sequence,
        "terminal": {"step_id": terminal["step_id"], "prosrc_sha256": terminal["prosrc_sha256"], "native_abi_sha256": terminal["native_abi_sha256"]},
        "allowed_abi_delta": [], "stable_conflict": _CONFLICT, "root_rollback_required": True,
        "must_execute_original_do_and_create": True, "owner_order_is_stricter_than_threshold_do": True,
        "runtime_validation_status": "not_run", "formal_execution_verified": False,
        "other_original_requires_remain_required": True, "graph_installed_by_this_tool": False,
        "failure_policy": "前驱不存在或hash/ABI不匹配在CREATE前报stable conflict；原DO自身错误保留并终止，整根事务回滚，禁止savepoint吞错后继续或仅执行CREATE。"}


def validate_guard_predecessor(step_id: str, observed_prosrc_sha256: str | None, observed_abi_sha256: str | None) -> None:
    """参数为guard步骤和读取到的前像正文/ABI摘要；匹配owner严格链返回无；任何不符抛稳定ValueError。

    这是纯前置判定，不读取目录、不获得锁、不执行DO/CREATE，也不能证明调用者已整根回滚。
    """
    identities = _GROUPS[0][1]
    if step_id not in identities:
        raise ValueError(_CONFLICT)
    index = identities.index(step_id)
    if index == 0:
        if observed_prosrc_sha256 is not None or observed_abi_sha256 is not None:
            raise ValueError(_CONFLICT)
    elif observed_prosrc_sha256 != _GUARD_BODY_SHA[index - 1] or observed_abi_sha256 != _GUARD_ABI_SHA:
        raise ValueError(_CONFLICT)


def _metadata_guard(root: Path, step: dict[str, JsonValue], ordinal: int, excluded: dict[str, dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为根、retained CREATE、原件语句序号与排除清单；返回原DO和目标catalog冻结条目；来源不符抛异常。"""
    reference = pgast.record(step["source_reference"])
    source = read_source(root, root.parent, _text(reference["source"]))
    span = sql_spans(source)[ordinal - 1]
    raw = source[span.start:span.end]
    identity = "a006:s" + str(ordinal).zfill(4)
    if sha256(raw).hexdigest() != excluded[identity]["sha256"]:
        raise ValueError("Q60_CONFLICT_RETAINED_DO_PIN_MISMATCH")
    _, selected_reference = _selected(root, {"source_reference": {**reference, "selector": [span.start, span.end], "sha256": excluded[identity]["sha256"]}})
    body = _do_body(raw)
    opener, closer = "frozen:=$frozen$", "$frozen$::jsonb;"
    if body.count(opener) != 1 or body.count(closer) != 1:
        raise ValueError("Q60_CONFLICT_RETAINED_FROZEN_LITERAL_INVALID")
    first = body.index(opener) + len(opener)
    last = body.index(closer, first)
    entries = pgast.array(json.loads(body[first:last], object_pairs_hook=_unique))
    matches = [(index, pgast.record(entry)) for index, entry in enumerate(entries)
               if pgast.record(entry).get("namespace") == "dayu_platform" and pgast.record(entry).get("name") == "check_pg_retained_nested_closed_document_v1"]
    if len(matches) != 1:
        raise ValueError("Q60_CONFLICT_RETAINED_ENTRY_IDENTITY_INVALID")
    index, entry = matches[0]
    return {"step_id": identity, "native_node": "DoStmt", "source_reference": selected_reference,
        "source_disposition": excluded[identity]["reason"], "included_in_fixed_execution_plan": False,
        "body_sha256": sha256(body.encode()).hexdigest(), "target_entry_pointer": "frozen#/" + str(index),
        "target_entry": entry, "catalog_comparison_loop": body[last + len(closer):],
        "guards_this_function": True, "guards_whole_original_catalog_too": True,
        "formal_execution_verified": False}


def _retained_evidence(root: Path, steps: dict[str, dict[str, JsonValue]], base: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为根、step索引和原图；返回真实前后metadata DO及逐字段catalog规格比较；错配抛异常。"""
    excluded = {_text(row["id"]): row for row in _rows(base, "excluded_units")}
    before = _metadata_guard(root, steps["a006:s0007"], 3, excluded)
    after = _metadata_guard(root, steps["a006:s0007"], 8, excluded)
    original, candidate = pgast.record(before["target_entry"]), pgast.record(after["target_entry"])
    if original["body_sha"] != _function(root, steps["a000:s1436"])["prosrc_sha256"] or candidate["body_sha"] != _function(root, steps["a006:s0007"])["prosrc_sha256"]:
        raise ValueError("Q60_CONFLICT_RETAINED_BODY_EXPECTATION_MISMATCH")
    comparison: dict[str, JsonValue] = {}
    for field in sorted(set(original) | set(candidate)):
        comparison[field] = {"before": original.get(field), "after": candidate.get(field), "equal": original.get(field) == candidate.get(field)}
    return {"predecessor_guard": before, "postcondition_guard": after, "source_catalog_field_comparison": comparison,
        "abi_declaration_to_catalog_evidence": _retained_abi_evidence(root, steps, original, candidate),
        "source_catalog_expectations_equal_excluding_prosrc": all(original.get(field) == candidate.get(field) for field in set(original) | set(candidate) if field != "body_sha"),
        "runtime_catalog_equivalence_verified": False,
        "declaration_equivalence_notes": {
            "json_qualification": "原CREATE json与候选pg_catalog.json在两份源冻结catalog中均为pg_catalog.json；实际名称绑定仍未执行验证。",
            "option_order": "CREATE选项顺序不同，但源冻结catalog逐字段相同；原生ABI声明树仍保留此差异，不把顺序当属性改变。",
            "cost_leakproof": "原版未显式写COST/LEAKPROOF，候选COST100/NOT LEAKPROOF；前后源冻结catalog均cost=100、leakproof=false。不是本工具实查PG默认或目录。",
            "guard_location": "原prosrc hash在install.sql第3条metadata_guard的frozen目标条目；循环按唯一namespace/name回读pg_proc并比全条目（含body_sha），确实guard本函数，但该DO被固定图exclude_outside_fixed_fragment排除。CREATE本身没有此前像校验。",
            "remaining_blocker": "未获retained后继差集/整段metadata前后像适配裁定；不得因发现历史guard或声明catalog规格等价就选择候选或把历史DO搬入当前正式库。"}}


def _option_groups(abi: dict[str, JsonValue]) -> dict[str, list[JsonValue]]:
    """参数为native ABI；按选项名保留全部声明值及同名顺序；错误树抛ValueError。"""
    result: dict[str, list[JsonValue]] = {}
    for wrapped in _rows(abi, "options"):
        option = pgast.record(wrapped["DefElem"])
        result.setdefault(_text(option["defname"]), []).append(option["arg"])
    return result


def _retained_abi_evidence(root: Path, steps: dict[str, dict[str, JsonValue]], original: dict[str, JsonValue], candidate: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为根、step和两份独立catalog规格；返回每类native字段到目录字段的比较；未覆盖字段抛异常。"""
    before = pgast.record(_function(root, steps["a000:s1436"])["native_abi"])
    after = pgast.record(_function(root, steps["a006:s0007"])["native_abi"])
    if set(before) != {"funcname", "parameters", "returnType", "options"} or set(after) != set(before):
        raise ValueError("Q60_CONFLICT_RETAINED_ABI_FIELD_UNCOVERED")
    fields: dict[str, tuple[str, ...]] = {
        "funcname": ("namespace", "name"),
        "parameters": ("input_types", "all_types", "argmodes", "argnames", "nargs", "ndefaults", "hasdefaults", "hasvariadic"),
        "returnType": ("return_type", "retset"),
    }
    options: dict[str, tuple[str, ...]] = {"language": ("language",), "volatility": ("volatility",),
        "strict": ("strict",), "security": ("security",), "parallel": ("parallel",), "cost": ("cost",),
        "leakproof": ("leakproof",), "set": ("config",)}
    before_options, after_options = _option_groups(before), _option_groups(after)
    if set(before_options) | set(after_options) != set(options):
        raise ValueError("Q60_CONFLICT_RETAINED_OPTION_UNCOVERED")
    declarations: list[tuple[str, JsonValue, JsonValue, tuple[str, ...]]] = [
        (name, before[name], after[name], names) for name, names in fields.items()]
    declarations.extend(("options/" + name, [value for value in before_options.get(name, [])],
                         [value for value in after_options.get(name, [])], names) for name, names in options.items())
    declarations.append(("options_order", [_text(pgast.record(row["DefElem"])["defname"]) for row in _rows(before, "options")],
                         [_text(pgast.record(row["DefElem"])["defname"]) for row in _rows(after, "options")], ("language", "volatility", "strict", "security", "parallel", "config", "cost", "leakproof")))
    return [{"native_field": name, "declared_before": left, "declared_after": right, "declaration_equal": left == right,
        "source_catalog_fields": {field: {"before": original[field], "after": candidate[field], "equal": original[field] == candidate[field]} for field in names},
        "source_catalog_expectations_equal": all(original[field] == candidate[field] for field in names),
        "evidence_basis": "独立固定install.sql的pre/post metadata_guard frozen条目及实际pg_proc比较循环；不是从当前observed生成expected。",
        "runtime_catalog_equivalence_verified": False} for name, left, right, names in declarations]


def build_report(root: Path) -> dict[str, JsonValue]:
    """参数为根；返回owner条件guard链v2及四组未选择状态；历史字节或原source/ABI/DO漂移抛异常。

    默认v2不覆盖v1，也不刷新pending/runtime/graph源码pin；只记录裁定，不声称正式执行或安装权限已就绪。
    """
    historical = _build_historical_report(root)
    for path, (size, digest) in _HISTORICAL_PINS.items():
        raw = (root / path).read_bytes()
        if len(raw) != size or sha256(raw).hexdigest() != digest:
            raise ValueError("Q60_CONFLICT_HISTORICAL_PIN_MISMATCH:" + path)
        if path == _HISTORICAL_REPORT and _document(raw) != historical:
            raise ValueError("Q60_CONFLICT_HISTORICAL_REPLAY_MISMATCH")
    groups = _rows(historical, "groups")
    steps = {_text(step["id"]): step for step in _rows(_document(_pinned(root, _POLICY)), "steps")}
    chain = _guard_chain(root, groups[0], steps)
    defaults = {"o44_economic_planner": "a000:s1860", "o44_projection_append": "a000:s1863", "execute_request": "a021:s0001"}
    blocked: list[JsonValue] = []
    for group in groups:
        name = _text(group["group"])
        guard = name == "bounded_brief_guard"
        group.update({"effective_implementation_selected": guard,
            "status": "conditionally_authorized_not_run" if guard else "blocked",
            "effective_implementation": "a113:s0031" if guard else None,
            "baseline_default_step_id": defaults.get(name), "candidate_successor_difference_signed": False})
        for member in _rows(group, "members"):
            member["status"] = "conditionally_authorized_not_run" if guard else "blocked"
            member["effective_implementation_selected"] = guard and member["step_id"] == "a113:s0031"
            if not guard:
                blocked.append(member["step_id"])
        if guard:
            group["origin_anchor_is_effective_selection"] = False
            group["conditional_terminal_prosrc_sha256"] = _GUARD_BODY_SHA[-1]
        else:
            group["default_is_successor_selection_or_runtime_proof"] = False
    retained = _retained_evidence(root, steps, _document(_pinned(root, _BASE)))
    return {**historical, "format": "q60-implementation-conflicts-v2", "groups": [group for group in groups],
        "effective_implementation_selected": False, "conditionally_selected_group_count": 1,
        "unselected_blocked_group_count": 4, "blocked_step_count": len(blocked), "blocked_steps": sorted(blocked, key=_text),
        "conditional_guard_step_count": 4, "retained_nested_source_evidence": retained,
        "historical_v1": {"path": _HISTORICAL_REPORT, "bytes": _HISTORICAL_PINS[_HISTORICAL_REPORT][0],
            "sha256": _HISTORICAL_PINS[_HISTORICAL_REPORT][1], "meaning": "历史12条全阻断证据，原字节保留；v2只叠加明确owner裁定，不倒改历史结论。"},
        "authority_decision": {"source": "explicit_owner_instruction_in_current_task", "scope": "guard_ordered_upgrade_only",
            "formal_execution_verified": False, "all_implementations_selected": False},
        "source_pin_changes": {"original_source_pins": historical["source_pins"], "original_pins_changed": False,
            "added_historical_artifact_pins": {path: {"bytes": size, "sha256": digest} for path, (size, digest) in _HISTORICAL_PINS.items()},
            "reason": "v2叠加owner有序guard裁定及原DO来源证据；没有收养并行prefix/graph/runtime新源码，也不刷新pending。"},
        "barrier_contract": {"diagnostic": _CONFLICT, "guard_upgrade_chain": chain,
            "remaining_blocked_groups": [name for name, _ in _GROUPS if name != "bounded_brief_guard"],
            "remaining_blocked_steps": blocked, "baseline_defaults_do_not_release_conflict_barriers": True,
            "graph_installed_by_this_tool": False, "runtime_validation_status": "not_run",
            "root_rollback_required": True}}


def render_report(report: dict[str, JsonValue]) -> str:
    """参数为报告对象；返回稳定排序UTF8 JSON文本；不可序列化值抛TypeError。"""
    return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def validate_report(root: Path, raw: bytes) -> dict[str, JsonValue]:
    """参数为根与待验报告字节；返回重放一致的报告；来源或报告任何字段漂移抛ValueError。"""
    actual = _document(raw)
    expected = build_report(root)
    if actual != expected:
        raise ValueError("Q60_CONFLICT_REPORT_MISMATCH")
    return actual


def main(argv: Sequence[str] | None = None) -> int:
    """参数为可选CLI参数；返回成功码并只输出JSON；来源/报告漂移或参数错误抛异常/退出。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-report", action="store_true", help="只向stdout重放候选报告，不写文件")
    args = parser.parse_args(argv)
    report = build_report(_ROOT) if args.print_report else validate_report(_ROOT, (_ROOT / _REPORT).read_bytes())
    print(render_report(report) if args.print_report else render_report({
        "groups": report["group_count"], "blocked_steps": report["blocked_step_count"], "sealed_single_create": len(pgast.array(report["sealed_views"])),
        "conditional_guard_steps": report["conditional_guard_step_count"], "unselected_blocked_groups": report["unselected_blocked_group_count"],
        "runtime_validation_status": "not_run", "runtime_binding_not_verified": True, "sql_executed": False}), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
