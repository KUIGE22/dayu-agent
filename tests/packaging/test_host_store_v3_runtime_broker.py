"""P0 固定分发入口的公开面、输出和静态副作用边界。"""

from __future__ import annotations

import ast
import base64
import hashlib
import os
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import FrozenInstanceError, fields
from pathlib import Path
from typing import NoReturn

import pytest

from dayu.contracts.agent_canonical_json import (
    CanonicalArray,
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    parse_canonical_json,
)
from dayu.packaging.host_store_v3 import runtime_broker

pytestmark = pytest.mark.unit

_FIXTURE = Path(__file__).parents[1] / "fixtures/host_store_v3/p0_runtime_stub_v1.json"
_PROJECT_ROOT = Path(__file__).parents[2]
_PUBLIC_SYMBOLS = [
    "HostStoreV3P0RuntimeBrokerDispositionV1",
    "HostStoreV3P0RuntimeBrokerReadbackV1",
    "run_host_store_v3_p0_runtime_stub_v1",
    "main",
]
_SCHEMA = "HOST_STORE_V3_P0_RUNTIME_BROKER_READBACK_V1"
_DESIGN_SHA256 = "89c7c4aa5afc9c3ebfad0e638f7610fcd68f8eecfcbb66c11bd7c15799779a81"
_AUTHORITY_IDENTITIES = (
    (
        "P0_WHEEL_STUB_VALIDATION_V1", "wheel-stub-contract", 53, 8921,
        "a35ab250da88a422066aef433ef522119226b1821952ed48f2b6edad7b3bf26c",
    ),
    (
        "P0_DISTRIBUTION_CONTRACT_V1", "distribution-contract", 9, 308,
        "5bcea6ccd11cf9ced2ed90d8c97803cd5094a688ecf565f639b6636e5f43da5e",
    ),
)


def _record(value: CanonicalValue) -> dict[str, CanonicalValue]:
    """取得已解析测试数据的对象字段。

    Args:
        value: 严格 JSON 语法节点。
    Returns:
        具名且无重复键的字段映射。
    Raises:
        AssertionError: 节点不是对象。
    """
    assert isinstance(value, CanonicalRecord)
    return dict(value.entries)


def _text(value: CanonicalValue) -> str:
    """取得测试数据中的字符串。

    Args:
        value: 严格 JSON 语法节点。
    Returns:
        原字符串。
    Raises:
        AssertionError: 节点不是字符串。
    """
    assert isinstance(value, str)
    return value


def _integer(value: CanonicalValue) -> int:
    """读取已冻结的较小计数和退出码。

    Args:
        value: 严格 JSON 语法节点。
    Returns:
        对应整数。
    Raises:
        AssertionError: 节点或计数位数不符。
    """
    assert isinstance(value, CanonicalInteger) and len(value.lexeme) <= 5
    return int(value.lexeme)


def _fixture() -> dict[str, CanonicalValue]:
    """读取同仓库的固定测试数据。

    Returns:
        测试数据对象。
    Raises:
        OSError: 固定测试文件无法读取。
        ValueError: 文件不是严格 JSON。
    """
    raw = _FIXTURE.read_bytes()
    return _record(parse_canonical_json(raw, max_bytes=len(raw)))


def _call_name(expression: ast.expr) -> str:
    """保留静态调用的完整名字，动态调用返回空串。

    Args:
        expression: 调用目标表达式。
    Returns:
        可静态识别的点分名字。
    Raises:
        无。
    """
    if isinstance(expression, ast.Name):
        return expression.id
    if isinstance(expression, ast.Attribute):
        owner = _call_name(expression.value)
        return f"{owner}.{expression.attr}" if owner else ""
    return ""


def _assert_fixed_stub_classes(module: ast.Module) -> None:
    """核精确两类的声明，拒绝类体和定义期表达式副作用。

    Args:
        module: 已解析的固定 stub 或合成候选。
    Returns:
        无。
    Raises:
        AssertionError: 类、字段、默认值或 decorator 参数越出合同。
    """
    classes = [node for node in ast.walk(module) if isinstance(node, ast.ClassDef)]
    declarations = ast.parse(
        "class HostStoreV3P0RuntimeBrokerDispositionV1(str, Enum):\n"
        "    NOT_ACTIVATED = 'NOT_ACTIVATED'\n"
        "class HostStoreV3P0RuntimeBrokerReadbackV1:\n"
        "    schema_name: Literal['HOST_STORE_V3_P0_RUNTIME_BROKER_READBACK_V1']\n"
        "    schema_version: Literal[1]\n"
        "    disposition: HostStoreV3P0RuntimeBrokerDispositionV1\n"
    )
    assert len(classes) == len(declarations.body) == 2
    for index, (actual, declaration) in enumerate(zip(classes, declarations.body, strict=True)):
        assert isinstance(declaration, ast.ClassDef)
        assert actual.name == declaration.name and actual.keywords == []
        assert [ast.dump(base) for base in actual.bases] == [ast.dump(base) for base in declaration.bases]
        assert len(actual.body) == len(declaration.body) + 1
        overview = actual.body[0]
        assert isinstance(overview, ast.Expr)
        assert isinstance(overview.value, ast.Constant) and isinstance(overview.value.value, str)
        assert [ast.dump(node) for node in actual.body[1:]] == [ast.dump(node) for node in declaration.body]
        if index == 0:
            assert actual.decorator_list == []
        else:
            assert len(actual.decorator_list) == 1
            decorator = actual.decorator_list[0]
            assert isinstance(decorator, ast.Call) and _call_name(decorator.func) == "dataclass"
            assert decorator.args == [] and len(decorator.keywords) == 3
            settings = {keyword.arg: keyword.value for keyword in decorator.keywords}
            assert set(settings) == {"frozen", "slots", "kw_only"}
            assert all(isinstance(value, ast.Constant) and value.value is True for value in settings.values())


def _assert_stub_ast(source: str) -> None:
    """以独立白名单核固定 stub 的 import、调用和 main 形状。

    Args:
        source: 当前实现或合成负例的源码。
    Returns:
        无。
    Raises:
        AssertionError: 发现额外 import、调用、函数或入口选择逻辑。
        SyntaxError: 合成源码语法非法。
    """
    module = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            assert all(alias.asname is None for alias in node.names)
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module is not None
            assert all(alias.asname is None for alias in node.names)
            imports.update(f"{node.module}.{alias.name}" for alias in node.names)
    assert imports == {
        "__future__.annotations", "json", "sys", "collections.abc.Sequence",
        "dataclasses.dataclass", "enum.Enum", "typing.Literal",
    }
    for index, node in enumerate(module.body):
        if isinstance(node, ast.Expr):
            assert index == 0 and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            assert not any(isinstance(child, ast.Call) for child in ast.walk(node))
        else:
            assert isinstance(node, (ast.Import, ast.ImportFrom, ast.ClassDef, ast.FunctionDef))
    assert sum(isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(module)) == sum(
        isinstance(node, (ast.Import, ast.ImportFrom)) for node in module.body
    )
    functions = [node for node in ast.walk(module) if isinstance(node, ast.FunctionDef)]
    assert [function.name for function in functions] == ["run_host_store_v3_p0_runtime_stub_v1", "main"]
    _assert_fixed_stub_classes(module)
    permitted_calls = {
        "run_host_store_v3_p0_runtime_stub_v1": (
            "HostStoreV3P0RuntimeBrokerReadbackV1", "json.dumps", "sys.stderr.write", "sys.stdout.write",
        ),
        "main": ("run_host_store_v3_p0_runtime_stub_v1", "tuple"),
    }
    for function in functions:
        assert function.decorator_list == []
        body_calls = [
            _call_name(node.func)
            for statement in function.body
            for node in ast.walk(statement)
            if isinstance(node, ast.Call)
        ]
        assert sorted(body_calls) == list(permitted_calls[function.name])
    assert not any(isinstance(node, (ast.If, ast.With, ast.Try, ast.For)) for node in module.body)
    calls = [_call_name(node.func) for node in ast.walk(module) if isinstance(node, ast.Call)]
    assert set(calls) == {
        "dataclass", "HostStoreV3P0RuntimeBrokerReadbackV1", "json.dumps",
        "sys.stdout.write", "sys.stderr.write", "tuple", "run_host_store_v3_p0_runtime_stub_v1",
    }
    assert calls.count("run_host_store_v3_p0_runtime_stub_v1") == 1
    assert len(calls) == 1 + sum(len(owner_calls) for owner_calls in permitted_calls.values())
    expected = ast.parse(
        "def main():\n"
        "    runtime_argv = tuple(sys.argv[1:] if argv is None else argv)\n"
        "    return run_host_store_v3_p0_runtime_stub_v1(runtime_argv)\n"
    ).body[0]
    assert isinstance(expected, ast.FunctionDef)
    assert [ast.dump(node) for node in functions[1].body[1:]] == [ast.dump(node) for node in expected.body]
    signatures = ast.parse(
        "def run_host_store_v3_p0_runtime_stub_v1(argv: Sequence[str]) -> int: pass\n"
        "def main(argv: Sequence[str] | None = None) -> int: pass\n"
    )
    for actual, declaration in zip(functions, signatures.body, strict=True):
        assert isinstance(declaration, ast.FunctionDef)
        assert ast.dump(actual.args) == ast.dump(declaration.args)
        assert actual.returns is not None and declaration.returns is not None
        assert ast.dump(actual.returns) == ast.dump(declaration.returns)


@pytest.mark.parametrize("entry", (
    runtime_broker.run_host_store_v3_p0_runtime_stub_v1,
    runtime_broker.main,
))
def test_empty_arguments_return_exact_frozen_readback(
    entry: Callable[[Sequence[str]], int], capsys: pytest.CaptureFixture[str],
) -> None:
    """两个正常入口均输出同一固定三字段回执。

    Args:
        entry: 需要验证的公开入口。
        capsys: 标准流捕获。
    Returns:
        无。
    Raises:
        AssertionError: 退出码、字节或回执键不符。
    """
    expected = _record(_fixture()["success"])
    assert entry(()) == _integer(expected["exit_code"]) == 0
    captured = capsys.readouterr()
    assert captured.out == _text(expected["stdout"])
    assert captured.err == _text(expected["stderr"]) == ""
    raw = captured.out[:-1].encode()
    body = _record(parse_canonical_json(raw, max_bytes=len(raw)))
    assert set(body) == {"disposition", "schema_name", "schema_version"}
    assert _text(body["disposition"]) == "NOT_ACTIVATED"
    assert _text(body["schema_name"]) == _SCHEMA
    assert _integer(body["schema_version"]) == 1


@pytest.mark.parametrize("entry", (
    runtime_broker.run_host_store_v3_p0_runtime_stub_v1,
    runtime_broker.main,
))
@pytest.mark.parametrize("argv", (("--help",), ("install-prerequisite",), ("--base", "/synthetic/workspace")))
def test_every_nonempty_argument_sequence_returns_fixed_error(
    entry: Callable[[Sequence[str]], int], argv: tuple[str, ...], capsys: pytest.CaptureFixture[str],
) -> None:
    """所有非空参数都走同一固定拒绝分支。

    Args:
        entry: 公开入口。
        argv: 合成参数。
        capsys: 标准流捕获。
    Returns:
        无。
    Raises:
        AssertionError: 发生参数解释、错误字节或退出码漂移。
    """
    expected = _record(_fixture()["rejected_argv"])
    assert entry(argv) == _integer(expected["exit_code"]) == 64
    captured = capsys.readouterr()
    assert captured.out == _text(expected["stdout"]) == ""
    assert captured.err == _text(expected["stderr"])


@pytest.mark.parametrize("process_args", ((), ("--help",)))
def test_main_uses_process_arguments_only_when_none(
    process_args: tuple[str, ...], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """main 的 None 分支精确使用去除程序名后的参数。

    Args:
        process_args: 合成进程参数。
        monkeypatch: 参数替换器。
        capsys: 标准流捕获。
    Returns:
        无。
    Raises:
        AssertionError: 进程参数或退出码不符。
    """
    monkeypatch.setattr(sys, "argv", ["dayu-host-store-v3", *process_args])
    case = "rejected_argv" if process_args else "success"
    expected = _record(_fixture()[case])
    assert runtime_broker.main() == _integer(expected["exit_code"])
    captured = capsys.readouterr()
    assert captured.out == _text(expected["stdout"])
    assert captured.err == _text(expected["stderr"])


def test_public_types_and_symbols_match_the_fixed_contract() -> None:
    """公共符号、枚举和不可变回执满足冻结公开面。

    Returns:
        无。
    Raises:
        AssertionError: 符号、字段或不可变性不符。
    """
    symbols = _fixture()["runtime_public_symbols"]
    assert isinstance(symbols, CanonicalArray)
    assert runtime_broker.__all__ == [_text(value) for value in symbols.items] == _PUBLIC_SYMBOLS
    assert list(runtime_broker.HostStoreV3P0RuntimeBrokerDispositionV1.__members__) == ["NOT_ACTIVATED"]
    readback = runtime_broker.HostStoreV3P0RuntimeBrokerReadbackV1(
        schema_name=_SCHEMA, schema_version=1,
        disposition=runtime_broker.HostStoreV3P0RuntimeBrokerDispositionV1.NOT_ACTIVATED,
    )
    assert [field.name for field in fields(readback)] == ["schema_name", "schema_version", "disposition"]
    assert readback.disposition.value == "NOT_ACTIVATED"
    with pytest.raises(FrozenInstanceError):
        readback.__setattr__("schema_version", 2)
    with pytest.raises(TypeError):
        vars(readback)


def test_stub_does_not_access_runtime_resources(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """真实正常入口在资源入口全部设 sentinel 时仍返回固定回执。

    Args:
        monkeypatch: 资源入口替换器。
        capsys: 标准流捕获。
    Returns:
        无。
    Raises:
        AssertionError: 触及文件、数据库、socket、进程或 umask。
    """
    with monkeypatch.context() as isolated:
        isolated.setattr("builtins.open", _forbidden_runtime_access)
        isolated.setattr(Path, "open", _forbidden_runtime_access)
        isolated.setattr(sqlite3, "connect", _forbidden_runtime_access)
        isolated.setattr(socket, "socket", _forbidden_runtime_access)
        isolated.setattr(subprocess, "Popen", _forbidden_runtime_access)
        isolated.setattr(os, "umask", _forbidden_runtime_access)
        isolated.setattr("builtins.__import__", _forbidden_runtime_access)
        assert runtime_broker.main(()) == 0
    assert '"disposition":"NOT_ACTIVATED"' in capsys.readouterr().out


def _forbidden_runtime_access() -> NoReturn:
    """作为不应调用的资源入口固定失败。

    Returns:
        不返回。
    Raises:
        AssertionError: stub 访问了运行时资源。
    """
    raise AssertionError("P0 stub touched a runtime resource")


def test_static_stub_graph_and_empty_package_files() -> None:
    """实际入口保持固定调用图和封闭的 Host 包文件集合。

    Returns:
        无。
    Raises:
        AssertionError: 静态调用图、空包文件或资源集合不符。
    """
    source = Path(runtime_broker.__file__)
    _assert_stub_ast(source.read_text())
    assert (source.parent / "__init__.py").read_bytes() == b""
    assert (source.parent.parent / "__init__.py").read_bytes() == b""
    assert {path.name for path in source.parent.iterdir() if path.name != "__pycache__"} == {
        "__init__.py", "runtime_broker.py", "receipt_archive.py", "static_activation_registry.py",
        "runtime_broker_handlers.py", "install_supervisor.py", "assets",
    }
    codec = ast.parse((source.parent / "receipt_archive.py").read_text())
    assert tuple(
        ast.unparse(node) for node in ast.walk(codec) if isinstance(node, (ast.Import, ast.ImportFrom))
    ) == (
        "from collections.abc import Iterable, Iterator, Mapping, Sequence", "from dataclasses import dataclass, field",
        "from enum import Enum, IntEnum", "from hashlib import sha256", "from re import compile as compile_pattern",
        "from typing import cast",
    )
    forbidden = {
        "__import__", "open", "exec", "eval", "connect", "socket", "read_bytes", "read_text",
        "write_bytes", "write_text", "import_module",
    }
    assert not any(
        isinstance(node, ast.Call) and (
            isinstance(node.func, ast.Name) and node.func.id in forbidden
            or isinstance(node.func, ast.Attribute) and node.func.attr in forbidden
        )
        for node in ast.walk(codec)
    )
    static = ast.parse((source.parent / "static_activation_registry.py").read_text())
    assert tuple(
        ast.unparse(node) for node in ast.walk(static) if isinstance(node, (ast.Import, ast.ImportFrom))
    ) == (
        "import os", "import stat", "from contextlib import ExitStack", "from dataclasses import dataclass",
        "from hashlib import sha256", "from unicodedata import normalize",
    )
    assert {
        node.attr for node in ast.walk(static)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os"
    } == {
        "O_RDONLY", "O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC", "O_NONBLOCK",
        "open", "close", "stat_result", "get_inheritable", "fstat", "stat", "read", "listdir",
    }


@pytest.mark.parametrize("mutation", (
    "import sqlite3\n",
    "from dayu.packaging.host_store_v3.runtime_broker_handlers import run_host_store_v3_runtime_broker_v1\n",
    "from . import runtime_broker_handlers\nruntime_broker_handlers._verify_schema_v3(None, None)\n",
    "from dayu.packaging.host_store_v3 import receipt_archive\n",
    "from dayu.packaging.host_store_v3 import static_activation_registry\n",
    "import os\nos.umask(63)\n",
    "sys.stdout.write('unexpected import output')\n",
    "import_output = sys.stdout.write('unexpected import output')\n",
    "open('/synthetic/forbidden', 'w')\n",
    "alias = run_host_store_v3_p0_runtime_stub_v1\nalias(())\n",
    "def wrapper(argv: Sequence[str]) -> int:\n    return run_host_store_v3_p0_runtime_stub_v1(argv)\n",
))
def test_static_oracle_rejects_extra_owners_imports_and_side_effects(mutation: str) -> None:
    """独立 AST oracle 拒绝合成副作用及第二层入口。

    Args:
        mutation: 追加到源码的合成负例。
    Returns:
        无。
    Raises:
        AssertionError: oracle 未拒绝越界源码。
    """
    source = Path(runtime_broker.__file__).read_text()
    with pytest.raises(AssertionError):
        _assert_stub_ast(source + "\n" + mutation)


def test_static_oracle_rejects_conditional_main_dispatch() -> None:
    """即使仍有一次 stub 调用，额外条件分派也必须被拒绝。

    Returns:
        无。
    Raises:
        AssertionError: oracle 未拒绝条件分派。
    """
    source = Path(runtime_broker.__file__).read_text()
    altered = source.replace(
        "return run_host_store_v3_p0_runtime_stub_v1(runtime_argv)",
        "return run_host_store_v3_p0_runtime_stub_v1(runtime_argv) if runtime_argv else 0",
    )
    assert altered != source
    with pytest.raises(AssertionError):
        _assert_stub_ast(altered)


@pytest.mark.parametrize("mutation", ("extra_class_body", "dto_field_default", "dataclass_argument", "main_decorator", "main_default"))
def test_static_oracle_rejects_definition_time_output(mutation: str) -> None:
    """允许的运行时输出名在类体、默认值或 decorator 中仍须拒绝。

    Args:
        mutation: 已接受 finding 的定向定义期负例。
    Returns:
        无。
    Raises:
        AssertionError: oracle 放过定义期输出。
    """
    source = Path(runtime_broker.__file__).read_text()
    if mutation == "extra_class_body":
        altered = source + "\nclass Extra:\n    sys.stdout.write('unexpected import output')\n"
    elif mutation == "dto_field_default":
        altered = source.replace(
            "    schema_version: Literal[1]\n",
            "    schema_version: Literal[1] = sys.stdout.write('unexpected default output')\n", 1,
        )
    elif mutation == "dataclass_argument":
        altered = source.replace(
            "@dataclass(frozen=True, slots=True, kw_only=True)",
            "@dataclass(frozen=True, slots=True, kw_only=True, eq=sys.stdout.write('unexpected decorator output'))", 1,
        )
    elif mutation == "main_decorator":
        altered = source.replace("def main(", "@sys.stdout.write('unexpected decorator output')\ndef main(", 1)
    else:
        altered = source.replace("argv: Sequence[str] | None = None", "argv: Sequence[str] | None = sys.stdout.write('unexpected default output')", 1)
    assert altered != source
    with pytest.raises(AssertionError):
        _assert_stub_ast(altered)


def test_fixture_carries_exact_portable_authority_blocks() -> None:
    """外层 metadata 保存精确冻结块，wire 字节独立保持固定。

    Returns:
        无。
    Raises:
        AssertionError: 源设计、tag、字节数、行数或摘要漂移。
    """
    metadata = _record(_fixture()["metadata"])
    assert _text(metadata["source_design_sha256"]) == _DESIGN_SHA256
    blocks = _record(metadata["authority_blocks"])
    for name, tag, line_count, byte_count, digest in _AUTHORITY_IDENTITIES:
        block = _record(blocks[name])
        assert _text(block["tag"]) == tag
        encoded = _text(block["tagged_preimage_b64u"])
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        assert base64.urlsafe_b64encode(raw).decode().rstrip("=") == encoded
        opener = f"~~~{tag} id={name}\n".encode()
        assert raw.startswith(opener) and raw.endswith(b"~~~\n")
        assert raw.count(opener) == 1
        interior = raw[len(opener):-len(b"~~~\n")]
        assert _integer(block["interior_byte_count"]) == byte_count == len(interior)
        assert _integer(block["interior_line_count"]) == line_count == len(interior.splitlines())
        assert _text(block["interior_sha256"]) == digest == hashlib.sha256(interior).hexdigest()


def test_console_script_is_declared_once_with_existing_package_discovery() -> None:
    """源码元数据将入口绑定唯一 stub，并由既有 dayu* 发现新包。

    Returns:
        无。
    Raises:
        AssertionError: console script 或包发现配置不符。
    """
    text = (_PROJECT_ROOT / "pyproject.toml").read_text()
    declaration = 'dayu-host-store-v3 = "dayu.packaging.host_store_v3.runtime_broker:main"'
    assert text.count(declaration) == 1
    scripts = text.split("[project.scripts]\n", 1)[1].split("\n[", 1)[0]
    assert declaration in scripts
    discovery = text.split("[tool.setuptools.packages.find]\n", 1)[1].split("\n[", 1)[0]
    assert 'include = ["dayu*"]' in discovery
