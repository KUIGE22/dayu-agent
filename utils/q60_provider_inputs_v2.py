"""纯来源固定的 Q60 provider 补集输入；保留旧252资产，不执行SQL、不选择运行权威。"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from dayu.investment.domain.evidence import JsonValue
from utils import q60_pg16_ast as pgast
from utils.build_q60_formal_inputs import read_source, sql_spans

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "docs/plans/q60-formal-20261125/"
_BASE = _DIRECTORY + "formal-input-manifest.json"
_POLICY = _DIRECTORY + "creation-policy-v2.json"
_OUTPUT = _DIRECTORY + "formal-input-manifest-v2.json"
_ARCHIVE = "../full88-cost-provider-two-family-literal-completion-20261024/"
_PROVIDER = _ARCHIVE + "cost-provider-functions.sql"
_DELIVERY = _ARCHIVE + "author-delivery.json"
_O31 = "docs/plans/shadow-execution-owner-20261114/staged-o31-provider-billing-conflict.sql"
_PENDING_NAME = "provider_bill_pending_preimage_v1"
_PENDING_SHA = "dfd2a922ce5276287c42a2489fbd1cdc770db4fe947209a9e6bdbe288bb39a7a"
_FUNCTION_OWNER = "dayu_platform_function_owner"
_FUNCTION_COUNT = 20
_ASSET_COUNT = 252
_OLD_CREATE_COUNT = 14
_OLD_OWNER_COUNT = 14
_PINS: dict[str, tuple[int, str]] = {
    _BASE: (2097665, "2ff0486a9416b550e8b515830219136b5e9c42cf44b2828f6b9803d53037bd9f"),
    _POLICY: (12115748, "8bedbe0d9a74c0d39e1875b0157aaab72a203fee310b56b4bf355545c5b40174"),
    _DELIVERY: (8819, "df9d48ceba80c2a119c8d5b0051a8d12af19aeaeb02d4c9c245f3ae89949ab93"),
    _O31: (27766, "a69bf6561765528b48ffab509b2e615cdacd73838256dd95d0ee03bc32cb8844"),
    "utils/build_q60_formal_inputs.py": (34264, "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"),
    "utils/q60_pg16_ast.py": (2223, "9a600bde9509ede871e2e75d880a38571fa6188fc12deba18ab1e28446b630e5"),
}
_IDENTIFIER = re.compile(r"[a-z_][a-z_0-9]*")
_BUILTIN_TYPES = frozenset(("uuid", "int4", "int8", "bpchar", "varchar", "numeric", "timestamptz", "bytea", "text"))


def _text(value: JsonValue) -> str:
    """参数为JSON值；返回严格字符串；错误形状抛ValueError。"""
    if not isinstance(value, str):
        raise ValueError("Q60_PROVIDER_TEXT_REQUIRED")
    return value


def _rows(document: dict[str, JsonValue], name: str) -> list[dict[str, JsonValue]]:
    """参数为JSON对象和数组键；返回对象列表；缺键或形状错误抛KeyError/ValueError。"""
    return [pgast.record(row) for row in pgast.array(document[name])]


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为JSON键值对；返回无重复键对象；重复键抛ValueError。"""
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Q60_PROVIDER_DUPLICATE_KEY")
        result[key] = value
    return result


def _document(raw: bytes) -> dict[str, JsonValue]:
    """参数为UTF8 JSON原字节；返回拒重复键对象；解码或形状错误抛异常。"""
    return pgast.record(json.loads(raw, object_pairs_hook=_unique))


def _pin(raw: bytes) -> dict[str, JsonValue]:
    """参数为原字节；返回size/SHA身份；无预期异常。"""
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _fixed(root: Path, path: str) -> bytes:
    """参数为根和独立固定路径；返回原字节；缺文件、越界或pin漂移抛异常。"""
    raw = read_source(root, root.parent, path)
    size, digest = _PINS[path]
    if _pin(raw) != {"bytes": size, "sha256": digest}:
        raise ValueError("Q60_PROVIDER_INPUT_PIN_DRIFT:" + path)
    return raw


def _names(value: JsonValue) -> tuple[str, ...]:
    """参数为native名字节点列表；返回ASCII小写标识符元组；非本片词法范围抛ValueError。"""
    parts = tuple(_text(pgast.record(pgast.record(part)["String"])["sval"]) for part in pgast.array(value))
    if not parts or any(_IDENTIFIER.fullmatch(part) is None for part in parts):
        raise ValueError("Q60_PROVIDER_IDENTIFIER_UNSUPPORTED")
    return parts


def _type_name(native: dict[str, JsonValue]) -> str:
    """参数为native TypeName裸树；返回声明的PG内建身份类型；非白名单/数组等抛ValueError，不证明实库OID绑定。"""
    parts = _names(native["names"])
    if native.get("arrayBounds") or native.get("pct_type") or native.get("setof"):
        raise ValueError("Q60_PROVIDER_TYPE_UNSUPPORTED")
    if len(parts) == 1 and parts[0] in _BUILTIN_TYPES:
        return "pg_catalog." + parts[0]
    if len(parts) == 2 and parts[0] == "pg_catalog" and parts[1] in _BUILTIN_TYPES:
        return ".".join(parts)
    raise ValueError("Q60_PROVIDER_TYPE_UNSUPPORTED")


def _body(native: dict[str, JsonValue]) -> str:
    """参数为native CREATE函数裸树；返回唯一AS解码原正文；多体或未知结构抛ValueError。"""
    bodies: list[str] = []
    for wrapped in _rows(native, "options"):
        option = pgast.record(wrapped["DefElem"])
        if option["defname"] == "as":
            bodies.extend(_text(pgast.record(pgast.record(item)["String"])["sval"])
                          for item in pgast.array(pgast.record(pgast.record(option["arg"])["List"])["items"]))
    if len(bodies) != 1 or "sql_body" in native:
        raise ValueError("Q60_PROVIDER_SINGLE_BODY_REQUIRED")
    return bodies[0]


def native_operation(raw: bytes) -> tuple[str, str]:
    """参数为单条原SQL；返回native节点种类与函数身份签名；非CREATE/精确OWNER或未知类型抛异常。

    身份类型不含typmod，这是函数身份签名而非完整ABI；不会改写任何原SQL，也不推断运行期权限。
    """
    tree = pgast.parse_statement(raw)
    if set(tree) == {"CreateFunctionStmt"}:
        native = pgast.record(tree["CreateFunctionStmt"])
        names = _names(native["funcname"])
        types: list[str] = []
        for item in pgast.array(native.get("parameters", [])):
            parameter = pgast.record(pgast.record(item)["FunctionParameter"])
            if parameter["mode"] != "FUNC_PARAM_DEFAULT" or "defexpr" in parameter:
                raise ValueError("Q60_PROVIDER_PARAMETER_UNSUPPORTED")
            types.append(_type_name(pgast.record(parameter["argType"])))
        if native.get("replace", False):
            raise ValueError("Q60_PROVIDER_REPLACEMENT_FORBIDDEN")
        kind = "CreateFunctionStmt"
    elif set(tree) == {"AlterOwnerStmt"}:
        native = pgast.record(tree["AlterOwnerStmt"])
        owner = pgast.record(native["newowner"])
        if native["objectType"] != "OBJECT_FUNCTION" or owner.get("rolename") != _FUNCTION_OWNER or owner["roletype"] != "ROLESPEC_CSTRING":
            raise ValueError("Q60_PROVIDER_OWNER_MISMATCH")
        function = pgast.record(pgast.record(native["object"])["ObjectWithArgs"])
        if function.get("args_unspecified", False):
            raise ValueError("Q60_PROVIDER_OWNER_SIGNATURE_REQUIRED")
        names = _names(function["objname"])
        types = [_type_name(pgast.record(pgast.record(argument)["TypeName"])) for argument in pgast.array(function.get("objargs", []))]
        kind = "AlterOwnerStmt"
    else:
        raise ValueError("Q60_PROVIDER_NATIVE_OPERATION_UNSUPPORTED")
    if len(names) != 2 or names[0] != "dayu_platform":
        raise ValueError("Q60_PROVIDER_FUNCTION_NAMESPACE_MISMATCH")
    return kind, ".".join(names) + "(" + ",".join(types) + ")"


def _reference(path: str, raw: bytes, start: int, end: int) -> dict[str, JsonValue]:
    """参数为来源名、全文件和半开区间；返回完整原字节selector/hash；越界抛ValueError。"""
    if not 0 <= start < end <= len(raw):
        raise ValueError("Q60_PROVIDER_SELECTOR_INVALID")
    return {"kind": "original_byte_selector", "source": path, "selector": [start, end],
            "sha256": sha256(raw[start:end]).hexdigest(), "asset_bytes": len(raw), "asset_sha256": sha256(raw).hexdigest()}


def _old_selections(raw: bytes, steps: list[dict[str, JsonValue]]) -> dict[int, dict[str, JsonValue]]:
    """参数为provider原文件及旧policy步骤；返回原语句起点到旧精确selection；仅外部空白差异可显式匹配，否则拒绝。"""
    spans = sql_spans(raw)
    selected: dict[int, dict[str, JsonValue]] = {}
    for step in steps:
        reference = pgast.record(step["source_reference"])
        if reference.get("source") != _PROVIDER:
            continue
        selector = pgast.array(reference["selector"])
        if len(selector) != 2 or type(selector[0]) is not int or type(selector[1]) is not int:
            raise ValueError("Q60_PROVIDER_OLD_SELECTOR_INVALID")
        start, end = selector
        assert type(start) is int and type(end) is int
        if reference != _reference(_PROVIDER, raw, start, end):
            raise ValueError("Q60_PROVIDER_OLD_SELECTION_PIN_DRIFT")
        matches = [span for span in spans if span.start <= start < end <= span.end
                   and not raw[span.start:start].strip() and not raw[end:span.end].strip()]
        if len(matches) != 1 or matches[0].start in selected:
            raise ValueError("Q60_PROVIDER_OLD_SELECTION_NOT_WHOLE_STATEMENT")
        kind, signature = native_operation(raw[start:end])
        if step["object"] != "function:" + signature or step["object_type"] != "function":
            raise ValueError("Q60_PROVIDER_OLD_NATIVE_TARGET_MISMATCH")
        selected[matches[0].start] = {"id": step["id"], "object": step["object"], "object_type": "function",
            "native_node": kind, "source_reference": reference, "old_statement_sha256_verified": True,
            "original_statement_source_reference": _reference(_PROVIDER, raw, matches[0].start, matches[0].end),
            "outer_whitespace_excluded_by_old_selector": start != matches[0].start or end != matches[0].end}
    return selected


def _pending_pin(raw: bytes, functions: list[JsonValue]) -> dict[str, JsonValue]:
    """参数为独立固定O31原件和函数清单；返回native断言函数内的原pin与整语句/字面量selector；不匹配抛异常。"""
    pending = [pgast.record(value) for value in functions if _text(pgast.record(value)["signature"]).startswith("dayu_platform." + _PENDING_NAME + "(")]
    if len(pending) != 1 or pending[0]["prosrc_sha256"] != _PENDING_SHA:
        raise ValueError("Q60_PROVIDER_PENDING_BODY_PIN_MISMATCH")
    matches: list[JsonValue] = []
    for span in sql_spans(raw):
        selected = raw[span.start:span.end]
        tree = pgast.parse_statement(selected)
        if "CreateFunctionStmt" not in tree:
            continue
        native = pgast.record(tree["CreateFunctionStmt"])
        if _names(native["funcname"]) != ("dayu_platform", "_assert_staged_o31_native_v1"):
            continue
        body = _body(native)
        anchor = "('" + _PENDING_NAME + "','" + _PENDING_SHA + "',"
        if body.count(anchor) != 1 or "sha256(convert_to(p.prosrc,'UTF8'))" not in body or "p.proname::text=x.proc" not in body:
            raise ValueError("Q60_PROVIDER_O31_PIN_GUARD_MISMATCH")
        digest = _PENDING_SHA.encode()
        if selected.count(digest) != 1:
            raise ValueError("Q60_PROVIDER_O31_PIN_AMBIGUOUS")
        start = span.start + selected.index(digest)
        matches.append({"assertion_source_ref": _reference(_O31, raw, span.start, span.end),
            "pin_literal_source_ref": _reference(_O31, raw, start, start + len(digest)),
            "assertion_original_sql": selected.decode(), "pin_literal": _PENDING_SHA,
            "provider_body_sha256": pending[0]["prosrc_sha256"], "native_node": "CreateFunctionStmt",
            "runtime_verification_status": "not_run"})
    if len(matches) != 1:
        raise ValueError("Q60_PROVIDER_O31_ASSERTION_REQUIRED")
    return pgast.record(matches[0])


def build_provider_input_v2(root: Path) -> dict[str, JsonValue]:
    """参数为仓库根；返回保留旧全部资产的provider输入v2；任一原件/数量/配对/选择器/前像漂移抛异常。

    只产出原SQL补集和静态来源证据，不连PG、不读取生产配置、不修改图/权限或解除任何运行阻断。
    """
    fixed = {path: _fixed(root, path) for path in _PINS}
    base = _document(fixed[_BASE])
    assets = _rows(base, "assets")
    if base["asset_count"] != _ASSET_COUNT or len(assets) != _ASSET_COUNT or len({_text(row["path"]) for row in assets}) != _ASSET_COUNT:
        raise ValueError("Q60_PROVIDER_BASE_ASSET_COUNT_MISMATCH")
    source = b""
    for asset in assets:
        path = _text(asset["path"])
        raw = read_source(root, root.parent, path)
        if _pin(raw) != {"bytes": asset["bytes"], "sha256": asset["sha256"]}:
            raise ValueError("Q60_PROVIDER_ASSET_PIN_DRIFT:" + path)
        if path == _PROVIDER:
            source = raw
    if not source:
        raise ValueError("Q60_PROVIDER_ASSET_REQUIRED")
    delivery = _document(fixed[_DELIVERY])
    claims = [row for row in _rows(delivery, "changed_core_artifacts") if _text(row["path"]).endswith("/cost-provider-functions.sql")]
    if delivery["function_count"] != _FUNCTION_COUNT or len(claims) != 1 or _pin(source) != {"bytes": claims[0]["bytes"], "sha256": claims[0]["sha256"]}:
        raise ValueError("Q60_PROVIDER_AUTHOR_DELIVERY_MISMATCH")
    old = _old_selections(source, _rows(_document(fixed[_POLICY]), "steps"))
    functions: list[JsonValue] = []
    operations: list[JsonValue] = []
    create_signatures: set[str] = set()
    spans = sql_spans(source)
    if len(spans) != _FUNCTION_COUNT * 2:
        raise ValueError("Q60_PROVIDER_STATEMENT_COUNT_MISMATCH")
    for index in range(_FUNCTION_COUNT):
        pair: list[dict[str, JsonValue]] = []
        for offset, expected_kind, prefix in ((0, "CreateFunctionStmt", "c"), (1, "AlterOwnerStmt", "o")):
            span = spans[index * 2 + offset]
            reference = pgast.record(old[span.start]["source_reference"]) if span.start in old else _reference(_PROVIDER, source, span.start, span.end)
            start, end = pgast.array(reference["selector"])
            assert type(start) is int and type(end) is int
            raw = source[start:end]
            kind, signature = native_operation(raw)
            if kind != expected_kind:
                raise ValueError("Q60_PROVIDER_CREATE_OWNER_ORDER_MISMATCH")
            operation: dict[str, JsonValue] = {"id": old[span.start]["id"] if span.start in old else "provider-input-v2:" + prefix + str(index + 1).zfill(2),
                "object": "function:" + signature, "object_type": "function", "native_node": kind,
                "source_reference": reference, "original_sql": raw.decode(), "signature": signature,
                "already_selected_in_old_policy": span.start in old, "runtime_validation_status": "not_run"}
            if span.start not in old:
                operations.append(operation)
            pair.append(operation)
        if pair[0]["signature"] != pair[1]["signature"] or _text(pair[0]["signature"]) in create_signatures:
            raise ValueError("Q60_PROVIDER_CREATE_OWNER_SIGNATURE_MISMATCH")
        create_signatures.add(_text(pair[0]["signature"]))
        native = pgast.record(pgast.parse_statement(_text(pair[0]["original_sql"]).encode())["CreateFunctionStmt"])
        body = _body(native)
        functions.append({"function_ordinal": index + 1, "signature": pair[0]["signature"], "source_ref": pair[0]["source_reference"],
            "prosrc_sha256": sha256(body.encode()).hexdigest(), "prosrc_bytes": len(body.encode()),
            "original_sql": pair[0]["original_sql"], "create_operation": pair[0], "owner_operation": pair[1],
            "runtime_binding_not_verified": True})
    old_creates = sum(row["native_node"] == "CreateFunctionStmt" for row in old.values())
    old_owners = sum(row["native_node"] == "AlterOwnerStmt" for row in old.values())
    if (old_creates, old_owners) != (_OLD_CREATE_COUNT, _OLD_OWNER_COUNT):
        raise ValueError("Q60_PROVIDER_OLD_SELECTION_COUNT_MISMATCH")
    return {**base, "format": "DAYU_Q60_FORMAL_INPUT_MANIFEST_V2", "version": 2,
        "base_manifest": {"path": _BASE, **_pin(fixed[_BASE])}, "new_selection": [pgast.record(operation)["id"] for operation in operations],
        "provider_input": {"provider_source": {"path": _PROVIDER, **_pin(source), "pin_origin": "unchanged_base_manifest_assets"},
            "function_count": len(functions), "owner_count": _FUNCTION_COUNT, "old_create_count": old_creates,
            "old_owner_count": old_owners, "new_create_count": _FUNCTION_COUNT - old_creates,
            "new_owner_count": _FUNCTION_COUNT - old_owners, "all_functions": functions,
            "old_selected_operations": [row for row in old.values()], "new_operations": operations,
            "author_delivery": {"path": _DELIVERY, **_pin(fixed[_DELIVERY]), "function_count": delivery["function_count"],
                "accepted_families": delivery["accepted_families"], "claim_is_runtime_authority": False},
            "pending_preimage_pin": _pending_pin(fixed[_O31], functions),
            "source_pins": {path: _pin(raw) for path, raw in fixed.items()},
            "source_selection_is_runtime_authority": False, "runtime_validation_status": "not_run"},
        "old_assets_fields_unchanged": True, "database_access": False, "sql_executed": False, "installable": False}


def render_provider_input_v2(document: dict[str, JsonValue]) -> str:
    """参数为输入清单；返回稳定排序UTF8 JSON文本；不可序列化值抛TypeError。"""
    return json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    """参数为可选CLI参数；打印候选或只读校验新清单并输出计数，返回零；漂移或参数错误抛异常。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-manifest", action="store_true")
    arguments = parser.parse_args(argv)
    document = build_provider_input_v2(_ROOT)
    rendered = render_provider_input_v2(document)
    if arguments.print_manifest:
        print(rendered, end="")
    else:
        if (_ROOT / _OUTPUT).read_bytes() != rendered.encode():
            raise ValueError("Q60_PROVIDER_MANIFEST_DRIFT")
        provider = pgast.record(document["provider_input"])
        print(json.dumps({key: provider[key] for key in ("function_count", "owner_count", "old_create_count", "old_owner_count", "new_create_count", "new_owner_count", "runtime_validation_status")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
