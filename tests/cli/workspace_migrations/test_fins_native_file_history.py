"""init 文件历史空字段迁移的真实文件系统测试。"""

from __future__ import annotations

import io
import subprocess
import sys
import json
import os
from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from typing_extensions import Buffer
from dayu.cli.workspace_migrations import fins_native_file_history as migration
from dayu.fins.storage.workspace_migration_fence import WorkspaceFenceError

from dayu.cli.workspace_migrations.fins_native_file_history import migrate_fins_native_file_history
from dayu.fins.domain.file_history import NativeHistoryError


@pytest.mark.parametrize("family", ["filings", "materials", "filings/.rejections", "processed"])
def test_null_only_roundtrip(tmp_path: Path, family: str) -> None:
    """四布局迁移只补空且第二次字节不变。

    Args:
        tmp_path: 隔离工作区。
        family: owned 布局。
    Returns:
        无。
    Raises:
        AssertionError: 业务数据或 mode 变化。
    """
    path = (
        tmp_path
        / "portfolio/AAPL"
        / family
        / "doc"
        / ("tool_snapshot_meta.json" if family == "processed" else "meta.json")
    )
    path.parent.mkdir(parents=True)
    payload = {
        "files": ["a"] if family == "processed" else [{"name": "a", "uri": "x"}],
        "business": {"n": [1, True, "x"]},
    }
    path.write_text(json.dumps(payload))
    path.chmod(0o640)
    assert migrate_fins_native_file_history(tmp_path) == 1
    raw = path.read_bytes()
    assert json.loads(raw)["business"] == payload["business"]
    assert path.stat().st_mode & 0o777 == 0o640
    assert migrate_fins_native_file_history(tmp_path) == 0
    assert path.read_bytes() == raw


@pytest.mark.parametrize("name", ["repo_batches", "repo_backups", "remote_ops"])
def test_pending_recovery_preflight(tmp_path: Path, name: str) -> None:
    """pending recovery 在业务读取或 marker 前拒绝。

    Args:
        tmp_path: 隔离工作区。
        name: recovery 根名。
    Returns:
        无。
    Raises:
        AssertionError: pending 状态被迁移。
    """
    root = tmp_path / ".dayu" / name
    root.mkdir(parents=True)
    (root / "pending").write_text("x")
    with pytest.raises(ValueError, match="pending_recovery"):
        migrate_fins_native_file_history(tmp_path)
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()


@pytest.mark.parametrize("alias", ["symlink", "dangling", "hardlink"])
def test_alias_preflight(tmp_path: Path, alias: str) -> None:
    """metadata 别名在写入前拒绝。

    Args:
        tmp_path: 隔离工作区。
        alias: 别名种类。
    Returns:
        无。
    Raises:
        AssertionError: 别名被接受。
    """
    path = tmp_path / "portfolio/AAPL/filings/doc/meta.json"
    path.parent.mkdir(parents=True)
    target = tmp_path / "body"
    if alias != "dangling":
        target.write_text('{"files": []}')
    if alias == "hardlink":
        os.link(target, path)
    else:
        path.symlink_to(target)
    with pytest.raises(ValueError, match="unsafe_fins_migration_file"):
        migrate_fins_native_file_history(tmp_path)
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()


def test_partial_failure_retry(tmp_path: Path) -> None:
    """后文件损坏保留先前转换，修复后继续。

    Args:
        tmp_path: 隔离工作区。
    Returns:
        无。
    Raises:
        AssertionError: 失败 marker 或重试计数不正确。
    """
    paths = [tmp_path / f"portfolio/AAPL/filings/{name}/meta.json" for name in ("a", "b")]
    for path in paths:
        path.parent.mkdir(parents=True)
    paths[0].write_text('{"files":[{"name":"a","uri":"x"}]}')
    paths[1].write_text("{}")
    with pytest.raises(NativeHistoryError):
        migrate_fins_native_file_history(tmp_path)
    assert json.loads(paths[0].read_text())["files"][0]["native_history"] is None
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()
    paths[1].write_text('{"files":[]}')
    assert migrate_fins_native_file_history(tmp_path) == 0


@pytest.mark.parametrize(
    "family, document",
    [
        ("filings", "_quarter"),
        ("filings", "quartermanifest.json"),
        ("materials", "_quarter"),
        ("materials", ".rejections"),
        ("processed", "_quarter"),
        ("processed", "quartermanifest.json"),
        ("filings/.rejections", "_quarter"),
    ],
)
def test_exact_layout_accepts_all_document_names(tmp_path: Path, family: str, document: str) -> None:
    """合法目录名不能被前后缀启发式漏迁移。

    Args:
        tmp_path: 隔离工作区。
        family: 精确 owned 家族。
        document: 合法文档目录名。
    Returns:
        无。
    Raises:
        AssertionError: 目标被跳过或重复改写。
    """
    name = "tool_snapshot_meta.json" if family == "processed" else "meta.json"
    path = tmp_path / "portfolio/AAPL" / family / document / name
    path.parent.mkdir(parents=True)
    payload = {"files": ["a"]} if family == "processed" else {"files": [{"name": "a", "uri": "x"}]}
    path.write_text(json.dumps(payload))
    assert migrate_fins_native_file_history(tmp_path) == 1
    raw = path.read_bytes()
    assert migrate_fins_native_file_history(tmp_path) == 0
    assert path.read_bytes() == raw


def test_noise_files_are_unread_and_unchanged(tmp_path: Path) -> None:
    """枚举层普通文件不属于后代 metadata namespace。

    Args:
        tmp_path: 隔离工作区。
    Returns:
        无。
    Raises:
        AssertionError: 噪声阻断迁移或内容被改写。
    """
    source = tmp_path / "portfolio/AAPL/filings/doc/meta.json"
    source.parent.mkdir(parents=True)
    source.write_text('{"files":[{"name":"a","uri":"x"}]}')
    noise = [
        tmp_path / "portfolio/.DS_Store",
        tmp_path / "portfolio/README",
        tmp_path / "portfolio/AAPL/README",
        source.parent.parent / "filing_manifest.json",
        source.parent.parent / "_download_rejections.json",
        source.parent.parent / "arbitrary",
    ]
    for path in noise:
        path.write_bytes(b"\xff non-JSON noise")
    assert migrate_fins_native_file_history(tmp_path) == 1
    assert all(path.read_bytes() == b"\xff non-JSON noise" for path in noise)


@pytest.mark.parametrize(
    "owned",
    [
        "portfolio/AAPL/filings",
        "portfolio/AAPL/materials",
        "portfolio/AAPL/processed",
        "portfolio/AAPL/filings/.rejections",
    ],
)
@pytest.mark.parametrize("shape", ["file", "symlink", "dangling"])
def test_owned_family_wrong_type_precedes_metadata_write(tmp_path: Path, owned: str, shape: str) -> None:
    """具体 owned 家族的错误类型始终在业务写入前拒绝。

    Args:
        tmp_path: 隔离工作区。
        owned: 具体 owned 家族路径。
        shape: 错误文件类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误类型被跳过或业务文件被改写。
    """
    source = tmp_path / "portfolio/0000/filings/doc/meta.json"
    source.parent.mkdir(parents=True)
    original = b'{"files":[{"name":"a","uri":"x"}]}'
    source.write_bytes(original)
    path = tmp_path / owned
    path.parent.mkdir(parents=True, exist_ok=True)
    if shape == "file":
        path.write_text("not-directory")
    else:
        target = tmp_path / "target"
        if shape == "symlink":
            target.mkdir()
        path.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError):
        migrate_fins_native_file_history(tmp_path)
    assert source.read_bytes() == original
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"files":[{"name":"\\ud800","uri":"x"}]}',
        b'{"files":[],"business":NaN}',
        b'{"files":[],"business":{"\\udfff":"x"}}',
    ],
)
def test_invalid_json_domain_does_not_replace_or_publish_marker(tmp_path: Path, raw: bytes) -> None:
    """损坏 JSON 值域保持固定错误、原字节与 marker 缺席。

    Args:
        tmp_path: 隔离工作区。
        raw: 非法 metadata 原字节。
    Returns:
        无。
    Raises:
        AssertionError: 坏文件被替换或 marker 提前发布。
    """
    source = tmp_path / "portfolio/AAPL/filings/doc/meta.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(raw)
    with pytest.raises(NativeHistoryError):
        migrate_fins_native_file_history(tmp_path)
    assert source.read_bytes() == raw
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()


_IO_FAILURE = OSError("injected_migration_io_failure")
_CANCEL_FAILURE = KeyboardInterrupt("injected_migration_cancel")


def _fail_fsync(fd: int) -> None:
    """在真实 fsync 边界注入唯一 I/O 错误。

    Args:
        fd: 已打开的文件描述符。
    Returns:
        不返回。
    Raises:
        OSError: 注入的原错误对象。
    """
    raise _IO_FAILURE


def _fail_replace(source: Path, target: str | Path) -> Path:
    """在替换边界注入唯一 I/O 错误。

    Args:
        source: owned 临时文件。
        target: 原 metadata 目标。
    Returns:
        不返回。
    Raises:
        OSError: 注入的原错误对象。
    """
    raise _IO_FAILURE


def _cancel_fsync(fd: int) -> None:
    """在 fsync 边界注入原控制流对象。

    Args:
        fd: 已打开的文件描述符。
    Returns:
        不返回。
    Raises:
        KeyboardInterrupt: 注入的原取消对象。
    """
    raise _CANCEL_FAILURE


class _CloseFailureWriter(io.BufferedWriter):
    """真实缓冲文件关闭后抛错的测试流。"""

    def close(self) -> None:
        """关闭真实文件并在第一次关闭注入错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: 首次关闭后的原 I/O 错误。
        """
        if self.closed:
            return
        super().close()
        raise _IO_FAILURE


class _WriteFailureWriter(io.BufferedWriter):
    """在真实文件 write 边界注入失败的缓冲流。"""

    def write(self, buffer: Buffer, /) -> int:
        """在写入前注入原错误对象。

        Args:
            buffer: 本次待写入字节缓冲。
        Returns:
            不返回。
        Raises:
            OSError: 注入的原 I/O 错误。
        """
        raise _IO_FAILURE


@pytest.mark.parametrize("operation", ["fsync", "replace"])
def test_migration_io_failure_preserves_target_and_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """迁移 fsync/replace 失败原样传播，保留旧文件且不发布 marker。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 精确 I/O 错误注入工具。
        operation: 失败的持久化阶段。
    Returns:
        无。
    Raises:
        AssertionError: 错误身份、文件或 owned temp 清理错误。
    """
    source = tmp_path / "portfolio/AAPL/filings/doc/meta.json"
    source.parent.mkdir(parents=True)
    original = b'{"files":[{"name":"a","uri":"x"}]}'
    source.write_bytes(original)
    if operation == "fsync":
        monkeypatch.setattr(migration.os, "fsync", _fail_fsync)
    else:
        monkeypatch.setattr(Path, "replace", _fail_replace)
    with pytest.raises(OSError) as error:
        migrate_fins_native_file_history(tmp_path)
    assert error.value is _IO_FAILURE
    assert source.read_bytes() == original
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()
    assert not list(source.parent.glob(".*.native-history-*.tmp"))


@pytest.mark.parametrize("operation", ["write", "close", "cancel-and-close"])
def test_atomic_stream_failures_keep_original_identity(tmp_path: Path, mocker: MockerFixture, operation: str) -> None:
    """write/close 与取消加 close 错误保留既定优先级和原对象。

    Args:
        tmp_path: 隔离工作区。
        mocker: 精确流打开与 fsync 边界替换工具。
        operation: 失败组合。
    Returns:
        无。
    Raises:
        AssertionError: 错误对象或真实文件资源失真。
    """
    target = tmp_path / "metadata.json"
    target.write_bytes(b"original")
    raw = io.FileIO(tmp_path / "owned-fault-stream", "w")
    stream = _WriteFailureWriter(raw) if operation == "write" else _CloseFailureWriter(raw)
    mocker.patch.object(Path, "open", return_value=stream)
    if operation == "cancel-and-close":
        mocker.patch.object(migration.os, "fsync", side_effect=_cancel_fsync)
        with pytest.raises(KeyboardInterrupt) as error:
            migration._atomic_write(target, b"new", 0o640)
        assert error.value is _CANCEL_FAILURE
    else:
        with pytest.raises(OSError) as io_error:
            migration._atomic_write(target, b"new", 0o640)
        assert io_error.value is _IO_FAILURE
    mocker.stopall()
    assert stream.closed and raw.closed
    assert target.read_bytes() == b"original"
    assert not list(tmp_path.glob(".*.native-history-*.tmp"))


def _forbid_metadata_read(path: Path) -> bytes:
    """EX 未准入时不得读取任何业务 metadata。

    Args:
        path: 候选业务文件。
    Returns:
        不返回。
    Raises:
        AssertionError: 业务读取早于 EX 准入。
    """
    raise AssertionError("metadata_read_before_exclusive_admission")


def test_real_shared_holder_blocks_before_metadata_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实子进程持 SH 时插件 EX 失败且业务 metadata 零读取。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 业务读取禁止探针。
    Returns:
        无。
    Raises:
        AssertionError: 锁顺序或资源终结错误。
    """
    source = tmp_path / "portfolio/AAPL/filings/doc/meta.json"
    source.parent.mkdir(parents=True)
    original = b'{"files":[{"name":"a","uri":"x"}]}'
    source.write_bytes(original)
    script = "from pathlib import Path\nimport sys\nfrom dayu.fins.storage.workspace_migration_fence import acquire_workspace_shared_fence\nwith acquire_workspace_shared_fence(Path(sys.argv[1])):\n print('READY', flush=True)\n sys.stdin.readline()\n"
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "READY"
        monkeypatch.setattr(Path, "read_bytes", _forbid_metadata_read)
        with pytest.raises(WorkspaceFenceError, match="busy"):
            migrate_fins_native_file_history(tmp_path)
    finally:
        monkeypatch.undo()
        child.communicate("release\n", timeout=10)
    assert child.returncode == 0
    assert source.read_bytes() == original
    assert not (tmp_path / ".dayu/fins_history/format.json").exists()
