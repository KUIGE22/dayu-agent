"""PG16 表达式的值保持结构规范：原生 AST 保留全部节点，只规范声明过的原生隐式强制转换及 SQL 糖。"""

from collections.abc import Mapping
from decimal import Decimal
import re

from dayu.investment.domain.evidence import JsonValue
from utils.q60_expression_columns import ExpressionColumn
from utils.q60_pg16_ast import array, expression_tree, record

_POSITION_FIELDS = frozenset(("location", "stmt_location", "stmt_len"))
_TEXT_TYPES = frozenset(("text", "varchar", "character varying"))
_NUMERIC_TYPES = frozenset(("int2", "int4", "int8", "numeric"))
_ALIASES = {"integer": "int4", "bigint": "int8", "smallint": "int2", "boolean": "bool",
    "character varying": "varchar", "character": "bpchar", "decimal": "numeric"}
_COMPARISONS = frozenset(("=", "<>", "!=", "<", ">", "<=", ">=", "distinct", "not_distinct", "nullif"))
_REGEX = frozenset(("~", "~*", "!~", "!~*"))
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1
_UNSPECIFIED_TYPEMOD = -1


def _strings(value: JsonValue) -> list[str]:
    """参数为原生 String 节点列表；返回区分大小写的实际标识符；形状错误抛 ValueError。"""
    result: list[str] = []
    for entry in array(value):
        name = record(record(entry)["String"])["sval"]
        if not isinstance(name, str):
            raise ValueError("Q60_NATIVE_IDENTIFIER_REQUIRED")
        result.append(name)
    return result


def _name(value: JsonValue) -> str:
    """参数为原生名称节点；返回限定名，只有可信 pg_catalog 前缀规范化；形状错误抛 ValueError。"""
    names = _strings(value)
    if names[:1] == ["pg_catalog"]:
        names = names[1:]
    return ".".join(names)


def _type(node: JsonValue) -> str:
    """参数为 TypeName；返回含数组维数的规范类型名称；缺少名称抛 ValueError。"""
    specification = record(node)
    name = _name(specification["names"])
    name = _ALIASES.get(name, name)
    bounds = specification.get("arrayBounds", [])
    return name + "[]" * len(array(bounds))


def _infer(node: JsonValue, columns: Mapping[str, ExpressionColumn]) -> str | None:
    """参数为原节点与实际列类型；返回可证明的原生类型提示；未知返回 None，不假装已绑定。"""
    if not isinstance(node, dict):
        return None
    if "TypeCast" in node:
        return _type(record(node["TypeCast"])["typeName"])
    if "ColumnRef" in node:
        names = _strings(record(node["ColumnRef"])["fields"])
        column = columns.get(names[-1])
        if column is None:
            return None
        name = _ALIASES.get(column.type_name, column.type_name)
        return name if column.type_schema == "pg_catalog" else column.type_schema + "." + name
    if "A_Const" in node:
        value = record(node["A_Const"])
        if "ival" in value:
            return "int4"
        if "fval" in value:
            literal = record(value["fval"]).get("fval", "0")
            if isinstance(literal, str) and re.fullmatch(r"[+-]?[0-9]+", literal) and _INT64_MIN <= int(literal) <= _INT64_MAX:
                return "int8"
            return "numeric"
        if "boolval" in value:
            return "bool"
    if "NullTest" in node or "BooleanTest" in node or "BoolExpr" in node:
        return "bool"
    if "A_Expr" in node:
        specification = record(node["A_Expr"])
        if specification.get("kind") == "AEXPR_NULLIF":
            return _infer(specification.get("lexpr"), columns)
        operator = _name(specification.get("name", []))
        if operator in _COMPARISONS | _REGEX or specification.get("kind") not in ("AEXPR_OP", "AEXPR_NULLIF"):
            return "bool"
        return _infer(specification.get("lexpr"), columns) or _infer(specification.get("rexpr"), columns)
    if "FuncCall" in node:
        name = _name(record(node["FuncCall"])["funcname"])
        return {"current_setting": "text", "convert_to": "bytea", "octet_length": "int4", "char_length": "int4",
            "extract": "numeric", "div": "numeric", "tstzrange": "tstzrange",
            "dayu_platform._common_forward_parent_is_sealed_v1": "bool"}.get(name)
    if "CollateClause" in node:
        return _infer(record(node["CollateClause"])["arg"], columns)
    if "CaseExpr" in node:
        specification = record(node["CaseExpr"])
        for branch in array(specification.get("args", [])):
            inferred = _infer(record(record(branch)["CaseWhen"])["result"], columns)
            if inferred is not None:
                return inferred
        return _infer(specification.get("defresult"), columns)
    return None


def _constant(node: dict[str, JsonValue], hint: str | None) -> JsonValue:
    """参数为原生常量及可证明的上下文类型；返回值与类型，不舍弃数值或文本内容；坏形状抛 ValueError。"""
    if node.get("isnull") is True:
        return {"null": True, "type": hint}
    if "sval" in node:
        value = record(node["sval"]).get("sval", "")
        if isinstance(value, str) and hint in _NUMERIC_TYPES:
            return {"number": format(Decimal(value).normalize(), "f"), "type": hint}
        return {"string": value, "type": hint or "unknown"}
    if "boolval" in node:
        return {"boolean": record(node["boolval"]).get("boolval", False)}
    if "ival" in node:
        value = record(node["ival"]).get("ival", 0)
        return {"number": str(value), "type": hint or "int4"}
    if "fval" in node:
        value = record(node["fval"]).get("fval", "0")
        if not isinstance(value, str):
            raise ValueError("Q60_NATIVE_NUMERIC_LITERAL_REQUIRED")
        natural = _infer({"A_Const": node}, {})
        return {"number": format(Decimal(value).normalize(), "f"), "type": hint or natural or "numeric"}
    return {"A_Const": _generic(node, {}, None)}


def _coerce(value: JsonValue, natural: str | None, hint: str | None) -> JsonValue:
    """参数为已规范值、源类型和已证明上下文类型；返回保留必要转换的值；无预期异常。"""
    if hint is None or natural == hint:
        return value
    if isinstance(value, dict) and ((hint == "text" and natural in _TEXT_TYPES and "string" in value) or
        (hint == "numeric" and natural in _NUMERIC_TYPES and "number" in value)):
        converted = dict(value)
        converted["type"] = hint
        return converted
    if hint == "text" and natural in _TEXT_TYPES | {"bpchar"} or hint == "numeric" and natural in _NUMERIC_TYPES:
        return {"cast": hint, "modifiers": [], "value": value}
    return value


def _is_identity_column_cast(argument: JsonValue, target: dict[str, JsonValue], columns: Mapping[str, ExpressionColumn]) -> bool:
    """参数为直接实参、目标 TypeName 与实际列目录；返回类型和 typmod 是否精确相等；元数据或 AST 形状错误抛 ValueError。

    format_type 的输入是实际 atttypid/atttypmod，不用 typname 代替 typmod；表达式、嵌套转换和未知列一律不折叠。
    """
    if not isinstance(argument, dict) or set(argument) != {"ColumnRef"}:
        return False
    names = _strings(record(argument["ColumnRef"])["fields"])
    if len(names) != 1:
        return False
    column = columns.get(names[-1])
    if column is None:
        return False
    actual = record(record(record(expression_tree("NULL::" + column.formatted_type))["TypeCast"])["typeName"])
    actual_parts = _strings(actual["names"])
    catalog_parts = [column.type_schema, column.type_name]
    if column.type_schema == "pg_catalog":
        actual_parts = actual_parts[1:] if actual_parts[:1] == ["pg_catalog"] else actual_parts
        catalog_parts = [column.type_name]
    if actual_parts != catalog_parts:
        return False
    target_parts = _strings(target["names"])
    if target_parts[:1] == ["pg_catalog"]:
        target_parts = target_parts[1:]
    if set(target) - {"names", "typmods", "typemod", "arrayBounds", "location"} or target.get("typemod", _UNSPECIFIED_TYPEMOD) != _UNSPECIFIED_TYPEMOD:
        return False
    return (target_parts == actual_parts and
        _generic(target.get("typmods", []), {}, None) == _generic(actual.get("typmods", []), {}, None) and
        _generic(target.get("arrayBounds", []), {}, None) == _generic(actual.get("arrayBounds", []), {}, None))


def _cast(node: dict[str, JsonValue], columns: Mapping[str, ExpressionColumn], hint: str | None) -> JsonValue:
    """参数为显式/反解转换与上下文；返回完整类型、typmod和原值；不删除语义性转换，坏形状抛 ValueError。"""
    specification = record(node["typeName"])
    target = _type(specification)
    modifiers = [_canonical(value, columns, None) for value in array(specification.get("typmods", []))]
    argument = node["arg"]
    value = _canonical(argument, columns, target)
    if _is_identity_column_cast(argument, specification, columns):
        return _coerce(value, target, hint)
    if not modifiers:
        if isinstance(argument, dict) and "A_Const" in argument:
            return _coerce(value, target, hint)
        if isinstance(argument, dict) and "A_ArrayExpr" in argument and target.endswith("[]") and len(array(specification.get("arrayBounds", []))) == 1:
            return value
        if isinstance(argument, dict) and "ColumnRef" in argument and isinstance(value, dict) and value.get("cast") == target and value.get("modifiers") == []:
            return _coerce(value, target, hint)
    result: JsonValue = {"cast": target, "modifiers": modifiers, "value": value}
    bounds = specification.get("arrayBounds")
    if bounds is not None:
        assert isinstance(result, dict)
        result["array_bounds"] = _generic(bounds, columns, None)
    return _coerce(result, target, hint)


def _comparison_type(left: JsonValue, right: JsonValue, columns: Mapping[str, ExpressionColumn], operator: str) -> str | None:
    """参数为操作数、实际列类型和操作符；返回原生可证明公共输入类型；未证明返回 None。"""
    if operator in _REGEX:
        return "text"
    first, second = _infer(left, columns), _infer(right, columns)
    if "numeric" in (first, second) and all(value in _NUMERIC_TYPES | {None} for value in (first, second)):
        return "numeric"
    resolved = first or second
    return "text" if resolved in _TEXT_TYPES else resolved


def _boolean(operator: str, arguments: list[JsonValue]) -> dict[str, JsonValue]:
    """参数为布尔操作符和有序操作数；返回同类 AND/OR 的 PG 等价结合结构；坏子结构抛 ValueError。

    只合并同一个三值布尔运算，保持操作数原顺序；不跨越 AND/OR/NOT 边界，不重排、去重或改变算术括号。
    """
    flattened: list[JsonValue] = []
    for argument in arguments:
        if operator in ("and", "or") and isinstance(argument, dict) and set(argument) == {"boolean_operator", "arguments"} and argument["boolean_operator"] == operator:
            flattened.extend(array(argument["arguments"]))
        else:
            flattened.append(argument)
    return {"boolean_operator": operator, "arguments": flattened}


def _operator(node: dict[str, JsonValue], columns: Mapping[str, ExpressionColumn]) -> JsonValue:
    """参数为 A_Expr 与列类型；返回保留比较/运算、IN/BETWEEN 等价展开的结构；坏形状抛 ValueError。"""
    kind = node["kind"]
    operator = _name(node.get("name", []))
    left, right = node.get("lexpr"), node.get("rexpr")
    if kind in ("AEXPR_DISTINCT", "AEXPR_NOT_DISTINCT", "AEXPR_NULLIF"):
        operator = {"AEXPR_DISTINCT": "distinct", "AEXPR_NOT_DISTINCT": "distinct", "AEXPR_NULLIF": "nullif"}[str(kind)]
    hint = _comparison_type(left, right, columns, operator) if operator in _COMPARISONS | _REGEX or kind != "AEXPR_OP" else (
        "numeric" if _infer(left, columns) == "numeric" or _infer(right, columns) == "numeric" else None)
    lhs = _canonical(left, columns, hint)
    if kind == "AEXPR_IN":
        values = array(record(record(right)["List"])["items"])
        if len(values) == 1:
            return {"binary": operator, "left": lhs, "right": _canonical(values[0], columns, hint)}
        return {"binary": operator, "quantifier": "all" if operator == "<>" else "any", "left": lhs,
            "right": {"array": [_canonical(value, columns, hint) for value in values], "element_type": hint}}
    if kind in ("AEXPR_OP_ANY", "AEXPR_OP_ALL"):
        return {"binary": operator, "quantifier": "any" if kind == "AEXPR_OP_ANY" else "all", "left": lhs,
            "right": _canonical(right, columns, (hint + "[]") if hint else None)}
    if isinstance(kind, str) and "BETWEEN" in kind:
        values = array(record(record(right)["List"])["items"])
        negative = "NOT" in kind
        lower, upper = (_canonical(value, columns, hint) for value in values)
        result: JsonValue = _boolean("or" if negative else "and", [
            {"binary": "<" if negative else ">=", "left": lhs, "right": lower},
            {"binary": ">" if negative else "<=", "left": lhs, "right": upper}])
        if "SYM" in kind:
            reversed_range: JsonValue = _boolean("or" if negative else "and", [
                {"binary": "<" if negative else ">=", "left": lhs, "right": upper},
                {"binary": ">" if negative else "<=", "left": lhs, "right": lower}])
            result = _boolean("and" if negative else "or", [result, reversed_range])
        return result
    result = {"binary": operator, "kind": kind, "left": lhs, "right": _canonical(right, columns, hint)}
    if kind in ("AEXPR_OP", "AEXPR_DISTINCT", "AEXPR_NOT_DISTINCT", "AEXPR_NULLIF"):
        result.pop("kind")
    return {"boolean_operator": "not", "arguments": [result]} if kind == "AEXPR_NOT_DISTINCT" else result


def _function(node: dict[str, JsonValue], columns: Mapping[str, ExpressionColumn]) -> JsonValue:
    """参数为完整函数调用；返回名字、全部选项及参数类型/值；仅固定原生签名推导字面量类型，不执行函数。"""
    name = _name(node["funcname"])
    arguments = array(node.get("args", []))
    hints: tuple[str | None, ...] = {"current_setting": ("text", "bool"), "convert_to": ("text", "name"),
        "tstzrange": ("timestamptz", "timestamptz", "text"), "extract": ("text", "interval"), "div": ("numeric", "numeric")}.get(name, ())
    if name in ("octet_length", "char_length") and arguments:
        source_type = _infer(arguments[0], columns)
        hints = ("text" if source_type in _TEXT_TYPES else source_type,)
    result = {key: _generic(value, columns, None) for key, value in node.items()
        if key not in _POSITION_FIELDS | {"funcname", "args"}}
    result["function"] = name
    result["arguments"] = [_canonical(value, columns, hints[index] if index < len(hints) else None)
        for index, value in enumerate(arguments)]
    return result


def _generic(value: JsonValue, columns: Mapping[str, ExpressionColumn], hint: str | None) -> JsonValue:
    """参数为任意原生字段及上下文；返回全部语义字段，不删除未知节点；形状错误由专用节点检查抛出。"""
    if isinstance(value, dict):
        return {key: _canonical(child, columns, hint) for key, child in value.items() if key not in _POSITION_FIELDS}
    if isinstance(value, list):
        return [_canonical(child, columns, hint) for child in value]
    return value


def _canonical(value: JsonValue, columns: Mapping[str, ExpressionColumn], hint: str | None) -> JsonValue:
    """参数为原生节点、实际列类型和上下文；返回保留全部语义的结构；错误结构抛 ValueError。"""
    if not isinstance(value, dict):
        return _generic(value, columns, hint)
    if "A_Const" in value:
        return _constant(record(value["A_Const"]), hint)
    if "ColumnRef" in value:
        names = _strings(record(value["ColumnRef"])["fields"])
        result: JsonValue = {"column": ".".join(names)}
        return _coerce(result, _infer(value, columns), hint)
    if "TypeCast" in value:
        return _cast(record(value["TypeCast"]), columns, hint)
    if "A_Expr" in value:
        return _operator(record(value["A_Expr"]), columns)
    if "A_ArrayExpr" in value:
        element_type = hint.removesuffix("[]") if hint and hint.endswith("[]") else None
        return {"array": [_canonical(item, columns, element_type) for item in array(record(value["A_ArrayExpr"]).get("elements", []))], "element_type": element_type}
    if "FuncCall" in value:
        return _function(record(value["FuncCall"]), columns)
    if "BoolExpr" in value:
        node = record(value["BoolExpr"])
        return _boolean(str(node["boolop"]).removesuffix("_EXPR").lower(),
            [_canonical(item, columns, "bool") for item in array(node["args"])])
    if "CollateClause" in value:
        node = record(value["CollateClause"])
        names = _strings(node["collname"])
        if names[:1] == ["pg_catalog"]:
            names = names[1:]
        name = ".".join('"' + entry.replace('"', '""') + '"' for entry in names)
        return {"collate": name, "value": _canonical(node["arg"], columns, hint)}
    if "CaseExpr" in value:
        node = record(value["CaseExpr"])
        result_type = _infer(value, columns)
        argument = node.get("arg")
        argument_type = _infer(argument, columns)
        if argument_type in _TEXT_TYPES:
            argument_type = "text"
        return {"case_argument": _canonical(argument, columns, argument_type), "branches": [
            {"when": _canonical(record(record(branch)["CaseWhen"])["expr"], columns, argument_type or "bool"),
             "then": _canonical(record(record(branch)["CaseWhen"])["result"], columns, result_type)}
            for branch in array(node.get("args", []))],
            "else": _canonical(node["defresult"], columns, result_type) if "defresult" in node else {"null": True, "type": result_type}}
    return _generic(value, columns, hint)


def canonical_expression(source: str, columns: Mapping[str, ExpressionColumn]) -> JsonValue:
    """参数为源/反解表达式与已验证列类型；返回 PG16 值保持结构；不合法或越界语句抛解析异常。

    原生 AST 的未知语义字段全部保留，不把解析成功当实际目录绑定完成；实际创建、目录差集和绑定仍由 handler 验收。
    """
    return _canonical(expression_tree(source), columns, None)
