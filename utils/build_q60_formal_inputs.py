"""只读抽取 Q60 正式输入候选：验证来源和精确选择器，不导入夹具、不执行 SQL。"""

import argparse
import ast
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue

_ROOT = Path(__file__).resolve().parents[1]
_PLAN = "docs/plans/q60-formal-20261125/closure-install-plan.md"
_MANIFEST = "docs/plans/q60-formal-20261125/formal-input-manifest.json"
_PREFIX = "tests.integration.investment."
_ROOTS = (
    (_PREFIX + "m3_trusted_human_session_fixture", "m3_fixture"),
    (_PREFIX + "test_b0_shadow_execution_v6_boundary", "_shadow_v6_database"),
    (_PREFIX + "test_b0_brief_precedence_publication", "test_native_precedence_publication_and_application_ack"),
    (_PREFIX + "admission_pre_e_native", "_definition"),
    (_PREFIX + "buy_fill_key_native", "install_buy_fill_key_native"),
)
_BASELINE = "dayu/investment/storage/migrations/_f0_baseline_relations.py"
_P1_NAME = "p1.sql"
_P1_ARCHIVE = "full88-native-original-schema-bootstrap-v2-parent-source-20261025"
_P1 = f"../{_P1_ARCHIVE}/{_P1_NAME}"
_NATIVE = "../c9-real-reservation-worktree-20261025/dayu/investment/storage/sql/c9_revocation/original395-native-order.sql"
_PLAN_ROW = re.compile(r"^\| (?:\d+ \| )?`([^`]+)` \| (\d+) \| `([0-9a-f]{64})` \|$", re.MULTILINE)
_P1_MARKER = re.compile(rb"(?m)^-- P1:(\d+) ([^\n]+)\n")
_DOLLAR = re.compile(rb"\$(?:[a-zA-Z_][a-zA-Z_0-9]*)?\$")
_NAME = rb'(?:(?:"dayu_platform"|dayu_platform)\s*\.\s*)?"?([a-z_][a-z_0-9]*)"?'
_PARENT_CHANGE = re.compile(
    rb"\b(?:GRANT|REVOKE)\b[^;]*?\bON\s+(?!(?:FUNCTION|PROCEDURE|ROUTINE|SCHEMA|TYPE|DATABASE|ALL)\b)"
    rb"(?:TABLE\s+)?([^;]*?)\b(?:TO|FROM)\b"
    + rb"|\b(?:CREATE|ALTER|DROP)\s+POLICY\b[^;]*?\bON\s+(" + _NAME + rb")",
    re.IGNORECASE,
)
_GAPS = (
    "G01: full execution order, overload/trigger/dynamic dispatch closure and live catalog not proven",
    "G02: every old-parent GRANT/REVOKE/POLICY span must be stripped; read replacement belongs to parent_read worker",
    "G03: original O44 CREATE-to-REPLACE test transformation needs separately approved successor identity",
    "G04: O15 write-block SHA remains independently frozen; owner-approved successor belongs to other worker",
    "G05: 13 row encoders require production port and live ordered-column/type/nullability checks",
    "G06: full34/cost/recipe/view fragments require final object/signature/owner/ACL catalog coverage",
    "G07: btree_gist version/object admission and release packaging of adjacent archives not implemented",
    "G08: mixed fixture seed/DDL and temporary bridges must be separated; no test import in installer",
    "G09: installer root transaction, rollback/replay receipts and genuine I extension admission owned by controller",
)
_MATRIX = "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
_F2 = "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json"
_PRIMITIVES = {
    "uuid": "dayu_platform.knowledge_text_json_v1({field}::pg_catalog.text)",
    "text": "dayu_platform.knowledge_text_json_v1({field})",
    "bigint": "dayu_platform.knowledge_int8_json_v1({field})",
    "integer": "dayu_platform.knowledge_int4_json_v1({field})",
    "numeric(38,0)": "dayu_platform.knowledge_numeric_json_v1({field})",
    "timestamptz": "dayu_platform.knowledge_timestamp_json_v1({field})",
    "bytea": "dayu_platform.knowledge_bytea_json_v1({field})",
    "date": "dayu_platform.c9_native_date_json_v1({field})",
    "boolean": "COALESCE(pg_catalog.to_json({field})::pg_catalog.text,'null')",
    **{f"char({width})": "dayu_platform.knowledge_bpchar_json_v1({field})" for width in (3, 64)},
    **{f"varchar({width})": "dayu_platform.knowledge_text_json_v1({field}::pg_catalog.text)"
       for width in (2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96)},
}
_NATIVE_RELATIONS = frozenset((
    "quant_policy_snapshots", "shadow_portfolios", "baseline_allocation_lines", "trade_proposals",
    "trade_proposal_lines", "risk_verdicts", "treatment_lines", "shadow_cash_accounts",
    "shadow_position_lots", "shadow_reservations", "shadow_projection_receipts",
))


@dataclass(frozen=True, slots=True)
class SourcePin:
    """独立清单中的来源身份；摘要只表示字节封存，不表示 owner 签发。"""

    path: str
    size: int
    digest: str


@dataclass(frozen=True, slots=True)
class Span:
    """UTF-8 原件的半开字节区间；不规范化换行或 SQL。"""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class NativeField:
    """冻结矩阵中的有序原生列；实际 PG 目录仍须由安装器严格核验。"""

    name: str
    sql_type: str
    nullable: bool


def read_source(root: Path, archive_root: Path, name: str) -> bytes:
    """参数为工作树、归档根与相对路径；返回原字节；越界或读取失败抛 ValueError/OSError。"""
    archived = name.startswith("../")
    if archived:
        base, relative = archive_root.resolve(), name[3:]
    else:
        base, relative = root.resolve(), name
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or ".." in parts:
        raise ValueError("Q60_SOURCE_PATH_ESCAPE")
    allowed = (base / parts[0]).resolve() if archived else base
    path = (base / relative).resolve()
    if not path.is_relative_to(allowed):
        raise ValueError("Q60_SOURCE_PATH_ESCAPE")
    return path.read_bytes()


def _identity(raw: bytes) -> dict[str, JsonValue]:
    """参数为原字节；返回精确大小与摘要；无预期异常。"""
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _span_row(raw: bytes, span: Span) -> dict[str, JsonValue]:
    """参数为原字节与区间；返回摘要、字节偏移和一基行号；越界抛 ValueError。"""
    if not 0 <= span.start < span.end <= len(raw):
        raise ValueError("Q60_SELECTOR_RANGE_INVALID")
    return {**_identity(raw[span.start:span.end]), "start": span.start, "end": span.end,
            "first_line": raw.count(b"\n", 0, span.start) + 1,
            "last_line": raw.count(b"\n", 0, span.end - 1) + 1}


def between(raw: bytes, first: bytes, end: bytes) -> Span:
    """参数为原字节和唯一首尾锚；返回含首不含尾的区间；缺失或重复边界抛 ValueError。"""
    if raw.count(first) != 1:
        raise ValueError("Q60_SELECTOR_START_NOT_UNIQUE")
    start = raw.index(first)
    after = raw.find(end, start + len(first))
    if after < 0:
        raise ValueError("Q60_SELECTOR_END_MISSING")
    return Span(start, after)


def sql_spans(raw: bytes) -> tuple[Span, ...]:
    """参数为 PostgreSQL 原字节；返回顶层分号区间；未闭合字符串、注释或美元体抛 ValueError。

    仅词法分割，不是 PG 语法验证；保留注释，支持嵌套块注释与 E 字符串。
    """
    position = start = 0
    result: list[Span] = []
    while position < len(raw):
        if raw.startswith(b"--", position):
            newline = raw.find(b"\n", position)
            position = len(raw) if newline < 0 else newline + 1
        elif raw.startswith(b"/*", position):
            depth = 1
            position += 2
            while position < len(raw) and depth:
                if raw.startswith(b"/*", position):
                    depth += 1
                    position += 2
                elif raw.startswith(b"*/", position):
                    depth -= 1
                    position += 2
                else:
                    position += 1
            if depth:
                raise ValueError("Q60_SQL_UNCLOSED_COMMENT")
        elif raw[position:position + 1] in (b"'", b'"'):
            quote = raw[position:position + 1]
            escaped = quote == b"'" and position > 0 and raw[position - 1:position].lower() == b"e"
            position += 1
            while position < len(raw):
                if escaped and raw[position:position + 1] == b"\\":
                    position += 2
                elif raw[position:position + 1] == quote:
                    position += 1
                    if raw[position:position + 1] != quote:
                        break
                    position += 1
                else:
                    position += 1
            else:
                raise ValueError("Q60_SQL_UNCLOSED_QUOTE")
        elif matched := _DOLLAR.match(raw, position):
            after = raw.find(matched[0], matched.end())
            if after < 0:
                raise ValueError("Q60_SQL_UNCLOSED_BODY")
            position = after + len(matched[0])
        elif raw[position:position + 1] == b";":
            position += 1
            result.append(Span(start, position))
            start = position
        else:
            position += 1
    if raw[start:].strip():
        result.append(Span(start, len(raw)))
    return tuple(result)


def _python_span(raw: bytes, node: ast.stmt) -> Span:
    """参数为 Python 原字节与 AST 语句；返回含中文时仍精确的区间；缺终点抛 ValueError。"""
    if node.end_lineno is None or node.end_col_offset is None:
        raise ValueError("Q60_PYTHON_NODE_END_REQUIRED")
    lines = raw.splitlines(keepends=True)
    return Span(sum(map(len, lines[:node.lineno - 1])) + node.col_offset,
                sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset)


def _bindings(tree: ast.Module, module: str) -> dict[str, str]:
    """参数为模块 AST 与模块名；返回不执行 import 的符号绑定；无预期异常。"""
    result: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                result[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                result[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = f"{module}.{node.name}"
    return result


def _resolve(node: ast.expr, bindings: dict[str, str]) -> str | None:
    """参数为名称/属性表达式与绑定；返回静态引用或空；无预期异常，不求值动态表达式。"""
    if isinstance(node, ast.Name):
        return bindings.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _resolve(node.value, bindings)
        return f"{base}.{node.attr}" if base else None
    return None


def _canonical_symbol(root: Path, symbol: str, sources: dict[str, bytes]) -> str | None:
    """参数为静态引用和来源缓存；返回跨多层模块别名的函数名；未解析/成环返回空，缺源抛 OSError。"""
    seen: set[str] = set()
    while symbol.startswith(_PREFIX) and symbol not in seen:
        seen.add(symbol)
        parts = symbol.split(".")
        for width in range(len(parts) - 1, 0, -1):
            module = ".".join(parts[:width])
            path = module.replace(".", "/") + ".py"
            if not (root / path).is_file():
                continue
            raw = sources.setdefault(path, (root / path).read_bytes())
            bindings = _bindings(ast.parse(raw), module)
            tail = parts[width:]
            target = bindings.get(tail[0])
            if not target:
                return None
            replacement = ".".join((target, *tail[1:]))
            if replacement == symbol:
                return symbol if len(tail) == 1 else None
            symbol = replacement
            break
        else:
            return None
    return None


def fixture_graph(root: Path) -> tuple[dict[str, bytes], list[JsonValue]]:
    """参数为工作树；返回原生夹具静态函数图及读过的模块；缺源抛 OSError/SyntaxError。

    仅解析 Python，连函数引用也追踪，以覆盖 partial/monkeypatch 和 seed 中 DDL；动态调用不冒称已解析。
    """
    pending = deque(f"{module}.{symbol}" for module, symbol in _ROOTS)
    seen: set[str] = set()
    sources: dict[str, bytes] = {}
    rows: list[JsonValue] = []
    while pending:
        candidate = pending.popleft()
        symbol = _canonical_symbol(root, candidate, sources)
        if symbol is None:
            continue
        if symbol in seen or not symbol.startswith(_PREFIX):
            continue
        seen.add(symbol)
        module, _, name = symbol.rpartition(".")
        path = module.replace(".", "/") + ".py"
        if not (root / path).is_file():
            continue
        raw = sources.setdefault(path, (root / path).read_bytes())
        tree = ast.parse(raw)
        bindings = _bindings(tree, module)
        selected = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
        if not selected:
            continue
        node = selected[0]
        references: set[str] = set()
        for reference in ast.walk(node):
            if isinstance(reference, (ast.Name, ast.Attribute)):
                resolved = _resolve(reference, bindings)
                if resolved and resolved.startswith(_PREFIX):
                    references.add(resolved)
        pending.extend(sorted(references))
        row: dict[str, JsonValue] = {"symbol": symbol, "path": path, "selector": _span_row(raw, _python_span(raw, node)),
                                     "references": [value for value in sorted(references)], "executable": False}
        rows.append(row)
    return sources, sorted(rows, key=_symbol_key)


def _symbol_key(row: JsonValue) -> str:
    """参数为图节点；返回排序键；节点格式不合法抛 ValueError。"""
    if not isinstance(row, dict) or not isinstance(row.get("symbol"), str):
        raise ValueError("Q60_GRAPH_ROW_INVALID")
    return str(row["symbol"])


def _baseline_tables(raw: bytes) -> frozenset[str]:
    """参数为原基线模块；返回原八 revision 表集合及真 Q01；缺声明抛 ValueError。"""
    tree = ast.parse(raw)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "_TABLES_BY_REVISION" for target in node.targets):
            names = {value.value for value in ast.walk(node.value) if isinstance(value, ast.Constant) and isinstance(value.value, str)}
            return frozenset((*names, "agent_run_outcome_commits"))
    raise ValueError("Q60_BASELINE_TABLE_DECLARATION_REQUIRED")


def _classification(path: str) -> str:
    """参数为来源路径；返回保守输入类别；无预期异常，未知 SQL 也不授执行权。"""
    if Path(path).name in ("bootstrap.sql", "parent-delta.sql", "job-owner-access.sql") or "synthetic-brief-" in path:
        return "excluded_diagnostic_or_synthetic"
    if path.endswith(".py"):
        return "python_generator_or_fixture_reference"
    if path.endswith(".json"):
        return "generation_or_oracle_input_not_sql"
    if path.endswith(".md"):
        return "investigation_reference_not_sql"
    if path == _P1:
        return "p1_original_blocks_not_install_plan"
    return "sql_candidate_requires_projection_review"


def source_pins(root: Path, archive_root: Path) -> tuple[SourcePin, ...]:
    """参数为两个来源根；首次封存原计划及静态图的身份；原计划摘要漂移抛 ValueError/OSError。

    仅供发行侧建立候选输入，不在 CLI 校验路径自动刷新 pin，不将旧 F0/M3 快照冒称当前前驱契约。
    """
    plan = read_source(root, archive_root, _PLAN)
    required = _plan_pins(plan)
    modules, _ = fixture_graph(root)
    modules[_PLAN] = plan
    modules[_BASELINE] = read_source(root, archive_root, _BASELINE)
    for path, raw in modules.items():
        pin = SourcePin(path, len(raw), sha256(raw).hexdigest())
        if path in required and required[path] != pin:
            raise ValueError(f"Q60_PLAN_SOURCE_DRIFT:{path}")
        required[path] = pin
    return tuple(required[name] for name in sorted(required))


def _plan_pins(plan: bytes) -> dict[str, SourcePin]:
    """参数为原调查计划；返回非 F0/M3 历史快照的源 pin；重复身份冲突抛 ValueError。"""
    required: dict[str, SourcePin] = {}
    for name, size, digest in _PLAN_ROW.findall(plan.decode()):
        if name.startswith("dayu/") or Path(name).suffix not in (".sql", ".py", ".json"):
            continue
        pin = SourcePin(name, int(size), digest)
        if name in required and required[name] != pin:
            raise ValueError("Q60_PLAN_CONFLICTING_PINS")
        required[name] = pin
    if _P1 not in required or _NATIVE not in required:
        raise ValueError("Q60_PLAN_ORIGINALS_REQUIRED")
    return required


def _p1_rows(raw: bytes, parents: frozenset[str]) -> list[JsonValue]:
    """参数为 P1 和既有表；返回全部原块/剥离原因/摘要；缺号、表数或 FK 数漂移抛 ValueError。"""
    markers = tuple(_P1_MARKER.finditer(raw))
    rows: list[JsonValue] = []
    table_count = foreign_count = 0
    for index, marker in enumerate(markers):
        ordinal = int(marker[1])
        if ordinal != index + 1:
            raise ValueError("Q60_P1_ORDINAL_DRIFT")
        kind, subject = marker[2].decode().split(" ", 1)
        end = markers[index + 1].start() if index + 1 < len(markers) else len(raw)
        body = raw[marker.end():end]
        table_count += kind == "table"
        foreign_count += b" FOREIGN KEY (" in body
        old = any(subject == f"dayu_platform.{parent}" or subject.startswith((f"dayu_platform.{parent}.", f"dayu_platform.{parent}:")) for parent in parents)
        disposition = "exclude_existing_f0_object" if old else "retain_candidate"
        if kind in ("role", "extension"):
            disposition = "exclude_role_use_real_f0" if kind == "role" else "blocked_extension_admission"
        rows.append({"ordinal": ordinal, "kind": kind, "subject": subject, "disposition": disposition,
                     "selector": _span_row(raw, Span(marker.start(), end))})
    if table_count != 88 or foreign_count != 401:
        raise ValueError("Q60_P1_COUNTS_DRIFT")
    return rows


def _sql_inventory(raw: bytes, parents: frozenset[str]) -> list[JsonValue]:
    """参数为 SQL 原件及旧表集合；返回语句身份和旧表权限剥离区间；词法不闭合抛 ValueError。"""
    rows: list[JsonValue] = []
    for ordinal, span in enumerate(sql_spans(raw), 1):
        body = raw[span.start:span.end]
        stripped = re.sub(rb"/\*.*?\*/|--[^\n]*", b" ", body, flags=re.DOTALL).lstrip()
        kind_match = re.match(rb"([A-Za-z]+)(?:\s+([A-Za-z]+))?", stripped)
        kind = kind_match[0].decode().upper() if kind_match else "COMMENT"
        touched: set[str] = set()
        for matched in _PARENT_CHANGE.finditer(body):
            targets = matched.group(1) or matched.group(2)
            touched.update(found[1].decode() for found in re.finditer(_NAME, targets) if found[1].decode() in parents)
        row: dict[str, JsonValue] = {"ordinal": ordinal, "kind": kind, "selector": _span_row(raw, span),
                     "old_parent_acl_policy_targets": [name for name in sorted(touched)],
                     "disposition": "strip_old_parent_acl_policy_entire_statement" if touched else "unreviewed_candidate",
                     "contains_type_definition": bool(re.search(rb"\bCREATE\s+TYPE\b", body, re.IGNORECASE)),
                     "contains_fixture_bridge": b"_fixture_" in body,
                     "contains_replace": bool(re.search(rb"\bCREATE\s+OR\s+REPLACE\b", body, re.IGNORECASE))}
        rows.append(row)
    return rows


def _native_fields(entries: JsonValue, *, nullable_default: bool) -> tuple[NativeField, ...]:
    """参数为矩阵列与缺省可空规则；返回严格有序列；坏字段、类型、重复或空列表抛 ValueError。"""
    if not isinstance(entries, list) or not entries:
        raise ValueError("Q60_NATIVE_FIELDS_REQUIRED")
    result: list[NativeField] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Q60_NATIVE_FIELD_INVALID")
        name, kind = entry.get("name"), entry.get("sql_type")
        nullable = entry.get("nullable", False) if nullable_default else entry.get("nullable")
        if not isinstance(name, str) or re.fullmatch(r"[a-z][a-z0-9_]*", name) is None or not isinstance(kind, str) or kind not in _PRIMITIVES or type(nullable) is not bool:
            raise ValueError("Q60_NATIVE_FIELD_INVALID")
        result.append(NativeField(name, kind, nullable))
    if len({field.name for field in result}) != len(result):
        raise ValueError("Q60_NATIVE_FIELD_DUPLICATE")
    return tuple(result)


def native_definition(relation: str, fields: tuple[NativeField, ...], schema: str, function: str) -> bytes:
    """参数为核验列、关系/schema/函数名；返回原生成器同字节定义；非法标识或类型抛 ValueError/KeyError。"""
    if any(re.fullmatch(r"[a-z_][a-z_0-9]*", name) is None for name in (relation, schema, function)):
        raise ValueError("Q60_NATIVE_IDENTIFIER_INVALID")
    if not fields or len({field.name for field in fields}) != len(fields) or any(
        re.fullmatch(r"[a-z][a-z0-9_]*", field.name) is None or field.sql_type not in _PRIMITIVES
        or type(field.nullable) is not bool for field in fields
    ):
        raise ValueError("Q60_NATIVE_FIELD_INVALID")
    entries = ",\n    ".join(
        f'\'{{"name":"{field.name}","sql_type":"{field.sql_type}","value":\' || '
        f"{_PRIMITIVES[field.sql_type].format(field=f'(p_row).{field.name}')} || '}}'"
        for field in fields
    )
    name = f"dayu_shadow_execution.{function}"
    signature = f"{name}({schema}.{relation})"
    return f"""
CREATE FUNCTION {name}(p_row {schema}.{relation}) RETURNS pg_catalog.json
LANGUAGE sql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $pre_e$
SELECT ('[' || pg_catalog.array_to_string(ARRAY[
    {entries}
], ',') || ']')::pg_catalog.json
$pre_e$;
ALTER FUNCTION {signature} OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION {signature} FROM PUBLIC;
""".encode()


def _encoder_row(source: str, schema: str, relation: str, function: str, fields: tuple[NativeField, ...]) -> dict[str, JsonValue]:
    """参数为冻结生成输入；返回派生身份及实际目录核验要求；不支持类型抛 KeyError。"""
    raw = native_definition(relation, fields, schema, function)
    return {"source": source, "signature": f"dayu_shadow_execution.{function}({schema}.{relation})",
            **_identity(raw), "executable": False, "live_column_check_required": True,
            "ordered_fields": [{"name": field.name, "sql_type": field.sql_type, "nullable": field.nullable} for field in fields]}


def _encoders(sources: dict[str, bytes]) -> list[JsonValue]:
    """参数为核验源；返回十一 PRE_E 和两个 fill 原生编码器摘要；矩阵漂移抛 ValueError。"""
    matrix: JsonValue = json.loads(sources[_MATRIX], object_pairs_hook=_pairs_unique)
    f2: JsonValue = json.loads(sources[_F2], object_pairs_hook=_pairs_unique)
    if not isinstance(matrix, dict) or not isinstance(rows := matrix.get("ordered_full_native_rows"), dict) or rows.keys() != _NATIVE_RELATIONS:
        raise ValueError("Q60_PRE_E_RELATIONS_DRIFT")
    result: list[JsonValue] = []
    for relation, entries in sorted(rows.items()):
        fields = _native_fields(entries, nullable_default=False)
        result.append(_encoder_row(_MATRIX, "dayu_platform", relation, "_admission_pre_e_native_v5", fields))
    if not isinstance(f2, dict) or not isinstance(fill_rows := f2.get("source_rows"), dict):
        raise ValueError("Q60_FILL_MATRIX_REQUIRED")
    for key, schema, relation, count in (
        ("request_native_fields", "dayu_shadow_execution", "shadow_execution_requests", 23),
        ("order_before_native_fields", "dayu_platform", "shadow_orders", 64),
    ):
        fields = _native_fields(fill_rows.get(key), nullable_default=True)
        if len(fields) != count:
            raise ValueError("Q60_FILL_COLUMN_COUNT_DRIFT")
        result.append(_encoder_row(_F2, schema, relation, "_buy_fill_key_native_v1", fields))
    return result


def _fragments(sources: dict[str, bytes]) -> list[JsonValue]:
    """参数为核验后原件；返回已知纯截取片段；源缺失或锚漂移抛 KeyError/ValueError。"""
    specs = (
        ("original395-body", _NATIVE, b"CREATE FUNCTION ", b"\nCOMMIT;"),
        ("full34-threshold", "../full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027/install.sql",
         b"CREATE FUNCTION dayu_platform._rr_t_shadow_threshold_policy_body_v1", b"DO $metadata_guard$"),
        ("full34-semantic", "../full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027/install.sql",
         b"CREATE FUNCTION dayu_platform._m1_new_policy_component_values_candidate_v1", b"DO $metadata_guard$"),
        ("admission-recipe", "../full88-ADMISSION-recipe-Root-native-runner-v18-stage-20261029/proposed/009_admission_projection_recipe.sql",
         b"CREATE TYPE dayu_fill_control.admission_recipe_rule_v1 AS", "-- 精确 owner-only".encode()),
    )
    rows: list[JsonValue] = []
    for name, path, first, end in specs:
        raw = sources[path]
        if name == "original395-body":
            start = raw.index(first)
            span = Span(start, raw.rindex(b"COMMIT;"))
        else:
            span = between(raw, first, end)
        rows.append({"id": name, "source": path, "start_anchor": first.decode(), "end_anchor": end.decode(),
                     "selector": _span_row(raw, span), "executable": False})
    cost_path = "../full88-cost-provider-two-family-literal-completion-20261024/cost-provider-functions.sql"
    cost = sources[cost_path]
    guard = between(cost, b"CREATE FUNCTION dayu_platform.guard_model_cost_set_relations_v1",
                    b"CREATE FUNCTION dayu_platform.guard_provider_bill_chain_relations_v1")
    prefix = Span(0, cost.index(b"CREATE FUNCTION dayu_platform.provider_bill_pending_preimage_v1"))
    segments = [prefix, guard]
    rows.append({"id": "cost-set-codecs-and-guard", "source": cost_path,
                 "segments": [_span_row(cost, span) for span in segments], "join": "",
                 **_identity(b"".join(cost[span.start:span.end] for span in segments)), "executable": False})
    knowledge_path = "../full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql"
    knowledge = sources[knowledge_path]
    genesis = between(knowledge, b"CREATE FUNCTION dayu_platform.knowledge_cost_genesis_root_preimage_v1",
                      b"CREATE FUNCTION dayu_platform.knowledge_cost_manifest_preimage_v1")
    rows.append({"id": "knowledge-cost-genesis-codecs", "source": knowledge_path,
                 "selector": _span_row(knowledge, genesis), "executable": False})
    return rows


def build_manifest(pins: tuple[SourcePin, ...], root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为冻结身份与两个根；返回全部可重现选择器和非安装偏序；错源或不全抛 ValueError/OSError。"""
    if not pins or tuple(pin.path for pin in pins) != tuple(sorted({pin.path for pin in pins})):
        raise ValueError("Q60_SOURCE_SET_NOT_CANONICAL")
    sources: dict[str, bytes] = {}
    assets: list[JsonValue] = []
    for pin in pins:
        raw = read_source(root, archive_root, pin.path)
        if len(raw) != pin.size or sha256(raw).hexdigest() != pin.digest:
            raise ValueError(f"Q60_SOURCE_DRIFT:{pin.path}")
        sources[pin.path] = raw
    modules, graph = fixture_graph(root)
    if not modules.keys() <= sources.keys() or any(sources[name] != raw for name, raw in modules.items()):
        raise ValueError("Q60_FIXTURE_SOURCE_SET_INCOMPLETE")
    required = _plan_pins(sources[_PLAN])
    if set(required) | set(modules) | {_PLAN, _BASELINE} != set(sources):
        raise ValueError("Q60_ORIGINAL_SOURCE_SET_INCOMPLETE")
    for pin in required.values():
        if len(sources[pin.path]) != pin.size or sha256(sources[pin.path]).hexdigest() != pin.digest:
            raise ValueError(f"Q60_PLAN_SOURCE_DRIFT:{pin.path}")
    parents = _baseline_tables(sources[_BASELINE])
    for path, raw in sources.items():
        category = _classification(path)
        row: dict[str, JsonValue] = {"path": path, **_identity(raw), "classification": category, "executable": False}
        if path.endswith(".sql") and category != "excluded_diagnostic_or_synthetic" and path != _P1:
            inventory = _sql_inventory(raw, parents)
            row["sql_unit_count"] = len(inventory)
            row["sql_inventory_sha256"] = sha256(json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            row["sql_review_spans"] = [unit for unit in inventory if isinstance(unit, dict) and (
                unit["old_parent_acl_policy_targets"] or unit["contains_type_definition"]
                or unit["contains_fixture_bridge"] or unit["contains_replace"]
            )]
        if path.endswith(".py"):
            tree = ast.parse(raw)
            row["module_assignment_selectors"] = [
                _span_row(raw, _python_span(raw, node)) for node in tree.body
                if isinstance(node, (ast.Assign, ast.AnnAssign))
            ]
        assets.append(row)
    return {"format": "DAYU_Q60_FORMAL_INPUTS_V1", "installable": False,
            "status": "KNOWN_INPUTS_VERIFIABLE_EXECUTION_CLOSURE_INCOMPLETE", "execution_plan": None,
            "predecessor": "genuine F00010 via original protocol; M3 strict real-I admission; never synthesize parents or I",
            "assets": assets, "asset_count": len(assets), "fixture_graph": graph,
            "fixture_graph_is_execution_order": False, "p1_blocks": _p1_rows(sources[_P1], parents),
            "fragments": _fragments(sources), "generated_encoders": _encoders(sources), "old_parent_tables": [name for name in sorted(parents)],
            "partial_order": [
                ["genuine-F00010-and-real-I", "P1-retained-new-tables"],
                ["P1-retained-new-tables", "P1-retained-constraints-indexes-security"],
                ["P1-retained-constraints-indexes-security", "original395-body"],
                ["original395-body", "v6001_schema"], ["v6001_schema", "v6002_codecs"],
                ["v6002_codecs", "v6003_auth"], ["v6003_auth", "v6004_requests"],
                ["v6004_requests", "v6005_execution"], ["v6005_execution", "v6006_finalizer"],
                ["v6006_finalizer", "v6007_grants-stripped"],
                ["row-composite-types-and-original-scalar-codecs", "PRE_E-and-buy-fill-encoders"],
                ["q010-q012-q013-qpop-hidden-seed-DDL", "Q53-Q68-original-writers"],
                ["Q53-Q68-original-writers", "Q69-precedence-evidence"],
                ["Q69-precedence-evidence", "Q60-publication-and-original-ACK"],
            ], "partial_order_complete": False, "unresolved": [gap for gap in _GAPS],
            "runtime_import_tests": False, "database_access": False, "sql_output": False}


def render_manifest(manifest: dict[str, JsonValue]) -> str:
    """参数为派生清单；返回规范 JSON；不可编码值抛 TypeError。"""
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _pairs_unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为 JSON 键值序列；返回唯一键字典；重复键抛 ValueError。"""
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Q60_MANIFEST_DUPLICATE_KEY")
        result[key] = value
    return result


def parse_pins(raw: bytes) -> tuple[SourcePin, ...]:
    """参数为冻结 JSON 字节；返回严格来源身份；键重复、形状或类型不符抛 ValueError。"""
    document: JsonValue = json.loads(raw, object_pairs_hook=_pairs_unique)
    if not isinstance(document, dict) or not isinstance(assets := document.get("assets"), list):
        raise ValueError("Q60_MANIFEST_ASSETS_REQUIRED")
    result: list[SourcePin] = []
    for row in assets:
        if not isinstance(row, dict):
            raise ValueError("Q60_MANIFEST_PIN_INVALID")
        path, size, digest = row.get("path"), row.get("bytes"), row.get("sha256")
        if not isinstance(path, str) or type(size) is not int or size < 0 or not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
            raise ValueError("Q60_MANIFEST_PIN_INVALID")
        result.append(SourcePin(path, size, digest))
    return tuple(result)


def validate_manifest(raw: bytes, root: Path, archive_root: Path) -> dict[str, JsonValue]:
    """参数为冻结清单字节和来源根；返回核验清单；源、选择器、计数、偏序或状态漂移抛 ValueError。"""
    generated = build_manifest(parse_pins(raw), root, archive_root)
    if render_manifest(generated).encode() != raw:
        raise ValueError("Q60_FORMAL_INPUT_MANIFEST_DRIFT")
    return generated


def main() -> None:
    """参数来自 CLI；只读核验/打印清单；错源或选择器漂移时失败退出，不支持 install。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    parser.add_argument("--archive-root", type=Path, default=_ROOT.parent)
    parser.add_argument("--manifest", type=Path, default=_ROOT / _MANIFEST)
    parser.add_argument("--print-manifest", action="store_true")
    arguments = parser.parse_args()
    manifest = validate_manifest(arguments.manifest.read_bytes(), arguments.root, arguments.archive_root)
    if arguments.print_manifest:
        print(render_manifest(manifest), end="")
    else:
        print(f"Q60_FORMAL_INPUTS: {manifest['asset_count']} assets PASS; installable=false; no database/install")


if __name__ == "__main__":
    main()
