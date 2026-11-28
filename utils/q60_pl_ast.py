"""P0 原文 PL 结构入口；PG16.1 离线 AST 与原文字节保留，绝不投影目录字段。

原生 JSON 只提供行号而不提供完整节点区间；line_anchor 明确是定位锚，不能作
完整源节点覆盖凭证。原文 token 保留精确字节 span，包括 JSON 省略的 NULL。
目录信息可解析声明，但 pglast 没有目录注入接口；46 类字段目标失败仍显式拒绝。
"""

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
import re

from pglast import scan
from pglast.parser import get_postgresql_version, parse_plpgsql_json

from dayu.investment.domain.evidence import JsonValue
from utils.q60_body_contract import ObjectPredecessor, SourceSpan, TypeIdentity
from utils.q60_pg16_ast import array, parse_statement, record
from utils.q60_pl_tupledesc import DeclarationCatalog, TupleDescription, checked_row

_PG_MAJOR = 16
_DOLLAR = re.compile(rb"\$[A-Za-z_][A-Za-z_0-9]*\$|\$\$")


class NodeOrigin(str, Enum):
    """区分原文行锚、编译器合成与无法定位的派生节点。"""

    SOURCE = "source_line_anchor"
    SYNTHETIC = "synthetic"
    DERIVED = "derived_unlocated"


@dataclass(frozen=True)
class SourceToken:
    """原正文 token 的精确 UTF-8 字节区间；不把 token 当过程语义 AST。"""

    text: str
    span: SourceSpan
    kind: str


@dataclass(frozen=True)
class ProcedureNode:
    """原生节点路径、完整载荷与可用行锚；span 不是完整语句覆盖区间。"""

    path: tuple[str, ...]
    kind: str
    origin: NodeOrigin
    line_anchor: SourceSpan | None
    payload: JsonValue


@dataclass(frozen=True)
class ProcedureAST:
    """原字节、原生树与源定位；仅语法结构，不代表绑定、全 span 或安装通过。"""

    source: bytes
    source_sha256: str
    body_span: SourceSpan
    tokens: tuple[SourceToken, ...]
    nodes: tuple[ProcedureNode, ...]
    native: JsonValue
    parser_version: tuple[int, int]


@dataclass(frozen=True)
class DeclarationType:
    """声明目录绑定结果；RECORD 未赋形与固定行明确区分。"""

    type: TypeIdentity | None
    row: TupleDescription | None
    unshaped_record: bool


def bind_declaration(type_source: str, catalog: DeclarationCatalog,
                     predecessors: tuple[ObjectPredecessor, ...], frontier: str,
                     *, row: bool) -> DeclarationType:
    """参数为原类型与冻结目录前提、是否行类型；返回描述；未知或图外对象抛 ValueError。"""
    if type_source.strip().lower() == "record":
        return DeclarationType(None, None, True)
    if row:
        descriptor = checked_row(catalog, type_source, predecessors, frontier)
        return DeclarationType(descriptor.row_type, descriptor, False)
    binding = catalog.resolve_type(type_source)
    binding.validate(predecessors, frontier)
    return DeclarationType(binding.type, None, False)


def source_tokens(source: bytes, span: SourceSpan) -> tuple[SourceToken, ...]:
    """参数为完整原字节与正文区间；返回精确字节 token；编码或词法非法抛异常。"""
    body = span.extract(source)
    # scanner 暴露 Python 字符偏移；显式累计 UTF-8 长度，不能拿它切原字节。
    text = body.decode()
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + len(char.encode()))
    return tuple(SourceToken(text[t.start:t.end + 1],
        SourceSpan(span.start + offsets[t.start], span.start + offsets[t.end + 1]), t.name)
        for t in scan(text))


def body_span(source: bytes) -> SourceSpan:
    """参数为单个 CREATE FUNCTION；返回未转义 dollar 正文位置；其它表示抛 ValueError。"""
    statement = parse_statement(source)
    function = record(statement["CreateFunctionStmt"])
    options = tuple(record(record(option)["DefElem"]) for option in array(function["options"]))
    language = [record(record(o["arg"])["String"])["sval"]
                for o in options if o["defname"] == "language"]
    if language != ["plpgsql"]:
        raise ValueError("Q60_PL_LANGUAGE_REQUIRED")
    definitions = [o for o in options if o["defname"] == "as"]
    if len(definitions) != 1:
        raise ValueError("Q60_PL_SINGLE_BODY_REQUIRED")
    location = definitions[0]["location"]
    if not isinstance(location, int):
        raise ValueError("Q60_PL_BODY_LOCATION_REQUIRED")
    # 从 AS 原生位置起，仅允许 dollar 字符串；不猜测字符串反转义的位置映射。
    suffix = source[location:]
    match = _DOLLAR.search(suffix)
    if match is None or suffix[:match.start()].strip().lower() != b"as":
        raise ValueError("Q60_PL_DOLLAR_BODY_REQUIRED")
    start = location + match.end()
    end = source.find(match[0], start)
    if end < start or end == start:
        raise ValueError("Q60_PL_BODY_EMPTY_OR_UNCLOSED")
    return SourceSpan(start, end)


def _synthetic_paths(value: JsonValue, path: tuple[str, ...]) -> frozenset[tuple[str, ...]]:
    """参数为原生树与路径；返回由 CASE 结构身份确定的合成路径；不按变量名字猜测。"""
    result: set[tuple[str, ...]] = set()
    if isinstance(value, list):
        for index, child in enumerate(value):
            result.update(_synthetic_paths(child, (*path, str(index))))
    elif isinstance(value, dict):
        for key, child in value.items():
            child_path = (*path, key)
            if key == "PLpgSQL_stmt_case":
                case = record(child)
                number = case.get("t_varno")
                if case.get("t_expr") is not None and isinstance(number, int):
                    result.add(("0", "PLpgSQL_function", "datums", str(number), "PLpgSQL_var"))
                    for index, _ in enumerate(array(case.get("case_when_list", []))):
                        result.add((*child_path, "case_when_list", str(index),
                                    "PLpgSQL_case_when", "expr", "PLpgSQL_expr"))
            result.update(_synthetic_paths(child, child_path))
    return frozenset(result)


def _nodes(value: JsonValue, path: tuple[str, ...], source: bytes,
           span: SourceSpan, synthetic: frozenset[tuple[str, ...]]) -> tuple[ProcedureNode, ...]:
    """参数为原生树、路径与源位置；返回节点清单；无预期异常，不推断缺失位置。"""
    result: list[ProcedureNode] = []
    if isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_nodes(child, (*path, str(index)), source, span, synthetic))
    elif isinstance(value, dict):
        for key, child in value.items():
            child_path = (*path, key)
            if key.startswith("PLpgSQL_"):
                payload = record(child)
                line = payload.get("lineno")
                anchor: SourceSpan | None = None
                origin = NodeOrigin.DERIVED
                if child_path in synthetic or key == "PLpgSQL_row":
                    origin = NodeOrigin.SYNTHETIC
                elif isinstance(line, int) and line > 0:
                    parts = span.extract(source).split(b"\n")
                    lines = [part + b"\n" for part in parts[:-1]] + [parts[-1]]
                    if line <= len(lines):
                        start = span.start + sum(len(part) for part in lines[:line - 1])
                        anchor = SourceSpan(start, start + len(lines[line - 1]))
                        origin = NodeOrigin.SOURCE
                elif key == "PLpgSQL_stmt_return":
                    origin = NodeOrigin.SYNTHETIC
                result.append(ProcedureNode(child_path, key, origin, anchor, child))
            result.extend(_nodes(child, child_path, source, span, synthetic))
    return tuple(result)


def parse_procedure(source: bytes) -> ProcedureAST:
    """参数为唯一 CREATE 原字节；返回未投影 PG16 原生过程树；目录缺口或语法错误原样抛出。"""
    version = get_postgresql_version()
    if version[0] != _PG_MAJOR:
        raise ValueError("Q60_PL_PARSER_VERSION_MISMATCH")
    span = body_span(source)
    native: JsonValue = json.loads(parse_plpgsql_json(source.decode()))
    functions = array(native)
    if len(functions) != 1 or "PLpgSQL_function" not in record(functions[0]):
        raise ValueError("Q60_PL_SINGLE_FUNCTION_REQUIRED")
    return ProcedureAST(source, sha256(source).hexdigest(), span, source_tokens(source, span),
                        _nodes(native, (), source, span, _synthetic_paths(native, ())), native, version)
