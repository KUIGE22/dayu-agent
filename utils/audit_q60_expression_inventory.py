"""只读盘点固定 Q60 四类 DDL 的全部原生 PG16 表达式及当前 checker 首失败；不签发绑定或执行证明。"""

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from pglast.parser import ParseError, get_postgresql_version, scan

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast
from utils import q60_sql_expression as checker
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_IMPORTED_CHECKER_SHA = sha256(Path(checker.__file__).read_bytes()).hexdigest()
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_KINDS = frozenset(("constraint", "index", "trigger", "policy"))
_CARRIERS = {
    "Constraint": frozenset(("raw_expr", "where_clause")),
    "IndexElem": frozenset(("expr",)), "IndexStmt": frozenset(("whereClause",)),
    "CreateTrigStmt": frozenset(("whenClause",)),
    "CreatePolicyStmt": frozenset(("qual", "with_check")),
    "AlterPolicyStmt": frozenset(("qual", "with_check")),
    "ColumnDef": frozenset(("raw_default",)),
}
_EXPRESSION_NODES = frozenset((
    "A_Const", "A_Expr", "ColumnRef", "ParamRef", "FuncCall", "NamedArgExpr", "TypeCast", "CollateClause",
    "BoolExpr", "NullTest", "BooleanTest", "CaseExpr", "CaseWhen", "CoalesceExpr", "MinMaxExpr",
    "SQLValueFunction", "XmlExpr", "RowExpr", "SubLink", "A_ArrayExpr", "A_Indirection", "A_Indices",
    "A_Star", "GroupingFunc", "SetToDefault", "CurrentOfExpr", "MultiAssignRef",
))
_STRUCTURAL_NODES = frozenset((
    "String", "Integer", "Float", "Boolean", "BitString", "List", "IntList", "OidList", "TypeName",
    "AlterTableStmt", "AlterTableCmd", "Constraint", "IndexStmt", "IndexElem", "CreateTrigStmt",
    "CreatePolicyStmt", "AlterPolicyStmt", "RangeVar", "RoleSpec", "DefElem", "ColumnDef", "CreateStmt",
    "SelectStmt", "ResTarget", "SortBy", "WindowDef", "RangeSubselect", "RangeFunction", "JoinExpr",
    "Alias", "WithClause", "CommonTableExpr", "IntoClause", "LockingClause",
    "AlterOwnerStmt", "RenameStmt", "DropStmt",
))
_SEMANTIC_FORMS = {"CaseExpr": "CASE", "CaseWhen": "CASE_WHEN", "CollateClause": "COLLATE",
    "TypeCast": "TypeCast", "A_ArrayExpr": "ARRAY", "A_Indirection": "INDIRECTION",
    "A_Indices": "ARRAY_INDEX_OR_SLICE", "SubLink": "SubLink", "FuncCall": "FuncCall",
    "BoolExpr": "BOOLEAN", "NullTest": "NULL_TEST", "BooleanTest": "BOOLEAN_TEST"}
_ZERO_FORMS = ("CASE", "COLLATE", "TypeCast", "TYPEMOD", "ARRAY", "MULTIDIMENSIONAL_ARRAY",
               "SUBSCRIPT", "SubLink", "FuncCall", "BOOLEAN", "COMPARISON", "ARITHMETIC")
_COMPARISONS = frozenset(("=", "<>", "!=", "<", ">", "<=", ">=", "~", "!~", "~*", "!~*"))
_ARITHMETIC = frozenset(("+", "-", "*", "/", "%", "^"))
_COMMENT_TOKENS = frozenset(("SQL_COMMENT", "C_COMMENT"))


@dataclass(frozen=True)
class SourceToken:
    """原生词法 token 的 UTF-8 原字节半开区间；不混用扫描器字符偏移。"""

    start: int
    end: int
    name: str


@dataclass(frozen=True)
class ExpressionSlot:
    """原生 DDL 中明确承载表达式的路径、语法字段与完整原生子树。"""

    path: str
    field: str
    tree: JsonValue


def _digest(value: JsonValue) -> str:
    """参数为 JSON 值；返回稳定编码 SHA256；不可编码时抛 TypeError。"""
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _semantic(value: JsonValue) -> JsonValue:
    """参数为 PG 原生 AST；返回仅移除位置元数据的完整结构；不改常量、cast、typmod、运算符或数组，无预期异常。"""
    if isinstance(value, dict):
        return {key: _semantic(child) for key, child in value.items() if key != "location"}
    if isinstance(value, list):
        return [_semantic(child) for child in value]
    return value


def _nodes(value: JsonValue, path: str = "") -> list[tuple[str, str, dict[str, JsonValue]]]:
    """参数为 AST 与路径；返回逐节点完整列表（含未知节点）；错误 tagged 节点形状抛 ValueError。"""
    result: list[tuple[str, str, dict[str, JsonValue]]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + "/" + key
            if key and key[0].isupper():
                result.append((child_path, key, pgast.record(child)))
            result.extend(_nodes(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_nodes(child, path + "/" + str(index)))
    return result


def _slots(tree: dict[str, JsonValue]) -> tuple[list[ExpressionSlot], list[dict[str, JsonValue]]]:
    """参数为原生单条 DDL；返回所有表达式槽及未知/漏抽节点；未知不会被忽略，无预期异常。"""
    nodes = _nodes(tree)
    slots: list[ExpressionSlot] = []
    missing: list[dict[str, JsonValue]] = []
    for path, tag, body in nodes:
        fields = _CARRIERS.get(tag, frozenset())
        if tag == "AlterTableCmd" and body.get("subtype") == "AT_ColumnDefault":
            fields = frozenset(("def",))
        for field, value in body.items():
            if field in fields and value is not None:
                slots.append(ExpressionSlot(path + "/" + field, tag + "." + field, value))
        if tag not in _EXPRESSION_NODES | _STRUCTURAL_NODES:
            missing.append({"path": path, "node": tag, "reason": "unknown_native_node"})
    for path, tag, _ in nodes:
        if tag in _EXPRESSION_NODES and not any(path.startswith(slot.path + "/") for slot in slots):
            missing.append({"path": path, "node": tag, "reason": "expression_outside_declared_slot"})
    return slots, missing


def _tokens(source: bytes) -> list[SourceToken]:
    """参数为原文；返回原生扫描器 token 的原字节区间；非法 UTF-8/词法错误抛原异常。"""
    text = source.decode()
    # AST 的 location 是 UTF-8 字节偏移，scan 的 start/end 却是字符偏移。
    offsets = [0]
    for character in text:
        offsets.append(offsets[-1] + len(character.encode()))
    return [SourceToken(offsets[token.start], offsets[token.end + 1], token.name)
            for token in scan(text) if token.name not in _COMMENT_TOKENS]


def _locations(value: JsonValue) -> list[int]:
    """参数为原生表达式；返回所有非负原字节位置；不猜测缺失位置，无预期异常。"""
    result: list[int] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "location" and type(child) is int and child >= 0:
                result.append(child)
            else:
                result.extend(_locations(child))
    elif isinstance(value, list):
        for child in value:
            result.extend(_locations(child))
    return result


def extract_expression(source: bytes, tree: JsonValue) -> tuple[int, int, str]:
    """参数为完整原语句和独立原生表达式子树；返回原字节区间/原文；无法以原生 AST 回证候选则抛 ValueError。

    仅定位原文，不用反解器重写 CAST 或常量；候选必须经 expression_tree 重解析并逐字段匹配。
    """
    locations = _locations(tree)
    tokens = _tokens(source)
    if not locations:
        raise ValueError("Q60_EXPRESSION_SOURCE_LOCATION_MISSING")
    starts = [index for index, token in enumerate(tokens) if token.start <= min(locations) < token.end]
    ends = [index for index, token in enumerate(tokens) if token.start <= max(locations) < token.end]
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("Q60_EXPRESSION_SOURCE_LOCATION_INVALID")
    first = starts[0]
    candidates = [first]
    while first and tokens[first - 1].name == "ASCII_40":
        first -= 1
        candidates.append(first)
    expected = _semantic(tree)
    for start_index in reversed(candidates):
        for end_index in range(ends[0], len(tokens)):
            if tokens[end_index].name == "ASCII_59":
                break
            start, end = tokens[start_index].start, tokens[end_index].end
            raw = source[start:end].decode()
            try:
                actual = pgast.expression_tree(raw)
            except (ValueError, ParseError):
                continue
            if _semantic(actual) == expected:
                return start, end, raw
    raise ValueError("Q60_EXPRESSION_SOURCE_UNEXTRACTABLE")


def _strings(value: JsonValue) -> str:
    """参数为原生 String 节点数组；返回限定名称/运算符；坏节点形状抛 ValueError。"""
    return ".".join(order.text_value(pgast.record(pgast.record(item)["String"])["sval"])
                    for item in pgast.array(value))


def _forms(tree: JsonValue) -> Counter[str]:
    """参数为完整原生表达式；返回所有原生节点及细分语义形态次数；未知节点保留，形状错误抛 ValueError。"""
    result: Counter[str] = Counter()
    for _, tag, body in _nodes(tree):
        result["node:" + tag] += 1
        if tag in _SEMANTIC_FORMS:
            result[_SEMANTIC_FORMS[tag]] += 1
        if tag == "TypeCast":
            type_name = pgast.record(body["typeName"])
            if type_name.get("typmods"):
                result["TYPEMOD"] += 1
            if type_name.get("arrayBounds"):
                result["ARRAY_TYPE_CAST"] += 1
        elif tag == "A_ArrayExpr" and any(isinstance(item, dict) and "A_ArrayExpr" in item
                                         for item in pgast.array(body.get("elements", []))):
            result["MULTIDIMENSIONAL_ARRAY"] += 1
        elif tag == "BoolExpr":
            result["BOOLEAN:" + order.text_value(body["boolop"])] += 1
        elif tag == "NullTest":
            result[order.text_value(body["nulltesttype"])] += 1
        elif tag == "A_Indirection" and any(isinstance(item, dict) and "A_Indices" in item
                                            for item in pgast.array(body.get("indirection", []))):
            result["SUBSCRIPT"] += 1
        elif tag == "SubLink":
            result["SubLink:" + order.text_value(body["subLinkType"])] += 1
        elif tag == "A_Expr":
            kind = order.text_value(body["kind"])
            result["A_Expr:" + kind] += 1
            operator = _strings(body.get("name", []))
            result["operator:" + operator] += 1
            if kind == "AEXPR_OP" and operator in _COMPARISONS:
                result["COMPARISON"] += 1
            elif kind == "AEXPR_OP" and operator in _ARITHMETIC:
                result["ARITHMETIC"] += 1
        elif tag == "FuncCall":
            result["function:" + _strings(body["funcname"]) + "/" + str(len(pgast.array(body.get("args", []))))] += 1
    return result


def _classification(tree: dict[str, JsonValue]) -> tuple[str, list[str]]:
    """参数为原生单条 DDL；返回创建/非创建 ALTER/未知与全部子命令；坏结构抛 ValueError。"""
    if len(tree) != 1:
        return "unparsed", []
    tag = next(iter(tree))
    body = pgast.record(tree[tag])
    if tag in ("IndexStmt", "CreateTrigStmt", "CreatePolicyStmt", "CreateStmt"):
        return "create", []
    if tag == "AlterTableStmt":
        commands = [order.text_value(pgast.record(pgast.record(command)["AlterTableCmd"])["subtype"])
                    for command in pgast.array(body["cmds"])]
        if commands and all(command in ("AT_AddConstraint", "AT_AddConstraintRecurse") for command in commands):
            return "create", commands
        return "alter_non_creation", commands
    if tag in ("AlterPolicyStmt", "AlterOwnerStmt", "RenameStmt", "DropStmt"):
        return "alter_non_creation" if tag != "DropStmt" else "drop_non_creation", []
    return "unparsed", []


def _probe(source: str) -> dict[str, JsonValue]:
    """参数为精确原表达式；返回当前 checker 的首个语法失败或未绑定语法状态；未知语法保留 ValueError 文本。"""
    try:
        checker.probe_expression_syntax(source)
    except (ValueError, ParseError) as error:
        return {"status": "first_failure", "error": str(error), "bound": False, "executed": False}
    return {"status": "syntax_parsed_unbound", "error": None, "bound": False, "executed": False}


def audit_statement(source: bytes) -> dict[str, JsonValue]:
    """参数为单条原 DDL；返回完整分类、所有表达式与未解析记录；语法失败记 unparsed，绝不执行 SQL。"""
    try:
        tree = pgast.parse_statement(source)
        classification, commands = _classification(tree)
        slots, missing = _slots(tree)
    except (ValueError, ParseError) as error:
        return {"classification": "unparsed", "expressions": [], "unparsed": [{"reason": str(error)}],
                "node_counts": {}, "statement_tag": None, "commands": []}
    if classification == "unparsed":
        missing.append({"reason": "unknown_statement_kind", "statement_tag": next(iter(tree))})
    expressions: list[JsonValue] = []
    for ordinal, slot in enumerate(slots, 1):
        row: dict[str, JsonValue] = {"expression_ordinal": ordinal, "ast_path": slot.path,
            "slot": slot.field, "ast": slot.tree, "ast_sha256": _digest(_semantic(slot.tree)),
            "forms": {name: count for name, count in sorted(_forms(slot.tree).items())}}
        try:
            start, end, raw = extract_expression(source, slot.tree)
            row.update({"status": "parsed", "selector": [start, end], "source_text": raw,
                "expression_sha256": sha256(source[start:end]).hexdigest(), "current_checker": _probe(raw),
                "source_parenthesis_pairs": sum(token.name == "ASCII_40" for token in _tokens(source[start:end]))})
        except (ValueError, ParseError) as error:
            row.update({"status": "unparsed", "selector": None, "source_text": None,
                        "current_checker": {"status": "not_run", "error": str(error)}})
            missing.append({"path": slot.path, "reason": str(error)})
        expressions.append(row)
    nodes = Counter(tag for _, tag, _ in _nodes(tree))
    metadata: Counter[str] = Counter()
    for _, tag, body in _nodes(tree):
        if tag == "IndexElem":
            for field in ("name", "collation", "opclass", "ordering", "nulls_ordering"):
                if field in body:
                    metadata["IndexElem." + field] += 1
    return {"classification": classification, "statement_tag": next(iter(tree)), "commands": [command for command in commands],
        "expressions": expressions, "unparsed": [entry for entry in missing],
        "node_counts": {name: count for name, count in sorted(nodes.items())},
        "index_key_metadata_counts": {name: count for name, count in sorted(metadata.items())}}


def _source_reference(step: dict[str, JsonValue], asset: dict[str, JsonValue], ordinal: int) -> dict[str, JsonValue]:
    """参数为固定步骤、资产及全计划一基序号；返回完整来源引用；身份/原源序号形状不符抛 ValueError。"""
    identity = order.text_value(step["id"])
    suffix = re.fullmatch(r"a[0-9]+:([ps])([0-9]+)", identity)
    if suffix is None:
        raise ValueError("Q60_EXPRESSION_SOURCE_ORDINAL_INVALID")
    return {"id": identity, "ordinal": ordinal, "source_ordinal": int(suffix[2]),
        "source_ordinal_kind": suffix[1], "object_type": step["object_type"], "source": step["source"],
        "source_selector": step["selector"], "statement_sha256": step["sha256"],
        "source_bytes": asset["bytes"], "source_sha256": asset["sha256"]}


def build_inventory(root: Path) -> dict[str, JsonValue]:
    """参数为工作树根；返回四类全部固定步骤的频次清单及当前 checker 探针；源/选择器/工具漂移抛 ValueError/OSError。"""
    raw = (root / _BASE).read_bytes()
    if sha256(raw).hexdigest() != _BASE_SHA:
        raise ValueError("Q60_EXPRESSION_BASE_DRIFT")
    base = pgast.record(json.loads(raw, object_pairs_hook=order._unique))
    checker_path = root / "utils/q60_sql_expression.py"
    checker_before = checker_path.read_bytes()
    if sha256(checker_before).hexdigest() != _IMPORTED_CHECKER_SHA:
        raise ValueError("Q60_EXPRESSION_CHECKER_IMPORT_DRIFT")
    assets = {order.text_value(asset["path"]): asset for asset in order.rows(base, "assets")}
    sources: dict[str, bytes] = {}
    statements: list[JsonValue] = []
    expressions: list[dict[str, JsonValue]] = []
    unparsed: list[JsonValue] = []
    node_counts: Counter[str] = Counter()
    metadata_counts: Counter[str] = Counter()
    for ordinal, step in enumerate(order.rows(base, "steps"), 1):
        if step["object_type"] not in _KINDS:
            continue
        path = order.text_value(step["source"])
        asset = assets[path]
        if path not in sources:
            source = read_source(root, root.parent, path)
            if len(source) != asset["bytes"] or sha256(source).hexdigest() != asset["sha256"]:
                raise ValueError("Q60_EXPRESSION_SOURCE_DRIFT:" + path)
            sources[path] = source
        selector = pgast.array(step["selector"])
        if len(selector) != 2 or any(type(value) is not int for value in selector):
            raise ValueError("Q60_EXPRESSION_SELECTOR_INVALID")
        start, end = selector
        assert type(start) is int and type(end) is int
        if not 0 <= start < end <= len(sources[path]):
            raise ValueError("Q60_EXPRESSION_SELECTOR_INVALID")
        selected = sources[path][start:end]
        if sha256(selected).hexdigest() != step["sha256"]:
            raise ValueError("Q60_EXPRESSION_SELECTOR_DRIFT:" + order.text_value(step["id"]))
        reference = _source_reference(step, asset, ordinal)
        result = audit_statement(selected)
        statement = {**reference, **result}
        local = order.rows(result, "expressions")
        statement["expressions"] = [f"{step['id']}#expression:{index}" for index in range(1, len(local) + 1)]
        statements.append(statement)
        for expression in local:
            expression_id = f"{step['id']}#expression:{expression['expression_ordinal']}"
            # 整份资产、原语句与原表达式三个摘要各自保留，不能互相覆盖。
            expressions.append({**reference, **expression, "expression_id": expression_id})
        for entry in order.rows(result, "unparsed"):
            unparsed.append({**reference, **entry})
        for name, count in pgast.record(result["node_counts"]).items():
            assert type(count) is int
            node_counts[name] += count
        for name, count in pgast.record(result.get("index_key_metadata_counts", {})).items():
            assert type(count) is int
            metadata_counts[name] += count
    if checker_path.read_bytes() != checker_before:
        raise ValueError("Q60_EXPRESSION_CHECKER_CHANGED_DURING_SCAN")
    forms = _aggregate_forms(expressions)
    steps = [pgast.record(statement) for statement in statements]
    kinds = Counter(order.text_value(step["object_type"]) for step in steps)
    operations = Counter(order.text_value(step["classification"]) for step in steps)
    probes = Counter(order.text_value(pgast.record(expression["current_checker"])["status"]) for expression in expressions)
    return {"format": "DAYU_Q60_EXPRESSION_INVENTORY_V1", "base": {"path": _BASE, "sha256": _BASE_SHA},
        "database_access": False, "sql_executed": False, "bindings_verified": False,
        "runtime_validation_status": "not_run", "installable": False,
        "parser_version": [part for part in get_postgresql_version()],
        "current_checker": {"path": "utils/q60_sql_expression.py", "sha256": sha256(checker_before).hexdigest(),
            "scope": "current checker on original byte-selected expressions; syntax only, not binding/execution",
            "counts": {name: count for name, count in sorted(probes.items())}},
        "counts": {"statements": len(statements), "expressions": len(expressions), "unparsed": len(unparsed),
            "by_object_type": {name: count for name, count in sorted(kinds.items())},
            "operations": {name: count for name, count in sorted(operations.items())}},
        "node_counts": {name: count for name, count in sorted(node_counts.items())},
        "index_key_metadata_counts": {name: count for name, count in sorted(metadata_counts.items())},
        "source_pins": [{"path": path, "bytes": assets[path]["bytes"], "sha256": assets[path]["sha256"]}
                        for path in sorted(sources)],
        "parentheses_note": "PG16 AST 保留优先级结构但不保留冗余括号节点；source_parenthesis_pairs 只数回证原片段中的括号 token（含调用/typmod/DDL 包裹），不伪称原生节点次数。",
        "array_note": "原 SQL 的 ARRAY/SubLink 与 IN 分开计数；不得把未来 pg_get_expr 的 ARRAY 当作原 SQL 已有 ARRAY。",
        "statements": statements, "expressions": [expression for expression in expressions],
        "forms": forms, "source_syntax_forms": _parenthesis_form(expressions), "unparsed": unparsed}


def _parenthesis_form(expressions: list[dict[str, JsonValue]]) -> list[JsonValue]:
    """参数为全部表达式；返回可回读的原文括号频次，原生节点次数明确为零；缺字段的未解析项不计词法频次，无预期异常。"""
    occurrences: list[JsonValue] = []
    total = 0
    for expression in expressions:
        count = expression.get("source_parenthesis_pairs", 0)
        if type(count) is int and count > 0:
            total += count
            occurrences.append({key: expression[key] for key in (
                "expression_id", "id", "ordinal", "source_ordinal", "source", "source_sha256")})
    return [{"form": "PARENTHESES", "expression_count": len(occurrences), "node_occurrences": 0,
             "source_token_pair_occurrences": total, "occurrences": occurrences}]


def _aggregate_forms(expressions: list[dict[str, JsonValue]]) -> list[JsonValue]:
    """参数为全部带来源表达式；返回按表达式频次/节点次数排序的完整形态及逐来源引用；坏计数抛 ValueError。"""
    counts: Counter[str] = Counter()
    references: dict[str, list[JsonValue]] = {name: [] for name in _ZERO_FORMS}
    for expression in expressions:
        for name, count in pgast.record(expression["forms"]).items():
            if type(count) is not int or count < 0:
                raise ValueError("Q60_EXPRESSION_FORM_COUNT_INVALID")
            counts[name] += count
            references.setdefault(name, []).append({key: expression[key] for key in (
                "expression_id", "id", "ordinal", "source_ordinal", "source", "source_sha256", "statement_sha256", "ast_path")})
    ordering = sorted((-len(values), -counts[name], name) for name, values in references.items())
    return [{"form": name, "expression_count": len(references[name]), "node_occurrences": counts[name],
             "occurrences": references[name]} for _expression_count, _node_count, name in ordering]


def main() -> None:
    """参数来自 CLI 的工作树根；只打印完整 JSON 清单；源身份或盘点失败抛异常并非零退出，不写文件或数据库。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    arguments = parser.parse_args()
    print(order.render_order(build_inventory(arguments.root)), end="")


if __name__ == "__main__":
    main()
