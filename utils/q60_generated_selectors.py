"""只读固定十一 matrix 与两个 F2 生成规格及派生 SQL；不签发运行期绑定或执行证明。"""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from types import CodeType

from dayu.investment.domain.evidence import JsonValue
from utils import build_q60_formal_inputs as generator
from utils import check_q60_install_order as order
from utils import q60_pg16_ast as pgast

_ROOT = Path(__file__).resolve().parents[1]
_BASE = "docs/plans/q60-formal-20261125/install-order-v1.json"
_BASE_BYTES = 7_135_814
_BASE_SHA = "3b8c3406871ad53cb3bae4b9ef1648e82fd3cb73273839edcf65417e0d1ebc3c"
_GENERATOR = "utils/build_q60_formal_inputs.py"
_GENERATOR_BYTES = 34_264
_GENERATOR_SHA = "436d8179746001f43621128a4bc88b31cd5239aee0b5d787d8da66fbe2558560"
_MATRIX = "../full88-ADMISSION-native-parent-hash-DAG-contract-v4-stage-20261029/v5/preimage-matrix.json"
_F2 = "../full88-O15-O28-first-BUY-owner-SCC-source-contract-v3-fallback-20261028/F2-operation-receipt-schema-WORKING.json"
_PRE_E = "_admission_pre_e_native_v5"
_FILL = "_buy_fill_key_native_v1"
_UNIT_IDS = tuple(f"generated:{index:02}" for index in range(13))
_SIGNATURE = re.compile(r"function:dayu_shadow_execution\.([a-z_][a-z_0-9]*)\(([a-z_][a-z_0-9]*)\.([a-z_][a-z_0-9]*)\)")
_SPACE = " \t\r\n"
_ACTION_KINDS = (("CreateFunctionStmt", "CREATE FUNCTION"), ("AlterOwnerStmt", "ALTER OWNER"), ("GrantStmt", "REVOKE"))
_STATUS = "runtime_binding_not_verified"


@dataclass(frozen=True, slots=True)
class JSONSelection:
    """经整份JSON唯一键校验后取得的原值与UTF8半开字节区间；不是SQL选择器。"""

    value: JsonValue
    start: int
    end: int


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """参数为解码后的JSON键值序列；返回原顺序对象；含转义后同名的重复键抛ValueError。"""
    result: dict[str, JsonValue] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Q60_GENERATED_DUPLICATE_JSON_KEY")
        result[name] = value
    return result


def _constant(token: str) -> JsonValue:
    """参数为JSON解析器的NaN/Infinity文本；不返回非法JSON数值；始终抛ValueError。"""
    raise ValueError("Q60_GENERATED_NON_JSON_CONSTANT:" + token)


def _space(text: str, start: int) -> int:
    """参数为原JSON文本及字符起点；返回仅跳过JSON四种空白的位置；无预期异常。"""
    while start < len(text) and text[start] in _SPACE:
        start += 1
    return start


def _pointer(pointer: str) -> tuple[str, ...]:
    """参数为RFC6901 JSONPointer；返回逐段解码键；非根/非法波浪转义抛ValueError。"""
    if pointer == "":
        return ()
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise ValueError("Q60_GENERATED_POINTER_INVALID")
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/"))


def _locate(text: str, start: int, parts: tuple[str, ...], decoder: json.JSONDecoder) -> tuple[int, int]:
    """参数为已验证整份JSON、字符起点及剩余路径；返回原值字符区间；缺键/非容器/非法数组索引抛ValueError。"""
    start = _space(text, start)
    value, end = decoder.raw_decode(text, start)
    if not parts:
        return start, end
    cursor = _space(text, start + 1)
    if isinstance(value, dict):
        for _ in range(len(value)):
            key, key_end = decoder.raw_decode(text, cursor)
            separator = _space(text, key_end)
            if text[separator:separator + 1] != ":":
                raise ValueError("Q60_GENERATED_JSON_SEPARATOR_INVALID")
            child_start = _space(text, separator + 1)
            if key == parts[0]:
                return _locate(text, child_start, parts[1:], decoder)
            _, child_end = decoder.raw_decode(text, child_start)
            cursor = _space(text, child_end)
            if text[cursor:cursor + 1] == ",":
                cursor = _space(text, cursor + 1)
    elif isinstance(value, list):
        if re.fullmatch(r"0|[1-9][0-9]*", parts[0]) is None or int(parts[0]) >= len(value):
            raise ValueError("Q60_GENERATED_ARRAY_INDEX_INVALID")
        for index in range(len(value)):
            if index == int(parts[0]):
                return _locate(text, cursor, parts[1:], decoder)
            _, child_end = decoder.raw_decode(text, cursor)
            cursor = _space(text, child_end)
            if text[cursor:cursor + 1] == ",":
                cursor = _space(text, cursor + 1)
    else:
        raise ValueError("Q60_GENERATED_POINTER_NOT_CONTAINER")
    raise ValueError("Q60_GENERATED_POINTER_MISSING")


def select_json_value(raw: bytes, pointer: str) -> JSONSelection:
    """参数为整份UTF8 JSON和JSONPointer；返回真实原值/原字节选择器；编码、重复键、尾随数据或路径错误抛异常。

    先验证整份JSON，包含未选中的嵌套键；再按容器层级定位，不全局搜索同名字符串。
    """
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder(object_pairs_hook=_unique, parse_constant=_constant)
    _, end = decoder.raw_decode(text, _space(text, 0))
    if _space(text, end) != len(text):
        raise ValueError("Q60_GENERATED_JSON_TRAILING_DATA")
    start, end = _locate(text, 0, _pointer(pointer), decoder)
    value: JsonValue = json.loads(text[start:end], object_pairs_hook=_unique, parse_constant=_constant)
    return JSONSelection(value, len(text[:start].encode("utf-8")), len(text[:end].encode("utf-8")))


def _pin(raw: bytes) -> dict[str, JsonValue]:
    """参数为原字节；返回独立大小与SHA256；无预期异常。"""
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def _check_generator(root: Path) -> None:
    """参数为工作树；核对生成器整文件及实际载入函数代码，不执行重新编译的代码；任意漂移抛ValueError/OSError。"""
    raw = (root / _GENERATOR).read_bytes()
    imported = Path(generator.__file__)
    expected = {"bytes": _GENERATOR_BYTES, "sha256": _GENERATOR_SHA}
    if _pin(raw) != expected or _pin(imported.read_bytes()) != expected:
        raise ValueError("Q60_GENERATED_GENERATOR_DRIFT")
    compiled = compile(raw, str(imported), "exec", dont_inherit=True)
    functions = {code.co_name: code for code in compiled.co_consts if isinstance(code, CodeType)}
    for function in (generator.native_definition, generator._native_fields, generator.sql_spans, generator.read_source):
        if functions.get(function.__name__) != function.__code__:
            raise ValueError("Q60_GENERATED_IMPORTED_CODE_DRIFT")


def _specification(step: dict[str, JsonValue]) -> tuple[str, str, str, str, bool]:
    """参数为固定generated步骤；返回指针/输入schema/关系/函数/允许缺nullable标志；来源或签名不符抛ValueError。"""
    matched = _SIGNATURE.fullmatch(order.text_value(step["object"]))
    if matched is None:
        raise ValueError("Q60_GENERATED_SIGNATURE_INVALID")
    function, schema, relation = matched.groups()
    if step["source"] == _MATRIX and function == _PRE_E and schema == "dayu_platform" and relation in generator._NATIVE_RELATIONS:
        return "/ordered_full_native_rows/" + relation, schema, relation, function, False
    if step["source"] == _F2 and function == _FILL:
        if (schema, relation) == ("dayu_shadow_execution", "shadow_execution_requests"):
            return "/source_rows/request_native_fields", schema, relation, function, True
        if (schema, relation) == ("dayu_platform", "shadow_orders"):
            return "/source_rows/order_before_native_fields", schema, relation, function, True
    raise ValueError("Q60_GENERATED_SOURCE_SIGNATURE_MISMATCH")


def _actions(bundle: bytes) -> tuple[list[JsonValue], tuple[bytes, ...]]:
    """参数为同字节生成bundle；返回三条语句的独立pin及真实字节，含原空白；数量/原生语法或动作种类漂移抛ValueError。"""
    spans = generator.sql_spans(bundle)
    if len(spans) != len(_ACTION_KINDS) or bundle[spans[-1].end:].strip():
        raise ValueError("Q60_GENERATED_ACTION_COUNT_DRIFT")
    pins: list[JsonValue] = []
    statements: list[bytes] = []
    for ordinal, (span, (tag, kind)) in enumerate(zip(spans, _ACTION_KINDS, strict=True), 1):
        end = len(bundle) if ordinal == len(spans) else span.end
        source = bundle[span.start:end]
        tree = pgast.parse_statement(source)
        if set(tree) != {tag}:
            raise ValueError("Q60_GENERATED_ACTION_KIND_DRIFT")
        native = pgast.record(tree[tag])
        if tag == "CreateFunctionStmt" and (native.get("replace", False) or native.get("is_procedure", False)):
            raise ValueError("Q60_GENERATED_ACTION_KIND_DRIFT")
        if tag == "GrantStmt" and native.get("is_grant", False):
            raise ValueError("Q60_GENERATED_ACTION_KIND_DRIFT")
        pins.append({"ordinal": ordinal, "kind": kind, "native_node": tag,
            "sql_selector": [span.start, end], "selector_space": "derived_sql_bundle_utf8_bytes", **_pin(source)})
        statements.append(source)
    if b"".join(statements) != bundle:
        raise ValueError("Q60_GENERATED_ACTION_COVERAGE_DRIFT")
    return pins, tuple(statements)


def _replay(root: Path) -> tuple[dict[str, JsonValue], dict[str, tuple[bytes, ...]]]:
    """参数为工作树；返回核验后manifest及内存三语句映射；源/规格/生成器/原固定body/action漂移抛异常，不执行SQL。"""
    raw = (root / _BASE).read_bytes()
    if _pin(raw) != {"bytes": _BASE_BYTES, "sha256": _BASE_SHA}:
        raise ValueError("Q60_GENERATED_BASE_DRIFT")
    base = pgast.record(json.loads(raw, object_pairs_hook=_unique, parse_constant=_constant))
    _check_generator(root)
    assets = {order.text_value(row["path"]): row for row in order.rows(base, "assets")}
    sources: dict[str, bytes] = {}
    for path in (_MATRIX, _F2):
        source = generator.read_source(root, root.parent, path)
        asset = assets[path]
        if _pin(source) != {"bytes": asset["bytes"], "sha256": asset["sha256"]}:
            raise ValueError("Q60_GENERATED_SOURCE_DRIFT:" + path)
        sources[path] = source
    steps = [row for row in order.rows(base, "steps") if order.text_value(row["id"]).startswith("generated:")]
    if len(steps) != len(_UNIT_IDS) or sorted(order.text_value(row["id"]) for row in steps) != list(_UNIT_IDS):
        raise ValueError("Q60_GENERATED_UNIT_SET_DRIFT")
    units: list[JsonValue] = []
    loaded: dict[str, tuple[bytes, ...]] = {}
    for step in sorted(steps, key=_step_identity):
        if step["object_type"] != "function" or "selector" in step:
            raise ValueError("Q60_GENERATED_STEP_KIND_DRIFT")
        pointer, schema, relation, function, nullable_default = _specification(step)
        path = order.text_value(step["source"])
        selected = select_json_value(sources[path], pointer)
        fields = generator._native_fields(selected.value, nullable_default=nullable_default)
        if path == _F2 and len(fields) != (23 if relation == "shadow_execution_requests" else 64):
            raise ValueError("Q60_GENERATED_FILL_COLUMN_COUNT_DRIFT")
        bundle = generator.native_definition(relation, fields, schema, function)
        if sha256(bundle).hexdigest() != step["sha256"]:
            raise ValueError("Q60_GENERATED_BUNDLE_DRIFT:" + order.text_value(step["id"]))
        actions, statements = _actions(bundle)
        identity = order.text_value(step["id"])
        units.append({"id": identity, "object": step["object"], "source": path,
            "specification": {"json_pointer": pointer, "source_byte_selector": [selected.start, selected.end],
                "selector_space": "source_json_specification_not_sql",
                "entry_bytes": selected.end - selected.start,
                "entry_sha256": sha256(sources[path][selected.start:selected.end]).hexdigest(), "field_count": len(fields)},
            "generation": {"schema": schema, "relation": relation, "function": function,
                "missing_nullable_allowed": nullable_default, "missing_nullable_value": False,
                "bundle_pin": _pin(bundle), "fixed_step_sha256": step["sha256"]},
            "actions": actions})
        loaded[identity] = statements
    _check_generator(root)
    if (root / _BASE).read_bytes() != raw or any(generator.read_source(root, root.parent, path) != source for path, source in sources.items()):
        raise ValueError("Q60_GENERATED_SOURCE_CHANGED_DURING_REPLAY")
    manifest: dict[str, JsonValue] = {"format": "DAYU_Q60_GENERATED_SELECTORS_V1",
        "base": {"path": _BASE, **_pin(raw)}, "generator": {"path": _GENERATOR,
            "bytes": _GENERATOR_BYTES, "sha256": _GENERATOR_SHA},
        "sources": [{"path": path, **_pin(source)} for path, source in sorted(sources.items())],
        "units": units, "unit_count": len(units), "action_count": sum(len(value) for value in loaded.values()),
        "database_access": False, "sql_executed": False, "binding_status": _STATUS, "installable": False}
    return manifest, loaded


def _step_identity(step: dict[str, JsonValue]) -> str:
    """参数为固定步骤；返回排序用精确ID，不猜生成顺序；ID非文本抛ValueError。"""
    return order.text_value(step["id"])


def build_generated_manifest(root: Path = _ROOT) -> dict[str, JsonValue]:
    """参数为工作树；返回两个源/十三规格/十三bundle/三十九action的独立pin；任何固定身份漂移抛异常，不写文件。"""
    manifest, _ = _replay(root)
    return manifest


def load_generated_units(root: Path, expected_manifest: dict[str, JsonValue]) -> dict[str, tuple[bytes, ...]]:
    """参数为工作树和外部封存manifest；返回各generated ID的三条原SQL字节；任一pin/selector/字段漂移抛ValueError。

    重新核对固定源、规格原字节、硬钉生成器与实际代码、原v1的bundle SHA及每条action；不收养新摘要，不返回已执行证明。
    """
    actual, loaded = _replay(root)
    if json.dumps(actual, sort_keys=True, separators=(",", ":"), allow_nan=False) != json.dumps(
        expected_manifest, sort_keys=True, separators=(",", ":"), allow_nan=False
    ):
        raise ValueError("Q60_GENERATED_EXPECTED_MANIFEST_DRIFT")
    return loaded


def main(argv: list[str] | None = None) -> int:
    """参数为可选CLI实参；向stdout输出manifest JSON并返回零；固定身份漂移传播异常，不写SQL或docs文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_ROOT)
    arguments = parser.parse_args(argv)
    print(json.dumps(build_generated_manifest(arguments.root), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
