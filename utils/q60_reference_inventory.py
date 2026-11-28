"""纯原文引用盘点：复用对象 AST，补正文 SQL/类型、注册表字面量与带置信度的保守候选。"""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import re

from pglast.parser import ParseError, scan

from dayu.investment.domain.evidence import JsonValue
from utils import audit_q60_function_bodies as audit
from utils import check_q60_install_order as order
from utils import q60_object_reference_edges as objects
from utils import q60_pg16_ast as pgast

_COMMENTS = frozenset(("SQL_COMMENT", "C_COMMENT"))
_REGISTRY_KINDS = {"regclass": "relation", "regprocedure": "function", "regproc": "function_name",
    "regtype": "type", "regnamespace": "schema", "regrole": "role"}
_RELATION_CONTEXTS = frozenset(("from", "join", "update", "into", "table", "references", "truncate"))
_TARGET_RELATION_CONTEXTS = frozenset(("into", "update", "table", "references", "truncate"))
_QUALIFIED_FALLBACK = re.compile(r"(?<![A-Za-z_0-9$])dayu_[a-z_0-9]+\.[a-z_][a-z_0-9]*")
_LAST_STATEMENT_CACHE_SIZE = 1


@dataclass(frozen=True)
class StatementSource:
    """一个原始 selector 的身份、SQL 原字节、来源证据与原策略 replacement 标记。"""

    identity: str
    raw: bytes
    source: dict[str, JsonValue]
    replacement: bool = False


@dataclass(frozen=True)
class _Lexeme:
    """原生 lexer token，坐标只指向已解码正文字符，不冒称原 selector 字节偏移。"""

    kind: str
    text: str
    start: int
    end: int


@lru_cache(maxsize=_LAST_STATEMENT_CACHE_SIZE)
def _stored_function(raw: bytes) -> bool:
    """参数为本条原 SQL；返回是否定义存储函数；解析失败返回假以保守保留立即执行前置，不连接数据库。

    同条语句的引用连续提取，只缓存最后原件；DO 的已解码正文不因此变成延后运行的存储正文。
    """
    try:
        return "CreateFunctionStmt" in pgast.parse_statement(raw)
    except (ValueError, ParseError):
        return False


def _reference(statement: StatementSource, kind: str, name: str, reason: str, confidence: str,
               path: str, start: int | None = None, end: int | None = None,
               native_semantics: JsonValue = None, column_path: tuple[str, ...] = ()) -> dict[str, JsonValue]:
    """构造有独立源身份、路径和置信度的语法引用，不作 baseline 或实际绑定判断。

    Args:
        statement: 原件身份及来源。
        kind: 对象类别或明确的候选类别。
        name: 原生或候选对象名。
        reason: 实际提取原因。
        confidence: 原生语法、字面量或保守候选层级。
        path: 原生节点或解码正文路径。
        start: 可选解码正文字符起点。
        end: 可选解码正文字符终点，半开区间。
        native_semantics: 类型修饰符、数组或COLLATE的完整原生语义，不由名字归一化替代。
        column_path: 关系之后的列或字段路径，不拼成另一个数据库对象名。
    Returns:
        引用记录，源 selector 原样保留。
    Raises:
        无；不执行查询或裁定可安装性。
    """
    in_body = (path.startswith(("$/body", "$/decoded_body")) or ".sql_body" in path) and _stored_function(statement.raw)
    lookup = reason.startswith("registry_literal:")
    phase = ("runtime_body_lookup" if in_body else "statement_lookup") if lookup else "hard_creation_reference"
    return {"kind": kind, "name": name, "consumer": statement.identity, "source": statement.source,
        "statement_sha256": sha256(statement.raw).hexdigest(), "reason": reason, "confidence": confidence,
        "ast_path": path, "decoded_character_range": [start, end] if start is not None else None,
        "phase": phase, "presence_requirement": lookup,
        "hard_creation_reference": not lookup or not in_body, "reference_context": "runtime_body" if in_body else "ddl",
        "presence_implies_creation_predecessor": not in_body if lookup else None,
        "native_semantics": native_semantics, "column_path": [name for name in column_path],
        "runtime_binding_verified": False}


def _parameters(node: dict[str, JsonValue]) -> frozenset[str]:
    """提取原生参数名字，用于排除参数复合字段而不是猜测其为 schema。

    Args:
        node: 原生函数声明。
    Returns:
        保留原生大小写的参数名字集合。
    Raises:
        ValueError: 原生参数记录形状错误。
    """
    return frozenset(order.text_value(parameter["name"]) for parameter in
        (pgast.record(pgast.record(value)["FunctionParameter"]) for value in pgast.array(node.get("parameters", [])))
        if "name" in parameter)


def _unsupported(statement: StatementSource, reason: str, path: str, detail: str) -> dict[str, JsonValue]:
    """保留无法证明的引用范围，不能以提取失败表示没有依赖。

    Args:
        statement: 原件。
        reason: 未支持或动态范围原因。
        path: 对应原生或解码正文路径。
        detail: 原生错误或待绑定表达式。
    Returns:
        明确未决且未绑定的记录。
    Raises:
        无。
    """
    return {"consumer": statement.identity, "source": statement.source, "reason": reason,
        "ast_path": path, "detail": detail, "confidence": "unresolved", "runtime_binding_verified": False,
        "phase": "runtime_body" if path.startswith(("$/body", "$/decoded_body")) else "unresolved_statement",
        "must_resolve_before_execution": reason != "body_native_parse_unresolved",
        "fallback_inspection_required": reason == "body_native_parse_unresolved"}


def _literal(value: JsonValue) -> str | None:
    """读取原生字符串常量，不把拼接、参数或函数计算结果当固定名字。

    Args:
        value: 原生表达式节点。
    Returns:
        精确解码字符串；不是字符串常量则为空。
    Raises:
        ValueError: 声称字符串的原生字段形状不符。
    """
    if not isinstance(value, dict) or not isinstance(value.get("A_Const"), dict):
        return None
    constant = pgast.record(value["A_Const"])
    text = constant.get("sval")
    return order.text_value(text["sval"]) if isinstance(text, dict) else None


def _registry_name(literal: str, registry: str) -> str:
    """用原生解析器验证注册表字面量名字，函数保留完整输入类型签名。

    Args:
        literal: 已解码的注册表目标。
        registry: regclass、regprocedure 等受支持类别。
    Returns:
        规范对象名；不解析实际 OID。
    Raises:
        ValueError: 不是可验证的名字身份。
        ParseError: 字面量不是合法的原生对象语法。
    """
    if registry == "regprocedure":
        tree = pgast.parse_statement(("GRANT EXECUTE ON FUNCTION " + literal + " TO PUBLIC;").encode())
        grant = pgast.record(tree["GrantStmt"])
        values = pgast.array(grant["objects"])
        if len(values) != 1:
            raise ValueError("Q60_REFERENCE_SINGLE_REGPROCEDURE_REQUIRED")
        return objects._object_reference(values[0], "OBJECT_FUNCTION").name
    if registry == "regtype":
        tree = pgast.parse_statement(("SELECT NULL::" + literal).encode())
        casts = [pgast.record(node["TypeCast"]) for _, node in objects._walk(tree) if "TypeCast" in node]
        if len(casts) != 1:
            raise ValueError("Q60_REFERENCE_SINGLE_REGTYPE_REQUIRED")
        return objects._type(casts[0]["typeName"])
    tokens = _lex(literal)
    if not tokens or len(tokens) % 2 == 0 or any(
        token.kind != "IDENT" if index % 2 == 0 else token.text != "." for index, token in enumerate(tokens)
    ):
        raise ValueError("Q60_REFERENCE_NAMED_REGISTRY_LITERAL_REQUIRED")
    return ".".join(_identifier(token.text) for token in tokens[::2])


def _registry_reference(statement: StatementSource, value: JsonValue, registry: str, path: str,
                        references: list[JsonValue], unsupported: list[JsonValue]) -> None:
    """记录注册表原生常量引用；动态参数或不合法名字显式未决。

    Args:
        statement: 原件。
        value: 原生常量或动态表达式。
        registry: 注册表类型。
        path: 原生引用位置。
        references: 累加引用的容器。
        unsupported: 累加未决项的容器。
    Returns:
        无；不更改来源或执行注册表解析查询。
    Raises:
        无；无效名字作为未决记录保留。
    """
    literal = _literal(value)
    if literal is None:
        unsupported.append(_unsupported(statement, "unresolved_dynamic_registry_reference", path, registry))
        return
    try:
        name = _registry_name(literal, registry)
    except (ValueError, KeyError, ParseError) as error:
        unsupported.append(_unsupported(statement, "unresolved_registry_literal", path, str(error)))
        return
    references.append(_reference(statement, _REGISTRY_KINDS[registry], name, "registry_literal:" + registry,
                                 "native_registry_literal_syntax_not_oid_binding", path))


def _native_references(statement: StatementSource, tree: dict[str, JsonValue], path: str,
                       references: list[JsonValue], unsupported: list[JsonValue], *, outer: bool,
                       parameters: frozenset[str] = frozenset()) -> set[objects.ObjectKey]:
    """复用原对象 AST 并补注册表表达式；正文 DDL 不登记为已发生的创建。

    Args:
        statement: 原件。
        tree: 完整原生 SQL 树。
        path: 原文或正文片段路径。
        references: 引用累加容器。
        unsupported: 未决累加容器。
        outer: 是否顶层真实语句，而非待调用正文。
        parameters: 语句所在函数的原生参数名，不能误归为数据库对象。
    Returns:
        顶层真实原生创建身份；正文创建返回空集合。
    Raises:
        无；支持范围错误作为未决保留，仍继续通用原生节点扫描。
    """
    created: set[objects.ObjectKey] = set()
    for operation, raw_node in tree.items():
        node = pgast.record(raw_node)
        if operation == "CreateFunctionStmt":
            parameters = parameters | _parameters(node)
        try:
            declarations = objects._creators(operation, node)
            if outer:
                created.update(declarations)
            elif declarations:
                unsupported.append(_unsupported(statement, "body_ddl_creation_requires_execution", path, operation))
            for reference in objects._references(operation, node, declarations):
                references.append(_reference(statement, reference.key.kind, reference.key.name, reference.reason,
                    "native_ast_syntax_not_binding", path + reference.ast_path.removeprefix("$")))
        except (ValueError, KeyError, IndexError) as error:
            unsupported.append(_unsupported(statement, "native_object_scope_unresolved", path, str(error)))
        if outer and operation not in objects._SUPPORTED_OPERATIONS and operation != "DoStmt":
            unsupported.append(_unsupported(statement, "native_operation_scope_unresolved", path, operation))
    for node_path, node in objects._walk(tree, path):
        if "ColumnRef" in node:
            column = pgast.record(node["ColumnRef"])
            fields = [pgast.record(value) for value in pgast.array(column["fields"])]
            parts = tuple("*" if "A_Star" in value else order.text_value(pgast.record(value["String"])["sval"]) for value in fields)
            if len(parts) >= 3 and parts[0].startswith("dayu_") and parts[0] not in parameters:
                references.append(_reference(statement, "relation", ".".join(parts[:2]), "native_qualified_column_parent",
                    "native_ast_syntax_not_binding", node_path, native_semantics=column, column_path=parts[2:]))
        if "RangeVar" in node:
            references.append(_reference(statement, "relation", objects._relation(node["RangeVar"]),
                "native_body_relation" if not outer else "native_relation", "native_ast_syntax_not_binding", node_path))
        if "TypeName" in node:
            try:
                name = objects._type(node["TypeName"]).removesuffix("[]")
                references.append(_reference(statement, "type", name, "native_type", "native_ast_syntax_not_binding", node_path,
                    native_semantics=node["TypeName"]))
            except (ValueError, KeyError) as error:
                unsupported.append(_unsupported(statement, "native_type_scope_unresolved", node_path, str(error)))
        for field in objects._TYPE_FIELDS:
            if isinstance(node.get(field), dict):
                try:
                    name = objects._type(node[field]).removesuffix("[]")
                    references.append(_reference(statement, "type", name, "native_type", "native_ast_syntax_not_binding",
                        node_path + "." + field, native_semantics=node[field]))
                except (ValueError, KeyError) as error:
                    unsupported.append(_unsupported(statement, "native_type_scope_unresolved", node_path, str(error)))
        if "collname" in node:
            references.append(_reference(statement, "collation", ".".join(objects._names(node["collname"])),
                "native_collation", "native_ast_syntax_not_binding", node_path, native_semantics=node))
        if isinstance(node.get("collation"), list) and node["collation"]:
            references.append(_reference(statement, "collation", ".".join(objects._names(node["collation"])),
                "native_collation", "native_ast_syntax_not_binding", node_path + ".collation",
                native_semantics={"collation": node["collation"]}))
        if "FuncCall" in node:
            call = pgast.record(node["FuncCall"])
            names = objects._names(call["funcname"])
            references.append(_reference(statement, "function_name", ".".join(names), "native_call_name",
                "native_ast_syntax_not_overload_binding", node_path))
            if names and names[-1].startswith("to_") and names[-1][3:] in _REGISTRY_KINDS and (len(names) == 1 or names[:-1] == ("pg_catalog",)):
                arguments = pgast.array(call.get("args", []))
                _registry_reference(statement, arguments[0] if len(arguments) == 1 else None,
                    names[-1][3:], node_path, references, unsupported)
        if "TypeCast" in node:
            cast = pgast.record(node["TypeCast"])
            names = objects._names(pgast.record(cast["typeName"])["names"])
            if names and names[-1] in _REGISTRY_KINDS and (len(names) == 1 or names[:-1] == ("pg_catalog",)):
                _registry_reference(statement, cast["arg"], names[-1], node_path, references, unsupported)
    return created


def _lex(body: str) -> tuple[_Lexeme, ...]:
    """取得原生 lexer 全量 token，排除注释但保留字符串供显式注册表/动态检查使用。

    Args:
        body: 解码正文或对象名字。
    Returns:
        有序 token，不把参数或 NEW 字段推断成 schema。
    Raises:
        ParseError: 原生 lexer 不能读取文本。
    """
    return tuple(_Lexeme(token.name, body[token.start:token.end + 1], token.start, token.end + 1)
                 for token in scan(body) if token.name not in _COMMENTS)


def _identifier(value: str) -> str:
    """还原 SQL 标识符，保留双引号内大小写。

    Args:
        value: 单个 lexer 标识符原文。
    Returns:
        解码标识符；未加引号者转为小写。
    Raises:
        无。
    """
    return value[1:-1].replace('""', '"') if value.startswith('"') else value.lower()


def _lexical_references(statement: StatementSource, body: str, path: str,
                         references: list[JsonValue], unsupported: list[JsonValue],
                         parameters: frozenset[str] = frozenset()) -> None:
    """补解码正文的 dayu 限定名、ROWTYPE/TYPE 和动态缺口，不把未解析当无依赖。

    Args:
        statement: 原件。
        body: 未执行的解码正文。
        path: 当前解码正文路径。
        references: 引用容器。
        unsupported: 未决容器。
        parameters: 原生声明的参数名，禁止把参数字段误认为 schema 对象。
    Returns:
        无；所有 lexer/regex 名字均保持候选置信度。
    Raises:
        无；词法失败及动态 SQL 均显式保留。
    """
    try:
        tokens = _lex(body)
    except (ParseError, ValueError) as error:
        unsupported.append(_unsupported(statement, "body_lexer_unresolved", path, str(error)))
        for match in _QUALIFIED_FALLBACK.finditer(body):
            references.append(_reference(statement, "qualified_object", match[0], "exact_dayu_regex_fallback",
                "unparsed_lexer_conservative_candidate", path, match.start(), match.end()))
        return
    for index, token in enumerate(tokens):
        if token.kind == "EXECUTE":
            unsupported.append(_unsupported(statement, "unresolved_dynamic_sql", path, body[token.start:token.start + 240]))
            if index + 1 < len(tokens) and tokens[index + 1].kind in ("SCONST", "USCONST"):
                literal = tokens[index + 1]
                try:
                    expression = pgast.expression_tree(literal.text)
                    text = _literal(expression)
                    if text is not None:
                        _native_references(statement, pgast.parse_statement(text.encode()), path + "/dynamic_literal",
                            references, unsupported, outer=False)
                except (ValueError, KeyError, ParseError) as error:
                    unsupported.append(_unsupported(statement, "dynamic_literal_parse_unresolved", path, str(error)))
        if token.kind in ("SCONST", "USCONST"):
            if index + 2 < len(tokens) and tokens[index + 1].text == "::":
                end = index + 2
                while end + 2 < len(tokens) and tokens[end + 1].text == ".":
                    end += 2
                registry = _identifier(tokens[end].text)
                qualifier = tokens[index + 2:end]
                builtin = not qualifier or len(qualifier) == 2 and _identifier(qualifier[0].text) == "pg_catalog"
                if registry in _REGISTRY_KINDS and builtin:
                    try:
                        tree = pgast.parse_statement(("SELECT " + body[token.start:tokens[end].end]).encode())
                        _native_references(statement, tree, path + "/registry_cast", references, unsupported, outer=False)
                    except (ValueError, KeyError, ParseError) as error:
                        unsupported.append(_unsupported(statement, "registry_cast_parse_unresolved", path, str(error)))
            continue
        spelling = _identifier(token.text)
        if token.kind == "IDENT" and spelling not in parameters and index + 1 < len(tokens) and tokens[index + 1].text == "(" and (not index or tokens[index - 1].text != "."):
            references.append(_reference(statement, "function_name", spelling, "lexer_unqualified_call",
                "native_lexer_conservative_candidate", path, token.start, token.end))
        builtin = not index or tokens[index - 1].text != "." or index > 1 and _identifier(tokens[index - 2].text) == "pg_catalog"
        if builtin and spelling.startswith("to_") and spelling[3:] in _REGISTRY_KINDS and index + 2 < len(tokens) and tokens[index + 1].text == "(":
            if tokens[index + 2].kind in ("SCONST", "USCONST") and index + 3 < len(tokens) and tokens[index + 3].text == ")":
                try:
                    tree = pgast.parse_statement(("SELECT " + spelling + "(" + tokens[index + 2].text + ")").encode())
                    _native_references(statement, tree, path + "/registry_call", references, unsupported, outer=False)
                except (ValueError, KeyError, ParseError) as error:
                    unsupported.append(_unsupported(statement, "registry_call_parse_unresolved", path, str(error)))
            else:
                unsupported.append(_unsupported(statement, "unresolved_dynamic_registry_reference", path, token.text))
        if token.kind != "IDENT" or spelling in parameters or not spelling.startswith("dayu_") or index and tokens[index - 1].text == ".":
            continue
        cursor = index
        names = [spelling]
        while cursor + 2 < len(tokens) and tokens[cursor + 1].text == "." and tokens[cursor + 2].kind == "IDENT":
            cursor += 2
            names.append(_identifier(tokens[cursor].text))
        if len(names) < 2:
            continue
        following = tokens[cursor + 1].text if cursor + 1 < len(tokens) else ""
        suffix = _identifier(tokens[cursor + 2].text) if cursor + 2 < len(tokens) else ""
        preceding = tokens[index - 1].text.lower() if index else ""
        target_relation = preceding in _TARGET_RELATION_CONTEXTS or (
            preceding == "only" and index > 1 and tokens[index - 2].text.lower() in _TARGET_RELATION_CONTEXTS)
        if following == "%" and suffix in ("rowtype", "type"):
            kind, name, reason = "relation", ".".join(names[:2]), "plpgsql_" + suffix
        elif target_relation:
            kind, name, reason = "relation", ".".join(names[:2]), "lexer_target_relation_not_function"
        elif following == "(":
            kind, name, reason = "function_name", ".".join(names), "lexer_qualified_call"
        elif preceding == "::":
            kind, name, reason = "type", ".".join(names), "lexer_qualified_type"
        elif len(names) >= 3:
            kind, name, reason = "relation", ".".join(names[:2]), "lexer_qualified_column_parent"
        elif preceding in _RELATION_CONTEXTS:
            kind, name, reason = "relation", ".".join(names[:2]), "lexer_qualified_relation"
        else:
            kind, name, reason = "qualified_object", ".".join(names), "lexer_qualified_object"
        references.append(_reference(statement, kind, name, reason, "native_lexer_conservative_candidate",
                                     path, token.start, tokens[cursor].end,
                                     column_path=tuple(names[2:]) if kind == "relation" else ()))


def _decoded_bodies(operation: str, node: dict[str, JsonValue]) -> tuple[str, ...]:
    """读取原生 AS/DO 字符串正文，不用正则切美元引用或重写原 SQL。

    Args:
        operation: 原生顶层操作。
        node: 对应内容。
    Returns:
        按原顺序解码的正文。
    Raises:
        ValueError: 原生声明形状错误。
    """
    bodies: list[str] = []
    values = node.get("args" if operation == "DoStmt" else "options", [])
    for value in pgast.array(values):
        option = pgast.record(pgast.record(value)["DefElem"])
        if option.get("defname") == "as":
            argument = pgast.record(option["arg"])
            if "List" in argument:
                bodies.extend(objects._names(pgast.record(argument["List"])["items"]))
            elif "String" in argument:
                bodies.append(order.text_value(pgast.record(argument["String"])["sval"]))
    return tuple(bodies)


def _body_fragments(statement: StatementSource, node: dict[str, JsonValue], references: list[JsonValue],
                    unsupported: list[JsonValue]) -> None:
    """复用真实 audit 已解析片段，再读取原生 SQL 树以保留类型与注册表字面量。

    Args:
        statement: 完整原 CREATE FUNCTION。
        node: 对应原生函数节点。
        references: 引用容器。
        unsupported: 解析失败与支持范围缺口容器。
    Returns:
        无；不存在解析成功的正文时也必须留下缺口。
    Raises:
        无；原生失败作为未决保留，外层仍进行 lexer 回退。
    """
    try:
        body = pgast.record(audit.audit_statement(statement.raw)["body"])
    except (ValueError, KeyError, ParseError) as error:
        unsupported.append(_unsupported(statement, "body_audit_unresolved", "$/body", str(error)))
        return
    if body.get("native_plpgsql_status") == "unparsed":
        unsupported.append(_unsupported(statement, "body_native_parse_unresolved", "$/body",
            str(body.get("native_plpgsql_error", body.get("coverage_gap", "unknown")))))
    elif body.get("coverage_gap"):
        unsupported.append(_unsupported(statement, "body_language_scope_unresolved", "$/body", str(body["coverage_gap"])))
    for value in pgast.array(body.get("sql_fragments", [])):
        fragment = pgast.record(value)
        path = "$/body" + order.text_value(fragment["ast_path"])
        if fragment.get("parse_status") != "parsed":
            unsupported.append(_unsupported(statement, "body_sql_fragment_unresolved", path, str(fragment.get("error", "unparsed"))))
            continue
        if path.endswith("/sql_body"):
            _native_references(statement, pgast.record(node["sql_body"]), path, references, unsupported, outer=False,
                parameters=_parameters(node))
            continue
        query = order.text_value(fragment["query"])
        mode = fragment["parse_mode"]
        if mode in audit._ASSIGNMENT_MODES:
            assignments = [token for token in _lex(query) if token.text in (":=", "=")]
            if not assignments:
                unsupported.append(_unsupported(statement, "body_assignment_unresolved", path, query))
                continue
            query = "SELECT " + query[assignments[0].end:]
        elif mode == audit._EXPRESSION_MODE:
            query = "SELECT " + query
        try:
            _native_references(statement, pgast.parse_statement(query.encode()), path, references, unsupported, outer=False,
                parameters=_parameters(node))
        except (ValueError, KeyError, ParseError) as error:
            unsupported.append(_unsupported(statement, "body_fragment_native_replay_unresolved", path, str(error)))


def inventory_references(statements: tuple[StatementSource, ...]) -> dict[str, JsonValue]:
    """提取全部受支持的语法引用与保守候选，不做 baseline 分类或生成获批执行边。

    Args:
        statements: 原 selector 身份、完整字节、来源及原 replacement 标记。
    Returns:
        creators、references、unsupported 与语法范围元数据；没有 PG/OID/授权或闭包验收。
    Raises:
        ValueError: 输入身份重复；解析与动态绑定缺口留在 unsupported，不被吞成空依赖。
    """
    if len({statement.identity for statement in statements}) != len(statements):
        raise ValueError("Q60_REFERENCE_DUPLICATE_STEP")
    creators: list[JsonValue] = []
    references: list[JsonValue] = []
    unsupported: list[JsonValue] = []
    for statement in statements:
        if statement.source.get("sha256") is not None and statement.source["sha256"] != sha256(statement.raw).hexdigest():
            raise ValueError("Q60_REFERENCE_SOURCE_SHA_MISMATCH:" + statement.identity)
        try:
            tree = pgast.parse_statement(statement.raw)
            created = _native_references(statement, tree, "$", references, unsupported, outer=True)
            for key in sorted(created):
                creators.append({"kind": key.kind, "name": key.name, "step_id": statement.identity,
                    "source": statement.source, "replacement": statement.replacement,
                    "statement_sha256": sha256(statement.raw).hexdigest(), "confidence": "native_creation_identity_only"})
            for operation, value in tree.items():
                node = pgast.record(value)
                if operation == "CreateFunctionStmt":
                    _body_fragments(statement, node, references, unsupported)
                if operation in ("CreateFunctionStmt", "DoStmt"):
                    parameters = _parameters(node)
                    for ordinal, body in enumerate(_decoded_bodies(operation, node), 1):
                        path = f"$/decoded_body/{ordinal}"
                        _lexical_references(statement, body, path, references, unsupported, parameters)
                    if operation == "DoStmt":
                        unsupported.append(_unsupported(statement, "DO_execution_and_creator_scope_unresolved", "$", "DO names are candidates, not installed creators"))
        except (ValueError, KeyError, IndexError, ParseError) as error:
            unsupported.append(_unsupported(statement, "statement_native_parse_unresolved", "$", str(error)))
            _lexical_references(statement, statement.raw.decode("utf-8", errors="replace"), "$/unparsed_statement", references, unsupported)
    known: dict[str, list[dict[str, JsonValue]]] = {}
    for value in creators:
        creator = pgast.record(value)
        if creator["kind"] == "function":
            name = order.text_value(creator["name"]).split("(", 1)[0]
            if name.startswith("dayu_"):
                known.setdefault(name.rsplit(".", 1)[-1], []).append(creator)
    expanded: list[JsonValue] = []
    for value in references:
        reference = pgast.record(value)
        name = order.text_value(reference["name"])
        if reference["kind"] == "function_name" and "." not in name:
            for creator in known.get(name, []):
                full_name = order.text_value(creator["name"]).split("(", 1)[0]
                expanded.append({**reference, "name": full_name, "original_unqualified_name": name,
                    "reason": "known_dayu_creator_name_candidate", "confidence": "conservative_all_same_name_creators",
                    "candidate_creator": creator["step_id"], "overload_or_dispatch_resolved": False})
    references.extend(expanded)
    return {"format": "DAYU_Q60_REFERENCE_INVENTORY_V1", "creators": creators,
        "references": references, "unsupported": unsupported, "database_access": False, "sql_executed": False,
        "runtime_binding_verified": False, "baseline_classification_performed": False,
        "dependency_closure_verified": False,
        "body_registry_lookup_policy": "presence_requirement_not_an_automatic_creation_order_edge"}
