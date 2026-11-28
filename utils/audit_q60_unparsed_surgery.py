"""固定 Q60 未解析 DO 的纯静态原生 PL/SQL 清单和确定性 expected 配方；不提供任意 DO 执行入口。"""

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from pglast.parser import ParseError, parse_plpgsql_json

from dayu.investment.domain.evidence import JsonValue
from utils import q60_pg16_ast as pgast
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source

_ROOT = Path(__file__).resolve().parents[1]
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_LABELS = frozenset(("install", "source_locks", "compose", "attach"))
_REFERENCE = re.compile(r"\bdayu_[a-z_0-9]+\.[a-z_0-9]+")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_PROC_FIELDS = ("prosrc", "proowner", "proacl", "proconfig", "proname", "pronargs", "proargtypes")
_REG_TYPES = frozenset(("regprocedure", "regclass", "regtype", "regrole"))


@dataclass(frozen=True)
class Loop:
    """有限 VALUES/FOREACH 的原生控制流路径及全部确定性绑定，不猜测运行期 OID。"""

    path: str
    bindings: tuple[dict[str, JsonValue], ...]


def _walk(value: JsonValue, path: str = "") -> list[tuple[str, str, dict[str, JsonValue]]]:
    """参数为原生 SQL/PL JSON 及路径；返回全部 tagged 节点；坏节点形状抛 ValueError。"""
    result: list[tuple[str, str, dict[str, JsonValue]]] = []
    if isinstance(value, dict):
        for name, child in value.items():
            current = path + "/" + name
            if name and name[0].isupper():
                result.append((current, name, pgast.record(child)))
            result.extend(_walk(child, current))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_walk(child, path + "/" + str(index)))
    return result


def _names(value: JsonValue) -> str:
    """参数为原生 String 数组；返回完整限定名；坏形状抛 ValueError。"""
    return ".".join(order.text_value(pgast.record(pgast.record(item)["String"])["sval"])
                    for item in pgast.array(value))


def _evaluate(tree: JsonValue, bindings: dict[str, JsonValue]) -> JsonValue:
    """参数为原生表达式与有限常量绑定；返回常量或完整符号配方；未知计算保留原 AST，不执行 SQL。"""
    node = pgast.record(tree)
    if "A_Const" in node:
        body = pgast.record(node["A_Const"])
        for key, field, default in (("sval", "sval", ""), ("ival", "ival", 0), ("boolval", "boolval", False)):
            if key in body:
                return pgast.record(body[key]).get(field, default)
        return {"native_constant": tree}
    if "ColumnRef" in node:
        name = _names(pgast.record(node["ColumnRef"])["fields"])
        if name in bindings:
            return bindings[name]
        parts = name.split(".")
        root = bindings.get(parts[0])
        if len(parts) == 2 and isinstance(root, dict) and parts[1] in root:
            return root[parts[1]]
        return {"before_or_control_flow_reference": name}
    if "TypeCast" in node:
        body = pgast.record(node["TypeCast"])
        value = _evaluate(body["arg"], bindings)
        kind = _names(pgast.record(body["typeName"])["names"])
        if kind.removeprefix("pg_catalog.") in _REG_TYPES:
            return value
        return {"cast": kind, "value": value, "type_ast": body["typeName"]}
    if "A_ArrayExpr" in node:
        return [_evaluate(item, bindings) for item in pgast.array(pgast.record(node["A_ArrayExpr"])["elements"])]
    if "A_Expr" in node:
        body = pgast.record(node["A_Expr"])
        if _names(body.get("name", [])) == "||":
            left, right = _evaluate(body["lexpr"], bindings), _evaluate(body["rexpr"], bindings)
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            return {"operation": "concat", "left": left, "right": right}
    if "FuncCall" in node:
        body = pgast.record(node["FuncCall"])
        return {"operation": _names(body["funcname"]),
                "arguments": [_evaluate(item, bindings) for item in pgast.array(body.get("args", []))]}
    return {"native_expression": tree}


def _expr_query(body: dict[str, JsonValue]) -> tuple[str, JsonValue]:
    """参数为 PLpgSQL_expr 内容；返回原查询及原生 SQL/表达式 AST；未支持赋值或语法错误抛原异常。"""
    query = order.text_value(body["query"])
    mode = body.get("parseMode", 0)
    if mode == 0:
        return query, pgast.parse_statement(query.encode())
    if mode in (3, 4, 5):
        assignment = re.fullmatch(r"\s*([a-z_][a-z_0-9]*)\s*(?::=|=)\s*(.*)", query, re.S | re.I)
        if assignment is None:
            raise ValueError("Q60_SURGERY_ASSIGNMENT_UNMODELED")
        return query, pgast.expression_tree(assignment[2])
    return query, pgast.expression_tree(query)


def _defaults(pl: JsonValue) -> dict[str, JsonValue]:
    """参数为完整 PL 树；返回声明顺序的常量/符号初值；坏原生结构抛 ValueError/ParseError。"""
    result: dict[str, JsonValue] = {}
    for _path, tag, body in _walk(pl):
        if tag == "PLpgSQL_var" and "default_val" in body:
            value = pgast.record(pgast.record(body["default_val"])["PLpgSQL_expr"])
            _query, ast = _expr_query(value)
            result[order.text_value(body["refname"])] = _evaluate(ast, result)
    return result


def _loops(pl: JsonValue, bindings: dict[str, JsonValue]) -> list[Loop]:
    """参数为 PL 树与声明常量；返回全部有限循环绑定；不能穷举的循环抛 ValueError，不能默跳。"""
    datums = pgast.array(pgast.record(pgast.record(pgast.array(pl)[0])["PLpgSQL_function"])["datums"])
    result: list[Loop] = []
    for path, tag, body in _walk(pl):
        if tag == "PLpgSQL_stmt_foreach_a":
            variable = body["varno"]
            if type(variable) is not int:
                raise ValueError("Q60_SURGERY_LOOP_VARIABLE_INVALID")
            name = order.text_value(pgast.record(pgast.record(datums[variable])["PLpgSQL_var"])["refname"])
            _query, tree = _expr_query(pgast.record(pgast.record(body["expr"])["PLpgSQL_expr"]))
            values = _evaluate(tree, bindings)
            if not isinstance(values, list):
                raise ValueError("Q60_SURGERY_FOREACH_UNMODELED")
            result.append(Loop(path, tuple({name: value} for value in values)))
        elif tag == "PLpgSQL_stmt_fors":
            query = pgast.record(pgast.record(body["query"])["PLpgSQL_expr"])
            _text, tree = _expr_query(query)
            select_nodes = [value for _path, name, value in _walk(tree) if name == "SelectStmt" and "valuesLists" in value]
            if len(select_nodes) != 1:
                raise ValueError("Q60_SURGERY_FOR_QUERY_UNMODELED")
            rows = [pgast.array(pgast.record(pgast.record(row)["List"])["items"]) for row in pgast.array(select_nodes[0]["valuesLists"])]
            variable = pgast.record(body["var"])
            output: list[dict[str, JsonValue]] = []
            if "PLpgSQL_rec" in variable:
                name = order.text_value(pgast.record(variable["PLpgSQL_rec"])["refname"])
                aliases = [value for _path, kind, value in _walk(tree) if kind == "RangeSubselect" and "alias" in value]
                if len(aliases) != 1:
                    raise ValueError("Q60_SURGERY_FOR_ALIAS_UNMODELED")
                columns = [order.text_value(pgast.record(pgast.record(item)["String"])["sval"])
                           for item in pgast.array(pgast.record(aliases[0]["alias"])["colnames"])]
                for row in rows:
                    output.append({name: {column: _evaluate(value, bindings) for column, value in zip(columns, row, strict=True)}})
            else:
                columns = [order.text_value(pgast.record(item)["name"]) for item in pgast.array(pgast.record(variable["PLpgSQL_row"])["fields"])]
                for row in rows:
                    output.append({column: _evaluate(value, bindings) for column, value in zip(columns, row, strict=True)})
            result.append(Loop(path, tuple(output)))
    return result


def _contexts(path: str, defaults: dict[str, JsonValue], loops: list[Loop]) -> list[dict[str, JsonValue]]:
    """参数为节点路径、初值及循环；返回该节点全部有限路径绑定；保留 CASE/IF 原树，不替它们猜分支，无预期异常。"""
    contexts = [dict(defaults)]
    for loop in loops:
        if path.startswith(loop.path + "/"):
            contexts = [{**context, **binding} for context in contexts for binding in loop.bindings]
    return contexts


def _quote(value: str) -> str:
    """参数为字符串；返回 PG 普通字符串字面量；零字节抛 ValueError。"""
    if "\x00" in value:
        raise ValueError("Q60_SURGERY_LITERAL_NUL")
    return "'" + value.replace("'", "''") + "'"


def _format_preview(model: JsonValue) -> tuple[str | None, bool]:
    """参数为有限 format 配方；返回仅供原生解析的预览及正文占位标记；未知目标参数抛 ValueError，不执行预览。"""
    if isinstance(model, str):
        return model, False
    body = pgast.record(model)
    if body.get("operation") not in ("format", "pg_catalog.format"):
        return None, False
    arguments = pgast.array(body["arguments"])
    if not arguments or not isinstance(arguments[0], str):
        raise ValueError("Q60_SURGERY_FORMAT_TEMPLATE_UNMODELED")
    template = arguments[0]
    output: list[str] = []
    position = 1
    cursor = 0
    placeholder = False
    for matched in re.finditer(r"%[%IsL]", template):
        output.append(template[cursor:matched.start()])
        specifier = matched[0]
        if specifier == "%%":
            output.append("%")
        else:
            if position >= len(arguments):
                raise ValueError("Q60_SURGERY_FORMAT_ARITY")
            value = arguments[position]
            position += 1
            if not isinstance(value, str):
                if specifier != "%L":
                    raise ValueError("Q60_SURGERY_DYNAMIC_TARGET_UNMODELED")
                value = "__Q60_SYMBOLIC_PREDECESSOR_BODY_NOT_EXECUTABLE__"
                placeholder = True
            output.append(_quote(value) if specifier == "%L" else '"' + value.replace('"', '""') + '"' if specifier == "%I" else value)
        cursor = matched.end()
    output.append(template[cursor:])
    if position != len(arguments):
        raise ValueError("Q60_SURGERY_FORMAT_ARITY")
    return "".join(output), placeholder


def _sql_targets(tree: JsonValue, context: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为原生 SQL 及有限绑定；返回全部实际 regprocedure/regclass 等查找和符号目标；不声称目录已存在。"""
    targets: list[JsonValue] = []
    for path, tag, body in _walk(tree):
        if tag == "TypeCast":
            name = _names(pgast.record(body["typeName"])["names"]).removeprefix("pg_catalog.")
            if name in _REG_TYPES:
                targets.append({"kind": name, "value": _evaluate(body["arg"], context), "path": path})
        elif tag == "FuncCall":
            name = _names(body["funcname"]).removeprefix("pg_catalog.")
            if name in ("to_regprocedure", "to_regclass", "to_regtype"):
                arguments = pgast.array(body.get("args", []))
                if len(arguments) == 1:
                    targets.append({"kind": name.removeprefix("to_"), "value": _evaluate(arguments[0], context), "path": path})
    return targets


def _dynamic_summary(tree: JsonValue) -> dict[str, JsonValue]:
    """参数为已解析动态 DDL 预览；返回精确触发器/函数/ALTER/DROP 目标；未覆盖标签显式保留，不冒充支持。"""
    root = pgast.record(tree)
    tag = next(iter(root))
    body = pgast.record(root[tag])
    result: dict[str, JsonValue] = {"statement_tag": tag, "native_ast": tree}
    if tag == "CreateTrigStmt":
        relation = pgast.record(body["relation"])
        result.update({"relation": str(relation.get("schemaname", "")) + "." + str(relation["relname"]),
            "name": body["trigname"], "function": _names(body["funcname"]), "events": body["events"],
            "row": body.get("row", False), "timing": body.get("timing", 0),
            "columns": body.get("columns", []), "when": body.get("whenClause"), "expected_enabled": "A"})
    elif tag == "CreateFunctionStmt":
        result["function_name"] = _names(body["funcname"])
        result["parameters"] = body.get("parameters", [])
    elif tag == "AlterTableStmt":
        result["relation"] = body["relation"]
        result["commands"] = body["cmds"]
    elif tag == "DropStmt":
        result["remove_type"] = body["removeType"]
        result["objects"] = body["objects"]
    return result


def _replacement_sites(tree: JsonValue, context: dict[str, JsonValue]) -> list[JsonValue]:
    """参数为原生 SQL/表达式及常量绑定；返回所有旧片段到新片段的完整符号配方；不采样 after、不抹掉控制流。"""
    result: list[JsonValue] = []
    for path, tag, body in _walk(tree):
        if tag == "FuncCall" and _names(body["funcname"]).removeprefix("pg_catalog.") == "replace":
            arguments = pgast.array(body.get("args", []))
            if len(arguments) != 3:
                raise ValueError("Q60_SURGERY_REPLACE_ARITY")
            result.append({"path": path, "operation": "postgres_replace_all", "input": _evaluate(arguments[0], context),
                "old": _evaluate(arguments[1], context), "new": _evaluate(arguments[2], context),
                "native_ast": {"FuncCall": body}})
    return result


def _row_sources(pl: JsonValue, defaults: dict[str, JsonValue], loops: list[Loop]) -> list[JsonValue]:
    """参数为原生控制流与有限上下文；返回所有 SELECT INTO 行变量的确切原 regprocedure；符号目标如实保留。"""
    result: list[JsonValue] = []
    for path, tag, body in _walk(pl):
        if tag != "PLpgSQL_stmt_execsql" or body.get("into") is not True:
            continue
        target = pgast.record(body.get("target", {}))
        if "PLpgSQL_row" not in target:
            continue
        fields = pgast.array(pgast.record(target["PLpgSQL_row"]).get("fields", []))
        if len(fields) != 1:
            continue
        variable = order.text_value(pgast.record(fields[0])["name"])
        query = pgast.record(pgast.record(body["sqlstmt"])["PLpgSQL_expr"])
        _text, tree = _expr_query(query)
        for context in _contexts(path, defaults, loops):
            for lookup in _sql_targets(tree, context):
                record = pgast.record(lookup)
                if record["kind"] == "regprocedure":
                    result.append({"path": path, "variable": variable, "context": context, "regprocedure": record["value"]})
    return result


def _definition_aliases(pl: JsonValue) -> dict[str, JsonValue]:
    """参数为原生 PL 树；返回 definition 类变量的原生 getter 配方；不假执行任何条件分支，无预期异常。"""
    result: dict[str, JsonValue] = {}
    for _path, tag, body in _walk(pl):
        if tag != "PLpgSQL_stmt_assign":
            continue
        query = pgast.record(pgast.record(body["expr"])["PLpgSQL_expr"])
        text, tree = _expr_query(query)
        if isinstance(tree, dict) and "FuncCall" in tree:
            call = pgast.record(tree["FuncCall"])
            if _names(call["funcname"]).removeprefix("pg_catalog.") == "pg_get_functiondef":
                name = text.split(":=", 1)[0].strip()
                result[name] = _evaluate(tree, {})
    return result


def _getter_variables(value: JsonValue) -> set[str]:
    """参数为动态 DDL 配方；返回读取原函数定义的行变量名；不把函数名关键词当权限证据，无预期异常。"""
    result: set[str] = set()
    if isinstance(value, dict):
        if value.get("operation") in ("pg_get_functiondef", "pg_catalog.pg_get_functiondef"):
            for argument in pgast.array(value.get("arguments", [])):
                if isinstance(argument, dict):
                    name = argument.get("before_or_control_flow_reference")
                    if isinstance(name, str) and name.endswith(".oid"):
                        result.add(name[:-4])
        for child in value.values():
            result.update(_getter_variables(child))
    elif isinstance(value, list):
        for child in value:
            result.update(_getter_variables(child))
    return result


def model_source(source: bytes, label: str) -> dict[str, JsonValue]:
    """参数为独立原 DO 字节及来源标签；返回全原生控制流、有限 DDL 与 expected 配方；未建模项明确阻断，绝不执行 DO。"""
    sql_tree = pgast.parse_statement(source)
    if "DoStmt" not in sql_tree:
        raise ValueError("Q60_SURGERY_DO_REQUIRED")
    raw = parse_plpgsql_json(source.decode())
    if not isinstance(raw, str):
        raise ValueError("Q60_SURGERY_PL_JSON_REQUIRED")
    pl: JsonValue = json.loads(raw)
    defaults = _defaults(pl)
    loops = _loops(pl, defaults)
    row_sources = _row_sources(pl, defaults, loops)
    aliases = _definition_aliases(pl)
    queries: list[JsonValue] = []
    dynamic: list[JsonValue] = []
    replacements: list[JsonValue] = []
    dependencies: list[JsonValue] = []
    unmodeled: list[JsonValue] = []
    field_reads: set[str] = set()
    direct_updates = 0
    for path, tag, body in _walk(pl):
        if tag == "PLpgSQL_expr":
            try:
                text, tree = _expr_query(body)
                queries.append({"path": path, "query": text, "parse_mode": body.get("parseMode", 0), "native_ast": tree})
                for context in _contexts(path, defaults, loops):
                    replacements.extend({"pl_path": path, "context": context, **pgast.record(item)} for item in _replacement_sites(tree, context))
                    dependencies.extend({"pl_path": path, "context": context, **pgast.record(item)} for item in _sql_targets(tree, context))
                for _node_path, node_tag, node in _walk(tree):
                    if node_tag == "ColumnRef":
                        fields = pgast.array(node["fields"])
                        if all(isinstance(item, dict) and "String" in item for item in fields):
                            name = _names(fields)
                            if name.rsplit(".", 1)[-1].startswith("pro"):
                                field_reads.add(name)
                    elif node_tag == "UpdateStmt":
                        relation = pgast.record(node["relation"])
                        if relation["relname"] == "pg_proc":
                            direct_updates += 1
                            unmodeled.append({"path": path, "reason": "direct_pg_proc_update_not_authorized", "native_ast": node})
            except (ValueError, ParseError) as error:
                unmodeled.append({"path": path, "query": body.get("query"), "reason": str(error)})
        elif tag == "PLpgSQL_stmt_dynexecute":
            query = pgast.record(pgast.record(body["query"])["PLpgSQL_expr"])
            _text, tree = _expr_query(query)
            for context in _contexts(path, defaults, loops):
                symbolic = _evaluate(tree, {**context, **aliases})
                try:
                    preview, placeholder = _format_preview(symbolic)
                    result = _dynamic_summary(pgast.parse_statement(preview.encode())) if preview is not None else None
                    variables = _getter_variables(symbolic)
                    written = [item for item in row_sources if pgast.record(item)["variable"] in variables
                               and pgast.record(item)["context"] == context]
                    dynamic.append({"path": path, "context": context, "query": query["query"], "symbolic": symbolic,
                        "ddl": result, "preview_not_executable": True, "symbolic_body_placeholder": placeholder,
                        "definition_predecessor_bindings": written,
                        "kind": "pg_get_functiondef_rewrite" if preview is None else "finite_native_statement"})
                except (ValueError, ParseError) as error:
                    unmodeled.append({"path": path, "reason": str(error), "symbolic": symbolic})
    counts: Counter[str] = Counter(order.text_value(pgast.record(row["ddl"])["statement_tag"])
        for row in (pgast.record(item) for item in dynamic) if row["ddl"] is not None)
    rewrites = sum(pgast.record(item)["kind"] == "pg_get_functiondef_rewrite" for item in dynamic)
    if label == "compose":
        classification = "derive_function_from_definition"
    elif label == "attach":
        classification = "replace_trigger_attachments"
    elif counts["CreateTrigStmt"]:
        classification = "create_always_triggers"
    elif counts["CreateFunctionStmt"]:
        classification = "derive_functions_from_prosrc"
    elif rewrites:
        classification = "replace_existing_prosrc"
    else:
        classification = "assertion_only_syntax"
    textual = sorted(set(_REFERENCE.findall(source.decode())))
    sha_literals = sorted({order.text_value(pgast.record(node["sval"])["sval"])
        for item in queries for _path, tag, node in _walk(pgast.record(item)["native_ast"])
        if tag == "A_Const" and "sval" in node and _SHA.fullmatch(order.text_value(pgast.record(node["sval"])["sval"]))})
    pending_fragments: list[JsonValue] = [{**pgast.record(site),
        "reason": "ordered control-flow assignment or authorized predecessor value still symbolic"}
        for site in replacements if not isinstance(pgast.record(site)["old"], str) or not isinstance(pgast.record(site)["new"], str)]
    return {"classification": classification, "label": label, "source_text": source.decode(),
        "native_sql_ast": sql_tree, "native_plpgsql_ast": pl, "declaration_values": defaults,
        "finite_loops": [{"path": loop.path, "bindings": [binding for binding in loop.bindings]} for loop in loops],
        "queries": queries, "dynamic_operations": dynamic, "dynamic_statement_counts": {name: count for name, count in sorted(counts.items())},
        "pg_get_functiondef_rewrites": rewrites, "replacement_sites": replacements,
        "pending_fragment_sites": pending_fragments, "source_object_lookups": dependencies,
        "textual_object_references_not_bound": [name for name in textual], "source_sha256_literals": [value for value in sha_literals],
        "pg_proc_field_reads": [name for name in sorted(field_reads)], "direct_pg_proc_updates": direct_updates,
        "procedure_row_bindings": row_sources,
        "existing_definition_targets": [name for name in sorted({order.text_value(pgast.record(item)["regprocedure"])
            for operation in dynamic for item in pgast.array(pgast.record(operation)["definition_predecessor_bindings"])
            if isinstance(pgast.record(item)["regprocedure"], str)})],
        "lease_or_request_surface_mentions": [name for name in textual if any(term in name for term in ("claim", "lease", "execute_request", "lookup_request", "issue_request"))],
        "arc_surface_mentions": [name for name in textual if "agent_run_correlation" in name], "arc_dependency_closure_verified": False,
        "expected_contract": _expected_contract(classification), "unmodeled": unmodeled,
        "runtime_handler_status": "not_implemented", "runtime_validation_status": "not_run", "execution_authorized": False,
        "blockers": ["capture and authorize exact predecessor identities/body hashes before execution",
            "select IF/CASE branches using source-pinned predecessor state; never infer from after",
            "compile ordered assignment and pg_get_functiondef replacement recipes into exact expected rows",
            "prove dependency closure including quoted replacement bodies and verifier PERFORM calls",
            "deny touching initial protected F0/lease/ARC or trigger surfaces without explicit authorization",
            "real PG correct-source/wrong-DDL and mutation tests for each controlled runtime handler still required"]}


def _expected_contract(classification: str) -> dict[str, JsonValue]:
    """参数为源码实际分类；返回不依赖 after 的强制期望边界；无预期异常，不授予修改保护面的权限。"""
    inplace = classification == "replace_existing_prosrc"
    return {"expected_origin": "authorized before image + exact original source control flow and literals, never after",
        "required_pg_proc_fields": [field for field in _PROC_FIELDS],
        "in_place_allowed_fields": ["prosrc"] if inplace else [],
        "in_place_all_other_pg_proc_fields": "exact equality with authorized before row",
        "in_place_owner_acl_config_name_abi": "restore/preserve exact before values; source omission is not permission to change",
        "new_function_phase_owner_acl": "derive from this DO only; a042/compose do not restore F owner/private ACL inside the DO; do not borrow later ALTER/REVOKE",
        "trigger_phase": "expand every finite loop; exact CREATE/DROP/ENABLE ALWAYS set and dependencies, not catalog no-op",
        "other_catalogs": "unchanged except exact declared and independently verified object/dependency delta",
        "protected_membership": "must compare exact live class/OID with original root protected catalog; names are not proof",
        "protected_write_policy": "deny without separate explicit protected-surface authorization",
        "unrecognized_branch_or_attribute": "reject and rollback entire root transaction"}


def apply_expected_replacements(before: str, predecessor_sha256: str, successor_sha256: str,
                                replacements: tuple[tuple[str, str], ...]) -> str:
    """参数为合法前驱原正文、前后独立摘要及有序原片段替换；返回纯计算期望正文；摘要/前驱漂移抛 ValueError，不访问 after 或数据库。"""
    if sha256(before.encode()).hexdigest() != predecessor_sha256:
        raise ValueError("Q60_SURGERY_PREDECESSOR_BODY_DRIFT")
    expected = before
    for old, new in replacements:
        # PG replace 的空旧串不插入字符，与 Python str.replace('', value) 的行为不同。
        if old:
            expected = expected.replace(old, new)
    if sha256(expected.encode()).hexdigest() != successor_sha256:
        raise ValueError("Q60_SURGERY_EXPECTED_BODY_HASH_MISMATCH")
    return expected


def build_inventory(root: Path) -> dict[str, JsonValue]:
    """参数为工作树根；返回固定45项及22+3个DO的完整源码模型；源/selector/hash漂移立即抛异常，不执行SQL。"""
    raw = (root / _BASE).read_bytes()
    if sha256(raw).hexdigest() != _BASE_SHA:
        raise ValueError("Q60_SURGERY_BASE_DRIFT")
    base = pgast.record(json.loads(raw, object_pairs_hook=order._unique))
    assets = {order.text_value(row["path"]): row for row in order.rows(base, "assets")}
    sources: dict[str, bytes] = {}
    entries: list[JsonValue] = []
    excluded: list[JsonValue] = []
    for ordinal, step in enumerate(order.rows(base, "steps"), 1):
        issues = pgast.array(step["unresolved"])
        if "unparsed" not in issues:
            continue
        path = order.text_value(step["source"])
        asset = assets[path]
        if path not in sources:
            source = read_source(root, root.parent, path)
            if len(source) != asset["bytes"] or sha256(source).hexdigest() != asset["sha256"]:
                raise ValueError("Q60_SURGERY_SOURCE_DRIFT:" + path)
            sources[path] = source
        selector = pgast.array(step["selector"])
        if len(selector) != 2:
            raise ValueError("Q60_SURGERY_SELECTOR_INVALID")
        start, end = selector
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(sources[path]):
            raise ValueError("Q60_SURGERY_SELECTOR_INVALID")
        selected = sources[path][start:end]
        if sha256(selected).hexdigest() != step["sha256"]:
            raise ValueError("Q60_SURGERY_SELECTOR_DRIFT:" + order.text_value(step["id"]))
        tree = pgast.parse_statement(selected)
        label = re.search(rb"\bDO\s+\$([a-z_]+)\$", selected, re.I)
        reference: dict[str, JsonValue] = {"id": step["id"], "ordinal": ordinal, "source": path,
            "selector": step["selector"], "statement_sha256": step["sha256"], "source_bytes": asset["bytes"], "source_sha256": asset["sha256"]}
        if "DoStmt" in tree and label is not None and label[1].decode() in _LABELS:
            entries.append({**reference, **model_source(selected, label[1].decode())})
        else:
            excluded.append({**reference, "statement_tag": next(iter(tree)), "label": label[1].decode() if label else None,
                             "status": "outside_current_side_slice_still_unresolved"})
    classes = Counter(order.text_value(pgast.record(row)["classification"]) for row in entries)
    labels = Counter(order.text_value(pgast.record(row)["label"]) for row in entries)
    operations: Counter[str] = Counter()
    for item in entries:
        for name, count in pgast.record(pgast.record(item)["dynamic_statement_counts"]).items():
            assert type(count) is int
            operations[name] += count
    return {"format": "DAYU_Q60_UNPARSED_SURGERY_AUDIT_V1", "base": {"path": _BASE, "sha256": _BASE_SHA},
        "sql_executed": False, "database_access": False, "execution_authorized": False, "runtime_handlers_implemented": 0,
        "counts": {"fixed_unparsed": len(entries) + len(excluded), "modeled_do": len(entries), "outside_slice": len(excluded),
            "labels": {name: count for name, count in sorted(labels.items())},
            "classifications": {name: count for name, count in sorted(classes.items())},
            "finite_dynamic_statement_counts": {name: count for name, count in sorted(operations.items())},
            "unmodeled_records": sum(len(pgast.array(pgast.record(row)["unmodeled"])) for row in entries),
            "mutating_blocks_pending_runtime": sum(pgast.record(row)["classification"] != "assertion_only_syntax" for row in entries),
            "symbolic_fragment_records": sum(len(pgast.array(pgast.record(row)["pending_fragment_sites"])) for row in entries),
            "fully_compiled_expected_catalog_rows": 0},
        "source_pins": [{"path": path, "bytes": assets[path]["bytes"], "sha256": assets[path]["sha256"]} for path in sorted(sources)],
        "entries": entries, "outside_slice": excluded,
        "scope_note": "pure source inventory and symbolic expected recipes, not 25 runtime handlers; no arbitrary DO passthrough; unmodeled_records counts native parsing/finite expansion errors only, not unresolved expected-body compilation"}


def main() -> None:
    """参数来自CLI工作树根；只打印完整清单；身份/解析漂移抛异常，不能执行或写SQL/JSON产物。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    arguments = parser.parse_args()
    print(order.render_order(build_inventory(arguments.root)), end="")


if __name__ == "__main__":
    main()
