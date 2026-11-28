"""只读解析固定 Q60 DCL：以角色/对象创建链和原字节偏序证明局部 ACL，不执行 SQL。"""

import argparse
import ast
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_OUTPUT = "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_FOUNDATION = "dayu/investment/storage/migrations/versions/0001_platform_foundation.py"
_UPGRADE = "dayu/investment/storage/migrations/_f0_upgrade_ddl.py"
_ROLES = "dayu/investment/storage/migrations/_migration_authority_roles.py"
_M3_BOOTSTRAP = "dayu/investment/storage/human_session_migrations/bootstrap.py"
_M3_CATALOG = "dayu/investment/storage/human_session_migrations/catalog.py"
_AUTHORITY_PINS = (
    (_FOUNDATION, 30839, "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518"),
    (_UPGRADE, 5589, "6773bcfeb626503839e384c14042156eee19fe2b03420d825a73536afcc3fc1f"),
    (_ROLES, 13219, "c01325d77b17761a708aad2fea3a386122d412eecd0252beb34c47c2fb2ab0ca"),
    (_M3_BOOTSTRAP, 1122, "3210c413cce6bbfa79d54274be741ed16df13b833cdcf5fbe85ab4306c9b7836"),
    (_M3_CATALOG, 8029, "ced2dfcd3c4eaa53f14e62d6c39d528e730130011240f9a432a8c1d4662de745"),
)
_PRIVILEGES = {
    "table": frozenset(("select", "insert", "update", "delete", "truncate", "references", "trigger", "all")),
    "function": frozenset(("execute", "all")), "schema": frozenset(("usage", "create", "all")),
    "type": frozenset(("usage", "all")), "function_wildcard": frozenset(("execute", "all")),
}
_PROVIDERS = {
    "ROLE_CREATOR_MISSING": "Q60 角色 DDL 维护者/部署 owner：提供原角色创建 SQL、属性及前驱步骤；不需要凭据。",
    "OBJECT_CREATOR_MISSING": "对应资产维护者：提供精确身份的原建表/建函数/建 schema/type 步骤与来源。",
    "CREATOR_NOT_EARLIER": "安装顺序维护者：修订新版本依赖图；不得跳步或改固定 v1。",
    "WILDCARD_CATALOG_REQUIRED": "对应 schema 维护者：提供 ALL FUNCTIONS 的封闭对象集合及摘要。",
    "GRAMMAR_UNSUPPORTED": "解析器维护者：补真实语法样本的显式规则和拒绝测试。",
    "SOURCE_ORDER_UNPROVEN": "原资产维护者：澄清重叠/缺失选择器或原字节顺序与具体安装序列的冲突。",
}


@dataclass(frozen=True)
class DCL:
    """完整消费单条 GRANT/REVOKE 的静态语义；不携带执行句柄。"""

    operation: str
    kind: str
    targets: tuple[str, ...]
    roles: tuple[str, ...]
    privileges: tuple[tuple[str, tuple[str, ...]], ...]
    grant_option: bool
    grant_option_only: bool
    behavior: str


def _digest(value: JsonValue) -> str:
    """参数为 JSON 值；返回规范编码摘要；不可编码时抛 TypeError。"""
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _split(parts: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """参数为 token 列表；返回括号外逗号分组；不平衡、空项或注入分号抛 ValueError。"""
    result: list[tuple[str, ...]] = []
    start = depth = 0
    for position, token in enumerate(parts):
        if token in ("(", "["):
            depth += 1
        elif token in (")", "]"):
            depth -= 1
        if depth < 0 or token == ";":
            raise ValueError("GRAMMAR_UNSUPPORTED")
        if token == "," and depth == 0:
            result.append(parts[start:position])
            start = position + 1
    result.append(parts[start:])
    if depth or any(not item for item in result):
        raise ValueError("GRAMMAR_UNSUPPORTED")
    return tuple(result)


def _qualified(parts: tuple[str, ...]) -> str:
    """参数为完整对象名 token；返回不猜 search_path 的限定身份；非法或未限定抛 ValueError。"""
    if len(parts) != 3 or parts[1] != "." or any(re.fullmatch(r"[a-z_][a-z_0-9]*", part) is None for part in parts[::2]):
        raise ValueError("GRAMMAR_UNSUPPORTED")
    return parts[0] + "." + parts[2]


def parse_dcl(raw: bytes) -> DCL:
    """参数为单条原始 SQL；返回角色、对象、权限/列及 grant option；未完全消费语法抛 ValueError。"""
    parts = order.tokens(raw)
    if not parts or parts[-1] != ";" or parts.count(";") != 1 or parts[0] not in ("grant", "revoke"):
        raise ValueError("GRAMMAR_UNSUPPORTED")
    operation = parts[0]
    header = re.match(rb"\s*-- P1:\d+ (\w+)", raw)
    if header is not None:
        expected = {b"base_acl_reset": "revoke", b"base_acl_grant": "grant", b"accepted_proof_column_acl": "grant"}
        if expected.get(header[1]) != operation:
            raise ValueError("GRAMMAR_UNSUPPORTED")
    option_only = parts[1:4] == ("grant", "option", "for")
    start = 4 if option_only else 1
    if option_only and operation != "revoke":
        raise ValueError("GRAMMAR_UNSUPPORTED")
    if "on" not in parts or ("to" if operation == "grant" else "from") not in parts:
        raise ValueError("GRAMMAR_UNSUPPORTED")
    on = parts.index("on")
    direction = parts.index("to" if operation == "grant" else "from", on + 1)
    target_tokens = parts[on + 1:direction]
    if target_tokens[:4] == ("all", "functions", "in", "schema"):
        kind, target_tokens = "function_wildcard", target_tokens[4:]
    elif target_tokens and target_tokens[0] in _PRIVILEGES:
        kind, target_tokens = target_tokens[0], target_tokens[1:]
    else:
        kind = "table"
    targets: list[str] = []
    for target in _split(target_tokens):
        if kind == "function":
            if len(target) < 5 or target[3] != "(" or target[-1] != ")":
                raise ValueError("GRAMMAR_UNSUPPORTED")
            targets.append(_qualified(target[:3]) + "(" + order._arguments(target, 3, False) + ")")
        elif kind in ("schema", "function_wildcard"):
            if len(target) != 1 or re.fullmatch(r"[a-z_][a-z_0-9]*", target[0]) is None:
                raise ValueError("GRAMMAR_UNSUPPORTED")
            targets.append(target[0])
        else:
            targets.append(_qualified(target))
    tail = parts[direction + 1:-1]
    grant_option = tail[-3:] == ("with", "grant", "option")
    if grant_option:
        if operation != "grant":
            raise ValueError("GRAMMAR_UNSUPPORTED")
        tail = tail[:-3]
    behavior = tail[-1] if tail and tail[-1] in ("cascade", "restrict") else "default"
    if behavior != "default":
        if operation != "revoke":
            raise ValueError("GRAMMAR_UNSUPPORTED")
        tail = tail[:-1]
    roles: list[str] = []
    for role in _split(tail):
        if len(role) != 1 or re.fullmatch(r"[a-z_][a-z_0-9]*", role[0]) is None:
            raise ValueError("GRAMMAR_UNSUPPORTED")
        roles.append(role[0])
    privileges: list[tuple[str, tuple[str, ...]]] = []
    for group in _split(parts[start:on]):
        privilege = group[0]
        remainder = group[2:] if group[:2] == ("all", "privileges") else group[1:]
        columns: tuple[str, ...] = ()
        if remainder:
            if kind != "table" or remainder[0] != "(" or remainder[-1] != ")":
                raise ValueError("GRAMMAR_UNSUPPORTED")
            column_groups = _split(remainder[1:-1])
            if any(len(column) != 1 or re.fullmatch(r"[a-z_][a-z_0-9]*", column[0]) is None for column in column_groups):
                raise ValueError("GRAMMAR_UNSUPPORTED")
            columns = tuple(column[0] for column in column_groups)
            if privilege not in ("all", "select", "insert", "update", "references"):
                raise ValueError("GRAMMAR_UNSUPPORTED")
        if privilege not in _PRIVILEGES[kind]:
            raise ValueError("GRAMMAR_UNSUPPORTED")
        privileges.append((privilege, columns))
    if len(set(targets)) != len(targets) or len(set(roles)) != len(roles):
        raise ValueError("GRAMMAR_UNSUPPORTED")
    return DCL(operation, kind, tuple(targets), tuple(roles), tuple(privileges), grant_option, option_only, behavior)


def _semantic(parsed: DCL) -> dict[str, JsonValue]:
    """参数为解析结果；返回可固定摘要的显式字段；无预期异常。"""
    expanded: set[tuple[str, tuple[str, ...]]] = set()
    for name, columns in parsed.privileges:
        names = _PRIVILEGES[parsed.kind] - {"all"} if name == "all" else frozenset((name,))
        if columns and name == "all":
            names = frozenset(("select", "insert", "update", "references"))
        expanded.update((privilege, columns) for privilege in names)
    return {"operation": parsed.operation, "object_type": parsed.kind,
            "targets": [name for name in parsed.targets], "target_roles": [name for name in parsed.roles],
            "privileges": [{"name": name, "columns": [column for column in columns]} for name, columns in parsed.privileges],
            "privilege_set": [{"name": name, "columns": [column for column in columns]} for name, columns in sorted(expanded)],
            "with_grant_option": parsed.grant_option, "revoke_grant_option_only": parsed.grant_option_only,
            "revoke_behavior": parsed.behavior}


def _variant(raw: bytes, parsed: DCL) -> str:
    """参数为原件与完整解析；返回覆盖分组；P1 注释只分类，操作仍由真实语句核对，无预期异常。"""
    header = re.match(rb"\s*-- P1:\d+ (\w+)", raw)
    if header is not None:
        return header[1].decode()
    parts = order.tokens(raw)
    on = parts.index("on")
    category = "DAYU_PLATFORM" if parts[on + 1] == "dayu_platform" else parsed.kind.upper()
    return f"direct_{parsed.operation.upper()}_ON_{category}"


def _span(raw: bytes, first: bytes, last: bytes) -> dict[str, JsonValue]:
    """参数为固定原件及唯一首锚/尾锚；返回精确来源区间与摘要；缺失或重复抛 ValueError。"""
    if raw.count(first) != 1:
        raise ValueError("Q60_ACL_AUTHORITY_SELECTOR_DRIFT")
    start = raw.index(first)
    end = raw.index(last, start) + len(last)
    return {"start": start, "end": end, "sha256": sha256(raw[start:end]).hexdigest()}


def _authorities(root: Path) -> tuple[list[JsonValue], dict[str, dict[str, JsonValue]]]:
    """参数为工作树；返回冻结创建链与角色索引；任一原协议源漂移即失败，不连接数据库。"""
    sources: dict[str, bytes] = {}
    pins: list[JsonValue] = []
    for path, size, digest in _AUTHORITY_PINS:
        raw = (root / path).read_bytes()
        if len(raw) != size or sha256(raw).hexdigest() != digest:
            raise ValueError(f"Q60_ACL_AUTHORITY_SOURCE_DRIFT:{path}")
        sources[path] = raw
        pins.append({"path": path, "bytes": size, "sha256": digest})
    roles: dict[str, dict[str, JsonValue]] = {"public": {
        "kind": "builtin_public_principal", "creator_step": "builtin:PUBLIC", "precedes": _FRONTIER,
        "basis": "PUBLIC is the implicit PostgreSQL all-roles principal, not a creatable pg_roles entry"}}
    foundation = sources[_FOUNDATION]
    tree = ast.parse(foundation)
    for role in ("dayu_platform_app", "dayu_platform_audit"):
        sql = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
               and isinstance(node.value, str) and node.value.startswith("CREATE ROLE " + role + " ")]
        if len(sql) != 1:
            raise ValueError("Q60_ACL_AUTHORITY_SELECTOR_DRIFT")
        roles[role] = {"kind": "original_0001_role_creation", "creator_step": f"frontier:0001:{role}",
            "precedes": _FRONTIER, "source": _FOUNDATION, "source_sha256": _AUTHORITY_PINS[0][2],
            "creation_sql_sha256": sha256(sql[0].encode()).hexdigest(), "creation_sql": sql[0]}
    upgrade = sources[_UPGRADE]
    selector = _span(upgrade, b"    for role in _ROLE_NAMES:", b"    owner, executor = read_migration_authority_roles(connection)")
    for role, node in (("dayu_platform_function_owner", "F"), ("dayu_platform_system_executor", "E")):
        roles[role] = {"kind": "original_0010_role_creation", "creator_step": f"frontier:0010:{node}:{role}",
            "precedes": _FRONTIER, "source": _UPGRADE, "selector": selector,
            "role_names_source": _ROLES, "receipt_node": node, "required_frontier": "strict original PBFEI/0010"}
    role = "dayu_published_brief_ack_owner"
    roles[role] = {"kind": "original_M3_owner_creation_or_exact_admission", "creator_step": f"frontier:0009:{role}",
        "precedes": _FRONTIER, "source": _M3_BOOTSTRAP,
        "selector": _span(sources[_M3_BOOTSTRAP], b"  CREATE ROLE dayu_published_brief_ack_owner", b"NOREPLICATION NOBYPASSRLS;"),
        "strict_existing_profile_source": _M3_CATALOG, "required_frontier": "strict M3 owner/no-membership admission, not head-only"}
    return pins, roles


def _unit(step: dict[str, JsonValue], sources: dict[str, bytes]) -> bytes:
    """参数为原步骤和已核来源；返回精确原字节；选择器或摘要漂移抛 ValueError。"""
    selector = step.get("selector")
    if not isinstance(selector, list) or len(selector) != 2:
        raise ValueError("Q60_ACL_SELECTOR_INVALID")
    start, end = selector
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("Q60_ACL_SELECTOR_INVALID")
    raw = sources[order.text_value(step["source"])][start:end]
    if sha256(raw).hexdigest() != step["sha256"]:
        raise ValueError(f"Q60_ACL_SELECTOR_DRIFT:{step['id']}")
    return raw


def _indexes(base: dict[str, JsonValue], sources: dict[str, bytes]) -> tuple[
    dict[str, list[str]], dict[str, list[dict[str, JsonValue]]], dict[str, dict[str, JsonValue]],
]:
    """参数为固定顺序和原件；返回对象创建、按偏移资产序列及显式角色创建；坏选择器抛异常。"""
    creators: dict[str, list[str]] = {}
    by_source: dict[str, list[dict[str, JsonValue]]] = {}
    roles: dict[str, dict[str, JsonValue]] = {}
    for step in order.rows(base, "steps"):
        if "selector" not in step:
            continue
        raw = _unit(step, sources)
        path = order.text_value(step["source"])
        by_source.setdefault(path, []).append(step)
        description = order.describe(order.Unit(order.text_value(step["id"]), path, 0, len(raw), raw, "candidate"))
        if description.creates and description.kind in ("table", "function", "schema", "type", "view"):
            creators.setdefault(description.key, []).append(order.text_value(step["id"]))
        parts = order.tokens(raw)
        if len(parts) > 3 and parts[:2] == ("create", "role") and re.fullmatch(r"[a-z_][a-z_0-9]*", parts[2]):
            roles.setdefault(parts[2], {"kind": "pinned_explicit_role_creation", "creator_step": step["id"],
                              "source": path, "selector": step["selector"], "creation_sql_sha256": step["sha256"]})
    return creators, by_source, roles


def _offset(step: dict[str, JsonValue]) -> int:
    """参数为精确步骤；返回原字节起点；选择器形状不符抛 ValueError。"""
    selector = step["selector"]
    if not isinstance(selector, list) or type(selector[0]) is not int:
        raise ValueError("Q60_ACL_SELECTOR_INVALID")
    return selector[0]


def _byte_order(steps: list[dict[str, JsonValue]], positions: dict[str, int]) -> dict[str, JsonValue]:
    """参数为同源步骤和执行位置；返回按真实字节排序的证明；重叠或逆序保留拒绝原因。"""
    ordered = sorted(steps, key=_offset)
    identities = [order.text_value(step["id"]) for step in ordered]
    valid = all(positions[left] < positions[right] for left, right in zip(identities, identities[1:]))
    previous_end = 0
    for step in ordered:
        selector = step["selector"]
        assert isinstance(selector, list) and type(selector[1]) is int
        valid = valid and previous_end <= _offset(step)
        previous_end = selector[1]
    material: list[JsonValue] = [{"id": step["id"], "selector": step["selector"], "sha256": step["sha256"]} for step in ordered]
    return {"verified": valid, "source_order_sha256": _digest(material), "ordered_steps": [identity for identity in identities],
            "basis": "strict original byte offsets and non-overlap, checked against the concrete topological sequence; no numeric-ID sorting"}


def _resolve_entry(step: dict[str, JsonValue], raw: bytes, positions: dict[str, int],
        creators: dict[str, list[str]], roles: dict[str, dict[str, JsonValue]], byte_order: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为原步骤、字节及来源索引；返回三重创建链判定；不支持项保留样本和提供方，无执行副作用。"""
    result: dict[str, JsonValue] = {"id": step["id"], "source": step["source"], "selector": step["selector"],
        "original_acl_source_sha256": step["sha256"], "sql_text": raw.decode(), "source_order_sha256": byte_order["source_order_sha256"]}
    missing: set[str] = set()
    try:
        parsed = parse_dcl(raw)
    except ValueError:
        result.update({"parsed": None, "resolved_acl": False, "missing": ["GRAMMAR_UNSUPPORTED"],
                       "resolved_asset_order": byte_order["verified"] is True})
        return result
    semantic = _semantic(parsed)
    result["parsed"], result["parsed_sha256"] = semantic, _digest(semantic)
    result["variant"] = _variant(raw, parsed)
    role_proofs: list[JsonValue] = []
    for role in parsed.roles:
        proof = roles.get(role)
        if proof is None:
            missing.add("ROLE_CREATOR_MISSING")
            role_proofs.append({"role": role, "verified": False})
        else:
            creator = order.text_value(proof["creator_step"])
            prior = creator.startswith(("frontier:", "builtin:")) or positions.get(creator, len(positions)) < positions[order.text_value(step["id"])]
            if not prior:
                missing.add("CREATOR_NOT_EARLIER")
            role_proofs.append({"role": role, "verified": prior, "authority": proof})
    targets: list[JsonValue] = []
    for target in parsed.targets:
        key = parsed.kind + ":" + target
        candidates = list(creators.get(key, []))
        if parsed.kind == "table":
            candidates += creators.get("view:" + target, [])
        if parsed.kind == "type":
            candidates += creators.get("table:" + target, [])
        prior = [identity for identity in candidates if positions[identity] < positions[order.text_value(step["id"])]]
        if parsed.kind == "schema" and target == "dayu_platform":
            prior = [_FRONTIER]
        if parsed.kind == "function_wildcard":
            missing.add("WILDCARD_CATALOG_REQUIRED")
        elif not candidates and not prior:
            missing.add("OBJECT_CREATOR_MISSING")
        elif not prior:
            missing.add("CREATOR_NOT_EARLIER")
        targets.append({"object": key, "verified": bool(prior), "creator_steps": [identity for identity in prior],
                        "later_candidates": [identity for identity in candidates if identity not in prior]})
    if byte_order["verified"] is not True:
        missing.add("SOURCE_ORDER_UNPROVEN")
    result.update({"role_proofs": role_proofs, "object_proofs": targets, "resolved_acl": not missing,
        "resolved_asset_order": byte_order["verified"] is True, "missing": [reason for reason in sorted(missing)]})
    result["proof_sha256"] = _digest(result)
    return result


def _counts(steps: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为完整步骤；返回状态及问题计数；坏问题字段抛 ValueError。"""
    issues: Counter[str] = Counter()
    for step in steps:
        values = step["unresolved"]
        if not isinstance(values, list):
            raise ValueError("Q60_ACL_ISSUE_SHAPE")
        issues.update(order.text_value(value) for value in values)
    return {"unresolved": sum(step["status"] == "unresolved" for step in steps),
            "static_order_proven": sum(step["status"] == "static_order_proven" for step in steps),
            "issues": {name: count for name, count in sorted(issues.items())}}


def build_resolution(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为工作树与归档根；返回只读 ACL 证明及完整派生状态表；固定源或图漂移抛 ValueError。"""
    raw = (root / _BASE).read_bytes()
    if sha256(raw).hexdigest() != _BASE_SHA:
        raise ValueError("Q60_ACL_BASE_DRIFT")
    base = order.from_sources(root, archive_root)
    order.validate_order(raw, base)
    pins, role_proofs = _authorities(root)
    sources: dict[str, bytes] = {}
    source_pins: list[JsonValue] = []
    for asset in order.rows(base, "assets"):
        path = order.text_value(asset["path"])
        source = read_source(root, archive_root, path)
        if len(source) != asset["bytes"] or sha256(source).hexdigest() != asset["sha256"]:
            raise ValueError(f"Q60_SOURCE_DRIFT:{path}")
        sources[path] = source
        source_pins.append({"path": path, "bytes": asset["bytes"], "sha256": asset["sha256"]})
    steps = order.rows(base, "steps")
    positions = {order.text_value(step["id"]): position for position, step in enumerate(steps)}
    creators, by_source, local_roles = _indexes(base, sources)
    roles = {**local_roles, **role_proofs}
    byte_orders = {path: _byte_order(values, positions) for path, values in by_source.items()}
    entries: list[JsonValue] = []
    effective: list[dict[str, JsonValue]] = []
    for step in steps:
        issues = step["unresolved"]
        assert isinstance(issues, list)
        remaining = list(issues)
        if "acl" in issues:
            entry = _resolve_entry(step, _unit(step, sources), positions, creators, roles, byte_orders[order.text_value(step["source"])])
            entries.append(entry)
            if entry["resolved_acl"] is True:
                remaining.remove("acl")
            if "asset_order" in remaining and entry["resolved_asset_order"] is True:
                remaining.remove("asset_order")
        status = ("unresolved" if remaining else "static_order_proven") if step["status"] == "unresolved" else step["status"]
        effective.append({"id": step["id"], "status": status, "unresolved": remaining})
    order._depends_graph(steps)
    variants: Counter[str] = Counter(order.text_value(entry["variant"]) for entry in entries
                                   if isinstance(entry, dict) and "variant" in entry)
    return {"format": "DAYU_Q60_ACL_RESOLUTION_V1", "base": {"path": _BASE, "sha256": _BASE_SHA},
        "sql_executed": False, "database_access": False, "installable": False, "live_acl_verified": False,
        "scope": "ACL entries and their associated source-order issues only; no runtime admission or other issue class is resolved",
        "source_pins": source_pins, "authority_source_pins": pins, "providers": {name: value for name, value in _PROVIDERS.items()},
        "source_byte_order": {path: proof for path, proof in sorted(byte_orders.items()) if any(entry["source"] == path for entry in entries if isinstance(entry, dict))},
        "entries": entries, "effective_steps": [step for step in effective], "before": _counts(steps), "after": _counts(effective),
        "parser_coverage": {"total": len(entries), "parsed": sum(isinstance(entry, dict) and entry["parsed"] is not None for entry in entries),
            "unsupported": sum(isinstance(entry, dict) and entry["parsed"] is None for entry in entries),
            "variants": {name: count for name, count in sorted(variants.items())}},
        "role_authorities": {role: proof for role, proof in sorted(roles.items())}}


def validate_resolution(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """参数为落盘证明及从固定来源重算结果；返回无；字段、解析、角色或顺序篡改抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=order._unique)
    if not isinstance(document, dict) or order.render_order(document).encode() != raw or document != expected:
        raise ValueError("Q60_ACL_RESOLUTION_DRIFT")


def main() -> None:
    """参数来自 CLI；只读校验或打印解析产物；任何漂移非零退出，无写出/数据库/安装参数。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--archive-root", type=Path, default=_ROOT.parent)
    parser.add_argument("--resolution", type=Path, default=_ROOT / _OUTPUT)
    parser.add_argument("--print-resolution", action="store_true")
    arguments = parser.parse_args()
    expected = build_resolution(arguments.root, arguments.archive_root)
    if arguments.print_resolution:
        print(order.render_order(expected), end="")
    else:
        validate_resolution(arguments.resolution.read_bytes(), expected)
        before, after = expected["before"], expected["after"]
        assert isinstance(before, dict) and isinstance(after, dict)
        before_issues, after_issues = before["issues"], after["issues"]
        assert isinstance(before_issues, dict) and isinstance(after_issues, dict)
        print(f"Q60_ACL_RESOLUTION: parsed={len(order.rows(expected, 'entries'))}; "
              f"unresolved {before['unresolved']}->{after['unresolved']}; "
              f"acl {before_issues['acl']}->{after_issues['acl']}; "
              f"asset_order {before_issues['asset_order']}->{after_issues['asset_order']}; graph PASS; no SQL/database")


if __name__ == "__main__":
    main()
