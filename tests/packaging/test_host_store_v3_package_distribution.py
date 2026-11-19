"""P0 五阶段分发的唯一 ephemeral owner；纯测试先验边界，smoke须稳定窗口。"""

from __future__ import annotations

import ast
import base64
import configparser
import email.parser
import hashlib
import glob
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time
import tomllib
import unicodedata
import venv
import ensurepip
import importlib.metadata
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeAlias, cast
from types import ModuleType, TracebackType as _Traceback
from unittest.mock import Mock

import pytest

_Json: TypeAlias = str | int | float | bool | None | list["_Json"] | dict[str, "_Json"]
_Record: TypeAlias = dict[str, _Json]
_Stream: TypeAlias = Literal["stdout", "stderr"]
_ROOT_ENTRIES = ("LICENSE", "NOTICE", "README.md", "dayu", "pyproject.toml")
_TOOL = Path("/Users/wsk/workspace/dayu-agent/.venv/bin/python")
_FORBIDDEN = (Path("/Users/wsk/workspace/dayu-agent"), Path("/Users/wsk/Documents/ChatGPT/投资agent"))
_FIXTURE = Path(__file__).parents[1] / "fixtures/host_store_v3/p0_runtime_stub_v1.json"
_HOST_PACKAGE = "dayu/packaging"
_LEGACY_HOST_MODULES = (
    "dayu/packaging/__init__.py",
    "dayu/packaging/host_store_v3/__init__.py",
    "dayu/packaging/host_store_v3/runtime_broker.py",
)
_RECEIPT_MODULE = "dayu/packaging/host_store_v3/receipt_archive.py"
_STATIC_MODULE = "dayu/packaging/host_store_v3/static_activation_registry.py"
_HANDLER_MODULE = "dayu/packaging/host_store_v3/runtime_broker_handlers.py"
_A1_HOST_MODULES = (*_LEGACY_HOST_MODULES, _RECEIPT_MODULE, _STATIC_MODULE, _HANDLER_MODULE)
_AUTHORIZED_WORKTREES = {
    _FORBIDDEN[1] / "workspace/tmp/B0-F0-Predecessor-worktree-20261114": _LEGACY_HOST_MODULES,
    _FORBIDDEN[1] / "workspace/tmp/Primary-Host-V3-Runtime-Slot-worktree-20261119": _A1_HOST_MODULES,
}
_OUTPUT_CAP = 1048576
_STAGE_NS = 120000000000
_CLEANUP_NS = 2000000000
_GROUPS = ("browser", "web", "test", "dev")
_COUNTS = (25, 2, 1, 6, 8)
_DEPENDENCY_TOTAL = 42
_PSUTIL_REQUIREMENT = "psutil>=7.2.2,<7.3.0"
_PSUTIL_ROW = b'["BASE","psutil",[],["<7.3.0",">=7.2.2"]]'
_LEGACY_IMPORT_SHA256 = "b026350e44a8f82f0fe322881438d64258f2b836fae77a4ff5ce9529bfccf8ed"
_SUCCESSOR_IMPORT_SHA256 = "697eaef57fd3fc278d3593cf7db4d3a4a396ecfefce2bc5e2a27507a5898f359"
_IMPORT_BYTES = 2369
_IMPORT_REPLACEMENTS = ((b"len(src)==41", b"len(src)==42"), (b"len(wheel)==41", b"len(wheel)==42"))
_IMPORT_CHANGED_OFFSETS = (1444, 1871)
_LEGACY_RECIPE_SHA256 = "a35ab250da88a422066aef433ef522119226b1821952ed48f2b6edad7b3bf26c"
_SUCCESSOR_PROFILE = "F0_CORE_P3A_C5_SUCCESSOR_V1"
_NAME = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)(?:\[([A-Za-z0-9._-]+(?:,[A-Za-z0-9._-]+)*)\])?((?:(?:===|==|!=|~=|<=|>=|<|>)[A-Za-z0-9][A-Za-z0-9._*+!-]*)(?:,(?:===|==|!=|~=|<=|>=|<|>)[A-Za-z0-9][A-Za-z0-9._*+!-]*)*)")
_SPEC = re.compile(r"(===|==|!=|~=|<=|>=|<|>)([A-Za-z0-9][A-Za-z0-9._*+!-]*)")
pytestmark = pytest.mark.unit


def _record(value: _Json) -> _Record:
    """收窄已解析对象。

    Args:
        value: JSON或TOML有限值。
    Returns:
        同一字典。
    Raises:
        AssertionError: 不是对象。
    """
    assert type(value) is dict
    return value


def _text(value: _Json) -> str:
    """收窄文本。

    Args:
        value: 已解析值。
    Returns:
        同一文本。
    Raises:
        AssertionError: 非文本。
    """
    assert type(value) is str
    return value


def _strings(value: _Json) -> list[str]:
    """收窄精确文本数组。

    Args:
        value: 已解析值。
    Returns:
        文本数组。
    Raises:
        AssertionError: 任何成员非文本。
    """
    assert type(value) is list
    return [_text(item) for item in value]


def _wire(value: _Json) -> bytes:
    """独立规范JSON用于manifest与dependency身份。

    Args:
        value: 有限值。
    Returns:
        规范UTF8。
    Raises:
        ValueError: 无法编码。
    """
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _recipe() -> dict[str, str]:
    """只从封盘fixture抽唯一原Recipe，核完整块与import原字节。

    Args:
        无。
    Returns:
        冻结键值表。
    Raises:
        AssertionError: block或import代码身份不符。
    """
    fixture = _record(cast(_Json, json.loads(_FIXTURE.read_bytes())))
    blocks = _record(_record(fixture["metadata"])["authority_blocks"])
    block = _record(blocks["P0_WHEEL_STUB_VALIDATION_V1"])
    encoded = _text(block["tagged_preimage_b64u"])
    raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    opening = b"~~~wheel-stub-contract id=P0_WHEEL_STUB_VALIDATION_V1\n"
    assert raw.startswith(opening) and raw.endswith(b"~~~\n") and raw.count(b"~~~") == 2
    interior = raw[len(opening):-4]
    assert (len(interior.splitlines()), len(interior), hashlib.sha256(interior).hexdigest()) == (53, 8921, "a35ab250da88a422066aef433ef522119226b1821952ed48f2b6edad7b3bf26c")
    rows = [line.split("=", 1) for line in interior.decode().splitlines()]
    assert len(rows) == len({row[0] for row in rows})
    recipe = {row[0]: row[1] for row in rows}
    code = _import_code(recipe)
    assert len(code) == 2369
    return recipe


def _import_code(recipe: dict[str, str]) -> bytes:
    """核精确冻结import preimage，禁止替换样本。

    Args:
        recipe: 已冻结Recipe。
    Returns:
        原ASCII代码。
    Raises:
        AssertionError: 原字节不符。
    """
    encoded = recipe["import_code_b64u"]
    code = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    assert code.isascii() and len(code) == 2369
    assert hashlib.sha256(code).hexdigest() == "b026350e44a8f82f0fe322881438d64258f2b836fae77a4ff5ce9529bfccf8ed"
    return code


def _require_successor_import_delta(legacy: bytes, successor: bytes) -> None:
    """核唯一两个计数字节及机械反向恢复，不改变历史程序。

    Args:
        legacy: fixture校验后的历史原程序。
        successor: 当前派生程序。
    Returns:
        无。
    Raises:
        AssertionError: 任一前像、位置、长度或反向恢复不符。
    """
    assert len(legacy) == len(successor) == _IMPORT_BYTES
    assert hashlib.sha256(legacy).hexdigest() == _LEGACY_IMPORT_SHA256
    assert hashlib.sha256(successor).hexdigest() == _SUCCESSOR_IMPORT_SHA256
    assert (
        tuple(index for index, (before, after) in enumerate(zip(legacy, successor, strict=True)) if before != after)
        == _IMPORT_CHANGED_OFFSETS
    )
    restored = successor
    for before, after in _IMPORT_REPLACEMENTS:
        assert legacy.count(before) == successor.count(after) == 1
        restored = restored.replace(after, before, 1)
    assert restored == legacy


def _p3a_successor_import_code(recipe: dict[str, str]) -> bytes:
    """从已核历史程序仅派生41到42两个count断言，保留原parser及installed完整比较。

    Args:
        recipe: 原fixture的历史Recipe。
    Returns:
        已核2369byte当前successor程序。
    Raises:
        AssertionError: 原序列或派生差异不符。
    """
    legacy = _import_code(recipe)
    successor = legacy
    for before, after in _IMPORT_REPLACEMENTS:
        assert successor.count(before) == 1
        successor = successor.replace(before, after, 1)
    _require_successor_import_delta(legacy, successor)
    return successor


@dataclass(frozen=True, slots=True)
class _FileRow:
    """源叶子的完整内容、权限及同FD身份。"""

    path: str
    size: int
    sha256: str
    mode: int
    dev: int
    ino: int
    mtime_ns: int
    ctime_ns: int


@dataclass(slots=True)
class _HeldSource:
    """ExitStack持有的目录与每个file FD，全部不可继承。"""

    rows: tuple[_FileRow, ...]
    files: dict[str, int]
    directories: dict[str, int]


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    """比较同一regular inode读前后身份和大小。

    Args:
        info: 完整stat。
    Returns:
        精确identity。
    Raises:
        无。
    """
    return info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_fd(fd: int) -> bytes:
    """从同一FD读取fstat完整大小并验证EOF和前后identity。

    Args:
        fd: 已不可继承FD。
    Returns:
        完整内容。
    Raises:
        AssertionError: 短缺、增长、非regular或身份变化。
        OSError: 读取失败。
    """
    before = os.fstat(fd)
    assert stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and not os.get_inheritable(fd)
    chunks: list[bytes] = []
    offset = 0
    while offset < before.st_size:
        chunk = os.pread(fd, min(_OUTPUT_CAP, before.st_size - offset), offset)
        assert chunk
        chunks.append(chunk)
        offset += len(chunk)
    assert os.pread(fd, 1, offset) == b""
    assert _identity(before) == _identity(os.fstat(fd))
    return b"".join(chunks)


def _component(name: str) -> None:
    """拒绝相对路径逃逸、NFC及控制字符别名。

    Args:
        name: 一个目录项。
    Returns:
        无。
    Raises:
        AssertionError: 名字不规范。
    """
    assert name not in ("", ".", "..") and "/" not in name and "\\" not in name
    assert unicodedata.normalize("NFC", name) == name
    assert all(ord(char) >= 32 and ord(char) != 127 for char in name)
    name.encode("utf-8", errors="strict")


def _hold_directory(path: Path, stack: ExitStack) -> int:
    """从slash逐component no-follow打开并持有绝对目录。

    Args:
        path: 绝对路径。
        stack: FD生命周期。
    Returns:
        最终FD。
    Raises:
        AssertionError: symlink、特殊类型或path/FD漂移。
        OSError: 打开失败。
    """
    assert path.is_absolute()
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    stack.callback(os.close, fd)
    for name in path.parts[1:]:
        _component(name)
        observed = os.stat(name, dir_fd=fd, follow_symlinks=False)
        assert stat.S_ISDIR(observed.st_mode)
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
        stack.callback(os.close, child)
        held = os.fstat(child)
        assert (observed.st_dev, observed.st_ino) == (held.st_dev, held.st_ino)
        assert not os.get_inheritable(child)
        fd = child
    return fd


def _visit_source(fd: int, prefix: str, stack: ExitStack, rows: list[_FileRow], files: dict[str, int], directories: dict[str, int]) -> None:
    """只遍历已授权dayu源树，不读取任何业务或credential根。

    Args:
        fd: held目录。
        prefix: 相对POSIX路径。
        stack: FD生命周期。
        rows: manifest结果。
        files: 完整held叶子。
        directories: held目录表。
    Returns:
        无。
    Raises:
        AssertionError: alias、symlink、hardlink或special。
        OSError: 任意读取失败。
    """
    selected = _selected_names(os.listdir(fd))
    for name in selected:
        _component(name)
        relative = prefix + "/" + name if prefix else name
        observed = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(observed.st_mode):
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            stack.callback(os.close, child)
            held = os.fstat(child)
            assert (observed.st_dev, observed.st_ino) == (held.st_dev, held.st_ino)
            directories[relative] = child
            _visit_source(child, relative, stack, rows, files, directories)
        else:
            assert stat.S_ISREG(observed.st_mode) and observed.st_nlink == 1
            child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            stack.callback(os.close, child)
            held = os.fstat(child)
            assert _identity(observed) == _identity(held)
            raw = _read_fd(child)
            rows.append(_FileRow(relative, len(raw), hashlib.sha256(raw).hexdigest(), stat.S_IMODE(held.st_mode), held.st_dev, held.st_ino, held.st_mtime_ns, held.st_ctime_ns))
            files[relative] = child


@contextmanager
def _hold_source(root: Path) -> Iterator[_HeldSource]:
    """选择精确五root项，完整hold首轮manifest到调用方结束。

    Args:
        root: 当前隔离authority根。
    Yields:
        精确manifest和全部不可继承FD。
    Raises:
        AssertionError: 缺项、类型、alias或身份不符。
        OSError: 读取失败。
    """
    with ExitStack() as stack:
        root_fd = _hold_directory(root, stack)
        rows: list[_FileRow] = []
        files: dict[str, int] = {}
        directories: dict[str, int] = {"": root_fd}
        for name in _ROOT_ENTRIES:
            observed = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            if name == "dayu":
                assert stat.S_ISDIR(observed.st_mode)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd)
                stack.callback(os.close, child)
                held = os.fstat(child)
                assert (observed.st_dev, observed.st_ino) == (held.st_dev, held.st_ino)
                directories[name] = child
                _visit_source(child, name, stack, rows, files, directories)
            else:
                assert stat.S_ISREG(observed.st_mode) and observed.st_nlink == 1
                child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd)
                stack.callback(os.close, child)
                held = os.fstat(child)
                assert _identity(observed) == _identity(held)
                raw = _read_fd(child)
                files[name] = child
                rows.append(_FileRow(name, len(raw), hashlib.sha256(raw).hexdigest(), stat.S_IMODE(held.st_mode), held.st_dev, held.st_ino, held.st_mtime_ns, held.st_ctime_ns))
        yield _HeldSource(tuple(sorted(rows, key=lambda row: row.path.encode())), files, directories)


def _mkdir_at(parent_fd: int, name: str) -> int:
    """exclusive mkdir并核0700/no-follow后fsync父目录。

    Args:
        parent_fd: 已授权父FD。
        name: 新唯一名字。
    Returns:
        不可继承目录FD。
    Raises:
        FileExistsError: 目录已存在。
        AssertionError: 初始权限或身份不符。
        OSError: 创建或持久化失败。
    """
    _component(name)
    os.mkdir(name, mode=0o700, dir_fd=parent_fd)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
    try:
        assert stat.S_IMODE(os.fstat(fd).st_mode) == 0o700 and not os.get_inheritable(fd)
        os.fsync(parent_fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _copy_source(source: _HeldSource, destination: Path) -> None:
    """从held file FD exclusive copy，转0444后逐字节读回。

    Args:
        source: 首轮held source。
        destination: 已exclusive创建的空source目录。
    Returns:
        无。
    Raises:
        AssertionError: 任一权限、内容、大小或copymanifest不符。
        OSError: 创建/写入/fsync失败。
    """
    with ExitStack() as stack:
        root_fd = _hold_directory(destination, stack)
        assert os.listdir(root_fd) == []
        directories = {"": root_fd}
        for name in sorted((name for name in source.directories if name), key=lambda name: (name.count("/"), name.encode())):
            parent, _, leaf = name.rpartition("/")
            fd = _mkdir_at(directories[parent], leaf)
            stack.callback(os.close, fd)
            directories[name] = fd
        for row in source.rows:
            parent, _, name = row.path.rpartition("/")
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directories[parent])
            stack.callback(os.close, fd)
            raw = _read_fd(source.files[row.path])
            assert len(raw) == row.size and hashlib.sha256(raw).hexdigest() == row.sha256
            offset = 0
            while offset < len(raw):
                count = os.write(fd, raw[offset:])
                assert count > 0
                offset += count
            os.fchmod(fd, 0o444)
            os.fsync(fd)
            assert stat.S_IMODE(os.fstat(fd).st_mode) == 0o444
            assert _read_fd(fd) == raw
            os.fsync(directories[parent])
    assert tuple(sorted(item.name for item in destination.iterdir())) == _ROOT_ENTRIES
    with _hold_source(destination) as copied:
        assert [(row.path, row.size, row.sha256, row.mode) for row in copied.rows] == [(row.path, row.size, row.sha256, 0o444) for row in source.rows]


def _normalized(text: str) -> str:
    """按冻结PEP508子集规范name和extra。

    Args:
        text: 原名字。
    Returns:
        规范名字。
    Raises:
        无。
    """
    return re.sub(r"[-_.]+", "-", text).lower()


def _requirement(group: str, raw: str) -> bytes:
    """严格解析唯一冻结PEP508子集，不使用第三方parser。

    Args:
        group: BASE或固定extra。
        raw: 原声明。
    Returns:
        四字段JSON canonical row。
    Raises:
        AssertionError: URL/marker/空白/重复/语法错误。
    """
    assert ";" not in raw and "@" not in raw and not any(char.isspace() for char in raw)
    match = _NAME.fullmatch(raw)
    assert match is not None
    extras = sorted(_normalized(item) for item in match.group(2).split(",")) if match.group(2) else []
    assert len(extras) == len(set(extras))
    tail = match.group(3)
    specs: list[str] = []
    offset = 0
    while offset < len(tail):
        spec = _SPEC.match(tail, offset)
        assert spec is not None
        specs.append(spec.group(1) + spec.group(2))
        offset = spec.end()
        if offset < len(tail):
            assert tail[offset] == ","
            offset += 1
    assert len(specs) == len(set(specs))
    return _wire([group, _normalized(match.group(1)), list(extras), list(sorted(specs))])


def _require_current_psutil(rows: Sequence[bytes]) -> None:
    """独立锁唯一normalized psutil的精确BASE声明，不从实际源值构建期望。

    Args:
        rows: 严格parser已产生的canonical依赖行。
    Returns:
        无。
    Raises:
        AssertionError: 缺失、重复、extra或bounds与固定期望不同。
        ValueError: 非法JSON行。
    """
    selected: list[bytes] = []
    for row in rows:
        decoded = cast(_Json, json.loads(row))
        assert type(decoded) is list and len(decoded) == 4
        if _text(decoded[1]) == "psutil":
            selected.append(row)
    assert selected == [_PSUTIL_ROW]


def _source_dependencies(project: _Record) -> tuple[bytes, ...]:
    """读取25+17完整source multiset并拒绝缺组/额外组/重复。

    Args:
        project: copied pyproject的project表。
    Returns:
        排序唯一42行。
    Raises:
        AssertionError: 任一精确组或声明不符。
    """
    optional = _record(project["optional-dependencies"])
    assert tuple(optional) == _GROUPS
    groups = [("BASE", _strings(project["dependencies"]))] + [(group, _strings(optional[group])) for group in _GROUPS]
    assert tuple(len(values) for _, values in groups) == _COUNTS
    rows = [_requirement(group, raw) for group, values in groups for raw in values]
    assert len(rows) == len(set(rows)) == _DEPENDENCY_TOTAL
    _require_current_psutil(rows)
    return tuple(sorted(rows))


def _wheel_dependencies(name: str, extras: Sequence[str], requirements: Sequence[str]) -> tuple[bytes, ...]:
    """核installed/wheel metadata完整42行和精确literal分发名。

    Args:
        name: METADATA Name。
        extras: 原序Provides-Extra。
        requirements: 全部Requires-Dist。
    Returns:
        排序唯一canonical rows。
    Raises:
        AssertionError: 非冻结marker或任何缺/多/重复。
    """
    assert name == "dayu-agent" and tuple(extras) == _GROUPS
    rows: list[bytes] = []
    for raw in requirements:
        if ";" not in raw:
            rows.append(_requirement("BASE", raw))
        else:
            requirement, marker = raw.split(";", 1)
            match = re.fullmatch(r' extra == "(browser|web|test|dev)"', marker)
            assert match is not None
            rows.append(_requirement(match.group(1), requirement))
    assert len(rows) == len(set(rows)) == _DEPENDENCY_TOTAL
    _require_current_psutil(rows)
    return tuple(sorted(rows))


def _project_inputs(source: Path, rows: tuple[_FileRow, ...]) -> tuple[str, tuple[bytes, ...]]:
    """在stage1之前闭合所有setuptools引用和discover输入。

    Args:
        source: verified copy。
        rows: 受控manifest。
    Returns:
        version与完整source依赖投影。
    Raises:
        AssertionError: backend/input引用逃逸、缺失或额外。
        ValueError: TOML无效。
    """
    data = _record(cast(_Json, tomllib.loads((source / "pyproject.toml").read_text())))
    backend = _record(data["build-system"])
    assert set(backend) == {"requires", "build-backend"}
    assert backend["build-backend"] == "setuptools.build_meta" and backend["requires"] == ["setuptools>=68", "wheel"]
    project = _record(data["project"])
    assert project["name"] == "dayu-agent" and "dynamic" not in project
    assert project["readme"] == "README.md" and project["license"] == {"file": "LICENSE"}
    assert _record(project["scripts"])["dayu-host-store-v3"] == "dayu.packaging.host_store_v3.runtime_broker:main"
    setuptools = _record(_record(data["tool"])["setuptools"])
    assert set(setuptools) == {"packages", "package-data"}
    finder = _record(_record(setuptools["packages"])["find"])
    assert set(finder) == {"where", "include", "exclude"}
    assert finder["where"] == ["."] and finder["include"] == ["dayu*"]
    assert _strings(finder["exclude"]) == ["tests*", "utils*", "docs*", "workspace*", "ref*", "internel*"]
    selected = {row.path for row in rows}
    assert {"LICENSE", "NOTICE", "README.md", "pyproject.toml"} <= selected
    package_data = _record(setuptools["package-data"])
    for package, patterns in package_data.items():
        assert re.fullmatch(r"dayu(?:\.[a-zA-Z_][a-zA-Z_0-9]*)+", package)
        directory = source.joinpath(*package.split("."))
        assert directory.is_dir()
        for pattern in _strings(patterns):
            assert not pattern.startswith("/") and ".." not in pattern.split("/") and "\\" not in pattern
            members = list(directory.glob(pattern))
            if not glob.has_magic(pattern):
                assert len(members) == 1
                literal = directory / pattern
                info = literal.lstat()
                assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                assert literal.relative_to(source).as_posix() in selected
            for member in members:
                assert member.is_file() and member.relative_to(source).as_posix() in selected
    assert tuple(sorted(item.name for item in source.iterdir())) == _ROOT_ENTRIES
    return _text(project["version"]), _source_dependencies(project)


def _require_host_module_projection(root: Path, expected: tuple[str, ...]) -> None:
    """按已获准发行角色校验指定目录中的 exact Host package files。

    Args:
        root: 当前受控源码副本或安装根。
        expected: 从授权源角色获得的精确路径，顺序固定。
    Returns:
        无。
    Raises:
        AssertionError 或 OSError: 路径缺失、文件集合或类型失配。
    """
    package = root / _HOST_PACKAGE
    runtime = package / "host_store_v3"
    assert stat.S_ISDIR(package.lstat().st_mode) and stat.S_ISDIR(runtime.lstat().st_mode)
    assert {item.name for item in package.iterdir()} == {"__init__.py", "host_store_v3"}
    assert {item.name for item in runtime.iterdir()} == {Path(name).name for name in expected[1:]}
    assert all(stat.S_ISREG((root / name).lstat().st_mode) for name in expected)


def _wheel(
    path: Path, version: str, dependency_rows: tuple[bytes, ...], source: Path, expected: tuple[str, ...],
) -> _Record:
    """只读ZIP核唯一规范wheel、literal metadata和完整runtime资源。

    Args:
        path: 唯一wheel。
        version: copied project版本。
        dependency_rows: source完整42行。
        source: verified copy。
        expected: 对应该源角色的闭合包文件。
    Returns:
        wheel和runtime内容摘要。
    Raises:
        AssertionError: wheel成员、metadata、依赖或entrypoint错误。
        zipfile.BadZipFile: 非合法wheel。
    """
    assert path.name.startswith("dayu_agent-" + version + "-") and path.suffix == ".whl"
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        for member in archive.infolist():
            assert not member.filename.startswith("/") and ".." not in member.filename.split("/") and "\\" not in member.filename
            assert not stat.S_ISLNK(member.external_attr >> 16)
        metadata_names = [name for name in names if name.endswith(".dist-info/METADATA")]
        assert len(metadata_names) == 1
        metadata = email.parser.Parser().parsestr(archive.read(metadata_names[0]).decode())
        assert metadata["Name"] == "dayu-agent" and metadata["Version"] == version
        assert _wheel_dependencies(metadata["Name"], metadata.get_all("Provides-Extra", []), metadata.get_all("Requires-Dist", [])) == dependency_rows
        entry_names = [name for name in names if name.endswith(".dist-info/entry_points.txt")]
        assert len(entry_names) == 1
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(archive.read(entry_names[0]).decode())
        assert parser["console_scripts"]["dayu-host-store-v3"] == "dayu.packaging.host_store_v3.runtime_broker:main"
        runtime_prefix = "dayu/packaging/host_store_v3/"
        assert {name for name in names if name.startswith(_HOST_PACKAGE + "/")} == set(expected)
        for name in expected:
            assert archive.read(name) == source.joinpath(*name.split("/")).read_bytes()
        assert archive.read("dayu/packaging/__init__.py") == archive.read(runtime_prefix + "__init__.py") == b""
        return {"wheel_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "runtime_sha256": hashlib.sha256(archive.read(runtime_prefix + "runtime_broker.py")).hexdigest()}


def _check_installed_host_modules(virtualenv: Path, source: Path, expected: tuple[str, ...]) -> None:
    """独立核对该临时 venv 中 Host 包的精确成员和原源码字节。

    Args:
        virtualenv: 此五阶段 smoke 自己持有的隔离安装目录。
        source: 同一 smoke 的冻结源码副本。
        expected: 经过 source role 预先绑定的精确模块投影。
    Returns:
        无。
    Raises:
        AssertionError 或 OSError: 目录缺失、成员类型、集合或内容漂移。
    """
    roots = tuple(virtualenv.glob("lib/python*/site-packages"))
    assert len(roots) == 1
    installed = roots[0]
    _require_host_module_projection(installed, expected)
    for name in expected:
        assert (installed / name).read_bytes() == (source / name).read_bytes()


def _environment(root: Path) -> dict[str, str]:
    """建立exact sanitized环境，不复制ambient任何值。

    Args:
        root: 本test独占根。
    Returns:
        精确排序的环境。
    Raises:
        无。
    """
    values = {"HOME": str(root / "home"), "TMPDIR": str(root / "tmp"), "TEMP": str(root / "tmp"), "TMP": str(root / "tmp"), "XDG_CACHE_HOME": str(root / "xdg-cache"), "PIP_CACHE_DIR": str(root / "pip-cache"), "PIP_BUILD_TRACKER": str(root / "pip-build-tracker"), "PIP_CONFIG_FILE": "/dev/null", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "PYTHONHASHSEED": "0", "LANG": "C", "LC_ALL": "C"}
    return dict(sorted(values.items()))


@dataclass(slots=True)
class _Capture:
    """实时限额的两个独立输出缓冲区。"""

    stdout: bytearray = field(default_factory=bytearray)
    stderr: bytearray = field(default_factory=bytearray)

    def accept(self, stream: _Stream, chunk: bytes) -> None:
        """超限前拒绝追加，使内存始终有界。

        Args:
            stream: 精确流名。
            chunk: 一次非阻塞读取。
        Returns:
            无。
        Raises:
            OverflowError: 累计超过冻结1MiB。
        """
        buffer = self.stdout if stream == "stdout" else self.stderr
        if len(buffer) + len(chunk) > _OUTPUT_CAP:
            raise OverflowError("P0_STAGE_OUTPUT_LIMIT:" + stream)
        buffer.extend(chunk)


def _group_exists(pgid: int) -> bool:
    """仅观察当前owned PGID，不枚举其他进程。

    Args:
        pgid: 刚由本owner创建的session/group。
    Returns:
        该组是否仍存在。
    Raises:
        PermissionError: 不能核own group。
    """
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False


def _finish_group(process: subprocess.Popen[bytes]) -> None:
    """成功与失败都终止整组，wait顶层并有界确认无存活后代。

    Args:
        process: 本owner刚启动的新session顶层。
    Returns:
        无。
    Raises:
        AssertionError: owned group仍未清空。
        PermissionError: owned group不可观察。
    """
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=_CLEANUP_NS / 1000000000)
        except subprocess.TimeoutExpired:
            pass
        deadline = time.monotonic_ns() + _CLEANUP_NS
        while _group_exists(process.pid) and time.monotonic_ns() < deadline:
            time.sleep(0.01)
        if process.poll() is not None and not _group_exists(process.pid):
            return
    raise AssertionError("P0_OWNED_PROCESS_GROUP_NOT_EMPTY")


def _read_events(selector: selectors.BaseSelector, capture: _Capture, timeout: float) -> None:
    """非阻塞读取就绪流，每次读取即执行限额。

    Args:
        selector: 本阶段两个pipe。
        capture: 有界结果。
        timeout: 有界等待秒数。
    Returns:
        无。
    Raises:
        OverflowError: 立刻拒绝并由owner杀整组。
        OSError: pipe读取失败。
    """
    for key, _ in selector.select(timeout):
        try:
            chunk = os.read(key.fd, 65536)
        except BlockingIOError:
            continue
        if not chunk:
            selector.unregister(key.fd)
        else:
            assert key.data in ("stdout", "stderr")
            capture.accept(key.data, chunk)


def _capture_process(process: subprocess.Popen[bytes], selector: selectors.BaseSelector, capture: _Capture) -> None:
    """整个阶段独立120秒，top退出即交整组cleanup处理descendants。

    Args:
        process: 当前owner顶层。
        selector: 非阻塞输出pipe。
        capture: 两独立限额缓冲。
    Returns:
        无。
    Raises:
        TimeoutError: 本阶段超时。
        OverflowError: 输出超限。
    """
    deadline = time.monotonic_ns() + _STAGE_NS
    while process.poll() is None:
        remaining = deadline - time.monotonic_ns()
        if remaining <= 0:
            raise TimeoutError("P0_STAGE_TIMEOUT")
        _read_events(selector, capture, min(0.05, remaining / 1000000000))


def _drain_after_group(selector: selectors.BaseSelector, capture: _Capture) -> None:
    """整组退出后有界收尾pipe，拒绝逸出后代继续持有输出。

    Args:
        selector: 当前pipe集合。
        capture: 已有捕获。
    Returns:
        无。
    Raises:
        AssertionError: 组空后仍有pipe持有者。
        OverflowError: 收尾输出越界。
    """
    deadline = time.monotonic_ns() + _CLEANUP_NS
    while selector.get_map() and time.monotonic_ns() < deadline:
        _read_events(selector, capture, 0.01)
    assert not selector.get_map(), "P0_OUTPUT_PIPE_HELD_OUTSIDE_OWNED_GROUP"


def _run_stage(argv: Sequence[str], environment: dict[str, str]) -> _Record:
    """唯一top-level spawn owner，实际5阶段逐次调用同一安全边界。

    Args:
        argv: 冻结精确阶段argv。
        environment: 精确本test环境。
    Returns:
        完整有界输出与实际终态。
    Raises:
        OSError: spawn失败。
        AssertionError: exit/清理/FD错误。
        TimeoutError: 超时。
        OverflowError: 输出超限。
    """
    try:
        process = subprocess.Popen(tuple(argv), cwd="/", env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True, start_new_session=True)
    except OSError as error:
        print("P0_STAGE_SPAWN_FAILURE=" + _wire({"argv": list(argv), "failure_class": type(error).__name__}).decode())
        raise
    capture: _Capture | None = None
    selector: selectors.BaseSelector | None = None
    cleanup_attempted = False
    selector_entered = False
    try:
        capture = _Capture()
        selector = selectors.DefaultSelector()
        with selector:
            selector_entered = True
            try:
                assert process.stdout is not None and process.stderr is not None
                for stream, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
                    os.set_blocking(pipe.fileno(), False)
                    selector.register(pipe, selectors.EVENT_READ, stream)
                _capture_process(process, selector, capture)
            finally:
                cleanup_attempted = True
                _finish_group(process)
                _drain_after_group(selector, capture)
    finally:
        try:
            if not cleanup_attempted:
                _finish_group(process)
        finally:
            try:
                if selector is not None and not selector_entered:
                    selector.close()
            finally:
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()
                stdout = bytes(capture.stdout) if capture is not None else b""
                stderr = bytes(capture.stderr) if capture is not None else b""
                print("P0_STAGE_OBSERVATION=" + _wire({"argv": list(argv), "returncode": process.returncode, "stdout": stdout.decode(errors="replace"), "stderr": stderr.decode(errors="replace")}).decode())
    assert capture is not None
    assert process.returncode == 0, ("P0_STAGE_EXIT", process.returncode, bytes(capture.stderr).decode(errors="replace"))
    return {"argv": list(argv), "cwd": "/", "environment": dict(environment), "returncode": process.returncode, "pgid_empty": True, "stdout": bytes(capture.stdout).decode(), "stderr": bytes(capture.stderr).decode()}


def _no_escape(source: str) -> None:
    """核绑定工具源码没有session/PGID/可继承FD逃逸设置。

    Args:
        source: 只读stdlib或工具函数代码。
    Returns:
        无。
    Raises:
        AssertionError: 显式逃逸或FD边界放宽。
    """
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                assert node.func.attr not in ("setsid", "setpgid", "set_inheritable")
            for keyword in node.keywords:
                if keyword.arg == "start_new_session":
                    assert isinstance(keyword.value, ast.Constant) and keyword.value.value is False
                if keyword.arg == "close_fds":
                    assert isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                if keyword.arg == "pass_fds":
                    assert isinstance(keyword.value, (ast.Tuple, ast.List)) and keyword.value.elts == []


def _tool_audit() -> _Record:
    """只读绑定3.11及必要venv/ensurepip/pip/backend派生代码。

    Args:
        无。
    Returns:
        binary和已核代码身份，不读取凭据或Main业务。
    Raises:
        AssertionError: 工具不符或必要代码显式逃逸。
        OSError: 绑定工具不可读。
    """
    assert sys.version_info[:2] == (3, 11)
    assert Path(sys.executable).absolute() == _TOOL
    tool = _TOOL.resolve(strict=True)
    info = tool.stat()
    assert stat.S_ISREG(info.st_mode)
    sources: dict[str, str] = {}
    for module in (venv, ensurepip):
        assert module.__file__ is not None
        path = Path(module.__file__)
        sources[str(path)] = path.read_text()
    for package, members in (("pip", ("pip/_internal/utils/subprocess.py", "pip/__pip-runner__.py")), ("setuptools", ("setuptools/build_meta.py", "setuptools/_distutils/spawn.py"))):
        distribution = importlib.metadata.distribution(package)
        selected_members = list(members)
        if package == "pip":
            selected_members += [str(member) for member in distribution.files or () if str(member).startswith("pip/_internal/build_env/") and str(member).endswith(".py")]
            assert len(selected_members) > len(members)
        for member in selected_members:
            path = Path(str(distribution.locate_file(member)))
            assert path.is_file(), str(path)
            sources[str(path)] = path.read_text()
    for source in sources.values():
        _no_escape(source)
    assert venv.__file__ is not None and ensurepip.__file__ is not None
    call = _definition_source(sources[str(Path(venv.__file__))], "_call_new_python")
    assert "env = os.environ.copy()" in call and "env['VIRTUAL_ENV'] = context.env_dir" in call
    normalized_call = ast.unparse(ast.parse(call))
    assert "kwargs['cwd'] = context.env_dir" in normalized_call and "kwargs['env'] = env" in normalized_call
    assert "kwargs['executable'] = context.env_exec_cmd" in normalized_call
    pip_runner = _definition_source(sources[str(Path(ensurepip.__file__))], "_run_pip")
    assert "subprocess.run(" in pip_runner and "check=True" in pip_runner
    return {"python": str(_TOOL), "resolved_python": str(tool), "python_dev": info.st_dev, "python_ino": info.st_ino, "python_version": sys.version, "pip_version": importlib.metadata.version("pip"), "setuptools_version": importlib.metadata.version("setuptools"), "necessary_derivation_code_sha256": {path: hashlib.sha256(source.encode()).hexdigest() for path, source in sorted(sources.items())}, "descendant_policy": "same_owned_PGID;sanitized_parent_environment;stdlib_venv_VIRTUAL_ENV_and_owned_cwd_derivation_only;no_explicit_session_or_FD_escape"}


def _protected_roots() -> dict[str, list[int]]:
    """仅观察两个明确禁止根自身metadata，不枚举业务或凭据。

    Args:
        无。
    Returns:
        no-follow root身份/权限/拥有者/时间元数据。
    Raises:
        AssertionError: 根不是精确目录。
        OSError: 根不可观察。
    """
    result: dict[str, list[int]] = {}
    for path in _FORBIDDEN:
        info = path.lstat()
        assert stat.S_ISDIR(info.st_mode)
        result[str(path)] = [info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns]
    return result


def _outside_forbidden(root: Path) -> None:
    """本test根必须绝对、独占且与禁止根不相交。

    Args:
        root: 拟建ephemeral路径。
    Returns:
        无。
    Raises:
        AssertionError: 根或其ancestor可误删禁止范围。
    """
    assert root.is_absolute()
    resolved = root.resolve(strict=False)
    for forbidden in _FORBIDDEN:
        protected = forbidden.resolve(strict=True)
        assert not resolved.is_relative_to(protected) and not protected.is_relative_to(resolved)


def _source_root() -> tuple[Path, tuple[str, ...]]:
    """以当前测试自身no-follow regular位置绑定隔离source。

    Args:
        无。
    Returns:
        当前隔离仓库根和此角色唯一允许的包集合。
    Raises:
        AssertionError: 测试身份或源根指向Main。
    """
    path = Path(__file__).absolute()
    info = path.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    root = path.parents[2]
    assert root in _AUTHORIZED_WORKTREES
    return root, _AUTHORIZED_WORKTREES[root]


def _manifest_identity(rows: tuple[_FileRow, ...]) -> str:
    """完整排序源manifest的稳定digest。

    Args:
        rows: 全部selected leaves。
    Returns:
        含mode的canonical SHA。
    Raises:
        ValueError: 记录不可编码。
    """
    projection: list[_Json] = [[row.path, row.size, row.sha256, row.mode] for row in rows]
    return hashlib.sha256(_wire(projection)).hexdigest()


def _remove_owned(parent_fd: int, name: str, expected: tuple[int, int]) -> None:
    """只删除本test exclusive创建、身份仍相同的唯一根。

    Args:
        parent_fd: retained父FD。
        name: 本test唯一basename。
        expected: 创建时dev/ino。
    Returns:
        无。
    Raises:
        AssertionError: 根被替换或清理后仍存在。
        OSError: 删除失败。
    """
    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    assert stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == expected
    assert shutil.rmtree.avoids_symlink_attacks
    shutil.rmtree(name, dir_fd=parent_fd)
    with pytest.raises(FileNotFoundError):
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    os.fsync(parent_fd)


def _smoke(tmp_path: Path) -> _Record:
    """唯一完整五阶段smoke，成功/失败都清组删owned根并复核投影。

    Args:
        tmp_path: pytest管理、禁止根之外的私有父目录。
    Returns:
        非持久权威的实际terminal/identity回执。
    Raises:
        AssertionError: 任一步身份/输入/输出/cleanup不符。
        OSError: OS或spawn失败。
        TimeoutError: 阶段超时。
        OverflowError: 输出越界。
    """
    recipe = _recipe()
    root = tmp_path / "p0-owned-wheel"
    _outside_forbidden(root)
    authority, expected_modules = _source_root()
    protected = _protected_roots()
    tools = _tool_audit()
    expected_rows: tuple[_FileRow, ...] | None = None
    receipt: _Record = {"wheel_smoke": "EPHEMERAL_NON_AUTHORITATIVE", "persistent_install": False, "deployment_readiness": False, "global_zero_write_claim": False, "source_authority_root": str(authority), "tool_binding": tools, "forbidden_projection": "named_root_metadata_only_plus_authorized_selected_source_complete_bytes", "stages": [], "validation_profile": _SUCCESSOR_PROFILE, "legacy_recipe_sha256": _LEGACY_RECIPE_SHA256, "legacy_import_sha256": _LEGACY_IMPORT_SHA256, "successor_import_sha256": _SUCCESSOR_IMPORT_SHA256, "dependency_group_counts": list(_COUNTS)}
    stages: list[_Json] = []
    receipt["stages"] = stages
    with ExitStack() as stack:
        parent_fd = _hold_directory(tmp_path, stack)
        owned_fd = _mkdir_at(parent_fd, root.name)
        info = os.fstat(owned_fd)
        os.close(owned_fd)
        try:
            with _hold_source(authority) as source:
                expected_rows = source.rows
                receipt["source_manifest_sha256"] = _manifest_identity(source.rows)
                receipt["source_file_count"] = len(source.rows)
                for name in ("source", "wheel", "venv", "home", "tmp", "xdg-cache", "pip-cache", "pip-build-tracker"):
                    with ExitStack() as creation:
                        fd = _hold_directory(root, creation)
                        child = _mkdir_at(fd, name)
                        os.close(child)
                copied = root / "source"
                _copy_source(source, copied)
                with _hold_source(authority) as second:
                    assert second.rows == source.rows
                _require_host_module_projection(copied, expected_modules)
                version, dependencies = _project_inputs(copied, source.rows)
                receipt["dependency_rows_sha256"] = hashlib.sha256(b"\n".join(dependencies)).hexdigest()
                receipt["dependency_row_count"] = len(dependencies)
                environment = _environment(root)
                try:
                    stages.append(_run_stage((str(_TOOL), "-I", "-B", "-m", "venv", str(root / "venv")), environment))
                    stages.append(_run_stage((str(_TOOL), "-I", "-B", "-m", "pip", "wheel", "--no-deps", "--no-index", "--no-build-isolation", "--disable-pip-version-check", "--no-cache-dir", "--wheel-dir", str(root / "wheel"), str(copied)), environment))
                    wheels = list((root / "wheel").iterdir())
                    assert len(wheels) == 1 and wheels[0].is_file()
                    receipt["wheel"] = _wheel(wheels[0], version, dependencies, copied, expected_modules)
                    python = str(root / "venv/bin/python")
                    stages.append(_run_stage((python, "-I", "-B", "-m", "pip", "install", "--no-deps", "--no-index", "--disable-pip-version-check", "--no-cache-dir", "--no-compile", str(wheels[0])), environment))
                    stages.append(_run_stage((python, "-I", "-B", "-c", _p3a_successor_import_code(recipe).decode(), str(root / "venv"), str(copied / "pyproject.toml")), environment))
                    assert _record(stages[3])["stdout"] == recipe["import_success_stdout"].replace("\\n", "\n")
                    assert _record(stages[3])["stderr"] == ""
                    _check_installed_host_modules(root / "venv", copied, expected_modules)
                    stages.append(_run_stage((str(root / "venv/bin/dayu-host-store-v3"),), environment))
                    assert _record(stages[4])["stdout"] == recipe["runtime_success_stdout"].replace("\\n", "\n")
                    assert _record(stages[4])["stderr"] == "" and len(stages) == 5
                finally:
                    with _hold_source(authority) as final:
                        assert final.rows == source.rows
                    for fd in (*source.files.values(), *source.directories.values()):
                        assert not os.get_inheritable(fd)
        finally:
            try:
                _remove_owned(parent_fd, root.name, (info.st_dev, info.st_ino))
            finally:
                if expected_rows is not None:
                    with _hold_source(authority) as after_cleanup:
                        assert after_cleanup.rows == expected_rows
                assert _protected_roots() == protected
    receipt["owned_root_removed"] = True
    receipt["forbidden_metadata_unchanged"] = True
    return receipt


@pytest.mark.integration
def test_complete_ephemeral_five_stage_distribution(tmp_path: Path) -> None:
    """在Controller稳定窗口实际执行完整冻结Recipe，不能以纯测试代替。

    Args:
        tmp_path: pytest独占临时父目录。
    Returns:
        无。
    Raises:
        AssertionError: 分发或清理失败。
    """
    receipt = _smoke(tmp_path)
    print("P0_DISTRIBUTION_RECEIPT=" + _wire(receipt).decode())


def _definition_source(source: str, name: str) -> str:
    """只以AST读取已绑定stdlib私有函数，不调用私有API。

    Args:
        source: 原代码。
        name: 固定必要派生函数。
    Returns:
        原函数完整文本。
    Raises:
        AssertionError: 函数缺失或不唯一。
    """
    nodes = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(nodes) == 1
    text = ast.get_source_segment(source, nodes[0])
    assert text is not None
    return text


def _synthetic_project() -> _Record:
    """建立42行完整synthetic PEP508输入，不读取主仓业务。

    Args:
        无。
    Returns:
        独立project字典。
    Raises:
        无。
    """
    optional: _Record = {group: [f"{group}-dep{index}>=1,<3" for index in range(count)] for group, count in zip(_GROUPS, _COUNTS[1:], strict=True)}
    base: list[_Json] = [f"base-dep{index}>=1,<3" for index in range(24)]
    base.append(_PSUTIL_REQUIREMENT)
    return {"name": "dayu-agent", "version": "1.2.3", "readme": "README.md", "license": {"file": "LICENSE"}, "scripts": {"dayu-host-store-v3": "dayu.packaging.host_store_v3.runtime_broker:main"}, "dependencies": base, "optional-dependencies": optional}


def _synthetic_requirements(project: _Record) -> list[str]:
    """以明确source值建立metadata声明，用来独立变异比较。

    Args:
        project: synthetic project。
    Returns:
        42个metadata原声明。
    Raises:
        AssertionError: 值类型不符。
    """
    requirements = _strings(project["dependencies"])
    for group, values in _record(project["optional-dependencies"]).items():
        requirements += [raw + '; extra == "' + group + '"' for raw in _strings(values)]
    return requirements


def _tiny_source(path: Path) -> Path:
    """创建独占小型synthetic源树，只供纯文件边界测试。

    Args:
        path: pytest私有父目录。
    Returns:
        创建的源根。
    Raises:
        OSError: 创建失败。
    """
    root = path / "synthetic-source"
    root.mkdir(mode=0o700)
    (root / "dayu").mkdir(mode=0o700)
    for name, raw in (("LICENSE", b"synthetic license\n"), ("NOTICE", b"synthetic notice\n"), ("README.md", b"synthetic readme\n"), ("pyproject.toml", b"[project]\nname='dayu-agent'\n"), ("dayu/__init__.py", b"\n")):
        (root / name).write_bytes(raw)
    return root


def test_exact_recipe_import_preimage_and_sanitized_environment(tmp_path: Path) -> None:
    """fixture只读核原import代码、exact环境与冻结5阶段字段。

    Args:
        tmp_path: 独占synthetic路径。
    Returns:
        无。
    Raises:
        AssertionError: 原字节或环境漂移。
    """
    recipe = _recipe()
    assert recipe["subprocess_stage_count"] == "5"
    assert recipe["subprocess_policy"] == "cwd=/,stdin=/dev/null,fds=0|1|2,new_session=TRUE,timeout_ns=120000000000,stdout_max_bytes=1048576,stderr_max_bytes=1048576"
    environment = _environment(tmp_path)
    assert list(environment) == sorted(environment)
    assert set(environment) == {"HOME", "TMPDIR", "TEMP", "TMP", "XDG_CACHE_HOME", "PIP_CACHE_DIR", "PIP_BUILD_TRACKER", "PIP_CONFIG_FILE", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE", "PYTHONHASHSEED", "LANG", "LC_ALL"}
    assert not set(recipe["subprocess_absent_env"].split(",")) & set(environment)
    assert all(value.startswith(str(tmp_path)) for key, value in environment.items() if key in ("HOME", "TMPDIR", "TEMP", "TMP", "XDG_CACHE_HOME", "PIP_CACHE_DIR", "PIP_BUILD_TRACKER"))
    assert _import_code(recipe) == _import_code(_recipe())


def test_held_source_copy_second_pass_and_readonly_projection(tmp_path: Path) -> None:
    """小型source实际检验heldFD、0444/readback和第二轮一致。

    Args:
        tmp_path: 独占synthetic目录。
    Returns:
        无。
    Raises:
        AssertionError: copy或FD/manifest边界错误。
    """
    root = _tiny_source(tmp_path)
    (root / "dayu/__pycache__").mkdir()
    (root / "dayu/__pycache__/ignored.pyc").write_bytes(b"synthetic")
    (root / "dayu/ignored.pyc").write_bytes(b"synthetic")
    destination = tmp_path / "copy"
    destination.mkdir(mode=0o700)
    with _hold_source(root) as source:
        assert len(source.rows) == 5
        assert all(not os.get_inheritable(fd) for fd in (*source.files.values(), *source.directories.values()))
        _copy_source(source, destination)
        with _hold_source(root) as second:
            assert source.rows == second.rows and _manifest_identity(source.rows) == _manifest_identity(second.rows)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o444 for path in destination.rglob("*") if path.is_file())


@pytest.mark.parametrize("mutation", ("symlink", "hardlink", "fifo", "case_alias", "nfc_alias", "missing_root"))
def test_source_manifest_rejects_hostile_entries_before_stage1(tmp_path: Path, mutation: str) -> None:
    """源输入的symlink/special/alias/缺失都不能进入任何stage。

    Args:
        tmp_path: 仅synthetic源。
        mutation: 固定敌手类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误输入未拒绝。
    """
    root = _tiny_source(tmp_path)
    if mutation == "symlink":
        (root / "dayu/alias.py").symlink_to("__init__.py")
    elif mutation == "hardlink":
        os.link(root / "dayu/__init__.py", root / "dayu/alias.py")
    elif mutation == "fifo":
        os.mkfifo(root / "dayu/fifo")
    elif mutation == "case_alias":
        (root / "dayu/CASE.py").write_bytes(b"a")
        (root / "dayu/case.py").write_bytes(b"b")
        if len([p for p in (root / "dayu").iterdir() if p.name.lower() == "case.py"]) < 2:
            pytest.skip("当前文件系统本身拒绝双case实体")
    elif mutation == "nfc_alias":
        (root / "dayu/e\u0301.py").write_bytes(b"a")
    else:
        (root / "NOTICE").unlink()
    with pytest.raises((AssertionError, FileNotFoundError)):
        with _hold_source(root):
            pass


def test_held_source_detects_post_manifest_content_drift(tmp_path: Path) -> None:
    """heldFD内容变化不能被旧manifest或copy身份掩盖。

    Args:
        tmp_path: synthetic源。
    Returns:
        无。
    Raises:
        AssertionError: 篡改内容被copy成功。
    """
    root = _tiny_source(tmp_path)
    destination = tmp_path / "copy"
    destination.mkdir(mode=0o700)
    with _hold_source(root) as source:
        (root / "README.md").write_bytes(b"different synthetic content\n")
        with pytest.raises(AssertionError):
            _copy_source(source, destination)
        with _hold_source(root) as second:
            assert source.rows != second.rows


def test_pep508_full_42_rows_and_operator_order_only_equal() -> None:
    """完整42行必须相等，operator顺序变化保持同一含义。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 完整投影丢失或规范规则不符。
    """
    project = _synthetic_project()
    source = _source_dependencies(project)
    requirements = _synthetic_requirements(project)
    assert _wheel_dependencies("dayu-agent", _GROUPS, requirements) == source
    assert _wheel_dependencies("dayu-agent", _GROUPS, [raw.replace(">=1,<3", "<3,>=1") for raw in requirements]) == source
    assert _requirement("BASE", "Foo_Bar[x.Y,z]>=1") == _requirement("BASE", "foo-bar[x-y,z]>=1")


@pytest.mark.parametrize("requirement", ("x[x,x]>=1", "x>=1,>=1", "x>=1;python_version>'3'", "x@https://example.invalid/x.whl", "x >=1", "x>=1,", "x[]>=1"))
def test_pep508_rejects_grammar_duplicate_url_marker_and_whitespace(requirement: str) -> None:
    """独立严格子集不能借第三方宽松parser接受额外语法。

    Args:
        requirement: 合成敌手声明。
    Returns:
        无。
    Raises:
        AssertionError: 错误语法被接受。
    """
    with pytest.raises(AssertionError):
        _requirement("BASE", requirement)


@pytest.mark.parametrize("mutation", ("missing_base", "extra_base", "changed_bound", "duplicate_base", "missing_optional", "extra_optional", "changed_optional", "duplicate_optional", "missing_group", "unknown_group", "reordered_group", "wheel_marker", "wheel_foreign", "wheel_conjunction", "wheel_bad_extra", "wheel_url", "extra_missing", "extra_additional", "metadata_underscore", "metadata_other"))
def test_full_dependency_multiset_rejects_every_frozen_hostile(mutation: str) -> None:
    """source/wheel的所有冻结变异都破坏完整42行等价或严格语法。

    Args:
        mutation: 固定敌手分区。
    Returns:
        无。
    Raises:
        AssertionError: 变异未拒绝或未改变完整投影。
    """
    project = _synthetic_project()
    baseline = _source_dependencies(project)
    optional = _record(project["optional-dependencies"])
    requirements = _synthetic_requirements(project)
    extras: list[str] = list(_GROUPS)
    name = "dayu-agent"
    if mutation in ("missing_base", "extra_base", "changed_bound", "duplicate_base"):
        base = _strings(project["dependencies"])
        if mutation == "missing_base":
            base.pop()
        elif mutation == "extra_base":
            base.append("extra-package>=1")
        elif mutation == "changed_bound":
            base[0] = "base-dep0>=2,<3"
        else:
            base[0] = base[1]
        project["dependencies"] = list(base)
    elif mutation in ("missing_optional", "extra_optional", "changed_optional", "duplicate_optional"):
        values = _strings(optional["browser"])
        if mutation == "missing_optional":
            values.pop()
        elif mutation == "extra_optional":
            values.append("extra-browser>=1")
        elif mutation == "changed_optional":
            values[0] = "browser-dep0>=2,<3"
        else:
            values[0] = values[1]
        optional["browser"] = list(values)
    elif mutation == "missing_group":
        del optional["web"]
    elif mutation == "unknown_group":
        optional["unknown"] = ["u>=1"]
    elif mutation == "reordered_group":
        project["optional-dependencies"] = dict(reversed(list(optional.items())))
    elif mutation.startswith("wheel_"):
        requirements[-1] = {"wheel_marker": "dev-dep7>=1; python_version == '3'", "wheel_foreign": 'dev-dep7>=1; extra == "foreign"', "wheel_conjunction": 'dev-dep7>=1; extra == "dev" and os_name == "posix"', "wheel_bad_extra": "dev-dep7>=1;extra=='dev'", "wheel_url": "dev-dep7@https://example.invalid/a"}[mutation]
    elif mutation == "extra_missing":
        extras.pop()
    elif mutation == "extra_additional":
        extras.append("unknown")
    else:
        name = "dayu_agent" if mutation == "metadata_underscore" else "dayu"
    try:
        actual_source = _source_dependencies(project)
        actual_wheel = _wheel_dependencies(name, extras, requirements)
    except AssertionError:
        return
    assert actual_source != baseline or actual_source != actual_wheel


class _FakePipe:
    """完全合成pipe，不打开真实FD。"""

    def __init__(self, fd: int) -> None:
        """保存合成FD。

        Args:
            fd: 仅供记录。
        Returns:
            无。
        Raises:
            无。
        """
        self.fd = fd
        self.closed = False

    def fileno(self) -> int:
        """返回不实际读取的编号。

        Args:
            无。
        Returns:
            合成FD。
        Raises:
            无。
        """
        return self.fd

    def close(self) -> None:
        """标记pipe关闭。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.closed = True


class _FakeProcess:
    """只供纯测试的顶层已退出、后代可能仍活模型。"""

    def __init__(self) -> None:
        """建立完全合成状态。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.pid = 987654321
        self.returncode: int | None = 0
        self.stdout = _FakePipe(111)
        self.stderr = _FakePipe(112)
        self.waits = 0

    def poll(self) -> int | None:
        """返回显式顶层状态。

        Args:
            无。
        Returns:
            当前退出码。
        Raises:
            无。
        """
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        """只记录wait，不观察真实进程。

        Args:
            timeout: 有界等待参数。
        Returns:
            合成退出0。
        Raises:
            无。
        """
        assert timeout is not None and timeout <= 2
        self.waits += 1
        return 0


class _FakeSelector:
    """阶段纯测试所用显式selector上下文。"""

    def __enter__(self) -> _FakeSelector:
        """返回合成selector。

        Args:
            无。
        Returns:
            同一实例。
        Raises:
            无。
        """
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: _Traceback | None) -> None:
        """退出合成selector，无OS资源。

        Args:
            exc_type: 原异常类型。
            exc: 原异常。
            traceback: 原traceback。
        Returns:
            无。
        Raises:
            无。
        """
        self.close()

    def close(self) -> None:
        """记录标准selector context退出的close语义。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.closed = True

    def register(self, pipe: _FakePipe, events: int, data: str) -> None:
        """记录合法的两个合成pipe。

        Args:
            pipe: 合成pipe。
            events: READ事件。
            data: 精确流名。
        Returns:
            无。
        Raises:
            AssertionError: selector边界错误。
        """
        assert pipe.fd in (111, 112) and events == selectors.EVENT_READ and data in ("stdout", "stderr")


class _StageFault:
    """故障不启动进程，只保capture→整组cleanup→drain顺序。"""

    def __init__(self, case: str) -> None:
        """保存固定故障。

        Args:
            case: 合成分区。
        Returns:
            无。
        Raises:
            无。
        """
        self.case = case
        self.events: list[str] = []

    def capture(self, process: subprocess.Popen[bytes], selector: selectors.BaseSelector, capture: _Capture) -> None:
        """在阶段捕获点触发故障或模拟后代持pipe。

        Args:
            process: 合成顶层。
            selector: 合成selector。
            capture: 真实有界缓冲。
        Returns:
            无。
        Raises:
            TimeoutError: 超时case。
            OverflowError: stdout/stderr累计越界。
        """
        self.events.append("capture:" + self.case)
        if self.case == "timeout":
            raise TimeoutError("synthetic timeout")
        if self.case in ("stdout_overflow", "stderr_overflow"):
            capture.accept("stdout" if self.case == "stdout_overflow" else "stderr", b"a" * _OUTPUT_CAP)
            capture.accept("stdout" if self.case == "stdout_overflow" else "stderr", b"x")
        if self.case == "exit":
            process.returncode = 17
        else:
            capture.accept("stdout", b"synthetic")

    def finish(self, process: subprocess.Popen[bytes]) -> None:
        """即使顶层已退出也记录整owned descendant group处理。

        Args:
            process: 合成owned顶层。
        Returns:
            无。
        Raises:
            无。
        """
        assert process.pid == 987654321
        process.wait(timeout=2)
        self.events.append("group_terminated_and_empty")

    def drain(self, selector: selectors.BaseSelector, capture: _Capture) -> None:
        """只有整组清空后才收尾pipe。

        Args:
            selector: 合成selector。
            capture: 有界缓冲。
        Returns:
            无。
        Raises:
            AssertionError: group尚未处理。
        """
        assert self.events[-1] == "group_terminated_and_empty"
        self.events.append("drain_after_group")


@pytest.mark.parametrize("case", ("venv_ensurepip_descendant", "pip_backend_descendant", "parent_exit_holds_stdout", "parent_exit_holds_stderr", "timeout", "stdout_overflow", "stderr_overflow", "exit", "spawn"))
def test_stage_faults_cleanup_owned_descendants_and_close_pipes_without_real_spawn(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str) -> None:
    """所有实际spawn边界用纯fake故障证明finally，不增真实顶层stage。

    Args:
        monkeypatch: 仅本测试恢复的合成边界。
        tmp_path: 合成env路径。
        case: 故障/必要内部后代分区。
    Returns:
        无。
    Raises:
        AssertionError: 未清组、关闭pipe或spawn参数不符。
    """
    process = _FakeProcess()
    spawn = Mock(return_value=process, side_effect=OSError("synthetic spawn") if case == "spawn" else None)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(selectors, "DefaultSelector", _FakeSelector)
    monkeypatch.setattr(os, "set_blocking", Mock())
    fault = _StageFault(case)
    monkeypatch.setattr(sys.modules[__name__], "_capture_process", fault.capture)
    monkeypatch.setattr(sys.modules[__name__], "_finish_group", fault.finish)
    monkeypatch.setattr(sys.modules[__name__], "_drain_after_group", fault.drain)
    environment = _environment(tmp_path)
    argv = (str(_TOOL), "-I", "-B", "-m", "venv", str(tmp_path / "venv"))
    if case in ("timeout", "stdout_overflow", "stderr_overflow", "exit", "spawn"):
        with pytest.raises((TimeoutError, OverflowError, AssertionError, OSError)):
            _run_stage(argv, environment)
    else:
        assert _run_stage(argv, environment)["pgid_empty"] is True
    assert spawn.call_count == 1
    assert spawn.call_args.args == (argv,)
    assert spawn.call_args.kwargs == {"cwd": "/", "env": environment, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "close_fds": True, "start_new_session": True}
    if case == "spawn":
        assert fault.events == []
    else:
        assert fault.events[-2:] == ["group_terminated_and_empty", "drain_after_group"]
        assert process.stdout.closed and process.stderr.closed


class _GroupState:
    """只模拟owned group，绝不向真实PID发信号。"""

    def __init__(self, stubborn: bool) -> None:
        """设置必要descendant存活状态。

        Args:
            stubborn: 是否连SIGKILL后也不可证明清空。
        Returns:
            无。
        Raises:
            无。
        """
        self.stubborn = stubborn
        self.alive = True
        self.signals: list[int] = []
        self.tick = 0

    def killpg(self, pgid: int, sig: int) -> None:
        """仅更新内存group并记录signal。

        Args:
            pgid: 合成owned编号。
            sig: 零观察或TERM/KILL。
        Returns:
            无。
        Raises:
            ProcessLookupError: 合成组已空。
        """
        assert pgid == 987654321
        if not self.alive:
            raise ProcessLookupError
        if sig:
            self.signals.append(sig)
        if sig == signal.SIGKILL and not self.stubborn:
            self.alive = False

    def now(self) -> int:
        """每次推进1秒，无真实等待。

        Args:
            无。
        Returns:
            单调合成ns。
        Raises:
            无。
        """
        self.tick += 1000000000
        return self.tick


@pytest.mark.parametrize("stubborn", (False, True))
def test_group_cleanup_does_not_equate_top_level_exit_to_descendant_exit(monkeypatch: pytest.MonkeyPatch, stubborn: bool) -> None:
    """顶层已经退出时仍TERM/KILL整组，无法证明组空必须拒绝。

    Args:
        monkeypatch: 全部信号/时间纯fake。
        stubborn: 合成后代是否拒绝清空。
    Returns:
        无。
    Raises:
        AssertionError: 错把wait顶层作为全部后代退出证明。
    """
    process = _FakeProcess()
    state = _GroupState(stubborn)
    monkeypatch.setattr(os, "killpg", state.killpg)
    monkeypatch.setattr(time, "monotonic_ns", state.now)
    monkeypatch.setattr(time, "sleep", Mock())
    if stubborn:
        with pytest.raises(AssertionError, match="GROUP_NOT_EMPTY"):
            _finish_group(cast(subprocess.Popen[bytes], process))
    else:
        _finish_group(cast(subprocess.Popen[bytes], process))
    assert state.signals == [signal.SIGTERM, signal.SIGKILL] and process.waits == 2


@pytest.mark.parametrize("poison", ("os.setsid()", "os.setpgid(0,0)", "subprocess.Popen([], start_new_session=True)", "subprocess.Popen([], close_fds=False)", "subprocess.Popen([], pass_fds=(3,))"))
def test_bound_tool_derivation_oracle_rejects_escape_mutants(poison: str) -> None:
    """必要stdlib/backend派生禁止额外session和FD继承放宽。

    Args:
        poison: 只解析的合成源码。
    Returns:
        无。
    Raises:
        AssertionError: 逃逸变异未拒绝。
    """
    with pytest.raises(AssertionError):
        _no_escape(poison)


def test_existing_readonly_tool_binding_has_reviewable_internal_derivation() -> None:
    """读取现有工具的固定代码身份，不启动第六个准备stage。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 必要派生无法按当前版本证明。
    """
    audit = _tool_audit()
    assert audit["python"] == str(_TOOL)
    assert len(_record(audit["necessary_derivation_code_sha256"])) >= 7


def _complete_tiny_project(root: Path) -> _Record:
    """为full-owner纯故障测试补完整synthetic setuptools输入。

    Args:
        root: synthetic源根。
    Returns:
        完整synthetic project。
    Raises:
        OSError: 创建失败。
    """
    project = _synthetic_project()
    optional = _record(project["optional-dependencies"])
    lines = ["[build-system]", 'requires=["setuptools>=68","wheel"]', 'build-backend="setuptools.build_meta"', "[project]", 'name="dayu-agent"', 'version="1.2.3"', 'readme="README.md"', 'license={file="LICENSE"}', "dependencies=" + json.dumps(project["dependencies"]), "[project.optional-dependencies]"]
    lines += [group + "=" + json.dumps(optional[group]) for group in _GROUPS]
    lines += ["[project.scripts]", 'dayu-host-store-v3="dayu.packaging.host_store_v3.runtime_broker:main"', "[tool.setuptools.packages.find]", 'where=["."]', 'include=["dayu*"]', 'exclude=["tests*","utils*","docs*","workspace*","ref*","internel*"]', "[tool.setuptools.package-data]"]
    (root / "pyproject.toml").write_text("\n".join(lines) + "\n")
    package = root / "dayu/packaging/host_store_v3"
    package.mkdir(parents=True, mode=0o700)
    (package.parent / "__init__.py").write_bytes(b"")
    (package / "__init__.py").write_bytes(b"")
    (package / "runtime_broker.py").write_bytes(b'"""synthetic runtime fixture, never executed."""\n')
    (package / "receipt_archive.py").write_bytes(b'"""synthetic pure receipt module, never executed."""\n')
    (package / "static_activation_registry.py").write_bytes(b'"""synthetic static module, never executed."""\n')
    (package / "runtime_broker_handlers.py").write_bytes(b'"""synthetic native read handler, never executed."""\n')
    return project


def _make_wheel(
    wheel: Path, source: Path, project: _Record, *, name: str = "dayu-agent", resource: bool = False,
    modules: tuple[str, ...] = _A1_HOST_MODULES,
) -> None:
    """只制作synthetic ZIP，用于metadata与全owner故障单元测试。

    Args:
        wheel: 本test文件。
        source: synthetic source copy。
        project: synthetic dependency表。
        name: metadata名字poison。
        resource: 是否添加被禁止runtime资源。
        modules: 用于生成合成 wheel 的指定包集合。
    Returns:
        无。
    Raises:
        OSError: 文件创建失败。
    """
    metadata = "Metadata-Version: 2.4\nName: " + name + "\nVersion: 1.2.3\n"
    metadata += "".join("Provides-Extra: " + group + "\n" for group in _GROUPS)
    metadata += "".join("Requires-Dist: " + requirement + "\n" for requirement in _synthetic_requirements(project))
    with zipfile.ZipFile(wheel, "x") as archive:
        archive.writestr("dayu_agent-1.2.3.dist-info/METADATA", metadata)
        archive.writestr("dayu_agent-1.2.3.dist-info/entry_points.txt", "[console_scripts]\ndayu-host-store-v3 = dayu.packaging.host_store_v3.runtime_broker:main\n")
        for member in modules:
            archive.writestr(member, (source / member).read_bytes())
        if resource:
            archive.writestr("dayu/packaging/host_store_v3/forbidden.json", "{}")


class _FiveStageFake:
    """替代全部真实spawn，五阶段失败只测试文件owner清理。"""

    def __init__(self, fail_stage: int, project: _Record) -> None:
        """保存失败stage与synthetic metadata。

        Args:
            fail_stage: 1..5或0成功。
            project: synthetic project。
        Returns:
            无。
        Raises:
            无。
        """
        self.fail_stage = fail_stage
        self.project = project
        self.calls: list[tuple[str, ...]] = []
        self.root: Path | None = None

    def run(self, argv: Sequence[str], environment: dict[str, str]) -> _Record:
        """严格记录stage并合成一个合法ZIP，无真实child。

        Args:
            argv: owner实际计算的精确参数。
            environment: owner实际sanitized环境。
        Returns:
            合成回执，绝不作真实runtime验收。
        Raises:
            OSError: 声明stage故障。
        """
        self.calls.append(tuple(argv))
        index = len(self.calls)
        if index == 1:
            self.root = Path(argv[-1]).parent
        assert self.root is not None
        assert environment == _environment(self.root)
        if index == self.fail_stage:
            raise OSError("synthetic stage " + str(index))
        stdout = ""
        if index == 2:
            _make_wheel(self.root / "wheel/dayu_agent-1.2.3-py3-none-any.whl", self.root / "source", self.project)
        if index == 3:
            installed = self.root / "venv/lib/python3.11/site-packages"
            for name in _A1_HOST_MODULES:
                member = installed / name
                member.parent.mkdir(parents=True, exist_ok=True)
                member.write_bytes((self.root / "source" / name).read_bytes())
        if index == 4:
            stdout = _recipe()["import_success_stdout"].replace("\\n", "\n")
        if index == 5:
            stdout = _recipe()["runtime_success_stdout"].replace("\\n", "\n")
        return {"argv": list(argv), "returncode": 0, "stdout": stdout, "stderr": "", "pgid_empty": True}


@pytest.mark.parametrize("fail_stage", (0, 1, 2, 3, 4, 5))
def test_full_owner_cleans_exclusive_root_on_every_stage_and_preserves_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_stage: int) -> None:
    """实际五阶段owner用纯fake spawn验证各失败点清理及双轮源保护。

    Args:
        tmp_path: synthetic根。
        monkeypatch: 仅替代source绑定/工具观察/真实spawn。
        fail_stage: 成功或固定失败点。
    Returns:
        无。
    Raises:
        AssertionError: 失败泄漏临时根或源改变。
    """
    source = _tiny_source(tmp_path)
    project = _complete_tiny_project(source)
    before = (source / "pyproject.toml").read_bytes()
    parent = tmp_path / "owned-parent"
    parent.mkdir(mode=0o700)
    fake = _FiveStageFake(fail_stage, project)
    monkeypatch.setattr(sys.modules[__name__], "_source_root", Mock(return_value=(source, _A1_HOST_MODULES)))
    monkeypatch.setattr(sys.modules[__name__], "_tool_audit", Mock(return_value={"synthetic": "read-only"}))
    monkeypatch.setattr(sys.modules[__name__], "_protected_roots", Mock(return_value={"synthetic_protected_root": [1, 2]}))
    monkeypatch.setattr(sys.modules[__name__], "_run_stage", fake.run)
    if fail_stage:
        with pytest.raises(OSError, match="synthetic stage"):
            _smoke(parent)
        assert len(fake.calls) == fail_stage
    else:
        result = _smoke(parent)
        assert len(fake.calls) == 5 and result["owned_root_removed"] is True
        assert fake.calls[0][1:5] == ("-I", "-B", "-m", "venv")
        assert fake.calls[1][1:6] == ("-I", "-B", "-m", "pip", "wheel")
        assert fake.calls[2][1:6] == ("-I", "-B", "-m", "pip", "install")
        assert fake.calls[3][1:4] == ("-I", "-B", "-c")
        assert fake.calls[4][0].endswith("/venv/bin/dayu-host-store-v3")
    assert list(parent.iterdir()) == []
    assert (source / "pyproject.toml").read_bytes() == before


@pytest.mark.parametrize("mutation", ("wheel_filename", "metadata_name", "runtime_resource", "backend_escape", "readme_escape", "license_escape", "package_find_escape", "package_data_escape", "missing_input"))
def test_all_setuptools_and_wheel_inputs_are_closed_before_install(tmp_path: Path, mutation: str) -> None:
    """ZIP和setuptools引用不能引入manifest外输入或错误分发身份。

    Args:
        tmp_path: synthetic小项目。
        mutation: 固定敌手输入。
    Returns:
        无。
    Raises:
        AssertionError: 错误输入未拒绝。
    """
    source = _tiny_source(tmp_path)
    project = _complete_tiny_project(source)
    if mutation in ("wheel_filename", "metadata_name", "runtime_resource"):
        wheel = tmp_path / ("other-1.2.3-py3-none-any.whl" if mutation == "wheel_filename" else "dayu_agent-1.2.3-py3-none-any.whl")
        _make_wheel(wheel, source, project, name="dayu_agent" if mutation == "metadata_name" else "dayu-agent", resource=mutation == "runtime_resource")
        with pytest.raises(AssertionError):
            _wheel(wheel, "1.2.3", _source_dependencies(project), source, _A1_HOST_MODULES)
    else:
        text = (source / "pyproject.toml").read_text()
        replacements = {"backend_escape": ('build-backend="setuptools.build_meta"', 'build-backend="setuptools.build_meta"\nbackend-path=["../outside"]'), "readme_escape": ('readme="README.md"', 'readme="../private"'), "license_escape": ('license={file="LICENSE"}', 'license={file="../outside"}'), "package_find_escape": ('where=["."]', 'where=["../outside"]'), "package_data_escape": ('[tool.setuptools.package-data]', '[tool.setuptools.package-data]\n"dayu.config"=["../../outside"]')}
        if mutation == "missing_input":
            (source / "NOTICE").unlink()
        else:
            old, new = replacements[mutation]
            (source / "pyproject.toml").write_text(text.replace(old, new))
        with pytest.raises((AssertionError, FileNotFoundError)):
            with _hold_source(source) as held:
                _project_inputs(source, held.rows)


def _selected_names(names: Sequence[str]) -> list[str]:
    """独立核选中名字、NFC与casealias，字节排序后再遍历。

    Args:
        names: 一个held目录的原名字。
    Returns:
        精确selected名字。
    Raises:
        AssertionError: 名字重复或规范别名。
    """
    selected = sorted((name for name in names if name != "__pycache__" and not name.endswith(".pyc")), key=lambda name: name.encode())
    assert len({name.casefold() for name in selected}) == len(selected)
    for name in selected:
        _component(name)
    return selected


@pytest.mark.parametrize("names", (("CASE.py", "case.py"), ("é.py", "e\u0301.py"), ("../outside",), ("bad\0name",)))
def test_alias_predicate_rejects_synthetic_names_on_every_filesystem(names: tuple[str, ...]) -> None:
    """即使本机FS不允许两个case实体，独立纯谓词仍须拒绝。

    Args:
        names: 合成目录名字。
    Returns:
        无。
    Raises:
        AssertionError: alias或escape被接受。
    """
    with pytest.raises(AssertionError):
        _selected_names(names)


@pytest.mark.parametrize("case", ("missing_literal", "present_literal", "literal_not_in_manifest", "literal_directory", "unmatched_wildcard"))
def test_literal_package_data_requires_exact_existing_manifest_leaf(case: str, tmp_path: Path) -> None:
    """M1精确引用必须存在且属于manifest，wildcard零匹配语义保留。

    Args:
        case: 精确引用或glob分区。
        tmp_path: synthetic小项目。
    Returns:
        无。
    Raises:
        AssertionError: 缺叶被接受或正常literal/glob被错拒绝。
    """
    source = _tiny_source(tmp_path)
    _complete_tiny_project(source)
    pattern = "missing-*.json" if case == "unmatched_wildcard" else "required.json"
    pyproject = source / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + '"dayu.packaging"=[' + json.dumps(pattern) + ']\n')
    leaf = source / "dayu/packaging/required.json"
    if case in ("present_literal", "literal_not_in_manifest"):
        leaf.write_bytes(b"{}")
    elif case == "literal_directory":
        leaf.mkdir()
    with _hold_source(source) as held:
        rows = tuple(row for row in held.rows if not (case == "literal_not_in_manifest" and row.path == "dayu/packaging/required.json"))
        if case in ("missing_literal", "literal_not_in_manifest", "literal_directory"):
            with pytest.raises(AssertionError):
                _project_inputs(source, rows)
        else:
            assert _project_inputs(source, rows)[0] == "1.2.3"


class _SetupSelector(_FakeSelector):
    """M2只模拟context进入或register阶段的资源故障。"""

    def __init__(self, case: str) -> None:
        """保存故障点和close观测。

        Args:
            case: 合成setup边界。
        Returns:
            无。
        Raises:
            无。
        """
        self.case = case
        self.closed = False

    def __enter__(self) -> _SetupSelector:
        """context进入故障也必须由postspawn owner清理。

        Args:
            无。
        Returns:
            同一selector。
        Raises:
            OSError: 合成enter失败。
        """
        if self.case == "enter":
            raise OSError("synthetic selector enter")
        return self

    def register(self, pipe: _FakePipe, events: int, data: str) -> None:
        """注册前故障仍不允许泄漏child或pipe。

        Args:
            pipe: 合成pipe。
            events: READ事件。
            data: 流名。
        Returns:
            无。
        Raises:
            OSError: 合成注册失败。
        """
        if self.case == "register":
            raise OSError("synthetic selector register")
        super().register(pipe, events, data)

    def close(self) -> None:
        """标记已构造selector被关闭。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.closed = True


@pytest.mark.parametrize("case", ("construct", "enter", "capture_allocation", "fileno", "nonblocking", "register"))
def test_every_postspawn_setup_failure_cleans_group_waits_and_closes_pipes(case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """M2从Popen成功后立即覆盖所有setup，绝不真实spawn或kill。

    Args:
        case: 精确setup故障。
        tmp_path: synthetic环境路径。
        monkeypatch: 完全合成OS边界。
    Returns:
        无。
    Raises:
        AssertionError: 任一postspawn边界遗漏cleanup或原异常被掩盖。
    """
    process = _FakeProcess()
    selector = _SetupSelector(case)
    selector_factory = Mock(side_effect=OSError("synthetic selector construct") if case == "construct" else None, return_value=selector)
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(selectors, "DefaultSelector", selector_factory)
    monkeypatch.setattr(os, "set_blocking", Mock(side_effect=OSError("synthetic nonblocking") if case == "nonblocking" else None))
    fault = _StageFault("setup")
    finish = Mock(side_effect=fault.finish)
    monkeypatch.setattr(sys.modules[__name__], "_finish_group", finish)
    monkeypatch.setattr(sys.modules[__name__], "_drain_after_group", fault.drain)
    if case == "capture_allocation":
        monkeypatch.setattr(sys.modules[__name__], "_Capture", Mock(side_effect=OSError("synthetic capture allocation")))
    if case == "fileno":
        monkeypatch.setattr(_FakePipe, "fileno", Mock(side_effect=OSError("synthetic fileno")))
    with pytest.raises(OSError, match="synthetic"):
        _run_stage((str(_TOOL), "-I", "-B", "-m", "venv", str(tmp_path / "venv")), _environment(tmp_path))
    assert finish.call_count == 1 and process.waits == 1
    assert process.stdout.closed and process.stderr.closed
    if case in ("enter", "fileno", "nonblocking", "register"):
        assert selector.closed
    assert selector_factory.call_count == (0 if case == "capture_allocation" else 1)


def test_p3a_successor_retains_history_and_only_two_count_bytes() -> None:
    """独立核历史前像、exact byte delta和反向恢复，不把successor称原Recipe。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 程序边界或历史语义变化。
    """
    recipe = _recipe()
    legacy = _import_code(recipe)
    successor = _p3a_successor_import_code(recipe)
    assert len(legacy) == len(successor) == 2369
    assert hashlib.sha256(legacy).hexdigest() == "b026350e44a8f82f0fe322881438d64258f2b836fae77a4ff5ce9529bfccf8ed"
    assert hashlib.sha256(successor).hexdigest() == "697eaef57fd3fc278d3593cf7db4d3a4a396ecfefce2bc5e2a27507a5898f359"
    assert [i for i in range(len(legacy)) if legacy[i] != successor[i]] == [1444, 1871]
    assert bytes(successor[i] if i not in (1444, 1871) else ord("1") for i in range(len(successor))) == legacy
    comparisons = [ast.unparse(node) for node in ast.walk(ast.parse(successor)) if isinstance(node, ast.Compare)]
    assert "len(src) == 42" in comparisons and "len(wheel) == 42" in comparisons
    assert "len(src) == 41" in legacy.decode().replace("==", " == ")
    assert recipe["pep508_source_groups"].startswith("BASE:24,") and recipe["pep508_source_groups"].endswith("total41")
    assert _source_dependencies(_synthetic_project()).count(b'["BASE","psutil",[],["<7.3.0",">=7.2.2"]]') == 1


@pytest.mark.parametrize("case", ("unchanged", "source_only", "wheel_only", "third_byte", "appended", "wrong_legacy"))
def test_p3a_successor_rejects_any_other_payload_change(case: str) -> None:
    """少改、额外修改或历史前像变化均不能成为active程序。

    Args:
        case: 纯bytes变异。
    Returns:
        无。
    Raises:
        AssertionError: 非唯一delta被接受。
    """
    legacy = _import_code(_recipe())
    successor = _p3a_successor_import_code(_recipe())
    if case == "unchanged":
        successor = legacy
    elif case == "source_only":
        successor = legacy.replace(b"len(src)==41", b"len(src)==42", 1)
    elif case == "wheel_only":
        successor = legacy.replace(b"len(wheel)==41", b"len(wheel)==42", 1)
    elif case == "third_byte":
        successor = successor.replace(b"import importlib.metadata", b"import importlib.metadatx", 1)
    elif case == "appended":
        successor += b"\n"
    else:
        legacy = legacy.replace(b"import importlib.metadata", b"import importlib.metadatx", 1)
    with pytest.raises(AssertionError):
        _require_successor_import_delta(legacy, successor)


def _mutate_psutil_project(project: _Record, mutation: str) -> None:
    """保持合法组数时变异psutil的来源/界限，返回前写回合成project。

    Args:
        project: 独占合成输入。
        mutation: 固定缺失、额外或声明变异。
    Returns:
        无。
    Raises:
        AssertionError: 非预期case或源不含唯一精确声明。
    """
    base = _strings(project["dependencies"])
    assert base.count("psutil>=7.2.2,<7.3.0") == 1
    index = base.index("psutil>=7.2.2,<7.3.0")
    replacements = {
        "filler": "unrelated-replacement>=1",
        "wrong_lower": "psutil>=7.2.1,<7.3.0",
        "wrong_upper": "psutil>=7.2.2,<7.4.0",
        "requirement_extra": "psutil[synthetic]>=7.2.2,<7.3.0",
    }
    if mutation == "missing":
        base.pop(index)
    elif mutation == "extra":
        base.append("unrelated-extra>=1")
    elif mutation == "duplicate_normalized":
        base[0] = "PSUtil>=7.2.2,<7.4.0"
    elif mutation == "only_optional":
        base[index] = "unrelated-replacement>=1"
        optional = _record(project["optional-dependencies"])
        optional["web"] = ["psutil>=7.2.2,<7.3.0"]
    else:
        assert mutation in replacements
        base[index] = replacements[mutation]
    project["dependencies"] = list(base)


@pytest.mark.parametrize(
    "mutation",
    (
        "missing",
        "extra",
        "filler",
        "wrong_lower",
        "wrong_upper",
        "requirement_extra",
        "duplicate_normalized",
        "only_optional",
    ),
)
def test_p3a_source_requires_exact_unique_direct_psutil(mutation: str) -> None:
    """锁/工具中的transitive可用性不能代替完整42行中的唯一BASE声明。

    Args:
        mutation: 合成source变异。
    Returns:
        无。
    Raises:
        AssertionError: 缺psutil但generic补足或错误direct声明被接受。
    """
    project = _synthetic_project()
    _mutate_psutil_project(project, mutation)
    with pytest.raises(AssertionError):
        _source_dependencies(project)


@pytest.mark.parametrize(
    "mutation",
    (
        "missing",
        "extra",
        "filler",
        "wrong_lower",
        "wrong_upper",
        "requirement_extra",
        "duplicate_normalized",
        "only_optional",
    ),
)
def test_p3a_wheel_requires_exact_unique_direct_psutil(mutation: str) -> None:
    """独立metadata侧变异，不依赖source先失败来掩盖wheel oracle。

    Args:
        mutation: 合成wheel声明变异。
    Returns:
        无。
    Raises:
        AssertionError: metadata的psutil漂移被接受。
    """
    project = _synthetic_project()
    expected = _source_dependencies(project)
    _mutate_psutil_project(project, mutation)
    with pytest.raises(AssertionError):
        _wheel_dependencies("dayu-agent", _GROUPS, _synthetic_requirements(project))
    assert len(expected) == 42


def _execute_installed_successor(
    source: Path,
    virtualenv: Path,
    requirements: Sequence[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    name: str = "dayu-agent",
    extras: Sequence[str] = _GROUPS,
) -> None:
    """真实exec已核successor，仅替底层installed metadata与owned runtime模块身份。

    Args:
        source: owned copied pyproject所在根。
        virtualenv: owned venv路径身份。
        requirements: 完整合成installed Requires-Dist。
        monkeypatch: 标准库metadata/module注入生命周期。
        name: 合成METADATA Name。
        extras: 合成Provides-Extra顺序。
    Returns:
        无。
    Raises:
        AssertionError: successor的真实任一谓词失败。
        OSError: owned测试文件创建失败。
    """
    metadata = email.parser.Parser().parsestr(
        "Metadata-Version: 2.4\nName: "
        + name
        + "\n"
        + "".join("Provides-Extra: " + group + "\n" for group in extras)
        + "".join("Requires-Dist: " + raw + "\n" for raw in requirements)
    )
    distribution = Mock()
    distribution.metadata = metadata
    distribution.requires = list(requirements)
    distribution.entry_points = [
        importlib.metadata.EntryPoint(
            name="dayu-host-store-v3", value="dayu.packaging.host_store_v3.runtime_broker:main", group="console_scripts"
        )
    ]
    lookup = Mock(return_value=distribution)
    monkeypatch.setattr(importlib.metadata, "distribution", lookup)
    runtime_file = virtualenv / "lib/runtime_broker.py"
    runtime_file.parent.mkdir(parents=True, mode=0o700)
    runtime_file.write_bytes(b'"""synthetic module identity only; never executed."""\n')
    modules = [
        ModuleType(module_name)
        for module_name in (
            "dayu",
            "dayu.packaging",
            "dayu.packaging.host_store_v3",
            "dayu.packaging.host_store_v3.runtime_broker",
        )
    ]
    for module in modules:
        monkeypatch.setitem(sys.modules, module.__name__, module)
    for parent, child in zip(modules, modules[1:], strict=False):
        parent.__dict__["__path__"] = []
        parent.__dict__[child.__name__.rsplit(".", 1)[1]] = child
    modules[-1].__file__ = str(runtime_file)
    monkeypatch.setattr(sys, "argv", ["-c", str(virtualenv), str(source / "pyproject.toml")])
    try:
        exec(_p3a_successor_import_code(_recipe()).decode("ascii"), {})
    finally:
        lookup.assert_called_once_with("dayu-agent")


@pytest.mark.parametrize(
    "mutation",
    (
        "none",
        "missing",
        "extra",
        "filler",
        "wrong_lower",
        "wrong_upper",
        "requirement_extra",
        "duplicate_normalized",
        "only_optional",
        "other_41_row",
        "metadata_name",
        "extra_order",
        "foreign_marker",
    ),
)
def test_p3a_installed_program_checks_complete_42_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mutation: str,
) -> None:
    """完整运行真实installed比较，不以fake owner的IMPORT_OK代替第4stage谓词。

    Args:
        tmp_path: owned合成源和venv身份根。
        monkeypatch: 仅底层metadata/module注入。
        capsys: 核成功固定输出与失败零输出。
        mutation: 单侧installed变异，source保持正确25+17。
    Returns:
        无。
    Raises:
        AssertionError: 错误metadata通过或合法42失败。
    """
    source = _tiny_source(tmp_path)
    project = _complete_tiny_project(source)
    installed = _synthetic_project()
    assert len(_source_dependencies(project)) == 42
    if mutation in (
        "missing",
        "extra",
        "filler",
        "wrong_lower",
        "wrong_upper",
        "requirement_extra",
        "duplicate_normalized",
        "only_optional",
    ):
        _mutate_psutil_project(installed, mutation)
    elif mutation == "other_41_row":
        base = _strings(installed["dependencies"])
        base[0] = "base-dep0>=2,<3"
        installed["dependencies"] = list(base)
    requirements = _synthetic_requirements(installed)
    if mutation == "foreign_marker":
        requirements[-1] = "dev-dep7>=1; python_version == '3'"
    extras = tuple(reversed(_GROUPS)) if mutation == "extra_order" else _GROUPS
    name = "dayu_agent" if mutation == "metadata_name" else "dayu-agent"
    if mutation == "none":
        _execute_installed_successor(source, tmp_path / "venv", requirements, monkeypatch, name=name, extras=extras)
        captured = capsys.readouterr()
        assert captured.out == _recipe()["import_success_stdout"].replace("\\n", "\n")
        assert captured.err == ""
    else:
        with pytest.raises(AssertionError):
            _execute_installed_successor(source, tmp_path / "venv", requirements, monkeypatch, name=name, extras=extras)
        captured = capsys.readouterr()
        assert captured.out == captured.err == ""


def test_source_role_pins_legacy_and_a1_paths_independent_of_wheel_members(tmp_path: Path) -> None:
    """对照真实 ZIP，确认旧角色意外带新模块与新角色缺项都关闭。

    Args:
        tmp_path: pytest 拥有的合成源码副本和 ZIP 目录。
    Returns:
        无。
    Raises:
        AssertionError: 文件存在性被错误用来推断发行角色。
    """
    source = _tiny_source(tmp_path)
    project = _complete_tiny_project(source)
    dependencies = _source_dependencies(project)
    _require_host_module_projection(source, _A1_HOST_MODULES)
    with pytest.raises(AssertionError):
        _require_host_module_projection(source, _LEGACY_HOST_MODULES)
    path = tmp_path / "dayu_agent-1.2.3-py3-none-any.whl"
    _make_wheel(path, source, project, modules=_A1_HOST_MODULES)
    _wheel(path, "1.2.3", dependencies, source, _A1_HOST_MODULES)
    with pytest.raises(AssertionError):
        _wheel(path, "1.2.3", dependencies, source, _LEGACY_HOST_MODULES)
    path.unlink()
    handler = source / _HANDLER_MODULE
    handler_bytes = handler.read_bytes()
    handler.unlink()
    with pytest.raises(AssertionError):
        _require_host_module_projection(source, _A1_HOST_MODULES)
    handler.write_bytes(handler_bytes)
    (source / _STATIC_MODULE).unlink()
    with pytest.raises(AssertionError):
        _require_host_module_projection(source, _A1_HOST_MODULES)
    handler.unlink()
    (source / _RECEIPT_MODULE).unlink()
    _require_host_module_projection(source, _LEGACY_HOST_MODULES)
    _make_wheel(path, source, project, modules=_LEGACY_HOST_MODULES)
    _wheel(path, "1.2.3", dependencies, source, _LEGACY_HOST_MODULES)
    with pytest.raises(AssertionError):
        _wheel(path, "1.2.3", dependencies, source, _A1_HOST_MODULES)
