"""历史 Source 的固定引用、调用者所有权与本地故障资源验证。"""

from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest

from dayu.engine.processors.source import Source
from dayu.fins.domain.document_models import ProcessedHandle, SourceHandle
from dayu.fins.domain.file_history import (
    NativeFileVersionRecordV1,
    NativeFileVersionReference,
    NativeHistoryError,
    NativeHistoryErrorCode,
)
from dayu.fins.storage import native_history_source as module
from dayu.fins.storage.native_history_records import native_record_sha256
from dayu.fins.storage.native_history_source import NativeHistorySource, _NativeSourceOutput

_BODY = b"native-version-original"
_CONTROL_TYPES = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)


@dataclass
class _Reader:
    """只模拟明确 reader 合同，不模拟真实 S1/SDK 准入。"""

    content: bytes = _BODY
    error: BaseException | None = None
    register_error: BaseException | None = None
    release_error: BaseException | None = None
    calls: list[tuple[SourceHandle | ProcessedHandle, str, NativeFileVersionReference]] = field(default_factory=list)
    owners: list[_NativeSourceOutput] = field(default_factory=list)
    releases: list[_NativeSourceOutput] = field(default_factory=list)

    def _read_native_source_bytes(
        self, handle: SourceHandle | ProcessedHandle, name: str, reference: NativeFileVersionReference
    ) -> bytes:
        """记录原 context，模拟已关闭资源后的内容或错误。

        Args:
            handle: 原句柄。
            name: 原文件名。
            reference: 原引用。
        Returns:
            测试字节。
        Raises:
            BaseException: 所配置的原错误。
        """

        self.calls.append((handle, name, reference))
        if self.error is not None:
            raise self.error
        return self.content

    def _register_native_source_output(self, owner: _NativeSourceOutput) -> None:
        """确认资源尚未出生再强持本次 owner。

        Args:
            owner: 本次原 owner。
        Returns:
            无。
        Raises:
            BaseException: 所配置的登记错误。
        """

        assert owner._created is None and not owner.retired and not owner.blocked
        self.owners.append(owner)
        if self.register_error is not None:
            raise self.register_error

    def _release_native_source_output(self, owner: _NativeSourceOutput) -> None:
        """仅确认退役后撤槽，错误路径强持原 owner。

        Args:
            owner: 原登记的 owner。
        Returns:
            无。
        Raises:
            BaseException: 所配置的交接错误。
        """

        assert owner in self.owners and owner.retired
        self.releases.append(owner)
        if self.release_error is not None:
            raise self.release_error
        self.owners.remove(owner)


def _make_source(reader: _Reader, *, processed: bool = False) -> NativeHistorySource:
    """构造只验证 wrapper 职责的固定 ref/record fixture。

    Args:
        reader: 显式窄 reader。
        processed: 是否使用 processed 句柄。
    Returns:
        固定历史 Source。
    Raises:
        NativeHistoryError: fixture 不符合实际领域格式时抛出。
    """

    repository_id, store_id, policy_id, version_id = uuid4(), uuid4(), uuid4(), uuid4()
    operation_id = uuid4().hex
    raw_hash = hashlib.sha256(reader.content).hexdigest()
    kind = "processed" if processed else "filings"
    record = NativeFileVersionRecordV1(
        repository_id=repository_id,
        store_id=store_id,
        policy_id=policy_id,
        policy_sha256="a" * 64,
        file_version_id=version_id,
        operation_id=operation_id,
        final_key=f"ABC/{kind}/doc_1/report.pdf",
        staging_key=f".dayu-staging/native/{operation_id}/{version_id}/{raw_hash}",
        staging_version_id="staging-one",
        final_version_id="final-one",
        raw_sha256=raw_hash,
        byte_length=len(reader.content),
        content_type="application/pdf",
        recorded_at=datetime(2026, 10, 21, tzinfo=timezone.utc),
        retain_until=datetime(2027, 10, 21, tzinfo=timezone.utc),
    )
    reference = NativeFileVersionReference(repository_id, version_id, native_record_sha256(record))
    handle = ProcessedHandle("ABC", "doc_1") if processed else SourceHandle("ABC", "doc_1", "filings")
    return NativeHistorySource(reader, handle, "report.pdf", reference, record, f"s3://history/{record.final_key}")


def _local_temp(monkeypatch: pytest.MonkeyPatch, directory: Path) -> list[tuple[int, str]]:
    """将实际 mkstemp 限定到独占目录并记录真实资源。

    Args:
        monkeypatch: pytest 局部替换。
        directory: 本用例独占目录。
    Returns:
        实际 descriptor/path 创建结果。
    Raises:
        OSError: 真实临时文件创建失败时传播。
    """

    original = module.tempfile.mkstemp
    created: list[tuple[int, str]] = []

    def create(*, suffix: str = "") -> tuple[int, str]:
        """在 fixture 独占路径实际创建文件。

        Args:
            suffix: 已验证后缀。
        Returns:
            实际文件资源。
        Raises:
            OSError: 创建失败时传播。
        """

        result = original(suffix=suffix, dir=directory)
        created.append(result)
        return result

    monkeypatch.setattr(module.tempfile, "mkstemp", create)
    return created


@pytest.mark.parametrize("processed", [False, True])
def test_source_fixed_properties_and_each_open_reenters_reader(processed: bool) -> None:
    """原 context/ref 每次重新进入 reader，流由调用者独立关闭。

    Args:
        processed: 句柄种类。
    Returns:
        无。
    Raises:
        AssertionError: wrapper 丢失固定身份或流所有权时抛出。
    """

    reader = _Reader()
    source = _make_source(reader, processed=processed)
    protocol_source: Source = source
    assert protocol_source.uri == source.uri
    assert protocol_source.media_type == "application/pdf"
    assert protocol_source.content_length == len(_BODY)
    assert protocol_source.etag is None
    first, second = source.open(), source.open()
    try:
        assert first is not second and not first.closed and not second.closed
        assert first.read() == _BODY
        first.seek(0)
        assert first.read() == _BODY
        first.close()
        assert not second.closed and second.read() == _BODY
    finally:
        first.close()
        second.close()
    assert len(reader.calls) == 2
    assert all(h is source.handle and n == source.name and r is source.reference for h, n, r in reader.calls)
    assert not reader.owners and not reader.releases
    assert "reader=" not in repr(source)


@pytest.mark.parametrize("content", [b"", _BODY, b"z" * (64 * 1024 + 7)])
@pytest.mark.parametrize("suffix", [None, ".pdf", "报告.pdf"])
def test_materialize_actual_closed_private_file_and_caller_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes, suffix: str | None
) -> None:
    """完整读取后才创建，实际 descriptor 关闭且文件由调用者接管。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 局部工厂替换。
        content: 原内容及跨 chunk 内容。
        suffix: 合法后缀。
    Returns:
        无。
    Raises:
        AssertionError: 字节、权限、关闭或 owner 交接错误时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    reader = _Reader(content)
    path = _make_source(reader).materialize(suffix)
    try:
        assert len(reader.calls) == len(created) == 1
        with pytest.raises(OSError):
            os.fstat(created[0][0])
        assert path == Path(created[0][1]) and path.read_bytes() == content
        assert path.stat().st_mode & 0o777 == 0o600
        assert not reader.owners and len(reader.releases) == 1
        assert reader.releases[0].retired and not reader.releases[0].blocked
    finally:
        path.unlink()


@pytest.mark.parametrize("suffix", ["../x", "/x", "a/b", "a\\b", "\x00", "\n", "\x7f", "\ud800"])
def test_bad_suffix_rejected_before_read(suffix: str) -> None:
    """路径、控制和非法 UTF-8 后缀在任何 GET 前拒绝。

    Args:
        suffix: 非法后缀。
    Returns:
        无。
    Raises:
        AssertionError: 错误输入已触发 reader 时抛出。
    """

    reader = _Reader()
    with pytest.raises(ValueError):
        _make_source(reader).materialize(suffix)
    assert not reader.calls and not reader.owners


def test_non_string_suffix_rejected_before_read() -> None:
    """动态错误类型同样不得触发读取。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误类型绕过检查时抛出。
    """

    reader = _Reader()
    with pytest.raises(ValueError):
        _make_source(reader).materialize(cast(str, 3))
    assert not reader.calls


@pytest.mark.parametrize("control", [OSError, *_CONTROL_TYPES])
def test_read_failure_never_allocates_local_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: type[BaseException]
) -> None:
    """读取/关闭错误和控制异常原实例穿透，零本地输出出生。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 临时工厂替换。
        control: 故障类型。
    Returns:
        无。
    Raises:
        AssertionError: 原异常或零资源约束被改变时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    error = control()
    reader = _Reader(error=error)
    source = _make_source(reader)
    with pytest.raises(control) as caught:
        source.materialize()
    assert caught.value is error and not created and not reader.owners
    with pytest.raises(control) as caught:
        source.open()
    assert caught.value is error and len(reader.calls) == 2


def test_registration_failure_precedes_file_birth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """登记失败不得创建文件，不尝试撤销未知登记。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 临时工厂替换。
    Returns:
        无。
    Raises:
        AssertionError: 资源出生或错误身份错误时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    error = NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
    reader = _Reader(register_error=error)
    with pytest.raises(NativeHistoryError) as caught:
        _make_source(reader).materialize()
    assert caught.value is error and not created and not reader.releases
    assert len(reader.owners) == 1 and reader.owners[0]._created is None


@pytest.mark.parametrize("control", [OSError, *_CONTROL_TYPES])
def test_create_failure_retires_empty_owner(monkeypatch: pytest.MonkeyPatch, control: type[BaseException]) -> None:
    """尚无资源的创建失败也确认退役，原控制对象不变。

    Args:
        monkeypatch: 创建故障替换。
        control: 故障类型。
    Returns:
        无。
    Raises:
        AssertionError: 原异常或 owner 状态不符时抛出。
    """

    error = control()

    def fail(*, suffix: str = "") -> tuple[int, str]:
        """在资源出生前抛指定错误。

        Args:
            suffix: 未使用后缀。
        Returns:
            不返回。
        Raises:
            BaseException: 指定原错误。
        """

        del suffix
        raise error

    monkeypatch.setattr(module.tempfile, "mkstemp", fail)
    reader = _Reader()
    with pytest.raises(control) as caught:
        _make_source(reader).materialize()
    assert caught.value is error and not reader.owners
    assert len(reader.releases) == 1 and reader.releases[0].retired


@pytest.mark.parametrize("control", [OSError, *_CONTROL_TYPES])
def test_write_failure_closes_and_removes_every_actual_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: type[BaseException]
) -> None:
    """写入失败完整关闭及删除实际文件，保留原错误。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 写入故障替换。
        control: 故障类型。
    Returns:
        无。
    Raises:
        AssertionError: FD/path 泄漏或控制实例改变时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    error = control()

    def fail(descriptor: int, data: bytes | memoryview) -> int:
        """在实际输出出生后抛指定写入错误。

        Args:
            descriptor: 实际 descriptor。
            data: 未使用字节。
        Returns:
            不返回。
        Raises:
            BaseException: 指定原错误。
        """

        del descriptor, data
        raise error

    monkeypatch.setattr(module.os, "write", fail)
    reader = _Reader()
    with pytest.raises(control) as caught:
        _make_source(reader).materialize()
    assert caught.value is error and len(created) == 1 and not reader.owners
    with pytest.raises(OSError):
        os.fstat(created[0][0])
    assert not Path(created[0][1]).exists()


def test_real_partial_write_is_failure_and_file_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实部分内容写入不能交付半文件。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 短写替换。
    Returns:
        无。
    Raises:
        AssertionError: 部分文件残留或误交付时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    original = os.write

    def short(descriptor: int, data: bytes | memoryview) -> int:
        """实际写入少一个字节。

        Args:
            descriptor: 实际 descriptor。
            data: 实际内容片段。
        Returns:
            真实短写长度。
        Raises:
            OSError: 系统写入失败时传播。
        """

        return original(descriptor, data[:-1])

    monkeypatch.setattr(module.os, "write", short)
    reader = _Reader()
    with pytest.raises(OSError, match="短写"):
        _make_source(reader).materialize()
    assert not reader.owners and len(created) == 1 and not Path(created[0][1]).exists()


@pytest.mark.parametrize("cleanup_type", [OSError, *_CONTROL_TYPES])
@pytest.mark.parametrize("primary_type", [OSError, *_CONTROL_TYPES])
def test_close_unknown_preserves_first_control_and_never_retries_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    primary_type: type[BaseException],
    cleanup_type: type[BaseException],
) -> None:
    """写/close 双故障保留最早控制对象，仍删除文件并强持未知 owner。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 两个故障窗口。
        primary_type: 主错误类型。
        cleanup_type: close 错误类型。
    Returns:
        无。
    Raises:
        AssertionError: 优先级、单 close、全部清理或强 owner 错误时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    primary, secondary = primary_type(), cleanup_type()
    original_close = os.close
    close_calls: list[int] = []

    def fail_write(descriptor: int, data: bytes | memoryview) -> int:
        """抛原写入错误。

        Args:
            descriptor: 实际 descriptor。
            data: 内容片段。
        Returns:
            不返回。
        Raises:
            BaseException: 主错误。
        """

        del descriptor, data
        raise primary

    def fail_close(descriptor: int) -> None:
        """真实关闭后抛错，调用者仍须按结果未知处理。

        Args:
            descriptor: 实际 descriptor。
        Returns:
            不返回。
        Raises:
            BaseException: close 错误。
        """

        close_calls.append(descriptor)
        original_close(descriptor)
        raise secondary

    monkeypatch.setattr(module.os, "write", fail_write)
    monkeypatch.setattr(module.os, "close", fail_close)
    reader = _Reader()
    expected = secondary if primary_type is OSError and cleanup_type is not OSError else primary
    with pytest.raises(type(expected)) as caught:
        _make_source(reader).materialize()
    assert caught.value is expected and close_calls == [created[0][0]]
    assert not Path(created[0][1]).exists()
    assert len(reader.owners) == 1 and reader.owners[0].blocked and not reader.owners[0].retired
    assert not reader.releases


def test_successful_write_close_error_still_removes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """成功写入后的 close 未知不能返回路径，也不能再次 close。

    Args:
        tmp_path: 独占目录。
        monkeypatch: close 故障。
    Returns:
        无。
    Raises:
        AssertionError: 误交付或重复关闭时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    original = os.close
    calls: list[int] = []
    error = OSError("controlled close failure")

    def fail_close(descriptor: int) -> None:
        """实际关闭后报告未知。

        Args:
            descriptor: 实际文件。
        Returns:
            不返回。
        Raises:
            OSError: 固定测试错误。
        """

        calls.append(descriptor)
        original(descriptor)
        raise error

    monkeypatch.setattr(module.os, "close", fail_close)
    reader = _Reader()
    with pytest.raises(OSError) as caught:
        _make_source(reader).materialize()
    assert caught.value is error and calls == [created[0][0]]
    assert not Path(created[0][1]).exists() and reader.owners[0].blocked


def test_unlink_unknown_retains_owner_after_fd_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """unlink 故障仍已尝试实际 close，原 owner 不得清退。

    Args:
        tmp_path: 独占目录。
        monkeypatch: unlink 故障。
    Returns:
        无。
    Raises:
        AssertionError: 未知路径丢失 owner 或 FD 泄漏时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    original_unlink = os.unlink
    primary = OSError("controlled write failure")

    def fail_write(descriptor: int, data: bytes | memoryview) -> int:
        """抛指定写错误。

        Args:
            descriptor: 实际文件。
            data: 内容。
        Returns:
            不返回。
        Raises:
            OSError: 主错误。
        """

        del descriptor, data
        raise primary

    def fail_unlink(path: str) -> None:
        """保留实际文件并报告失败。

        Args:
            path: 原实际路径。
        Returns:
            不返回。
        Raises:
            OSError: 删除失败。
        """

        del path
        raise OSError("controlled unlink failure")

    monkeypatch.setattr(module.os, "write", fail_write)
    monkeypatch.setattr(module.os, "unlink", fail_unlink)
    reader = _Reader()
    try:
        with pytest.raises(OSError) as caught:
            _make_source(reader).materialize()
        assert caught.value is primary and Path(created[0][1]).exists()
        with pytest.raises(OSError):
            os.fstat(created[0][0])
        assert len(reader.owners) == 1 and reader.owners[0].blocked and not reader.releases
    finally:
        original_unlink(created[0][1])


@pytest.mark.parametrize("error_type", [OSError, *_CONTROL_TYPES])
def test_release_failure_retracts_undelivered_file_and_keeps_strong_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException]
) -> None:
    """路径交接错误不交付文件，不重复 release，保留 core 强锚。

    Args:
        tmp_path: 独占目录。
        monkeypatch: 临时工厂替换。
        error_type: 交接错误类型。
    Returns:
        无。
    Raises:
        AssertionError: 路径或未知 owner 被丢弃时抛出。
    """

    created = _local_temp(monkeypatch, tmp_path)
    error = error_type()
    reader = _Reader(release_error=error)
    with pytest.raises(error_type) as caught:
        _make_source(reader).materialize()
    assert caught.value is error and len(reader.releases) == 1
    assert not Path(created[0][1]).exists()
    assert len(reader.owners) == 1 and reader.owners[0].blocked and not reader.owners[0].retired
