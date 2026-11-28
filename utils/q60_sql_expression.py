"""保留字面量与运算优先级的有界 SQL 表达式结构比较；未知语法拒绝，不删除任意括号或强制转换。"""

from collections.abc import Mapping
from decimal import Decimal
import re

from dayu.investment.domain.evidence import JsonValue

_TOKEN = re.compile(r"\s+|--[^\n]*(?:\n|$)|'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[A-Za-z_][A-Za-z_0-9$]*|[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|::|!~\*|!~|~\*|>=|<=|<>|!=|\|\||[-+*/%=<>()\[\],.~]")
_PRECEDENCE = {"or": 10, "and": 20, "is": 30, "in": 30, "between": 30, "not": 30, "=": 30, "<>": 30,
    "!=": 30, "<": 30, ">": 30, "<=": 30, ">=": 30, "~": 30, "!~": 30, "~*": 30, "!~*": 30,
    "||": 40, "+": 50, "-": 50, "*": 60, "/": 60, "%": 60}
_ATOM_PRECEDENCE = 70
_TEXT_TYPES = frozenset(("text", "varchar", "character varying"))
_BUILTIN_CALLS = frozenset(("octet_length", "convert_to", "current_setting", "length", "char_length",
    "abs", "nullif", "coalesce", "greatest", "least", "any", "all"))


def sql_tokens(source: str) -> tuple[str, ...]:
    """参数为表达式或 DDL 片段；返回保留实际字符串值的 token；未知字符或不闭合区域抛 ValueError。"""
    result: list[str] = []
    position = 0
    while position < len(source):
        matched = _TOKEN.match(source, position)
        if matched is None:
            raise ValueError("Q60_EXPRESSION_TOKEN_UNSUPPORTED:" + source[position:position + 24])
        token = matched[0]
        position = matched.end()
        if token.isspace() or token.startswith("--"):
            continue
        if token.startswith('"'):
            identifier = token[1:-1].replace('""', '"')
            token = identifier if re.fullmatch(r"[a-z_][a-z_0-9]*", identifier) else token
        elif not token.startswith("'"):
            token = token.lower()
        result.append(token)
    return tuple(result)


class _Parser:
    """有界 Pratt 解析器；只实现已声明语法，保留剩余 token 作为拒绝而不是忽略。"""

    def __init__(self, source: str, columns: Mapping[str, str] | None) -> None:
        """参数为原式与实际已验证列类型；构造解析器，无返回值；词法错误抛 ValueError。"""
        self.parts = sql_tokens(source)
        self.position = 0
        self.columns = columns

    def peek(self) -> str:
        """参数无；返回当前 token 或结束标记；无预期异常。"""
        return self.parts[self.position] if self.position < len(self.parts) else ""

    def take(self, expected: str | None = None) -> str:
        """参数为可选期望 token；返回实际 token；不匹配或越界抛 ValueError。"""
        actual = self.peek()
        if not actual or expected is not None and actual != expected:
            raise ValueError("Q60_EXPRESSION_GRAMMAR_UNSUPPORTED:" + actual)
        self.position += 1
        return actual

    def arguments(self, close: str) -> list[JsonValue]:
        """参数为闭合符；返回完整参数列表；未知表达式或不闭合抛 ValueError。"""
        values: list[JsonValue] = []
        if self.peek() != close:
            while True:
                values.append(self.expression(0))
                if self.peek() != ",":
                    break
                self.take(",")
        self.take(close)
        return values

    def atom(self) -> JsonValue:
        """参数无；返回单值/列/函数/数组/括号的结构；未支持语法或非已知列抛 ValueError。"""
        token = self.take()
        if token == "(":
            value = self.expression(0)
            self.take(")")
            return value
        if token in ("not", "+", "-"):
            value = self.expression(25 if token == "not" else _ATOM_PRECEDENCE)
            if token in ("+", "-") and isinstance(value, dict) and "number" in value:
                return {"number": str(Decimal(order_string(value["number"])) * (-1 if token == "-" else 1))}
            return {"unary": token, "value": value}
        if token.startswith("'"):
            return {"string": token[1:-1].replace("''", "'")}
        if re.fullmatch(r"[0-9].*", token):
            return {"number": str(Decimal(token).normalize())}
        if token in ("null", "true", "false"):
            return {"keyword": token}
        if token == "array" and self.peek() == "[":
            self.take("[")
            return {"array": self.arguments("]")}
        name = token
        if self.peek() == ".":
            self.take(".")
            name += "." + self.take()
        if self.peek() == "(":
            self.take("(")
            function = name.removeprefix("pg_catalog.")
            if function not in _BUILTIN_CALLS:
                raise ValueError("Q60_EXPRESSION_FUNCTION_BINDING_UNSUPPORTED:" + name)
            arguments = self.arguments(")")
            if function == "convert_to" and len(arguments) == 2:
                encoding = arguments[1]
                if isinstance(encoding, dict) and encoding.get("cast") == "name":
                    value = encoding.get("value")
                    if isinstance(value, dict) and isinstance(value.get("string"), str):
                        arguments[1] = value
            return {"function": function, "arguments": arguments}
        if self.columns is None:
            return {"unbound_reference": name}
        if name not in self.columns:
            raise ValueError("Q60_EXPRESSION_COLUMN_OR_FORM_UNSUPPORTED:" + name)
        return {"column": name}

    def cast(self, value: JsonValue) -> JsonValue:
        """参数为左值；返回规范显式/安全透明 cast；未知类型修饰符抛 ValueError，不抹掉语义性转换。"""
        name = self.take()
        if self.peek() == ".":
            self.take(".")
            name += "." + self.take()
        name = name.removeprefix("pg_catalog.")
        if name == "character" and self.peek() == "varying":
            self.take("varying")
            name += " varying"
        if self.peek() == "[":
            self.take("[")
            self.take("]")
            name += "[]"
        if isinstance(value, dict):
            if name in _TEXT_TYPES and "string" in value:
                return value
            column = value.get("column")
            if name == "text" and isinstance(column, str) and self.columns is not None and self.columns[column] in _TEXT_TYPES:
                return value
            elements = value.get("array")
            if name == "text[]" and isinstance(elements, list) and all(
                isinstance(element, dict) and ("string" in element or element == {"keyword": "null"})
                for element in elements):
                return value
        return {"cast": name, "value": value}

    def expression(self, minimum: int) -> JsonValue:
        """参数为最低优先级；返回表达式树；未知 token/语法抛 ValueError，不吞掉尾部。"""
        left = self.atom()
        while self.peek():
            if self.peek() == "collate":
                self.take("collate")
                name = self.take()
                if self.peek() == ".":
                    self.take(".")
                    name += "." + self.take()
                if re.fullmatch(r'(?:[a-z_][a-z_0-9]*\.)?(?:[a-z_][a-z_0-9]*|"(?:[^"]|"")+")', name) is None:
                    raise ValueError("Q60_EXPRESSION_COLLATION_NAME_UNSUPPORTED")
                left = {"collate": name.removeprefix("pg_catalog."), "value": left}
                continue
            if self.peek() == "::":
                self.take("::")
                left = self.cast(left)
                continue
            operator = self.peek()
            precedence = _PRECEDENCE.get(operator, -1)
            if precedence < minimum:
                break
            self.take()
            if operator == "is":
                negated = self.peek() == "not"
                if negated:
                    self.take("not")
                terminal = self.take()
                if terminal not in ("null", "true", "false", "unknown"):
                    raise ValueError("Q60_EXPRESSION_IS_FORM_UNSUPPORTED")
                left = {"is": terminal, "not": negated, "value": left}
                continue
            negated = operator == "not"
            if negated:
                operator = self.take()
                if operator not in ("in", "between"):
                    raise ValueError("Q60_EXPRESSION_NOT_FORM_UNSUPPORTED")
            if operator == "between":
                lower = self.expression(precedence + 1)
                self.take("and")
                upper = self.expression(precedence + 1)
                left = {"binary": "or" if negated else "and",
                    "left": {"binary": "<" if negated else ">=", "left": left, "right": lower},
                    "right": {"binary": ">" if negated else "<=", "left": left, "right": upper}}
                continue
            if operator == "in":
                self.take("(")
                elements = self.arguments(")")
                right: JsonValue = elements[0] if len(elements) == 1 else {
                    "function": "all" if negated else "any", "arguments": [{"array": elements}]}
                left = {"binary": "<>" if negated else "=", "left": left, "right": right}
                continue
            right = self.expression(precedence + 1)
            if operator in ("~", "~*", "!~", "!~*"):
                left, right = self.regex_value(left), self.regex_value(right)
            left = {"binary": "<>" if operator == "!=" else operator, "left": left, "right": right}
        return left

    def regex_value(self, value: JsonValue) -> JsonValue:
        """参数为正则操作数；返回 text 接口下原生 bpchar 的等价结构；无预期异常，不处理其它 cast。"""
        if isinstance(value, dict) and "collate" in value:
            return {"collate": value["collate"], "value": self.regex_value(value["value"])}
        if isinstance(value, dict) and value.get("cast") == "text":
            inner = value.get("value")
            if isinstance(inner, dict):
                column = inner.get("column")
                if isinstance(column, str) and self.columns is not None and self.columns.get(column) in ("bpchar", "character"):
                    return inner
        return value


def order_string(value: JsonValue) -> str:
    """参数为结构中的数值文本；返回字符串；非文本抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_EXPRESSION_NUMBER_INVALID")
    return value


def canonical_expression(source: str, columns: Mapping[str, str]) -> JsonValue:
    """参数为原式/实际反解式与已验证列类型；返回语义结构；任何未支持或剩余语法抛 ValueError。"""
    parser = _Parser(source, columns)
    result = parser.expression(0)
    if parser.position != len(parser.parts):
        raise ValueError("Q60_EXPRESSION_TRAILING_UNSUPPORTED:" + parser.peek())
    return result


def expression_collations(expression: JsonValue) -> list[str]:
    """参数为已解析结构；返回全部显式 COLLATE 名称（保留重复）；形状损坏抛 ValueError，无数据库访问。"""
    names: list[str] = []
    if isinstance(expression, dict):
        name = expression.get("collate")
        if name is not None:
            if not isinstance(name, str):
                raise ValueError("Q60_EXPRESSION_COLLATION_SHAPE_INVALID")
            names.append(name)
        for value in expression.values():
            names.extend(expression_collations(value))
    elif isinstance(expression, list):
        for value in expression:
            names.extend(expression_collations(value))
    return names


def probe_expression_syntax(source: str) -> JsonValue:
    """参数为固定来源表达式；返回带 unbound_reference 的语法结构；未知语法抛 ValueError。

    此只读盘点入口不接纳任何列/目录身份，不是运行期核验；不能用于清理 unresolved 或签发已执行结果。
    """
    parser = _Parser(source, None)
    result = parser.expression(0)
    if parser.position != len(parser.parts):
        raise ValueError("Q60_EXPRESSION_TRAILING_UNSUPPORTED:" + parser.peek())
    return result
