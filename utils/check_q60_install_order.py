"""只读构造和核验 Q60 安装偏序；不执行 SQL，不导入夹具，不签发扩展目录。"""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import heapq
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from utils import build_q60_formal_inputs as inputs

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "docs/plans/q60-formal-20261125/"
_INPUT = _DIRECTORY + "formal-input-manifest.json"
_ORDER = _DIRECTORY + "install-order-v1.json"
_INPUT_SHA = "2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f"
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_ROLLBACK = "rollback_entire_root_transaction_keep_original_heads_catalog_and_acl"
_REPLAY = "whole_unit_exact_replay_only_never_adopt_drift"
_BUILTIN_TYPES = {
    "uuid": "uuid", "text": "text", "bytea": "bytea", "boolean": "bool", "bool": "bool",
    "integer": "int4", "int": "int4", "int4": "int4", "bigint": "int8", "int8": "int8",
    "smallint": "int2", "int2": "int2", "numeric": "numeric", "decimal": "numeric",
    "character": "bpchar", "char": "bpchar", "bpchar": "bpchar", "character varying": "varchar",
    "varchar": "varchar", "json": "json", "jsonb": "jsonb", "date": "date", "oid": "oid",
    "timestamp with time zone": "timestamptz", "timestamptz": "timestamptz",
    "timestamp without time zone": "timestamp", "timestamp": "timestamp", "record": "record",
    "double precision": "float8", "float8": "float8", "real": "float4", "float4": "float4",
    "void": "void", "interval": "interval", "regclass": "regclass", "regprocedure": "regprocedure",
}
_TOKEN = re.compile(r'\s+|--[^\n]*(?:\n|$)|/\*|\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$|'
                    r"[Ee]?'|\"(?:\"\"|[^\"])*\"|[A-Za-z_][A-Za-z_0-9$]*|.", re.S)
_REFERENCE = re.compile(r"(?:dayu_[a-z_0-9]+)\.[a-z_0-9]+")
_ISSUES = {
    "body_dependencies": "美元体/运行期读取与调用的完整依赖未证明；必须审正文、动态 SQL 和受控读取后继。",
    "unparsed": "非已支持的顶层 DDL；必须分离 DO、数据、角色、事务与元数据断言的实际对象及依赖。",
    "asset_order": "该来源只有输入身份，没有跨文件安装次序的直接证据；来源排序不是依赖证明。",
    "replacement": "存在替换或重复定义；必须固定受控前后像、签名与写入块，不能覆盖已有函数。",
    "acl": "DCL 尚未逐条证明精确目标、最终 ACL 与不扩张旧权限；不得直接执行。",
    "extension": "extension 版本、规范对象全集与 owner 准入未固定。",
    "generated": "仅有纯生成摘要；尚无生产生成器与实际列/类型/可空性核验。",
    "python": "Python 只是来源证据；嵌入 DDL/seed/测试桥与生成逻辑尚未拆成独立安装操作。",
    "catalog": "最终规范 DDL、owner、ACL、proconfig/prosrc 和独立 owner 签发摘要尚未完成。",
    "reference": "静态对象引用不在已声明创建者或真实 F0 表前驱中；不得猜测它已存在。",
    "unsupported_extension_kind": "当前扩展格式仅支持 schema/table/function；该对象须明确受控声明方案。",
}


@dataclass(frozen=True)
class Unit:
    """精确原件语句或 P1 块；不含可执行连接或 SQL 输出。"""

    identity: str
    source: str
    start: int
    end: int
    raw: bytes
    disposition: str


@dataclass(frozen=True)
class Description:
    """静态词法识别结果；未知部分保留，绝不当作完整 PG 解析。"""

    kind: str
    key: str
    target: str
    creates: bool
    references: tuple[str, ...]
    issues: tuple[str, ...]


def rows(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为 JSON 对象和列表键；返回严格记录列表；形状不符抛 ValueError。"""
    values = document.get(key)
    if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
        raise ValueError(f"Q60_ORDER_SHAPE:{key}")
    return [value for value in values if isinstance(value, dict)]


def text_value(value: JsonValue) -> str:
    """参数为 JSON 值；返回原字符串；非字符串抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_ORDER_TEXT_REQUIRED")
    return value


def _number(value: JsonValue) -> int:
    """参数为 JSON 值；返回非负整数；布尔或其他值抛 ValueError。"""
    if type(value) is not int or value < 0:
        raise ValueError("Q60_ORDER_INTEGER_REQUIRED")
    return value


def tokens(raw: bytes) -> tuple[str, ...]:
    """参数为 UTF-8 SQL；返回剔除注释和字面量内容的 token；不闭合区域抛 ValueError。"""
    source = raw.decode()
    result: list[str] = []
    position = 0
    while position < len(source):
        matched = _TOKEN.match(source, position)
        if matched is None:
            raise ValueError("Q60_ORDER_TOKEN_INVALID")
        token = matched[0]
        position = matched.end()
        if token.isspace() or token.startswith("--"):
            continue
        if token == "/*":
            depth = 1
            while depth and position < len(source):
                if source.startswith("/*", position):
                    depth += 1
                    position += 2
                elif source.startswith("*/", position):
                    depth -= 1
                    position += 2
                else:
                    position += 1
            if depth:
                raise ValueError("Q60_ORDER_UNCLOSED_COMMENT")
        elif token.startswith("$"):
            end = source.find(token, position)
            if end < 0:
                raise ValueError("Q60_ORDER_UNCLOSED_BODY")
            position = end + len(token)
            result.append("$body$")
        elif token in ("'", "E'", "e'"):
            closed = False
            while position < len(source):
                if token.lower() == "e'" and source[position] == "\\":
                    position += 2
                elif source[position] == "'":
                    position += 1
                    if position < len(source) and source[position] == "'":
                        position += 1
                    else:
                        closed = True
                        break
                else:
                    position += 1
            if not closed:
                raise ValueError("Q60_ORDER_UNCLOSED_STRING")
            result.append("$literal$")
        else:
            result.append(token[1:-1].replace('""', '"') if token.startswith('"') else token.lower())
    return tuple(result)


def _name(parts: tuple[str, ...], start: int) -> tuple[str, int]:
    """参数为 token 与名称起点；返回限定名和下一个位置；缺失名称抛 ValueError。"""
    if start >= len(parts) or re.fullmatch(r"[a-z_][a-z_0-9]*", parts[start]) is None:
        raise ValueError("Q60_ORDER_NAME_UNRESOLVED")
    end = start + 1
    while end + 1 < len(parts) and parts[end] == ".":
        end += 2
    return ".".join(parts[start:end:2]), end


def _arguments(parts: tuple[str, ...], start: int, declaration: bool) -> str:
    """参数为 token、左括号位置和是否声明参数；返回词法身份参数；不闭合抛 ValueError。

    参数名、内建类型别名与 typmod 作纯语法归一；最终 PG 身份核验仍为 unresolved。
    """
    if start >= len(parts) or parts[start] != "(":
        raise ValueError("Q60_ORDER_SIGNATURE_UNRESOLVED")
    arguments: list[str] = []
    current: list[str] = []
    depth = 0
    for token in parts[start + 1:]:
        if token == ")" and depth == 0 or token == "," and depth == 0:
            arguments.append(_argument_type(current, declaration))
            current = []
            if token == ")":
                return ",".join(arguments)
        else:
            depth += (token == "(") - (token == ")")
            current.append(token)
    raise ValueError("Q60_ORDER_SIGNATURE_UNRESOLVED")


def _argument_type(parts: list[str], declaration: bool) -> str:
    """参数为单个参数 token 和声明标志；返回词法类型身份；空参数返回空串，无预期异常。"""
    values = list(parts)
    if declaration:
        for marker in ("default", "="):
            if marker in values:
                values = values[:values.index(marker)]
        if values and values[0] in ("in", "inout", "variadic"):
            values = values[1:]
        if len(values) > 1 and values[1] not in (".", "(", "[", "with", "without", "varying", "precision"):
            values = values[1:]
    clean: list[str] = []
    depth = 0
    for token in values:
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif depth == 0:
            clean.append(token)
    name = " ".join(clean).replace(" . ", ".").replace(" [ ]", "[]")
    array = "[]" if name.endswith("[]") else ""
    base = name.removesuffix(array) if array else name
    builtin = _BUILTIN_TYPES.get(base.removeprefix("pg_catalog."))
    return ("pg_catalog." + builtin if builtin is not None else base) + array


def _columns(parts: tuple[str, ...], start: int) -> tuple[str, ...]:
    """参数为 token 和列括号起点；返回简单有序列名；复杂表达式或不闭合抛 ValueError。"""
    if start >= len(parts) or parts[start] != "(":
        raise ValueError("Q60_ORDER_KEY_UNRESOLVED")
    end = parts.index(")", start)
    columns = parts[start + 1:end]
    if not columns or any(token != "," for token in columns[1::2]):
        raise ValueError("Q60_ORDER_KEY_UNRESOLVED")
    return columns[::2]


def _idempotent(unit: Unit, description: Description) -> bool | None:
    """参数为原单元及识别结果；返回语句重复执行属性，未知返回空；不证明精确重放，无预期异常。"""
    parts = tokens(unit.raw)
    if description.kind == "unresolved" or "if" in parts[:6]:
        return None
    if description.kind == "grant" or parts[:3] == ("create", "or", "replace"):
        return True
    if description.creates or description.kind == "constraint":
        return False
    return True if parts and parts[0] == "alter" else None


def describe(unit: Unit) -> Description:
    """参数为已固定语句；返回对象身份、静态引用和缺口；无法识别保留 unresolved，不猜测。"""
    parts = tokens(unit.raw)
    joined = " ".join(parts).replace(" . ", ".")
    references = tuple(sorted(set(_REFERENCE.findall(joined))))
    creates = bool(parts and parts[0] == "create")
    kind = "unresolved"
    target = unit.identity
    key = "unresolved:" + target
    issues: tuple[str, ...] = ()
    try:
        offset = 3 if parts[:3] == ("create", "or", "replace") else 1
        if parts and parts[0] in ("create", "alter") and len(parts) > offset:
            kind = parts[offset]
            if kind in ("schema", "table", "function", "type", "view", "extension"):
                name_start = offset + (4 if parts[offset + 1:offset + 4] == ("if", "not", "exists") else 1)
                target, after = _name(parts, name_start)
                if kind == "function":
                    target += "(" + _arguments(parts, after, creates) + ")"
                if kind == "table" and "constraint" in parts and parts[0] == "alter" and "add" in parts:
                    kind = "constraint"
                    target += "." + parts[parts.index("constraint") + 1]
            elif kind in ("unique", "index"):
                kind = "index"
                target, _ = _name(parts, offset + (2 if parts[offset] == "unique" else 1))
                relation, _ = _name(parts, parts.index("on") + 1)
                if "." not in target:
                    target = relation.rsplit(".", 1)[0] + "." + target
            elif kind in ("policy", "trigger", "constraint"):
                kind = "trigger" if kind in ("trigger", "constraint") else "policy"
                name_start = offset + (2 if parts[offset] == "constraint" else 1)
                relation, _ = _name(parts, parts.index("on") + 1)
                target = relation + "." + parts[name_start]
            else:
                kind = "unresolved"
            if kind != "unresolved":
                key = kind + ":" + target
        elif parts and parts[0] in ("grant", "revoke"):
            kind = "grant"
            key = "grant:" + unit.identity
            target = unit.identity
            issues = ("acl",)
    except (ValueError, IndexError):
        kind, key, target = "unresolved", "unresolved:" + unit.identity, unit.identity
    if kind == "unresolved":
        issues += ("unparsed",)
    if kind == "function" and creates:
        issues += ("body_dependencies", "catalog")
    if kind == "extension":
        issues += ("extension",)
    if kind in ("view", "type"):
        issues += ("catalog",)
    if parts[:3] == ("create", "or", "replace"):
        issues += ("replacement",)
    return Description(kind, key, target, creates, references, issues)


def _units(document: dict[str, JsonValue], root: Path, archive_root: Path) -> tuple[Unit, ...]:
    """参数为已核验输入与来源根；返回所有 P1/SQL 语句精确单元；选择器形状错误抛 ValueError。"""
    result: list[Unit] = []
    for index, asset in enumerate(rows(document, "assets")):
        path = text_value(asset["path"])
        if not path.endswith(".sql") or asset["classification"] == "excluded_diagnostic_or_synthetic":
            continue
        raw = inputs.read_source(root, archive_root, path)
        if len(raw) != asset["bytes"] or sha256(raw).hexdigest() != asset["sha256"]:
            raise ValueError(f"Q60_SOURCE_DRIFT:{path}")
        if asset["classification"] == "p1_original_blocks_not_install_plan":
            for block in rows(document, "p1_blocks"):
                selector = block["selector"]
                if not isinstance(selector, dict):
                    raise ValueError("Q60_ORDER_SELECTOR_INVALID")
                start, end = _number(selector["start"]), _number(selector["end"])
                result.append(Unit(f"a{index:03}:p{_number(block['ordinal']):04}", path, start, end,
                                   raw[start:end], text_value(block["disposition"])))
        else:
            reviews = {_number(review["ordinal"]): review for review in rows(asset, "sql_review_spans")}
            fragments = [fragment for fragment in rows(document, "fragments") if fragment["source"] == path]
            ranges: list[tuple[int, int]] = []
            for fragment in fragments:
                selectors = rows(fragment, "segments") if "segments" in fragment else [fragment["selector"]]
                for selector in selectors:
                    if not isinstance(selector, dict):
                        raise ValueError("Q60_ORDER_SELECTOR_INVALID")
                    ranges.append((_number(selector["start"]), _number(selector["end"])))
            for ordinal, span in enumerate(inputs.sql_spans(raw), 1):
                review = reviews.get(ordinal)
                disposition = "candidate"
                selected_start = span.start
                if fragments:
                    matches = [(max(start, span.start), end) for start, end in ranges
                               if start < span.end <= end and not tokens(raw[span.start:max(start, span.start)])]
                    if not matches:
                        disposition = "exclude_outside_fixed_fragment"
                    else:
                        selected_start = matches[0][0]
                if review is not None and review["old_parent_acl_policy_targets"]:
                    disposition = "exclude_old_parent_acl_policy"
                result.append(Unit(f"a{index:03}:s{ordinal:04}", path, selected_start, span.end,
                                   raw[selected_start:span.end], disposition))
    return tuple(result)


def _depends_graph(steps: list[dict[str, JsonValue]]) -> tuple[str, ...]:
    """参数为操作表；返回确定性拓扑序；重复、未知依赖、自环或环抛 ValueError。"""
    by_id = {text_value(step["id"]): step for step in steps}
    if len(by_id) != len(steps):
        raise ValueError("Q60_ORDER_DUPLICATE_STEP")
    outgoing: dict[str, list[str]] = {identity: [] for identity in by_id}
    degrees: dict[str, int] = {}
    for identity, step in by_id.items():
        dependencies = step["requires"]
        if not isinstance(dependencies, list):
            raise ValueError("Q60_ORDER_DEPENDENCIES_INVALID")
        names = [text_value(value) for value in dependencies]
        if len(set(names)) != len(names) or any(name not in by_id for name in names):
            raise ValueError("Q60_ORDER_UNKNOWN_OR_DUPLICATE_PREDECESSOR")
        degrees[identity] = len(names)
        for predecessor in names:
            outgoing[predecessor].append(identity)
    ready = [identity for identity, degree in degrees.items() if not degree]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        identity = heapq.heappop(ready)
        ordered.append(identity)
        for successor in outgoing[identity]:
            degrees[successor] -= 1
            if degrees[successor] == 0:
                heapq.heappush(ready, successor)
    if len(ordered) != len(steps):
        raise ValueError("Q60_ORDER_CYCLE")
    return tuple(ordered)


def _declaration(description: Description) -> dict[str, JsonValue] | None:
    """参数为词法对象；返回扩展声明映射或空；不产生 owner 签发或摘要，无预期异常。"""
    target = description.target
    if not target.startswith("dayu_platform."):
        return None
    if description.kind in ("constraint", "policy", "trigger"):
        table = target.rsplit(".", 1)[0]
        kind, name = "table", table.split(".", 1)[1]
    elif description.kind == "index":
        candidates = [name for name in description.references if name.startswith("dayu_platform.") and name != target]
        return {"status": "unresolved", "rule": "fold_into_exact_parent_table_ddl", "issue": "catalog",
                "parent_table_candidates": [name for name in candidates]}
    elif description.kind in ("table", "function"):
        kind, name = description.kind, target.split(".", 1)[1].split("(", 1)[0]
    else:
        return {"status": "unresolved", "rule": "no_supported_standalone_extension_declaration",
                "issue": "unsupported_extension_kind"}
    return {"kind": kind, "schema_name": "dayu_platform", "name": name,
            "lexical_signature": target if kind == "function" else "", "status": "unresolved",
            "owner": None, "ddl_sha256": None, "acl_sha256": None, "prosrc_sha256": None,
            "rule": "declare_exact_object_final_attributes_before_owner_issuance", "issue": "catalog"}


def _connect(steps: list[dict[str, JsonValue]], descriptions: dict[str, Description],
             units: dict[str, Unit], parents: frozenset[str]) -> None:
    """参数为操作、解析结果、原单元与真实父表；加入已证明依赖；缺证据记 unresolved。"""
    tables: dict[str, str] = {}
    schemas: dict[str, str] = {}
    previous: dict[str, str] = {}
    security_previous: dict[str, str] = {}
    lexical = {identity: tokens(unit.raw) for identity, unit in units.items() if identity in descriptions}
    keys: dict[tuple[str, tuple[str, ...]], str] = {}
    p1_tail: list[str] = []
    first395: str | None = None
    last395: str | None = None
    v6_last: dict[str, str] = {}
    gist_predecessor: str | None = None
    for step in steps:
        identity = text_value(step["id"])
        if identity == _FRONTIER:
            continue
        description, unit = descriptions[identity], units[identity]
        if description.kind == "extension" and description.target == "btree_gist":
            gist_predecessor = identity
        if description.creates and description.kind == "table":
            tables.setdefault(description.target, identity)
        if description.creates and description.kind == "schema":
            schemas.setdefault(description.target, identity)
        if ":p" in identity:
            p1_tail.append(identity)
            parts = lexical[identity]
            if description.kind == "constraint" and "foreign" not in parts:
                if "primary" in parts or "unique" in parts:
                    marker = parts.index("primary") + 2 if "primary" in parts else parts.index("unique") + 1
                    marker = parts.index("(", marker)
                    keys[(description.target.rsplit(".", 1)[0], _columns(parts, marker))] = identity
        if "original395-native-order.sql" in unit.source:
            first395 = first395 or identity
            last395 = identity
        if "/sql/shadow_execution/00" in unit.source:
            v6_last[Path(unit.source).name[:3]] = identity
    barrier = "barrier:p1-complete"
    steps.append({"id": barrier, "object": None, "object_type": "barrier", "requires": [name for name in sorted(p1_tail)],
        "requires_real_0010_I": True, "status": "unresolved", "unresolved": ["catalog", "extension"],
        "idempotence": "verify_exact_declared_catalog_not_if_not_exists", "statement_idempotent": True, "failure": _ROLLBACK})
    for step in steps:
        identity = text_value(step["id"])
        if identity in (_FRONTIER, barrier):
            continue
        description, unit = descriptions[identity], units[identity]
        dependencies = {_FRONTIER}
        issues = set(description.issues)
        schema = description.target.split(".", 1)[0]
        if schema in schemas and schemas[schema] != identity:
            dependencies.add(schemas[schema])
        for reference in description.references:
            if reference in tables and tables[reference] != identity:
                dependencies.add(tables[reference])
        if ":p" in identity:
            parts = lexical[identity]
            if "gist" in parts:
                issues.add("extension")
                if gist_predecessor is not None:
                    dependencies.add(gist_predecessor)
            if description.kind in ("grant", "policy", "index") or description.kind == "table" and not description.creates:
                for reference in description.references:
                    if reference in tables:
                        if reference in security_previous:
                            dependencies.add(security_previous[reference])
                        security_previous[reference] = identity
            if "foreign" in parts:
                target, after = _name(parts, parts.index("references") + 1)
                key = keys.get((target, _columns(parts, after)))
                if key is not None:
                    dependencies.add(key)
                elif target.split(".", 1)[-1] not in parents:
                    issues.add("reference")
        else:
            if "original395-native-order.sql" not in unit.source and "/sql/shadow_execution/00" not in unit.source:
                issues.add("asset_order")
            if unit.source in previous:
                dependencies.add(previous[unit.source])
            previous[unit.source] = identity
            if identity == first395:
                dependencies.add(barrier)
        if "/sql/shadow_execution/00" in unit.source:
            stage = Path(unit.source).name[:3]
            predecessor = last395 if stage == "001" else v6_last.get(f"{int(stage) - 1:03}")
            if predecessor:
                dependencies.add(predecessor)
        step["requires"] = [name for name in sorted(dependencies)]
        step["unresolved"] = [name for name in sorted(issues)]
        step["status"] = "unresolved" if issues else "static_order_proven"

def build_order(document: dict[str, JsonValue], root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为已核验输入及根目录；返回不含执行权限的候选拓扑清单；未知图或重复身份抛 ValueError。"""
    units = _units(document, root, archive_root)
    descriptions: dict[str, Description] = {}
    objects: dict[str, dict[str, JsonValue]] = {}
    exclusions: list[JsonValue] = []
    steps: list[dict[str, JsonValue]] = [{"id": _FRONTIER, "object": None, "object_type": "precondition",
        "requires": [], "requires_real_0010_I": True, "status": "external_evidence_required",
        "unresolved": [], "idempotence": "verify_original_protocol_receipt_do_not_stamp_or_install_here",
        "statement_idempotent": True, "failure": _ROLLBACK}]
    for unit in units:
        if unit.disposition.startswith("exclude"):
            exclusions.append({"id": unit.identity, "reason": unit.disposition, "sha256": sha256(unit.raw).hexdigest()})
            continue
        description = describe(unit)
        descriptions[unit.identity] = description
        if description.key not in objects:
            objects[description.key] = {"id": description.key, "object_type": description.kind,
                "target": description.target, "f0_extension": _declaration(description), "operations": []}
        operations = objects[description.key]["operations"]
        if not isinstance(operations, list):
            raise ValueError("Q60_ORDER_OPERATIONS_INVALID")
        if description.creates and operations:
            description = Description(description.kind, description.key, description.target, True,
                                      description.references, (*description.issues, "replacement"))
            descriptions[unit.identity] = description
        operations.append(unit.identity)
        steps.append({"id": unit.identity, "object": description.key, "object_type": description.kind,
            "source": unit.source, "selector": [unit.start, unit.end], "sha256": sha256(unit.raw).hexdigest(),
            "requires": [], "requires_real_0010_I": True, "idempotence": _REPLAY, "failure": _ROLLBACK,
            "statement_idempotent": _idempotent(unit, description),
            "status": "unresolved", "unresolved": []})
        if description.creates and description.kind == "table":
            parts = tokens(unit.raw)
            for position, token in enumerate(parts[:-1]):
                if token != "constraint":
                    continue
                target = description.target + "." + parts[position + 1]
                key = "constraint:" + target
                if key not in objects:
                    child = Description("constraint", key, target, True, (), ("catalog",))
                    objects[key] = {"id": key, "object_type": "constraint", "target": target,
                        "f0_extension": _declaration(child), "operations": []}
                child_operations = objects[key]["operations"]
                if not isinstance(child_operations, list):
                    raise ValueError("Q60_ORDER_OPERATIONS_INVALID")
                child_operations.append(unit.identity)
    parents = frozenset(text_value(value) for value in document["old_parent_tables"]
                        ) if isinstance(document["old_parent_tables"], list) else frozenset()
    _connect(steps, descriptions, {unit.identity: unit for unit in units}, parents | {"agent_run_outcome_commits"})
    _add_encoders(document, steps, objects)
    order = _depends_graph(steps)
    by_id = {text_value(step["id"]): step for step in steps}
    assets: list[JsonValue] = []
    for asset in rows(document, "assets"):
        path = text_value(asset["path"])
        category = text_value(asset["classification"])
        assets.append({"path": path, "bytes": asset["bytes"], "sha256": asset["sha256"],
            "classification": category, "status": "inventoried_sql" if path.endswith(".sql") and
                          category != "excluded_diagnostic_or_synthetic" else "excluded" if
                          category == "excluded_diagnostic_or_synthetic" else "reference_only_unresolved",
            "unresolved": ["python"] if path.endswith(".py") else []})
    return {"format": "DAYU_Q60_INSTALL_ORDER_V1", "input_manifest_sha256": _INPUT_SHA,
        "installable": False, "complete_execution_order": False, "database_access": False,
        "sql_executed": False, "owner_extension_issued": False, "assets": assets,
        "frontier_evidence": {"id": _FRONTIER, "public_head": "0010_agent_run_outcomes",
            "m3_head": "0009_human_sessions", "requires": "original authority/anchor/history P-B-F-E-I reconciliation",
            "why": "P1 Q01/invocation FK require genuine ARC authority columns and exact unique keys; no diagnostic delta"},
        "failure_policy": _ROLLBACK, "issues": {key: value for key, value in _ISSUES.items()}, "excluded_units": exclusions,
        "transaction_policy": {"migration_lock": "original_root_transaction_witness_required",
            "root_transactions": 1, "commit_between_steps": False,
            "replay": "compare_exact_whole_unit_heads_catalog_owner_acl_and_receipt_before_noop"},
        "objects": list(objects.values()), "steps": [by_id[identity] for identity in order],
        "f0_platform_conflicts": [key for key, value in objects.items() if value["f0_extension"] is not None],
        "generated_unresolved": [encoder for encoder in rows(document, "generated_encoders")],
        "input_unresolved": document["unresolved"],
        "order_semantics": "Topological linearization of proved edges only; unrelated nodes use stable IDs, not inferred dependency. Unresolved forbids execution.",
        "extension_semantics": "Candidate conflict mapping, not issued declaration. Constraints/indexes/policies/triggers fold into exact table DDL; ACL/owner into target metadata. Existing F0 objects remain excluded."}


def _add_encoders(document: dict[str, JsonValue], steps: list[dict[str, JsonValue]],
                  objects: dict[str, dict[str, JsonValue]]) -> None:
    """参数为输入、步骤和对象表；原位加入13个生成器产出及已知类型前驱；坏形状抛 ValueError。"""
    table_creators: dict[str, str] = {}
    for step in steps:
        if step["object_type"] == "table":
            table_creators.setdefault(text_value(step["object"]), text_value(step["id"]))
    for index, encoder in enumerate(rows(document, "generated_encoders")):
        signature = text_value(encoder["signature"])
        identity = f"generated:{index:02}"
        key = "function:" + signature
        description = Description("function", key, signature, True, (), ("generated", "catalog"))
        if key in objects:
            raise ValueError("Q60_ORDER_GENERATED_DUPLICATE")
        objects[key] = {"id": key, "object_type": "function", "target": signature,
                        "f0_extension": _declaration(description), "operations": [identity]}
        relation = signature.split("(", 1)[1].removesuffix(")")
        dependencies = {_FRONTIER, "barrier:p1-complete"}
        if "table:" + relation in table_creators:
            dependencies.add(table_creators["table:" + relation])
        steps.append({"id": identity, "object": key, "object_type": "function", "source": encoder["source"],
            "sha256": encoder["sha256"], "requires": [name for name in sorted(dependencies)],
            "requires_real_0010_I": True, "idempotence": _REPLAY, "failure": _ROLLBACK,
            "statement_idempotent": False,
            "status": "unresolved", "unresolved": ["generated", "body_dependencies", "catalog"]})


def render_order(document: dict[str, JsonValue]) -> str:
    """参数为顺序清单；返回规范 JSON 字节文本；不可编码抛 TypeError。"""
    fields: list[str] = []
    for key, value in sorted(document.items()):
        if isinstance(value, list):
            encoded = "[\n" + ",\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True,
                separators=(",", ":")) for row in value) + "\n]"
        else:
            encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fields.append(json.dumps(key) + ":" + encoded)
    return "{\n" + ",\n".join(fields) + "\n}\n"


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为 JSON 键值；返回唯一键对象；重复键抛 ValueError。"""
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Q60_ORDER_DUPLICATE_KEY")
        result[key] = value
    return result


def assert_predecessors(step: dict[str, JsonValue], expected: dict[str, JsonValue]) -> None:
    """参数为候选和源码重算操作；返回无；任一依赖或真实 I 前提漂移抛 ValueError。"""
    if step.get("requires") != expected["requires"] or step.get("requires_real_0010_I") != expected["requires_real_0010_I"]:
        raise ValueError(f"Q60_ORDER_PREDECESSOR_DRIFT:{expected['id']}")


def validate_order(raw: bytes, expected: dict[str, JsonValue]) -> None:
    """参数为候选字节与已从固定来源重算的计划；返回无；图、全集、字段或前驱漂移抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(document, dict):
        raise ValueError("Q60_ORDER_DOCUMENT_REQUIRED")
    steps = rows(document, "steps")
    _depends_graph(steps)
    expected_steps = {text_value(step["id"]): step for step in rows(expected, "steps")}
    if {text_value(step["id"]) for step in steps} != expected_steps.keys():
        raise ValueError("Q60_ORDER_STEP_SET_DRIFT")
    seen: set[str] = set()
    for step in steps:
        identity = text_value(step["id"])
        assert_predecessors(step, expected_steps[identity])
        dependencies = step["requires"]
        if not isinstance(dependencies, list) or not all(text_value(value) in seen for value in dependencies):
            raise ValueError(f"Q60_ORDER_PREDECESSOR_NOT_EARLIER:{identity}")
        seen.add(identity)
    actual_objects = rows(document, "objects")
    keys = [text_value(row["id"]) for row in actual_objects]
    if len(keys) != len(set(keys)):
        raise ValueError("Q60_ORDER_DUPLICATE_OBJECT")
    if render_order(document) != render_order(expected) or raw != render_order(document).encode():
        raise ValueError("Q60_ORDER_MANIFEST_DRIFT")


def from_sources(root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为工作树和归档根；返回重算顺序；固定输入、252来源、选择器漂移抛 ValueError/OSError。"""
    raw = (root / _INPUT).read_bytes()
    if sha256(raw).hexdigest() != _INPUT_SHA:
        raise ValueError("Q60_ORDER_INPUT_MANIFEST_DRIFT")
    document = inputs.validate_manifest(raw, root, archive_root)
    return build_order(document, root, archive_root)


def main() -> None:
    """参数来自 CLI；只读核验或打印候选；漂移时非零退出，不支持写文件或安装。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--archive-root", type=Path, default=_ROOT.parent)
    parser.add_argument("--plan", type=Path, default=_ROOT / _ORDER)
    parser.add_argument("--print-plan", action="store_true")
    arguments = parser.parse_args()
    expected = from_sources(arguments.root, arguments.archive_root)
    if arguments.print_plan:
        print(render_order(expected), end="")
    else:
        validate_order(arguments.plan.read_bytes(), expected)
        print(f"Q60_INSTALL_ORDER: {len(rows(expected, 'assets'))} assets; "
              f"{len(rows(expected, 'objects'))} unique objects; {len(rows(expected, 'steps'))} steps PASS; "
              "installable=false; no SQL/database")


if __name__ == "__main__":
    main()
