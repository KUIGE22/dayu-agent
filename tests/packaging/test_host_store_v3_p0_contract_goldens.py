"""以可移植 V9 原字节和独立 stdlib oracle 核完整 P0 合同。"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import TypeAlias, cast

import pytest

import dayu.contracts.official_launcher_evidence as neutral
import dayu.host.host_store_v3_quiescence as host

pytestmark = pytest.mark.unit
_Json: TypeAlias = str | int | float | bool | None | list["_Json"] | dict[str, "_Json"]
_Record: TypeAlias = dict[str, _Json]
_ROOT = Path(__file__).parents[2]
_FIXTURE = _ROOT / "tests/fixtures/host_store_v3/p0_admission_quiescence_v1.json"
_REGISTRY = _FIXTURE.with_name("official_launcher_registry_v1.json")
_CARTESIAN = _FIXTURE.with_name("p0_admission_readback_cartesian_v1.jsonl")
_TAG = "~~~host-public-contract id=P0_HOST_PUBLIC_CONTRACT_V9\n"
_V9_SHA = "db93461f3d363facd9b4cca4fa04be0258a198b2c6369e061800073c04bbe04b"
_RAW_SHA = "2f348ac4eb6d0c575b0abf82519d2063cc7ee69c1b902ae4eb26c7c55fbdd069"
_EFFECTIVE_SHA = "ea15def879249ddd918412881a266d7e96581d15d84024188528db9cd9937029"
_RAW_ORDINARY = "8a6f75389850646456cdeea5d4e47b72c975cb478bc21bc48964c8d7624e6e10"
_STRICT_ORDINARY = "a1012a726355aab50814cd91383d9b16a67708ff50965006019ece07b3c30e08"


def _record(value: _Json) -> _Record:
    """收窄独立 JSON 对象。

    Args:
        value: 已解析值。
    Returns:
        同一对象。
    Raises:
        AssertionError: 不是字典。
    """
    assert type(value) is dict
    return value


def _text(value: _Json) -> str:
    """收窄独立 JSON 文本。

    Args:
        value: 已解析值。
    Returns:
        同一文本。
    Raises:
        AssertionError: 不是文本。
    """
    assert type(value) is str
    return value


def _wire(value: _Json) -> bytes:
    """独立规范编码，不调用生产 helper。

    Args:
        value: 合成值。
    Returns:
        排序无 LF 字节。
    Raises:
        ValueError: 非有限 JSON。
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _pairs(pairs: list[tuple[str, _Json]]) -> _Record:
    """拒绝重复键，避免 fixture 静默覆盖。

    Args:
        pairs: 解码器原键值序列。
    Returns:
        唯一键对象。
    Raises:
        AssertionError: 重复键。
    """
    assert len({key for key, _ in pairs}) == len(pairs)
    return dict(pairs)


def _load(raw: bytes) -> _Json:
    """以 stdlib 严格读取测试数据。

    Args:
        raw: UTF8 原字节。
    Returns:
        独立 JSON 值。
    Raises:
        ValueError: JSON 无效。
        AssertionError: 重复键。
    """
    return cast(_Json, json.loads(raw, object_pairs_hook=_pairs))


def _fixture() -> _Record:
    """读取可移植 fixture。

    Args:
        无。
    Returns:
        外层对象。
    Raises:
        AssertionError: 外层类型无效。
    """
    return _record(_load(_FIXTURE.read_bytes()))


def _b64(encoded: str) -> bytes:
    """解码完整无 padding base64url。

    Args:
        encoded: 冻结文本。
    Returns:
        原字节。
    Raises:
        ValueError: 文本无效。
    """
    return base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)


def _payload(name: str) -> bytes:
    """读取一个完整 payload 并核独立摘要。

    Args:
        name: 向量名字。
    Returns:
        原字节。
    Raises:
        AssertionError: 长度或摘要不符。
    """
    fixture = _fixture()
    raw = _b64(_text(fixture[name + "_b64u"]))
    assert len(raw) == fixture[name + "_bytes"]
    assert hashlib.sha256(raw).hexdigest() == fixture[name + "_sha256"]
    return raw


def _authority(preimage: str) -> dict[str, str]:
    """从 byte0 扫描唯一当前 V9 owner 并拒绝重复字段。

    Args:
        preimage: 带围栏精确文本。
    Returns:
        当前冻结字段。
    Raises:
        AssertionError: tag、身份或字段集合无效。
    """
    assert preimage.startswith(_TAG) and preimage.endswith("~~~\n")
    assert preimage.count("~~~host-public-contract") == 1
    assert preimage.count("~~~public-signatures") == 0
    assert preimage.count("~~~") == 2
    body = preimage[len(_TAG):-4].encode()
    assert len(body) == 144656 and len(body.splitlines()) == 385
    assert hashlib.sha256(body).hexdigest() == _V9_SHA
    rows = [line.split("=", 1) for line in body.decode().splitlines()]
    assert all(len(row) == 2 for row in rows)
    assert len({row[0] for row in rows}) == 385
    return {row[0]: row[1] for row in rows}


def _preimage() -> str:
    """取得已明确本地 schema 的 authority 载体。

    Args:
        无。
    Returns:
        唯一 tagged 文本。
    Raises:
        AssertionError: 载体结构无效。
    """
    blocks = _record(_record(_fixture()["metadata"])["authority_blocks"])
    assert set(blocks) == {"P0_HOST_PUBLIC_CONTRACT_V9"}
    block = _record(blocks["P0_HOST_PUBLIC_CONTRACT_V9"])
    assert block["source_design_sha256"] == "89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81"
    return _text(block["tagged_preimage"])


def test_unique_portable_authority_and_ordered_projections() -> None:
    """当前合同只能由唯一完整原块及精确有序投影定义。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原块或投影漂移。
    """
    preimage = _preimage()
    authority = _authority(preimage)
    assert authority["contract.schema"] == "P0_HOST_PUBLIC_CONTRACT_V9"
    body = preimage[len(_TAG):-4]
    for prefix, lines, size, digest in (
        ("neutral.", 36, 5911, "d4e578dd4f8ddae44ffdaf9447d111e4b79055a85e999382c8bac68c365d596c"),
        ("host.", 243, 104860, "43e50c1ede9f5e4f0baa2ccb3e88787ef9f4cc9071ff15f0344f070941d59be9"),
    ):
        projection = "".join(line for line in body.splitlines(keepends=True) if line.startswith(prefix)).encode()
        assert (len(projection.splitlines()), len(projection), hashlib.sha256(projection).hexdigest()) == (lines, size, digest)


@pytest.mark.parametrize("mutation", ("duplicate_tag", "extra_owner", "missing_tag", "duplicate_key", "undefined_golden", "extra_key"))
def test_authority_oracle_rejects_independent_mutants(mutation: str) -> None:
    """原块扫描不能接受多 owner、未知 golden 或静默覆盖。

    Args:
        mutation: 独立 source 变异。
    Returns:
        无。
    Raises:
        AssertionError: 错误源未拒绝。
    """
    original = _preimage()
    candidates = {
        "duplicate_tag": original + original,
        "extra_owner": original + "~~~public-signatures id=OTHER\nx=y\n~~~\n",
        "missing_tag": original.replace(_TAG, "", 1),
        "duplicate_key": original.replace("contract.version=9\n", "contract.version=9\ncontract.version=9\n"),
        "undefined_golden": original.replace("golden.begin.bytes=455", "golden.undefined.bytes=455"),
        "extra_key": original.replace("contract.version=9\n", "contract.version=9\ncontract.undefined=1\n"),
    }
    with pytest.raises(AssertionError):
        _authority(candidates[mutation])


def _annotation(node: ast.expr, aliases: dict[str, ast.expr], *, literal: bool = False) -> str:
    """独立标准化有限合同 annotation，不求值生产类型。

    Args:
        node: 原 AST 类型。
        aliases: 本文件有限 TypeAlias。
        literal: 当前是否是 Literal 值。
    Returns:
        可比较类型语法。
    Raises:
        AssertionError: 出现不支持的类型表达式。
    """
    if isinstance(node, ast.Name):
        if node.id in aliases:
            return _annotation(aliases[node.id], aliases)
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value if literal else _annotation(ast.parse(node.value, mode="eval").body, aliases)
        return "None" if node.value is None else "..." if node.value is Ellipsis else str(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _annotation(node.left, aliases) + "|" + _annotation(node.right, aliases)
    if isinstance(node, ast.Subscript):
        name = _annotation(node.value, aliases)
        values = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        separator = "|" if name == "Literal" else ","
        return name + "[" + separator.join(sorted(_annotation(item, aliases, literal=True) for item in values) if name == "Literal" else (_annotation(item, aliases) for item in values)) + "]"
    raise AssertionError(ast.dump(node))


def _expected_type(text: str) -> str:
    """消去冻结字段格式标记，保留 nullability 和 Literal。

    Args:
        text: V9 类型语法。
    Returns:
        独立标准类型文本。
    Raises:
        无。
    """
    normalized = text.replace("!", "").replace("str[lowerhex64]", "str").replace("bytes16", "bytes").replace("|null", "|None")
    for literal in re.findall(r"Literal\[([^]]+)\]", normalized):
        normalized = normalized.replace("Literal[" + literal + "]", "Literal[" + "|".join(sorted(literal.split("|"))) + "]")
    return normalized


def _split_arguments(text: str) -> list[str]:
    """按括号深度切开 V9 参数，不错误拆泛型逗号。

    Args:
        text: 冻结参数串。
    Returns:
        原序参数。
    Raises:
        AssertionError: 括号不平衡。
    """
    depth = 0
    result: list[str] = []
    start = 0
    for index, char in enumerate(text + ","):
        depth += (char == "[") - (char == "]")
        assert depth >= 0
        if char == "," and depth == 0:
            result.append(text[start:index])
            start = index + 1
    assert depth == 0
    return [item for item in result if item]


def _signature_arg(argument: ast.arg, aliases: dict[str, ast.expr]) -> ast.arg:
    """保留参数名和缺注解事实，仅标准化有限类型表达式。

    Args:
        argument: 真实或冻结参数。
        aliases: 当前source的有限type aliases。
    Returns:
        可结构比较的参数，不忽略未标注参数。
    Raises:
        AssertionError: 类型表达式非法。
    """
    annotation = None if argument.annotation is None else ast.Constant(value=_annotation(argument.annotation, aliases))
    return ast.arg(arg=argument.arg, annotation=annotation, type_comment=argument.type_comment)


def _signature_arguments(arguments: ast.arguments, aliases: dict[str, ast.expr]) -> str:
    """比较全部参数kind和default，不把posonly或variadic过滤掉。

    Args:
        arguments: 完整AST arguments。
        aliases: 当前source的有限type aliases。
    Returns:
        保留posonly/ordinary/kwonly/vararg/kwarg/default的结构文本。
    Raises:
        AssertionError: annotation不在有限类型语法内。
    """
    normalized = ast.arguments(
        posonlyargs=[_signature_arg(argument, aliases) for argument in arguments.posonlyargs],
        args=[_signature_arg(argument, aliases) for argument in arguments.args],
        vararg=None if arguments.vararg is None else _signature_arg(arguments.vararg, aliases),
        kwonlyargs=[_signature_arg(argument, aliases) for argument in arguments.kwonlyargs],
        kw_defaults=arguments.kw_defaults,
        kwarg=None if arguments.kwarg is None else _signature_arg(arguments.kwarg, aliases),
        defaults=arguments.defaults,
    )
    return ast.dump(normalized)


def _signature_matches(
    function: ast.FunctionDef, arguments: str, returns: str,
    aliases: dict[str, ast.expr], *, protocol: bool = False,
) -> bool:
    """从冻结调用形状构造独立AST；Protocol显式保留惯例self。

    Args:
        function: 当前函数或Protocol方法。
        arguments: V9打印参数串，不含括号。
        returns: V9返回类型。
        aliases: 当前source有限aliases。
        protocol: 是否添加Protocol声明惯例的required self。
    Returns:
        完整调用shape与返回型相等时True。
    Raises:
        AssertionError: 冻结声明或annotation不合法。
    """
    declaration = _expected_type(arguments)
    if protocol:
        declaration = "self," + declaration if declaration else "self"
    expected = ast.parse("def contract(" + declaration + "):\n    pass\n").body[0]
    assert isinstance(expected, ast.FunctionDef)
    return (
        _signature_arguments(function.args, aliases) == _signature_arguments(expected.args, {})
        and function.returns is not None
        and _annotation(function.returns, aliases) == _expected_type(returns)
    )


def _surface_errors(source: str, prefix: str, authority: dict[str, str]) -> list[str]:
    """逐符号核有序 exports、DTO、Protocol、signature 和枚举。

    Args:
        source: 只解析、不执行的 source。
        prefix: 当前中立或 Host owner。
        authority: 原 V9 表。
    Returns:
        独立错误列表。
    Raises:
        AssertionError: 合同字段缺失。
    """
    tree = ast.parse(source)
    definitions = {node.name: node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))}
    aliases = {node.target.id: node.value for node in tree.body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None and isinstance(node.annotation, ast.Name) and node.annotation.id == "TypeAlias"}
    aliases.update({target.id: node.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name) and node.value.value.id == "Literal" for target in node.targets if isinstance(target, ast.Name)})
    exported = [node for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)]
    errors: list[str] = []
    expected_exports = authority[prefix + ".__all__"].split(",")
    if len(exported) != 1 or list(ast.literal_eval(exported[0].value)) != expected_exports:
        errors.append("EXPORTS")
    for key, value in authority.items():
        if not key.startswith(prefix + "."):
            continue
        parts = key.split(".")
        if len(parts) != 3 or parts[1] not in ("dto", "signature", "protocol", "enum", "exception"):
            continue
        category, name = parts[1:]
        node = definitions.get(name)
        if node is None:
            errors.append("UNDEFINED:" + name)
            continue
        if category == "signature":
            assert isinstance(node, ast.FunctionDef)
            arguments, returns = value.rsplit("->", 1)
            if not _signature_matches(node, arguments[1:-1], returns, aliases):
                errors.append("SIGNATURE:" + name)
        elif isinstance(node, ast.ClassDef) and category == "dto":
            fields = [(item.target.id, _annotation(item.annotation, aliases)) for item in node.body if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)]
            field_text = value.split(";constructor", 1)[0]
            if field_text.startswith("@final;"):
                field_text = field_text.removeprefix("@final;dataclass_frozen_slots_kw_only;")
            expected_fields = [_expected_type(item) for item in field_text.split(";") if ":" in item]
            if [name + ":" + annotation for name, annotation in fields] != expected_fields:
                errors.append("DTO:" + name)
            flags = {kw.arg: ast.literal_eval(kw.value) for deco in node.decorator_list if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Name) and deco.func.id == "dataclass" for kw in deco.keywords}
            if not all(flags.get(flag) is True for flag in ("frozen", "slots", "kw_only")) or any(isinstance(item, ast.AnnAssign) and item.value is not None for item in node.body):
                errors.append("DTO_SHAPE:" + name)
        elif isinstance(node, ast.ClassDef) and category == "enum":
            values = [ast.literal_eval(item.value) for item in node.body if isinstance(item, ast.Assign)]
            if values != value.split(","):
                errors.append("ENUM:" + name)
        elif isinstance(node, ast.ClassDef) and category == "protocol":
            methods = {item.name: item for item in node.body if isinstance(item, ast.FunctionDef)}
            expected_methods = [part for part in value.split(";") if "->" in part]
            if set(methods) != {part.split("(", 1)[0] for part in expected_methods}:
                errors.append("PROTOCOL_METHODS:" + name)
            for method_text in expected_methods:
                method_name, remainder = method_text.split("(", 1)
                arguments, returns = remainder.rsplit(")->", 1)
                method = methods.get(method_name)
                if method is None:
                    continue
                if not _signature_matches(method, arguments, returns, aliases, protocol=True):
                    errors.append("PROTOCOL_SIGNATURE:" + name + "." + method_name)
        elif isinstance(node, ast.ClassDef) and category == "exception":
            properties = {item.name: item for item in node.body if isinstance(item, ast.FunctionDef) and any(isinstance(deco, ast.Name) and deco.id == "property" for deco in item.decorator_list)}
            for field in value.split(";"):
                field_name, annotation = field.removesuffix("!").split(":", 1)
                method = properties.get(field_name)
                if method is None or method.returns is None or _annotation(method.returns, aliases) != _expected_type(annotation):
                    errors.append("ERROR_FIELD:" + name + "." + field_name)
    for name in expected_exports:
        if not any(key in authority for key in (prefix + ".dto." + name, prefix + ".enum." + name, prefix + ".protocol." + name, prefix + ".exception." + name, prefix + ".signature." + name, prefix + ".constant." + name)):
            errors.append("UNDEFINED_EXPORT_OWNER:" + name)
    return errors


def test_complete_host_and_neutral_surfaces_against_independent_v9() -> None:
    """整个63/15 public surface都必须由当前原块解释。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一字段或签名漂移。
    """
    authority = _authority(_preimage())
    for prefix, path, count in (("host", host.__file__, 63), ("neutral", neutral.__file__, 15)):
        assert path is not None
        assert len(authority[prefix + ".__all__"].split(",")) == count
        assert _surface_errors(Path(path).read_text(), prefix, authority) == []


@pytest.mark.parametrize("prefix,owner,mutation", (
    ("host", "encode_host_store_connection_admission_request_v1", "vararg"),
    ("host", "encode_host_store_connection_admission_request_v1", "kwarg"),
    ("host", "build_host_store_official_legacy_admission_request_v1", "posonly_default"),
    ("host", "resolve_host_store_maintenance_scope", "default"),
    ("host", "HostStoreTrustedAdmissionUtcClockV1.now_utc_us", "kwarg"),
    ("host", "encode_host_store_connection_admission_request_v1", "posonly"),
    ("host", "encode_host_store_connection_admission_request_v1", "untyped_extra"),
    ("host", "encode_host_store_connection_admission_request_v1", "untyped_kwarg"),
    ("host", "build_host_store_maintenance_marker_v1", "keyword_default"),
    ("host", "HostStoreTrustedAdmissionUtcClockV1.now_utc_us", "vararg"),
    ("host", "HostStoreTrustedAdmissionUtcClockV1.now_utc_us", "missing_self"),
    ("host", "HostStoreTrustedInternalAdmissionVerifierV1.verify", "keyword_to_ordinary"),
    ("host", "HostStoreTrustedInternalAdmissionVerifierV1.verify", "untyped_extra"),
    ("neutral", "encode_official_launcher_registry_snapshot_v1", "kwarg"),
    ("neutral", "encode_official_launcher_registry_snapshot_v1", "vararg"),
    ("neutral", "build_official_launcher_registry_snapshot_v1", "keyword_default"),
    ("neutral", "HostStoreQuiescenceMonotonicClockV1.wait_until_monotonic_ns", "kwarg"),
))
def test_c2_m1_exact_signature_rejects_parameter_kinds_defaults_and_protocol_shapes(
    prefix: str, owner: str, mutation: str,
) -> None:
    """原五反例与相邻形状变异都只解析AST，合法完整surface保持通过。

    Args:
        prefix: Host或neutral冻结owner。
        owner: 精确公开函数或Protocol方法。
        mutation: 合成参数kind/default变更。
    Returns:
        无。
    Raises:
        AssertionError: 不符V9的shape被接受。
    """
    module_path = host.__file__ if prefix == "host" else neutral.__file__
    assert module_path is not None
    source = Path(module_path).read_text()
    authority = _authority(_preimage())
    assert _surface_errors(source, prefix, authority) == []
    tree = ast.parse(source)
    class_name, separator, method_name = owner.partition(".")
    declaration = next(node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name == class_name)
    if separator:
        assert isinstance(declaration, ast.ClassDef)
        function = next(node for node in declaration.body if isinstance(node, ast.FunctionDef) and node.name == method_name)
    else:
        assert isinstance(declaration, ast.FunctionDef)
        function = declaration
    typed_extra = ast.arg(arg="extra", annotation=ast.Name(id="str", ctx=ast.Load()))
    if mutation == "vararg":
        function.args.vararg = typed_extra
    elif mutation == "kwarg":
        function.args.kwarg = typed_extra
    elif mutation == "posonly_default":
        function.args.posonlyargs.append(typed_extra)
        function.args.defaults.append(ast.Constant(value="SYNTHETIC"))
    elif mutation == "default":
        function.args.defaults.append(ast.Constant(value="/SYNTHETIC_AST_ONLY"))
    elif mutation == "posonly":
        function.args.posonlyargs.append(function.args.args.pop(0))
    elif mutation == "untyped_extra":
        function.args.args.append(ast.arg(arg="extra", annotation=None))
    elif mutation == "untyped_kwarg":
        function.args.kwarg = ast.arg(arg="extra", annotation=None)
    elif mutation == "keyword_default":
        name = "created_at_utc_us" if prefix == "host" else "generation"
        index = next(index for index, argument in enumerate(function.args.kwonlyargs) if argument.arg == name)
        function.args.kw_defaults[index] = ast.Constant(value=1)
    elif mutation == "missing_self":
        assert function.args.args.pop(0).arg == "self"
    elif mutation == "keyword_to_ordinary":
        function.args.args.append(function.args.kwonlyargs.pop(0))
        function.args.kw_defaults.pop(0)
    else:
        raise AssertionError(mutation)
    errors = _surface_errors(ast.unparse(tree), prefix, authority)
    expected = "PROTOCOL_SIGNATURE:" + owner if separator else "SIGNATURE:" + owner
    assert expected in errors


def _root(domain: str, rows: list[_Json]) -> str:
    """独立实现 u32 大端长度帧根。

    Args:
        domain: 冻结域。
        rows: 已排序规范行。
    Returns:
        内容摘要。
    Raises:
        ValueError: 行不可规范编码。
    """
    raw = domain.encode() + b"\0" + struct.pack(">I", len(rows))
    for row in rows:
        wire = _wire(row)
        raw += struct.pack(">I", len(wire)) + wire
    return hashlib.sha256(raw).hexdigest()


def _roundtrip(name: str, raw: bytes) -> bytes:
    """以明确 public owner 执行已有 codec，不反射选 callable。

    Args:
        name: 冻结 payload 名。
        raw: 原始 bytes。
    Returns:
        公有 codec 重新编码结果。
    Raises:
        ValueError: 规范或语义失败。
    """
    if name in ("official_request", "trusted_request"):
        return host.encode_host_store_connection_admission_request_v1(host.decode_host_store_connection_admission_request_v1(raw))
    if name == "trusted_admission_readback":
        return host.encode_host_store_connection_admission_readback_v1(host.decode_host_store_connection_admission_readback_v1(raw))
    if name == "marker":
        return host.encode_host_store_maintenance_marker_v1(host.decode_host_store_maintenance_marker_v1(raw))
    if name == "marker_removal_intent":
        return host.encode_host_store_maintenance_marker_removal_intent_v1(host.decode_host_store_maintenance_marker_removal_intent_v1(raw))
    if name == "marker_removal_readback":
        return host.encode_host_store_maintenance_marker_removal_readback_v1(host.decode_host_store_maintenance_marker_removal_readback_v1(raw))
    if name in ("launcher_snapshot", "nonempty_launcher_snapshot"):
        return neutral.encode_official_launcher_registry_snapshot_v1(neutral.decode_official_launcher_registry_snapshot_v1(raw))
    if name in ("quiescence_request", "nonempty_quiescence_request"):
        return host.encode_host_store_legacy_writer_quiescence_request_v1(host.decode_host_store_legacy_writer_quiescence_request_v1(raw))
    if name in ("quiescence_readback", "nonempty_quiescence_readback"):
        return host.encode_host_store_legacy_writer_quiescence_v1(host.decode_host_store_legacy_writer_quiescence_v1(raw))
    if name == "begin":
        return host.encode_host_store_legacy_writer_quiescence_begin_v1(host.decode_host_store_legacy_writer_quiescence_begin_v1(raw))
    if name == "sample1_continuation":
        return host.encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(host.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(raw))
    if name == "sample2_continuation":
        return host.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(host.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(raw))
    raise AssertionError(name)


def test_all_25_exact_payloads_and_independent_semantic_hashes() -> None:
    """每个完整向量都核原字节、字段、摘要及其实际 codec owner。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任何向量未覆盖或内容漂移。
    """
    authority = _authority(_preimage())
    names = authority["golden.full_bytes_location"].split(":fields_", 1)[1].split(",")
    assert len(names) == len(set(names)) == 25
    assert {key for key in _fixture() if key.endswith("_b64u")} == set(names)
    bespoke = {"scope_custom_a", "scope_custom_b", "scope_custom_a_existing", "marker_publish_readback", "trusted_verifier_readback", "nonempty_observation_row"}
    matrices = {"trusted_admission_temporal_partition": "host.admission_temporal_partition", "scope_factory_raw_lexical_matrix": "host.scope.lexical_fixture", "scope_path_limit_matrix": "host.scope.path_limit_fixture"}
    key_names = {"official_request": "admission_request", "trusted_request": "admission_request", "trusted_admission_readback": "admission_readback", "official_readback": "admission_readback", "marker_publish_readback": "marker_readback", "scope_custom_a": "scope", "scope_custom_b": "scope", "scope_custom_a_existing": "scope", "begin": "quiescence_begin", "sample1_continuation": "quiescence_sample1_continuation", "sample2_continuation": "quiescence_sample2_continuation"}
    hashes = {"official_request": "canonical_request_sha256", "trusted_request": "canonical_request_sha256", "marker": "marker_sha256", "marker_removal_intent": "intent_sha256", "marker_removal_readback": "completion_sha256", "launcher_snapshot": "canonical_snapshot_sha256", "nonempty_launcher_snapshot": "canonical_snapshot_sha256", "quiescence_request": "canonical_request_sha256", "nonempty_quiescence_request": "canonical_request_sha256", "quiescence_readback": "record_sha256", "nonempty_quiescence_readback": "record_sha256", "begin": "begin_sha256", "sample1_continuation": "continuation_sha256", "sample2_continuation": "continuation_sha256"}
    for field in names:
        name = field.removesuffix("_b64u")
        raw = _payload(name)
        prefix = "golden." + name if name not in matrices else matrices[name]
        assert _b64(authority[prefix + ".b64u"]) == raw
        if name in matrices:
            digest, count, size = authority[prefix + ".identity"].split("/")
            assert (hashlib.sha256(raw).hexdigest(), len(raw.splitlines()), len(raw)) == (digest, int(count), int(size))
            for line in raw.splitlines():
                assert _wire(_load(line)) == line
            continue
        assert int(authority[prefix + ".bytes"]) == len(raw)
        assert authority[prefix + ".sha256"] == hashlib.sha256(raw).hexdigest()
        value = _record(_load(raw))
        assert _wire(value) == raw
        logical = key_names.get(name, name.removeprefix("nonempty_"))
        key = ("neutral.keys.snapshot" if "launcher_snapshot" in name else "neutral.keys.observation" if name == "nonempty_observation_row" else "host.keys." + logical)
        assert list(value) == authority[key].split(",")
        if name in hashes:
            hash_field = hashes[name]
            domain = b""
            computed = hashlib.sha256(domain + _wire({k: v for k, v in value.items() if k != hash_field})).hexdigest()
            assert value[hash_field] == computed, name
            assert authority[prefix + ".semantic_sha256"] == computed
        if name == "official_readback":
            assert len(_text(value["scope_sha256"])) == 67
            with pytest.raises(host.HostStoreConnectionAdmissionDenied, match="READBACK_MARKER_SCOPE_MISMATCH"):
                host.decode_host_store_connection_admission_readback_v1(raw)
            value["scope_sha256"] = "6" * 64
            strict = _wire(value)
            assert len(strict) == 279 and hashlib.sha256(strict).hexdigest() == _STRICT_ORDINARY
            assert host.encode_host_store_connection_admission_readback_v1(host.decode_host_store_connection_admission_readback_v1(strict)) == strict
        elif name not in bespoke:
            assert _roundtrip(name, raw) == raw


def _effective_rows(raw: bytes) -> bytes:
    """只投影唯一已裁决的 row0 readback 摘要。

    Args:
        raw: 原 JSONL 字节。
    Returns:
        严格 positive 投影。
    Raises:
        AssertionError: 原行或差异集合超范围。
    """
    rows = [_record(_load(line)) for line in raw.splitlines()]
    assert rows[0]["expected_pipeline_readback_sha256"] == _RAW_ORDINARY
    effective = [dict(row) for row in rows]
    effective[0]["expected_pipeline_readback_sha256"] = _STRICT_ORDINARY
    differences = [(index, key) for index, (left, right) in enumerate(zip(rows, effective, strict=True)) for key in left if left[key] != right[key]]
    assert differences == [(0, "expected_pipeline_readback_sha256")]
    return b"".join(_wire(row) + b"\n" for row in effective)


def _generator_allowed(source: str) -> bool:
    """独立限制冻结 generator 到已知 stdlib imports。

    Args:
        source: 待解析代码。
    Returns:
        仅独立固定 import 是否成立。
    Raises:
        SyntaxError: 不可解析代码。
    """
    imports = [node for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Import, ast.ImportFrom))]
    return len(imports) == 1 and isinstance(imports[0], ast.Import) and [alias.name for alias in imports[0].names] == ["hashlib", "json", "sys"]


def test_frozen_stdlib_generator_and_exact_cartesian_partition() -> None:
    """重跑原 generator，独立核1944行轴、计数、唯一差异和原摘要。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: generator、行分区或投影错误。
    """
    authority = _authority(_preimage())
    generator = _b64(authority["host.admission_cartesian_fixture.generator_b64u"])
    assert len(generator) == 5382 and hashlib.sha256(generator).hexdigest() == "4fa041ef695a379680ebf1432209c6a0db6c383dadeb4bc213c401753ae4c41c"
    assert _generator_allowed(generator.decode())
    result = subprocess.run([sys.executable, "-I", "-c", generator.decode()], capture_output=True, timeout=20, check=False)
    assert result.returncode == 0 and result.stderr == b""
    raw = _CARTESIAN.read_bytes()
    assert result.stdout == raw
    assert len(raw) == 1530377 and hashlib.sha256(raw).hexdigest() == _RAW_SHA
    effective = _effective_rows(raw)
    assert len(effective) == len(raw) and hashlib.sha256(effective).hexdigest() == _EFFECTIVE_SHA
    rows = [_record(_load(line)) for line in raw.splitlines()]
    assert len(rows) == 1944
    axes = ("request_kind", "decision", "request_hash_relation", "scope_relation", "marker_case", "verifier_case")
    sizes = (2, 2, 3, 2, 9, 9)
    for index, row in enumerate(rows):
        assert row["row_id"] == index and type(row["row_id"]) is int
        assert list(row) == authority["host.admission_cartesian_fixture.row_keys_sorted"].split(",")
        assert _wire(row) + b"\n" == raw.splitlines(keepends=True)[index]
        stride = 1944
        for axis, size in zip(axes, sizes, strict=True):
            stride //= size
            assert row[axis] == authority["host.admission_cartesian_fixture.axis." + axis].split(",")[(index // stride) % size]
        assert row["trusted_time_case"] == ("NOT_CALLED" if row["request_kind"] == "OFFICIAL_LEGACY" else "WITHIN")
        for key, value in row.items():
            if key == "row_id" or key.endswith("_calls"):
                assert type(value) is int and value in (range(1944) if key == "row_id" else (0, 1))
            elif key.endswith(("_code", "_detail", "_sha256", "_decision")):
                assert value is None or type(value) is str
            else:
                assert type(value) is str
    assert [row["row_id"] for row in rows if row["expected_pipeline_status"] == "SUCCESS"] == [0, 1640]
    assert sum(row["expected_pipeline_status"] == "ERROR" for row in rows) == 1942
    assert sum(row["marker_case"] in ("ACTIVE_SCOPE_AND_PHASE_MISMATCH", "INACTIVE_SCOPE_AND_CUTOVER_MISMATCH") and row["verifier_case"] == "WRONG_KIND_AND_HASH" for row in rows) == 48


def test_generator_and_projection_reject_independent_mutants() -> None:
    """不得以新生产依赖、额外投影或替换原JSONL绕过独立证据。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原始独立约束被放宽。
    """
    authority = _authority(_preimage())
    generator = _b64(authority["host.admission_cartesian_fixture.generator_b64u"]).decode()
    assert not _generator_allowed(generator + "\nimport dayu\n")
    assert not _generator_allowed(generator.replace("import hashlib,json,sys", "from dayu import hash_helper"))
    raw = _CARTESIAN.read_bytes()
    with pytest.raises(AssertionError):
        _effective_rows(_effective_rows(raw))
    with pytest.raises(AssertionError):
        _pairs([("duplicate", 1), ("duplicate", 2)])


def test_registry_synthetic_process_and_three_fd_roles_have_independent_roots() -> None:
    """当前中立数据包含空、PROCESS与三FD角色，不混用旧七行schema。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 行、计数、根或实际codec不符。
    """
    fixture = _record(_load(_REGISTRY.read_bytes()))
    assert fixture["metadata"] == _fixture()["metadata"]
    snapshots = _record(fixture["snapshots"])
    assert set(snapshots) == {"EMPTY", "PROCESS", "HOST_STORE_SQLITE", "HOST_STORE_WAL", "HOST_STORE_SHM"}
    for name, value in snapshots.items():
        snapshot = _record(value)
        members = snapshot["members"]
        assert isinstance(members, list)
        assert snapshot["member_count"] == len(members)
        for member_value in members:
            member = _record(member_value)
            observations = member["observations"]
            assert isinstance(observations, list)
            assert observations == sorted(observations, key=_wire)
            assert len({_wire(row) for row in observations}) == len(observations)
            processes = [row for row in observations if _record(row)["kind"] == "PROCESS"]
            assert member["process_count"] == len(processes) == 1
            assert member["evidence_count"] == len(observations)
            assert member["process_root_sha256"] == _root("DAYU_OFFICIAL_LAUNCHER_PROCESS_ROOT_V1", processes)
            assert member["evidence_root_sha256"] == _root("DAYU_OFFICIAL_LAUNCHER_EVIDENCE_ROOT_V1", observations)
            for row_value in observations:
                row = _record(row_value)
                assert row["launcher_id"] == member["launcher_id"] and row["pid"] == 1234
                if row["kind"] == "HOST_STORE_FD":
                    assert row["fd_role"] == name and type(row["fd"]) is int
        assert snapshot["member_root_sha256"] == _root("DAYU_OFFICIAL_LAUNCHER_MEMBER_ROOT_V1", members)
        assert snapshot["canonical_snapshot_sha256"] == hashlib.sha256(_wire({key: field for key, field in snapshot.items() if key != "canonical_snapshot_sha256"})).hexdigest()
        raw = _wire(snapshot)
        decoded = neutral.decode_official_launcher_registry_snapshot_v1(raw)
        assert neutral.encode_official_launcher_registry_snapshot_v1(decoded) == raw
        rebuilt = neutral.build_official_launcher_registry_snapshot_v1(os_family=decoded.os_family, generation=decoded.generation, discovery_source_count=decoded.discovery_source_count, discovery_source_root_sha256=decoded.discovery_source_root_sha256, members=decoded.members)
        assert neutral.encode_official_launcher_registry_snapshot_v1(rebuilt) == raw
    assert _wire(snapshots["EMPTY"]) == _payload("launcher_snapshot")
    assert _wire(snapshots["PROCESS"]) == _payload("nonempty_launcher_snapshot")


@pytest.mark.parametrize("mutation", ("export", "dto_type", "dto_default", "dto_flags", "signature", "protocol", "enum", "error"))
def test_surface_oracle_rejects_independent_ast_mutants(mutation: str) -> None:
    """直接变异source字符串，覆盖独立oracle各字段边界。

    Args:
        mutation: 合成变异种类。
    Returns:
        无。
    Raises:
        AssertionError: 定向错误未发现。
    """
    assert host.__file__ is not None
    source = Path(host.__file__).read_text()
    replacements = {
        "export": ("'HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1',", "'UndefinedOwner',"),
        "dto_type": ("canonical_db_path: Path", "canonical_db_path: str"),
        "dto_default": ("canonical_db_path: Path", 'canonical_db_path: Path = Path("/poison")'),
        "dto_flags": ("@dataclass(frozen=True, slots=True, kw_only=True)", "@dataclass(frozen=False, slots=True, kw_only=True)"),
        "signature": ("def encode_host_store_connection_admission_request_v1(request: HostStoreConnectionAdmissionRequestV1) -> bytes:", "def encode_host_store_connection_admission_request_v1(request: str) -> bytes:"),
        "protocol": ("def now_utc_us(self) -> int:", "def now_utc_us(self, extra: str) -> int:"),
        "enum": ('OFFICIAL_LEGACY = "OFFICIAL_LEGACY"', 'OFFICIAL_LEGACY = "POISON"'),
        "error": ("'TRUSTED_CLOCK_REQUIRED',", "'UNDEFINED_DETAIL',"),
    }
    before, after = replacements[mutation]
    assert before in source
    poison = source.replace(before, after, 1)
    assert _surface_errors(poison, "host", _authority(_preimage()))


@pytest.mark.parametrize("name", ("official_request", "trusted_request", "trusted_admission_readback", "marker", "marker_removal_intent", "marker_removal_readback", "launcher_snapshot", "nonempty_launcher_snapshot", "quiescence_request", "quiescence_readback", "begin", "sample1_continuation", "sample2_continuation"))
def test_real_codecs_reject_complete_field_and_wire_mutants(name: str) -> None:
    """每个生产codec逐字段及完整wire拒绝独立恶意变异。

    Args:
        name: 实际codec拥有的完整golden。
    Returns:
        无。
    Raises:
        AssertionError: 变异字段或非规范wire未拒绝。
    """
    raw = _payload(name)
    value = _record(_load(raw))
    errors = (ValueError, host.HostStoreConnectionAdmissionDenied, host.HostStoreMaintenancePersistenceError, neutral.OfficialLauncherEvidenceError)
    for key in value:
        missing = dict(value)
        del missing[key]
        poison = dict(value)
        poison[key] = {"undefined_type": True}
        for wire in (_wire(missing), _wire(poison)):
            with pytest.raises(errors):
                _roundtrip(name, wire)
    extra = dict(value)
    extra["undefined_extra"] = None
    duplicate = raw[:-1] + b',' + _wire({next(iter(value)): value[next(iter(value))]})[1:]
    reversed_wire = json.dumps(dict(reversed(list(value.items()))), separators=(",", ":")).encode()
    for wire in (_wire(extra), duplicate, reversed_wire, raw + b"\n", b"\xef\xbb\xbf" + raw):
        with pytest.raises(errors):
            _roundtrip(name, wire)


def _frames(domain: str, parts: list[str]) -> str:
    """独立实现scope域帧，不读取生产常量或helper。

    Args:
        domain: 冻结域。
        parts: 精确UTF8字段。
    Returns:
        小写SHA256。
    Raises:
        ValueError: 字段无法编码。
    """
    raw = domain.encode() + b"\0"
    for part in parts:
        payload = part.encode()
        raw += struct.pack(">I", len(payload)) + payload
    return hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("name,parent,ino,existing", (("scope_custom_a", "/safe/custom-a", 1001, False), ("scope_custom_b", "/safe/custom-b", 1002, False), ("scope_custom_a_existing", "/safe/custom-a", 1001, True)))
def test_scope_goldens_independently_rebuild_every_identity(name: str, parent: str, ino: int, existing: bool) -> None:
    """三scope的字节来源为独立域帧，而不是生产resolver输出。

    Args:
        name: 向量。
        parent: 独立固定父目录。
        ino: 独立固定父inode。
        existing: 是否观察真实定义的synthetic leaf。
    Returns:
        无。
    Raises:
        AssertionError: 任何完整字段不同。
    """
    parent_sha = _frames("DAYU_HOST_STORE_PARENT_IDENTITY_V1", [parent, "501", "20", "42", str(ino), "DIRECTORY", "0700"])
    slot = _frames("DAYU_HOST_STORE_DATABASE_SLOT_V1", [parent_sha, parent, "host.sqlite3", "501", "20"])
    observation = _frames("DAYU_HOST_STORE_DATABASE_EXISTING_V1", [slot, "42", "2001", "501", "20", "0600", "1", "REGULAR"]) if existing else _frames("DAYU_HOST_STORE_DATABASE_ABSENT_V1", [slot])
    scope = _frames("DAYU_HOST_STORE_MAINTENANCE_SCOPE_V2", [slot])
    basename = ".dayu-host-store-v3-maintenance-" + scope + ".json"
    expected: _Record = {"canonical_db_path": parent + "/host.sqlite3", "canonical_parent_path": parent, "database_state": "EXISTING" if existing else "ABSENT", "expected_uid": 501, "expected_gid": 20, "parent_st_dev": 42, "parent_st_ino": ino, "parent_mode": 448, "parent_identity_sha256": parent_sha, "leaf_name": "host.sqlite3", "database_slot_identity_sha256": slot, "database_observation_identity_sha256": observation, "marker_basename": basename, "marker_path": parent + "/" + basename, "scope_sha256": scope}
    assert _wire(expected) == _payload(name)


def test_noncodec_dto_goldens_have_explicit_literal_values() -> None:
    """无独立public codec的publish/verifier/row仍核完整字段和值。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 完整DTO投影不同。
    """
    scope = _record(_load(_payload("scope_custom_a")))
    expected_publish: _Record = {"scope_sha256": scope["scope_sha256"], "marker_path": scope["marker_path"], "marker_sha256": "a" * 64, "marker_size": 889, "marker_st_dev": 42, "marker_st_ino": 2001, "marker_uid": 501, "marker_gid": 20, "marker_mode": 384, "marker_nlink": 1, "disposition": "PUBLISHED"}
    expected_verifier: _Record = {"request_kind": "CUTOVER_TRUSTED_INTERNAL", "canonical_request_sha256": "1d597262eb8d34f257d0473acc83d9a13fdda3ebaa1954c2e0c12e1e15c9ebdf", "scope_sha256": "6" * 64, "marker_sha256": "7" * 64, "verifier_build_sha256": "8" * 64, "decision": "TRUSTED_INTERNAL_ACCEPTED"}
    expected_row: _Record = {"kind": "PROCESS", "launcher_id": "1" * 64, "pid": 1234, "process_start_identity_sha256": "2" * 64, "fd": None, "fd_role": None, "st_dev": None, "st_ino": None}
    for name, expected in (("marker_publish_readback", expected_publish), ("trusted_verifier_readback", expected_verifier), ("nonempty_observation_row", expected_row)):
        assert _wire(expected) == _payload(name)


def test_all_temporal_lexical_and_path_rows_have_independent_literal_expectations() -> None:
    """三个固定矩阵都逐字段核schema并独立重算成功/失败分区。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 关系、计数、优先级或有限值越界。
    """
    authority = _authority(_preimage())
    temporal = [_record(_load(line)) for line in _payload("trusted_admission_temporal_partition").splitlines()]
    time_values: tuple[int | str | None, ...] = (999999, 1000000, 1500000, 2000000, 2000001, True, "1500000", -1, 1 << 63, None)
    details = ("TRUSTED_MARKER_NOT_YET_VALID", None, None, "TRUSTED_MARKER_EXPIRED", "TRUSTED_MARKER_EXPIRED", "TRUSTED_CLOCK_NON_INTEGER", "TRUSTED_CLOCK_NON_INTEGER", "TRUSTED_CLOCK_NEGATIVE", "TRUSTED_CLOCK_OUT_OF_RANGE", "TRUSTED_CLOCK_EXCEPTION")
    for index, row in enumerate(temporal):
        assert list(row) == authority["host.admission_temporal_partition.row_keys_sorted"].split(",")
        assert row["row_id"] == index and row["trusted_time_case"] == authority["host.admission_temporal_partition.axis_order"].split(",")[index]
        assert row["clock_value"] == time_values[index] and type(row["clock_value"]) is type(time_values[index])
        assert row["expected_detail"] == details[index]
        assert row["expected_status"] == ("SUCCESS" if index in (1, 2) else "ERROR")
        assert row["expected_clock_calls"] == 1 and type(row["expected_clock_calls"]) is int
        assert row["expected_verifier_calls"] == (1 if index in (1, 2) else 0)
        assert row["clock_behavior"] == ("RAISE" if index == 9 else "VALUE")
        assert row["marker_created_at_utc_us"] == 1000000 and row["marker_expires_at_utc_us"] == 2000000
    lexical = [_record(_load(line)) for line in _payload("scope_factory_raw_lexical_matrix").splitlines()]
    for index, row in enumerate(lexical):
        assert row["row_id"] == index
        assert row["seam"] == ("FACTORY_PATH" if index < 6 else "RAW_STR_RESOLVER")
        assert row["expected_status"] == ("SUCCESS" if index in (0, 1, 2, 3, 6) else "ERROR")
        assert row["os_fspath_calls"] == (1 if index < 4 else 0)
        assert row["resolver_calls"] == (0 if index in (4, 5) else 1)
        assert row["sqlite_connect_calls"] == (1 if index < 4 else 0)
        assert row["expected_error"] == (None if index in (0, 1, 2, 3, 6) else "PATH_TYPE_INVALID" if index in (4, 5, 11) else "PATH_LEADING_DOUBLE_SLASH_INVALID" if index == 10 else "PATH_COMPONENT_INVALID")
    limits = [_record(_load(line)) for line in _payload("scope_path_limit_matrix").splitlines()]
    for index, row in enumerate(limits):
        assert row["row_id"] == index
        assert row["path_with_nul_bytes"] == cast(int, row["path_utf8_bytes"]) + 1
        root, parent = row["root_pc_path_max"], row["parent_pc_path_max"]
        if row["query_behavior"] == "RAISE":
            error = "PATH_LIMIT_QUERY_FAILED"
        elif type(root) is not int:
            error = "PATH_LIMIT_NON_INTEGER"
        elif root == -1:
            error = "PATH_LIMIT_UNLIMITED"
        else:
            assert type(parent) is int
            bound = min(4096, root, parent)
            assert row["expected_effective_path_max_with_nul"] == bound
            error = "PATH_FULL_LENGTH_EXCEEDED" if cast(int, row["path_with_nul_bytes"]) > bound else "PATH_COMPONENT_OVERLONG" if cast(int, row["component_utf8_bytes"]) > cast(int, row["component_name_max"]) else None
        assert row["expected_error"] == error
        assert row["expected_status"] == ("SUCCESS" if error is None else "ERROR")


def _ast_error_pairs(source: str, variable: str) -> dict[str, set[str]]:
    """读取source中有限pair表，不import私有成员或执行constructor。

    Args:
        source: 正式或poison source。
        variable: 唯一表名。
    Returns:
        全部精确合法pair。
    Raises:
        AssertionError: 非literal、重复code/detail或表不唯一。
    """
    tables = [node.value for node in ast.parse(source).body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == variable]
    assert len(tables) == 1 and isinstance(tables[0], ast.Dict)
    result: dict[str, set[str]] = {}
    for key, value in zip(tables[0].keys, tables[0].values, strict=True):
        assert isinstance(key, ast.Constant) and type(key.value) is str
        assert key.value not in result
        assert isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "frozenset" and len(value.args) == 1
        assert isinstance(value.args[0], ast.Tuple)
        details = [item.value for item in value.args[0].elts if isinstance(item, ast.Constant) and type(item.value) is str]
        assert len(details) == len(value.args[0].elts) == len(set(details))
        result[key.value] = set(details)
    return result


def test_error_pair_tables_equal_complete_frozen_mappings() -> None:
    """全部持久化和双样本pair按V9映射逐项独立核对。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 未知、额外、缺失或跨组pair出现。
    """
    authority = _authority(_preimage())
    assert host.__file__ is not None
    source = Path(host.__file__).read_text()
    maintenance: dict[str, set[str]] = {}
    for group in authority["host.marker.persistence_error_code_mapping"].split(";"):
        if "=>" in group:
            details, code = group.split("=>")
            assert code not in maintenance
            maintenance[code] = set(details.split("|"))
    quiescence: dict[str, set[str]] = {}
    for key, value in authority.items():
        if key.startswith("host.error."):
            for group in value.split(";"):
                code, details = group.split(":")
                quiescence.setdefault(code, set()).update(details.split("|"))
    assert _ast_error_pairs(source, "_MAINTENANCE_ERROR_PAIRS_V1") == maintenance
    assert _ast_error_pairs(source, "_Q_ERROR_PAIRS") == quiescence
    offset = source.index("_MAINTENANCE_ERROR_PAIRS_V1:")
    poison = source[:offset] + source[offset:].replace("'PRIVATE_STATE_INVALID',", "'TRUSTED_CLOCK_REQUIRED',", 1)
    assert _ast_error_pairs(poison, "_MAINTENANCE_ERROR_PAIRS_V1") != maintenance
