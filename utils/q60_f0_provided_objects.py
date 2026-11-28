"""全量原 SQL 创建身份与真实 I 观测交集、固定 Q01 执行 tuple 来源；不核目录定义、不授予跳过权限。"""

import ast
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from pglast.parser import ParseError

from dayu.investment.domain.evidence import JsonValue
from utils.build_q60_formal_inputs import read_source
from utils.q60_generated_selectors import load_generated_units
from utils.q60_object_reference_edges import ObjectKey, _creators
from utils.q60_pg16_ast import array, parse_statement, record

_DIRECTORY = "docs/plans/q60-formal-20261125/"
_POLICY = (_DIRECTORY + "creation-policy-v2.json", 12115748,
    "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174")
_PROVIDER = (_DIRECTORY + "formal-input-manifest-v2.json", 2575393,
    "592621e7747ea645caf534667ebaf825e4d59e7550d11b02b47250ed9f02a240")
_GENERATED = (_DIRECTORY + "generated-selectors-v1.json", 30728,
    "c12f3a5d971e0ff3ff29eb2c0b6dfdf37b8d71996d4782b415f341feff22714c")
_MIGRATIONS = "dayu/investment/storage/migrations/"
_F0_PINS = {
    "_f0_alembic_source.py": (15076, "7cc4597ccc0cd89b1fee5bb5d623b2f55465e0618b380b742fcf18f8a4cbf396"),
    "f0_versions/0010_agent_run_outcomes.py": (1010, "157bb9756033af43e8debac0b73e24e700e36dbd739c989dc45df03f64f8b9ae"),
    "_f0_alembic_operation.py": (13447, "2807e09593d12818474a99cd1ddf207e432cc314d70a6ac9c06b7b9e9cf26fd5"),
    "_f0_upgrade_ddl.py": (5589, "6773bcfeb626503839e384c14042156eee19fe2b03420d825a73536afcc3fc1f"),
    "_f0_outcome_schema.py": (12453, "3064c5d55a26b2e5e6e624fd9fba0fbbcf0831d966d70bc33bdc9860bc07d204"),
}
_F0_CONSTANT = "_Q01_DDL"
_SUPPORTED_INDEX_NAME = "dayu_platform.ix_q1_outcome_readback"
_UNMODELED_CREATORS = frozenset(("DoStmt", "CreateExtensionStmt"))
_FORMAT = "DAYU_Q60_F0_PROVIDED_SOURCE_INVENTORY_V1"


def _text(value: JsonValue) -> str:
    """参数为 JSON 字段；返回严格文本；形状错误抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_F0_SOURCE_TEXT_REQUIRED")
    return value


def _canonical(value: JsonValue) -> bytes:
    """参数为纯 JSON 证据；返回稳定字节；非法数值或不能编码时抛 ValueError/TypeError。"""
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, indent=2, allow_nan=False) + "\n").encode()


def _pin(path: str, raw: bytes) -> dict[str, JsonValue]:
    """参数为来源路径与原字节；返回观测身份；无预期异常，不把此观测当作独立信任锚。"""
    return {"path": path, "bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _fixed(root: Path, pin: tuple[str, int, str]) -> bytes:
    """参数为根及独立固定 pin；返回验过的原字节；一字节漂移或读失败抛 ValueError/OSError。"""
    path, length, digest = pin
    raw = (root / path).read_bytes()
    if len(raw) != length or sha256(raw).hexdigest() != digest:
        raise ValueError("Q60_F0_SOURCE_PIN_DRIFT:" + path)
    return raw


def _fixed_document(root: Path, pin: tuple[str, int, str]) -> dict[str, JsonValue]:
    """参数为根及固定 JSON pin；返回严格根对象；字节漂移、JSON语法或形状错误抛 ValueError。"""
    value: JsonValue = json.loads(_fixed(root, pin))
    return record(value)


def _rows(value: JsonValue) -> list[dict[str, JsonValue]]:
    """参数为 JSON 行数组；返回严格行对象列表；错误形状抛 ValueError。"""
    return [record(item) for item in array(value)]


def _steps(root: Path, policy: dict[str, JsonValue]) -> list[dict[str, JsonValue]]:
    """参数为根及本次完整策略；返回核原件身份后的步骤；缺失、重复、来源或对象漂移抛 ValueError。"""
    original = _rows(_fixed_document(root, _POLICY)["steps"])
    additions = _rows(record(_fixed_document(root, _PROVIDER)["provider_input"])["new_operations"])
    expected = {_text(row["id"]): row for row in original + additions}
    current = _rows(policy["steps"])
    identities = [_text(row["id"]) for row in current]
    if len(identities) != len(set(identities)) or set(identities) != set(expected):
        raise ValueError("Q60_F0_SOURCE_STEP_COVERAGE_DRIFT")
    for step in current:
        pinned = expected[_text(step["id"])]
        for name in ("source_reference", "object", "object_type"):
            if step[name] != pinned[name]:
                raise ValueError("Q60_F0_SOURCE_STEP_DRIFT:" + _text(step["id"]))
    return current


def _selected(root: Path, reference: dict[str, JsonValue], cache: dict[str, bytes]) -> bytes:
    """参数为根、原 selector 及只读缓存；返回完整原语句；整源、范围或片段 SHA 不符抛 ValueError。"""
    path = _text(reference["source"])
    if path not in cache:
        raw = read_source(root, root.parent, path)
        if len(raw) != reference["asset_bytes"] or sha256(raw).hexdigest() != reference["asset_sha256"]:
            raise ValueError("Q60_F0_SOURCE_ASSET_DRIFT:" + path)
        cache[path] = raw
    raw = cache[path]
    bounds = array(reference["selector"])
    if len(bounds) != 2:
        raise ValueError("Q60_F0_SOURCE_SELECTOR_INVALID")
    start, end = bounds
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("Q60_F0_SOURCE_SELECTOR_INVALID")
    selected = raw[start:end]
    if sha256(selected).hexdigest() != reference["sha256"]:
        raise ValueError("Q60_F0_SOURCE_STATEMENT_DRIFT")
    return selected


def _span(raw: bytes, node: ast.AST) -> tuple[int, int]:
    """参数为 Python 原件及带位置 AST；返回 UTF8 半开字节位置；节点无完整位置时抛 ValueError。"""
    if not isinstance(node, (ast.stmt, ast.expr)) or node.end_lineno is None or node.end_col_offset is None:
        raise ValueError("Q60_F0_PYTHON_POSITION_REQUIRED")
    lines = raw.splitlines(keepends=True)
    return (sum(map(len, lines[:node.lineno - 1])) + node.col_offset,
            sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset)


def _python_reference(path: str, raw: bytes, node: ast.AST) -> dict[str, JsonValue]:
    """参数为固定 Python 原件及节点；返回模块和局部 selector/hash；位置不完整抛 ValueError。"""
    start, end = _span(raw, node)
    return {"source": path, "asset_bytes": len(raw), "asset_sha256": sha256(raw).hexdigest(),
        "selector": [start, end], "sha256": sha256(raw[start:end]).hexdigest(),
        "coordinate_space": "python_source_utf8", "line": raw[:start].count(b"\n") + 1}


def _function(module: ast.Module, names: tuple[str, ...]) -> ast.FunctionDef:
    """参数为固定模块 AST 与限定函数路径；返回唯一真实函数；缺失/重复或非函数目标抛 ValueError。"""
    body = module.body
    found: ast.FunctionDef | ast.ClassDef | None = None
    for name in names:
        matches = [node for node in body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == name]
        if len(matches) != 1:
            raise ValueError("Q60_F0_EXECUTION_FUNCTION_REQUIRED:" + name)
        found = matches[0]
        body = found.body
    if not isinstance(found, ast.FunctionDef):
        raise ValueError("Q60_F0_EXECUTION_FUNCTION_REQUIRED")
    return found


def _execution_chain(sources: dict[str, bytes]) -> list[JsonValue]:
    """参数为独立 pin 后的五模块原件；返回 revision→原安装 tuple 的精确调用位置；链不完整抛 ValueError。"""
    declarations = (
        ("f0_versions/0010_agent_run_outcomes.py", ("upgrade",), "upgrade"),
        ("_f0_alembic_operation.py", ("F0AlembicOperation", "upgrade"), "apply_f0_upgrade_ddl"),
        ("_f0_upgrade_ddl.py", ("apply_f0_upgrade_ddl",), "install_f0_outcome_schema"),
        ("_f0_outcome_schema.py", ("install_f0_outcome_schema",), "exec_driver_sql"),
    )
    chain: list[JsonValue] = []
    for relative, names, called in declarations:
        raw = sources[relative]
        function = _function(ast.parse(raw), names)
        calls = [node for node in ast.walk(function) if isinstance(node, ast.Call) and
            ((isinstance(node.func, ast.Name) and node.func.id == called) or
             (isinstance(node.func, ast.Attribute) and node.func.attr == called))]
        if relative == "_f0_outcome_schema.py":
            loops = [node for node in ast.walk(function) if isinstance(node, ast.For) and
                isinstance(node.iter, ast.Name) and node.iter.id == _F0_CONSTANT and
                isinstance(node.target, ast.Name) and node.target.id == "statement"]
            if len(loops) != 1:
                raise ValueError("Q60_F0_EXECUTED_TUPLE_REQUIRED")
            calls = [node for node in ast.walk(loops[0]) if isinstance(node, ast.Call) and
                isinstance(node.func, ast.Attribute) and node.func.attr == called and len(node.args) == 1 and
                isinstance(node.args[0], ast.Name) and node.args[0].id == "statement"]
        if len(calls) != 1:
            raise ValueError("Q60_F0_EXECUTION_CALL_REQUIRED:" + called)
        path = _MIGRATIONS + relative
        chain.append({"function": ".".join(names), "calls": called,
            "function_reference": _python_reference(path, raw, function),
            "call_reference": _python_reference(path, raw, calls[0])})
    return chain


def build_f0_creation_provenance(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回原 Q01 实际执行 tuple 的创建来源索引；任何冻结源/执行链/字面量漂移抛 ValueError。

    仅用 Python AST 常量求值，不导入或执行 F0 模块；CREATE 与 ADD CONSTRAINT 使用既有原生 ObjectKey，普通 ALTER 不是创建。
    索引包含原件位置与解码 SQL/native AST，不证明实库定义相等，也不选择后继实现或批准运行期排除。
    """
    sources = {name: _fixed(root, (_MIGRATIONS + name, *pin)) for name, pin in _F0_PINS.items()}
    chain = _execution_chain(sources)
    relative = "_f0_outcome_schema.py"
    path, raw = _MIGRATIONS + relative, sources[relative]
    assignments = [node for node in ast.parse(raw).body if isinstance(node, ast.Assign) and
        any(isinstance(target, ast.Name) and target.id == _F0_CONSTANT for target in node.targets)]
    if len(assignments) != 1 or not isinstance(assignments[0].value, ast.Tuple):
        raise ValueError("Q60_F0_EXECUTED_TUPLE_REQUIRED")
    entries: list[JsonValue] = []
    for index, node in enumerate(assignments[0].value.elts):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            raise ValueError("Q60_F0_LITERAL_SQL_REQUIRED")
        sql = node.value.encode()
        tree = parse_statement(sql)
        operation, value = next(iter(tree.items()))
        created = sorted(_creators(operation, record(value)))
        if not created:
            continue
        literal_reference = _python_reference(path, raw, node)
        start, end = _span(raw, node)
        literal = raw[start:end]
        if literal[:3] != b'"""' or literal[-3:] != b'"""' or literal[3:-3] != sql:
            raise ValueError("Q60_F0_LITERAL_DIRECT_SQL_SELECTOR_REQUIRED")
        source_reference = {**literal_reference, "selector": [start + 3, end - 3],
            "sha256": sha256(sql).hexdigest(), "coordinate_space": "original_python_literal_sql_utf8"}
        entries.append({"module": _pin(path, raw), "constant": _F0_CONSTANT, "tuple_index": index,
            "literal_reference": literal_reference, "source_reference": source_reference,
            "sql": node.value, "sha256": sha256(sql).hexdigest(), "native_ast": tree,
            "created": [{"kind": key.kind, "name": key.name} for key in created],
            "execution_chain": chain})
    return {"format": "DAYU_Q60_F0_EXECUTED_TUPLE_PROVENANCE_V1", "entries": entries,
        "source_pins": [_pin(_MIGRATIONS + name, raw) for name, raw in sources.items()],
        "authority_verified": False, "sql_executed": False, "database_access": False}


def read_f0_index_provenance(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回唯一实际命中索引的原硬pin/tuple执行链来源；缺失、歧义或任何源漂移抛 ValueError。

    这是对原独立固定来源的重提取，不接受 caller 自签元数据；不查询目录、不声称定义/权限已验证。
    """
    entries = _rows(build_f0_creation_provenance(root)["entries"])
    key: JsonValue = {"kind": "index", "name": _SUPPORTED_INDEX_NAME}
    matches = [entry for entry in entries if key in array(entry["created"])]
    if len(matches) != 1:
        raise ValueError("Q60_F0_INDEX_PROVENANCE_REQUIRED")
    return matches[0]


def _baseline(graph: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], dict[ObjectKey, list[dict[str, JsonValue]]]]:
    """参数为含真实 I 只读观测的图；返回观测及按精确kind/name分组；缺严格头/观测标志或形状错抛 ValueError。"""
    baseline = record(graph["real_I_reference_baseline"])
    if (baseline.get("format") != "DAYU_Q60_REFERENCE_BASELINE_V1" or baseline.get("strict_I_verified") is not True or
        baseline.get("platform_head") != "0010_agent_run_outcomes" or baseline.get("m3_head") != "0009_human_sessions" or
        baseline.get("reference_presence_only") is not True or baseline.get("signed_authority") is not False):
        raise ValueError("Q60_F0_REAL_I_OBSERVATION_REQUIRED")
    grouped: dict[ObjectKey, list[dict[str, JsonValue]]] = defaultdict(list)
    for row in _rows(baseline["objects"]):
        grouped[ObjectKey(_text(row["kind"]), _text(row["name"]))].append(row)
    return baseline, grouped


def _candidate(step: dict[str, JsonValue], statement_id: str, sql: bytes, tree: dict[str, JsonValue], key: ObjectKey,
               matches: list[dict[str, JsonValue]], provenance: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为实际创建原件、精确键与观测/F0来源；返回仍阻断的单候选；形状错误抛 ValueError，绝不生成verified状态。"""
    original = [row for row in provenance if {"kind": key.kind, "name": key.name} in array(row["created"])]
    reasons = []
    if key.kind != "index" or key.name != _SUPPORTED_INDEX_NAME:
        reasons.append("unsupported_f0_provided_kind")
    if len(matches) != 1:
        reasons.append("ambiguous_baseline_identity")
    if len(original) != 1:
        reasons.append("f0_creation_source_missing_or_ambiguous")
    if key.kind == "index" and step["object"] != "index:" + key.name:
        reasons.append("step_object_identity_mismatch")
    baseline: JsonValue = matches[0] if len(matches) == 1 else {"matches": [row for row in matches]}
    return {"id": step["id"], "object": step["object"], "kind": key.kind, "name": key.name,
        "p1_source": step["source_reference"],
        "p1_statement": {"id": statement_id, "sql": sql.decode(), "sha256": sha256(sql).hexdigest(), "native_ast": tree},
        "f0_provenance": original[0] if len(original) == 1 else None,
        "baseline": baseline,
        "candidate_present": True, "definition_verified": False, "catalog_verified": False,
        "source_provenance_verified": False, "runtime_removed": False,
        "status": "f0_definition_conflict" if reasons else "blocked_pending_f0_verification",
        "blocked_reasons": reasons or ["live_definition_verification_required"]}


def build_f0_provided_inventory(root: Path, graph: dict[str, JsonValue], policy: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """参数为根、本次完整图及策略；返回全原件扫描与真实 I 身份交集；pin/覆盖/来源漂移或输入形状错误抛 ValueError。

    rows 只列身份相交候选，不列全部扫描动作；每项保留原 p1_source、实际 statement 及 F0 执行字面量证据。
    generated13 重放为39原动作，不把规格JSON或 ALTER OWNER 当 CREATE。DO/扩展隐藏创建未建模且单独保留。
    无 DB/DDL、不证明定义或权限相等、不删除步骤；真实强准入和逐字段目录验真由同根 verifier 另行完成。
    """
    steps = _steps(root, policy)
    baseline, actual = _baseline(graph)
    provenance = _rows(build_f0_creation_provenance(root)["entries"])
    generated = load_generated_units(root, _fixed_document(root, _GENERATED))
    cache: dict[str, bytes] = {}
    creators: list[JsonValue] = []
    candidates: list[JsonValue] = []
    scanned: list[JsonValue] = []
    unresolved: list[JsonValue] = []
    counts: Counter[str] = Counter()
    computed: Counter[tuple[str, str, str]] = Counter()
    generated_actions = 0
    for step in steps:
        identity = _text(step["id"])
        reference = record(step["source_reference"])
        if reference.get("source") is None:
            continue
        statements = generated[identity] if identity in generated else (_selected(root, reference, cache),)
        for ordinal, sql in enumerate(statements, 1):
            statement_id = identity + "#action:" + str(ordinal) if identity in generated else identity
            generated_actions += int(identity in generated)
            try:
                tree = parse_statement(sql)
                operation, value = next(iter(tree.items()))
                created = sorted(_creators(operation, record(value)))
            except (ValueError, ParseError, KeyError, IndexError) as error:
                unresolved.append({"id": statement_id, "reason": "native_creation_scope_unresolved", "error": str(error)})
                continue
            counts[operation] += 1
            scanned.append({"id": statement_id, "parent_step_id": identity, "native_operation": operation,
                "sha256": sha256(sql).hexdigest(), "creator_count": len(created)})
            if operation in _UNMODELED_CREATORS:
                unresolved.append({"id": statement_id, "reason": "execution_creator_scope_not_modeled", "native_operation": operation})
            for key in created:
                computed[(key.kind, key.name, statement_id)] += 1
                creators.append({"id": identity, "statement_id": statement_id, "kind": key.kind, "name": key.name,
                    "native_operation": operation, "source_reference": reference, "statement_sha256": sha256(sql).hexdigest()})
                if key in actual:
                    candidates.append(_candidate(step, statement_id, sql, tree, key, actual[key], provenance))
    recorded = Counter((_text(row["kind"]), _text(row["name"]), _text(row["step_id"]))
        for row in _rows(record(graph["reference_inventory"])["creators"]))
    if computed != recorded:
        raise ValueError("Q60_F0_RECORDED_CREATOR_INVENTORY_DRIFT")
    return {"format": _FORMAT, "rows": candidates, "creators": creators, "scanned_statements": scanned,
        "source_scope_unresolved": unresolved, "counts": {"source_steps": len(steps), "scanned_statements": len(scanned),
            "generated_actions": generated_actions, "native_creators": len(creators),
            "unique_creator_identities": len({(kind, name) for kind, name, _ in computed}), "candidates": len(candidates),
            "definition_verified": 0, "runtime_removed": 0, "native_operations": dict(counts)},
        "baseline_observation_sha256": sha256(_canonical(baseline)).hexdigest(),
        "recorded_inventory_matches_recomputed": True, "authority_verified": False,
        "definition_equality_proven": False, "read_only": True, "database_access": False,
        "sql_executed": False, "installable": False, "live_acl_verified": False,
        "coverage_scope": "top_level_native_creators_and_ADD_CONSTRAINT_including_structural_aliases_only",
        "hidden_DO_DDL_or_catalog_surgery_proven_absent": False}
