"""只读盘点固定 Q60 v1 函数原件与完整语法形态；不连接数据库，不证明运行期绑定。"""

import argparse
from collections import Counter
from collections.abc import Iterator
from hashlib import sha256
import json
from pathlib import Path
import re

from pglast.parser import ParseError, get_postgresql_version, parse_plpgsql_json, scan

from dayu.investment.domain.evidence import JsonValue
from utils import check_q60_install_order as order
from utils import q60_generated_selectors as generated
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source, sql_spans

_ROOT = Path(__file__).resolve().parents[1]
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_BYTES = 7_135_814
_BASE_SHA256 = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_STATUS = "runtime_binding_not_verified"
_EXAMPLE_LIMIT = 3
_PREVIEW_LENGTH = 240
_SQL_MODE = 0
_EXPRESSION_MODE = 2
_ASSIGNMENT_MODES = frozenset((3, 4, 5))
_POLYMORPHIC = frozenset(("anyelement", "anyarray", "anynonarray", "anyenum", "anyrange", "anymultirange",
                         "anycompatible", "anycompatiblearray", "anycompatiblenonarray", "anycompatiblerange",
                         "anycompatiblemultirange"))
_DML = frozenset(("InsertStmt", "UpdateStmt", "DeleteStmt", "MergeStmt"))
_DDL_DCL = frozenset(("GrantStmt", "GrantRoleStmt", "CommentStmt", "SecLabelStmt", "TruncateStmt",
                      "IndexStmt", "ViewStmt", "RenameStmt", "RuleStmt", "CompositeTypeStmt",
                      "DefineStmt", "RefreshMatViewStmt", "ReindexStmt"))
_READ_CONTROL = frozenset(("SelectStmt", "ReturnStmt"))
_COMMENTS = frozenset(("SQL_COMMENT", "C_COMMENT"))
_LEXICAL_FORMS = ("EXECUTE", "EXCEPTION", "LOOP", "FOREACH", "WHILE", "RAISE", "RETURN",
                  "RETURN QUERY", "RETURN NEXT", "RETURN QUERY EXECUTE", "FOR", "GET DIAGNOSTICS")
_FORMAT_SPEC = re.compile(r"%(?:[1-9][0-9]*\$)?-?(?:[0-9]+|\*(?:[1-9][0-9]*\$)?)?[sIL%]")


def _nodes(value: JsonValue, path: str = "") -> Iterator[tuple[str, str, dict[str, JsonValue]]]:
    """参数为原生 JSON 和结构路径；逐一返回所有 tagged 节点；非法节点形状抛 ValueError。"""
    if isinstance(value, dict):
        for name, child in value.items():
            nested = path + "/" + name
            if name and name[0].isupper():
                yield nested, name, pgast.record(child)
            elif name == "relation" and isinstance(child, dict) and "relname" in child:
                yield nested, "RangeVar", child
            yield from _nodes(child, nested)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _nodes(child, path + "/" + str(index))


def _counts(counter: Counter[str]) -> dict[str, JsonValue]:
    """参数为形态计数；返回稳定排序的 JSON 对象；无预期异常。"""
    return {name: count for name, count in sorted(counter.items())}


def _strings(value: JsonValue) -> list[str]:
    """参数为原生 String 节点列表；返回保留标识符大小写与分段的文本；错误形状抛 ValueError。"""
    return [order.text_value(pgast.record(pgast.record(item)["String"])["sval"]) for item in pgast.array(value)]


def _pin(raw: bytes) -> dict[str, JsonValue]:
    """参数为原字节；返回大小及 SHA256，不做换行规范化；无预期异常。"""
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _semantic(value: JsonValue) -> JsonValue:
    """参数为原生类型树；返回仅移除位置的结构用于频次归并，保留精确类型/typmod；无预期异常。"""
    if isinstance(value, dict):
        return {key: _semantic(child) for key, child in value.items() if key != "location"}
    if isinstance(value, list):
        return [_semantic(child) for child in value]
    return value


def _type(value: JsonValue) -> dict[str, JsonValue]:
    """参数为 TypeName；返回原名称、数组、typmod、SETOF及多态语法，不解析OID；错误形状抛 ValueError。"""
    if value is None:
        return {"declared": False, "polymorphic": False}
    native = pgast.record(value)
    names = _strings(native.get("names", []))
    return {"declared": True, "name_parts": list(names), "polymorphic": bool(names and
        (len(names) == 1 or names[:-1] == ["pg_catalog"]) and names[-1] in _POLYMORPHIC),
        "setof": native.get("setof", False), "pct_type": native.get("pct_type", False),
        "array_bounds": native.get("arrayBounds", []), "typmods": native.get("typmods", []), "native": native}


def _lexical(body: str) -> dict[str, JsonValue]:
    """参数为解码后的函数体；返回全体词法形态/调用候选，不扫描注释或字符串内容；词法失败抛原异常。"""
    tokens = [token for token in scan(body) if token.name not in _COMMENTS]
    words = [body[token.start:token.end + 1].upper() if token.name not in ("SCONST", "USCONST", "IDENT")
             else (body[token.start:token.end + 1].upper() if token.name == "IDENT" and
                   not body[token.start:token.end + 1].startswith('"') else "") for token in tokens]
    forms: Counter[str] = Counter()
    examples: dict[str, JsonValue] = {}
    for form in _LEXICAL_FORMS:
        parts = form.split()
        for index in range(len(words) - len(parts) + 1):
            if words[index:index + len(parts)] == parts:
                forms[form] += 1
                examples.setdefault(form, {"character_offset": tokens[index].start,
                    "preview": body[tokens[index].start:tokens[index].start + _PREVIEW_LENGTH]})
    format_calls = 0
    format_sources: list[JsonValue] = []
    for index, token in enumerate(tokens[:-1]):
        spelling = body[token.start:token.end + 1]
        if spelling.lower() in ("format", '"format"') and tokens[index + 1].name == "ASCII_40":
            format_calls += 1
            first = tokens[index + 2] if index + 2 < len(tokens) else None
            format_sources.append({"character_offset": token.start,
                "preview": body[token.start:token.start + _PREVIEW_LENGTH],
                "first_argument_literal_source": body[first.start:first.end + 1]
                    if first is not None and first.name == "SCONST" else None,
                "not_dynamic_execution_proof": True})
    return {"forms": {form: forms[form] for form in _LEXICAL_FORMS}, "examples": examples,
            "format_call_candidates": format_calls, "format_source_candidates": format_sources,
            "scope": "all_decoded_bodies_native_lexer_not_control_flow_or_dependency_proof"}


def _sql_features(tree: JsonValue) -> dict[str, JsonValue]:
    """参数为原生 SQL AST；返回所有节点/语句/语法调用与关系引用，不绑定重载/CTE/OID；错误形状抛 ValueError。"""
    nodes: Counter[str] = Counter()
    statements: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    relations: Counter[str] = Counter()
    formats: list[JsonValue] = []
    for path, tag, native in _nodes(tree):
        nodes[tag] += 1
        if tag.endswith("Stmt"):
            statements[tag] += 1
        if tag == "FuncCall":
            names = _strings(native["funcname"])
            arguments = pgast.array(native.get("args", []))
            call: dict[str, JsonValue] = {"name_parts": list(names), "argument_count": len(arguments),
                "named_arguments": [pgast.record(pgast.record(argument)["NamedArgExpr"])["name"]
                    for argument in arguments if isinstance(argument, dict) and "NamedArgExpr" in argument],
                "variadic": native.get("func_variadic", False), "star": native.get("agg_star", False)}
            calls[json.dumps(call, sort_keys=True)] += 1
            if names and names[-1] == "format":
                literal: JsonValue = None
                if arguments and isinstance(arguments[0], dict):
                    constant = pgast.record(arguments[0]).get("A_Const")
                    if isinstance(constant, dict) and isinstance(constant.get("sval"), dict):
                        literal = pgast.record(constant["sval"])["sval"]
                formats.append({"ast_path": path, "name_parts": list(names), "literal": literal,
                    "literal_specs": _FORMAT_SPEC.findall(literal) if isinstance(literal, str) else [],
                    "dynamic_template_not_resolved": True})
        elif tag == "RangeVar":
            names = [order.text_value(native[field]) for field in ("catalogname", "schemaname", "relname") if field in native]
            relations[json.dumps({"name_parts": list(names), "schema_qualified": "schemaname" in native}, sort_keys=True)] += 1
    ddl = {tag for tag in statements if tag.startswith(("Create", "Alter", "Drop")) or tag in _DDL_DCL}
    return {"nodes": _counts(nodes), "statement_nodes": _counts(statements),
        "dml_nodes": _counts(Counter({tag: statements[tag] for tag in statements if tag in _DML})),
        "ddl_dcl_nodes": _counts(Counter({tag: statements[tag] for tag in ddl})),
        "other_statement_nodes": _counts(Counter({tag: statements[tag] for tag in statements if tag not in ddl | _DML | _READ_CONTROL})),
        "locking_clauses": nodes["LockingClause"], "select_into_nodes": nodes["IntoClause"],
        "calls": [dict(pgast.record(json.loads(key)), occurrences=count) for key, count in sorted(calls.items())],
        "relations": [dict(pgast.record(json.loads(key)), occurrences=count) for key, count in sorted(relations.items())],
        "format_calls": formats, "read_only_proven": False, "binding_status": _STATUS}


def _fragment(query: str, mode: int, path: str) -> dict[str, JsonValue]:
    """参数为原生PL表达式文本、模式及路径；返回语法特征或明确缺口，不执行查询；未知模式不猜测绑定。"""
    result: dict[str, JsonValue] = {"ast_path": path, "parse_mode": mode, "query": query,
                                  "query_pin": _pin(query.encode()), "binding_status": _STATUS}
    try:
        if mode == _SQL_MODE:
            source = query
        elif mode == _EXPRESSION_MODE:
            source = "SELECT " + query
        elif mode in _ASSIGNMENT_MODES:
            assignments = [token for token in scan(query) if token.name in ("COLON_EQUALS", "ASCII_61")]
            if not assignments:
                raise ValueError("Q60_BODY_ASSIGNMENT_OPERATOR_MISSING")
            source = "SELECT " + query[assignments[0].end + 1:]
        else:
            raise ValueError("Q60_BODY_PARSE_MODE_UNSUPPORTED")
        result["sql"] = _sql_features(pgast.parse_statement(source.encode()))
        result["parse_status"] = "parsed"
        result["synthetic_select_wrapper"] = mode != _SQL_MODE
    except (ParseError, ValueError) as error:
        result.update(parse_status="unparsed", error=str(error), error_type=type(error).__name__)
    return result


def _body(source: bytes, native: dict[str, JsonValue], language: str) -> dict[str, JsonValue]:
    """参数为完整CREATE原件/原生声明/语言；返回体结构、每个嵌入SQL与词法全量计数；解析失败显式保留。"""
    literals: list[str] = []
    for option in pgast.array(native.get("options", [])):
        definition = pgast.record(pgast.record(option)["DefElem"])
        if definition["defname"] == "as":
            literals = _strings(pgast.record(pgast.record(definition["arg"])["List"])["items"])
    bodies = "\n".join(literals)
    result: dict[str, JsonValue] = {"decoded_body_literals": [{**_pin(part.encode()), "ordinal": index}
        for index, part in enumerate(literals, 1)], "lexical": _lexical(bodies),
        "native_plpgsql_status": "not_applicable", "native_plpgsql_nodes": {}, "native_plpgsql_examples": {},
        "sql_fragments": [], "binding_status": _STATUS, "read_only_proven": False}
    fragments: list[JsonValue] = []
    if language == "plpgsql":
        try:
            parsed: JsonValue = json.loads(parse_plpgsql_json(source.decode()))
            counts: Counter[str] = Counter()
            examples: dict[str, JsonValue] = {}
            for path, tag, child in _nodes(parsed):
                counts[tag] += 1
                example: dict[str, JsonValue] = {"ast_path": path, "lineno": child.get("lineno"),
                    "fields": [name for name in sorted(child)]}
                examples.setdefault(tag, example)
                if tag == "PLpgSQL_expr":
                    mode = child["parseMode"]
                    if type(mode) is not int:
                        raise ValueError("Q60_BODY_PARSE_MODE_REQUIRED")
                    fragments.append(_fragment(order.text_value(child["query"]), mode, path))
            result.update(native_plpgsql_status="parsed", native_plpgsql_nodes=_counts(counts),
                          native_plpgsql_examples=examples)
        except (ParseError, ValueError) as error:
            result.update(native_plpgsql_status="unparsed", native_plpgsql_error=str(error),
                native_plpgsql_error_type=type(error).__name__,
                coverage_gap="native_offline_parser_failed_no_type_or_field_binding_inferred")
    elif language == "sql":
        for index, literal in enumerate(literals, 1):
            for ordinal, span in enumerate(sql_spans(literal.encode()), 1):
                fragments.append(_fragment(literal.encode()[span.start:span.end].decode(), _SQL_MODE,
                                           f"/decoded_literal/{index}/statement/{ordinal}"))
        if "sql_body" in native:
            fragments.append({"ast_path": "/sql_body", "parse_status": "parsed", "parse_mode": _SQL_MODE,
                "synthetic_select_wrapper": False, "sql": _sql_features(native["sql_body"]),
                "binding_status": _STATUS})
    else:
        result["coverage_gap"] = "language_body_not_inspected"
    result["sql_fragments"] = fragments
    dml: Counter[str] = Counter()
    ddl: Counter[str] = Counter()
    for value in fragments:
        fragment = pgast.record(value)
        if fragment["parse_status"] == "parsed":
            features = pgast.record(fragment["sql"])
            _merge(dml, features["dml_nodes"])
            _merge(ddl, features["ddl_dcl_nodes"])
    result["observed_sql_effects"] = {"dml_nodes": _counts(dml), "ddl_dcl_nodes": _counts(ddl),
        "syntax_only_no_dml_or_ddl_observed": not dml and not ddl,
        "read_only_proven": False, "called_function_side_effects_verified": False}
    return result


def audit_statement(source: bytes) -> dict[str, JsonValue]:
    """参数为唯一固定函数DDL；返回声明及原生体语法盘点，不能以成功代表绑定；PG语法错误抛原异常。"""
    tree = pgast.parse_statement(source)
    if len(tree) != 1:
        raise ValueError("Q60_BODY_SINGLE_NATIVE_NODE_REQUIRED")
    tag = next(iter(tree))
    native = pgast.record(tree[tag])
    result: dict[str, JsonValue] = {"operation": tag, "binding_status": _STATUS, "source_pin": _pin(source)}
    if tag == "CreateFunctionStmt":
        options = [pgast.record(pgast.record(option)["DefElem"]) for option in pgast.array(native.get("options", []))]
        languages = [order.text_value(pgast.record(pgast.record(option["arg"])["String"])["sval"])
                     for option in options if option["defname"] == "language"]
        language = languages[0] if len(languages) == 1 else "not_explicit_or_ambiguous"
        parameters: list[JsonValue] = []
        for value in pgast.array(native.get("parameters", [])):
            parameter = pgast.record(pgast.record(value)["FunctionParameter"])
            parameters.append({"name": parameter.get("name"), "mode": parameter.get("mode"),
                "type": _type(parameter["argType"]), "default": parameter.get("defexpr")})
        names: list[JsonValue] = [name for name in _strings(native["funcname"])]
        result.update(name_parts=names, language=language,
            replace=native.get("replace", False), is_procedure=native.get("is_procedure", False),
            parameters=parameters, return_type=_type(native.get("returnType")),
            option_names=[option["defname"] for option in options],
            declaration_features=_sql_features({tag: {name: value for name, value in native.items() if name != "sql_body"}}),
            body=_body(source, native, language))
    else:
        result.update(native=tree, declaration_features=_sql_features(tree))
    return result


def _merge(target: Counter[str], value: JsonValue) -> None:
    """参数为目标计数及严格计数对象；原样累加全部键；错误计数类型抛 ValueError。"""
    for name, count in pgast.record(value).items():
        if type(count) is not int or count < 0:
            raise ValueError("Q60_BODY_COUNTER_INVALID")
        target[name] += count


def summarize(statements: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为全部原件盘点；返回完整形态次数/来源示例及离线缺口，不把部分成功扩成完整证明；错误结构抛 ValueError。"""
    operations: Counter[str] = Counter()
    languages: Counter[str] = Counter()
    forms: Counter[str] = Counter()
    lexical: Counter[str] = Counter()
    sql_nodes: Counter[str] = Counter()
    sql_statements: Counter[str] = Counter()
    pl_status: Counter[str] = Counter()
    effects: Counter[str] = Counter()
    fragments: Counter[str] = Counter()
    returns: Counter[str] = Counter()
    arguments: Counter[str] = Counter()
    modes: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    relations: Counter[str] = Counter()
    examples: dict[str, list[JsonValue]] = {}
    sql_examples: dict[str, list[JsonValue]] = {}
    gaps: list[JsonValue] = []
    format_sources: list[JsonValue] = []
    format_candidates = format_nodes = dynamic_functions = polymorphic = 0
    for statement in statements:
        operations[order.text_value(statement["operation"])] += 1
        if "body" not in statement:
            continue
        language = order.text_value(statement["language"])
        languages[language] += 1
        body = pgast.record(statement["body"])
        pl_status[order.text_value(body["native_plpgsql_status"])] += 1
        shape = pgast.record(statement["return_type"])
        returns[json.dumps(_semantic(shape), sort_keys=True)] += 1
        is_polymorphic = shape["polymorphic"] is True
        for parameter in pgast.array(statement["parameters"]):
            row = pgast.record(parameter)
            parameter_type = pgast.record(row["type"])
            arguments[json.dumps(_semantic(parameter_type), sort_keys=True)] += 1
            modes[str(row["mode"])] += 1
            is_polymorphic |= parameter_type["polymorphic"] is True
        polymorphic += is_polymorphic
        _merge(forms, body["native_plpgsql_nodes"])
        effect = pgast.record(body["observed_sql_effects"])
        effects["functions_with_observed_dml"] += bool(effect["dml_nodes"])
        effects["functions_with_observed_ddl_dcl"] += bool(effect["ddl_dcl_nodes"])
        effects["functions_without_observed_dml_ddl_not_proven_read_only"] += not effect["dml_nodes"] and not effect["ddl_dcl_nodes"]
        for name, value in pgast.record(body["native_plpgsql_examples"]).items():
            bucket = examples.setdefault(name, [])
            if len(bucket) < _EXAMPLE_LIMIT:
                bucket.append({"id": statement.get("id"), "source": statement.get("source"), "example": value})
        lex = pgast.record(body["lexical"])
        _merge(lexical, lex["forms"])
        candidate_count = lex["format_call_candidates"]
        assert type(candidate_count) is int
        format_candidates += candidate_count
        for value in pgast.array(lex["format_source_candidates"]):
            format_sources.append({"id": statement.get("id"), "source": statement.get("source"),
                                   "candidate": value})
        dynamic_functions += pgast.record(lex["forms"])["EXECUTE"] != 0
        if "coverage_gap" in body:
            gaps.append({"id": statement.get("id"), "reason": body["coverage_gap"],
                         "error": body.get("native_plpgsql_error")})
        feature_sets = [pgast.record(statement["declaration_features"])]
        for value in pgast.array(body["sql_fragments"]):
            fragment = pgast.record(value)
            status = order.text_value(fragment["parse_status"])
            fragments[status] += 1
            if status != "parsed":
                gaps.append({"id": statement.get("id"), "reason": "embedded_sql_unparsed",
                    "ast_path": fragment["ast_path"], "error": fragment.get("error")})
                continue
            features = pgast.record(fragment["sql"])
            _merge(sql_nodes, features["nodes"])
            for name in pgast.record(features["nodes"]):
                bucket = sql_examples.setdefault(name, [])
                if len(bucket) < _EXAMPLE_LIMIT:
                    bucket.append({"id": statement.get("id"), "source": statement.get("source"),
                        "ast_path": fragment["ast_path"], "query_preview": str(fragment.get("query", ""))[:_PREVIEW_LENGTH]})
            if fragment.get("synthetic_select_wrapper") is not True:
                _merge(sql_statements, features["statement_nodes"])
            feature_sets.append(features)
        for features in feature_sets:
            for value in pgast.array(features["calls"]):
                call = pgast.record(value)
                count = call["occurrences"]
                assert type(count) is int
                calls[json.dumps({key: item for key, item in call.items() if key != "occurrences"}, sort_keys=True)] += count
            for value in pgast.array(features["relations"]):
                relation = pgast.record(value)
                count = relation["occurrences"]
                assert type(count) is int
                relations[json.dumps({key: item for key, item in relation.items() if key != "occurrences"}, sort_keys=True)] += count
            format_nodes += len(pgast.array(features["format_calls"]))
    return {"operations": _counts(operations), "create_languages": _counts(languages),
        "native_plpgsql_status": _counts(pl_status), "native_plpgsql_nodes": _counts(forms),
        "native_plpgsql_examples": {name: values for name, values in examples.items()}, "all_body_lexical_forms": _counts(lexical),
        "lexical_execute_functions": dynamic_functions, "format_call_candidates": format_candidates,
        "parsed_format_call_nodes": format_nodes, "sql_fragment_status": _counts(fragments),
        "format_source_candidates": format_sources, "function_sql_effects_syntax_only": _counts(effects),
        "sql_nodes_including_expression_wrappers": _counts(sql_nodes),
        "sql_node_examples": {name: values for name, values in sql_examples.items()},
        "sql_statement_nodes_excluding_expression_wrappers": _counts(sql_statements),
        "polymorphic_create_functions": polymorphic, "parameter_modes": _counts(modes),
        "return_types": [{"type": pgast.record(json.loads(key)), "functions": count} for key, count in sorted(returns.items())],
        "parameter_types": [{"type": pgast.record(json.loads(key)), "parameters": count} for key, count in sorted(arguments.items())],
        "function_calls": [dict(pgast.record(json.loads(key)), occurrences=count) for key, count in sorted(calls.items())],
        "relation_references": [dict(pgast.record(json.loads(key)), occurrences=count) for key, count in sorted(relations.items())],
        "coverage_gaps": gaps, "binding_status": _STATUS, "read_only_proven": False}


def build_inventory(root: Path, *, generated_manifest: Path | None = None) -> dict[str, JsonValue]:
    """参数为工作树及显式可选生成清单路径；返回原件和已重放派生SQL正文盘点；路径越界/任一pin漂移抛ValueError/OSError。

    未显式提供时不读取任何生成清单。显式路径只能位于root内；生成loader独立验证固定源、规格、生成器和三动作字节，
    JSON规格selector不作为SQL输入。成功仍不证明运行期绑定或授权安装。
    """
    raw = (root / _BASE).read_bytes()
    if len(raw) != _BASE_BYTES or sha256(raw).hexdigest() != _BASE_SHA256:
        raise ValueError("Q60_BODY_BASE_DRIFT")
    base = pgast.record(json.loads(raw, object_pairs_hook=order._unique))
    generated_units: dict[str, tuple[bytes, ...]] = {}
    generated_rows: dict[str, dict[str, JsonValue]] = {}
    generated_input: JsonValue = None
    generated_path: Path | None = None
    generated_raw: bytes | None = None
    if generated_manifest is not None:
        generated_path = (root / generated_manifest).resolve()
        if not generated_path.is_relative_to(root.resolve()):
            raise ValueError("Q60_BODY_GENERATED_MANIFEST_PATH_ESCAPE")
        generated_raw = generated_path.read_bytes()
        document = pgast.record(json.loads(generated_raw, object_pairs_hook=order._unique))
        generated_units = generated.load_generated_units(root, document)
        generated_rows = {order.text_value(unit["id"]): unit for unit in order.rows(document, "units")}
        generated_input = {"path": str(generated_path.relative_to(root.resolve())), **_pin(generated_raw),
            "unit_count": len(generated_units), "action_count": sum(len(actions) for actions in generated_units.values()),
            "selection": "explicit_path_with_fixed_source_generator_bundle_action_replay", "binding_status": _STATUS}
    assets = {order.text_value(row["path"]): row for row in order.rows(base, "assets")}
    sources: dict[str, bytes] = {}
    statements: list[dict[str, JsonValue]] = []
    missing: list[JsonValue] = []
    function_steps = covered_steps = generated_steps = 0
    for ordinal, step in enumerate(order.rows(base, "steps"), 1):
        if step["object_type"] != "function":
            continue
        function_steps += 1
        path = order.text_value(step["source"])
        asset = assets[path]
        if path not in sources:
            source = read_source(root, root.parent, path)
            if _pin(source) != {"bytes": asset["bytes"], "sha256": asset["sha256"]}:
                raise ValueError("Q60_BODY_SOURCE_DRIFT:" + path)
            sources[path] = source
        if "selector" not in step:
            identity = order.text_value(step["id"])
            if identity in generated_units:
                unit = generated_rows[identity]
                actions = order.rows(unit, "actions")
                for action, selected in zip(actions, generated_units[identity], strict=True):
                    statements.append({"id": identity + "#action:" + str(action["ordinal"]),
                        "parent_step_id": identity, "ordinal": ordinal, "source": path,
                        "source_kind": "derived_sql_bundle_not_source_json", "static_status": step["status"],
                        "source_asset_pin": _pin(sources[path]), "specification": unit["specification"],
                        "generated_bundle_pin": pgast.record(unit["generation"])["bundle_pin"],
                        "generated_action": action, "statement_sha256": sha256(selected).hexdigest(),
                        **audit_statement(selected)})
                covered_steps += 1
                generated_steps += 1
                continue
            missing.append({"id": step["id"], "source": path, "source_asset_pin": _pin(sources[path]),
                "sha256": step["sha256"], "generated_body_digest_recomputed": False,
                "reason": "no_fixed_source_selector_generated_body_not_scanned", "binding_status": _STATUS})
            continue
        selector = pgast.array(step["selector"])
        if len(selector) != 2 or any(type(value) is not int for value in selector):
            raise ValueError("Q60_BODY_SELECTOR_INVALID")
        start, end = selector
        assert type(start) is int and type(end) is int
        if not 0 <= start < end <= len(sources[path]):
            raise ValueError("Q60_BODY_SELECTOR_INVALID")
        selected = sources[path][start:end]
        if sha256(selected).hexdigest() != step["sha256"]:
            raise ValueError("Q60_BODY_SELECTOR_DRIFT:" + order.text_value(step["id"]))
        statements.append({"id": step["id"], "ordinal": ordinal, "source": path, "static_status": step["status"],
            "selector": list(selector), "selector_bytes": len(selected), "statement_sha256": step["sha256"],
            "source_asset_pin": _pin(sources[path]), **audit_statement(selected)})
        covered_steps += 1
    if generated_steps != len(generated_units):
        raise ValueError("Q60_BODY_GENERATED_UNIT_SET_MISMATCH")
    if generated_path is not None and generated_path.read_bytes() != generated_raw:
        raise ValueError("Q60_BODY_GENERATED_MANIFEST_CHANGED_DURING_SCAN")
    if (root / _BASE).read_bytes() != raw or any(read_source(root, root.parent, path) != source for path, source in sources.items()):
        raise ValueError("Q60_BODY_SOURCE_CHANGED_DURING_SCAN")
    return {"format": "DAYU_Q60_FUNCTION_BODY_INVENTORY_V1", "base": {"path": _BASE, **_pin(raw)},
        "database_access": False, "sql_executed": False, "binding_status": _STATUS, "installable": False,
        "parser_postgresql_version": list(get_postgresql_version()),
        "function_steps": function_steps, "selected_function_steps": covered_steps,
        "selected_statements": len(statements), "generated_input": generated_input,
        "missing_source_selectors": missing, "summary": summarize(statements),
        "source_pins": [{"path": path, **_pin(source)} for path, source in sorted(sources.items())],
        "statements": list(statements),
        "limits": ["offline PL parser cannot resolve database composite/%ROWTYPE field bindings; failures remain gaps",
            "lexical keyword counts cover all decoded bodies but are not PL AST statement or execution counts",
            "SQL AST calls/relations are syntactic names, not overload/CTE/record/dynamic dispatch resolution",
            "SELECT/no DML syntax does not prove read-only: called functions can write",
            "dynamic SQL strings are recorded but never executed, expanded or treated as bound dependencies"]}


def main(argv: list[str] | None = None) -> int:
    """参数为可选CLI实参；标准输出完整JSON或摘要并返回零；校验/解析失败传播异常，不连接数据库。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--generated-manifest", type=Path,
        help="显式提供root内生成规格清单；先重放核验，再将派生SQL及正文送入原生扫描，默认不读取")
    arguments = parser.parse_args(argv)
    result = build_inventory(arguments.root, generated_manifest=arguments.generated_manifest)
    if arguments.summary:
        result = {key: value for key, value in result.items() if key != "statements"}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
