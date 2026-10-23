"""固定历史引用的 Source，以及调用者本地副本的实际资源所有权。"""

from __future__ import annotations

import asyncio
import io
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Protocol

from dayu.fins.domain.document_models import ProcessedHandle, SourceHandle
from dayu.fins.domain.file_history import NativeFileVersionRecordV1, NativeFileVersionReference

_WRITE_CHUNK_BYTES = 64 * 1024
_CLEANUP_NOTE = "native history Source 临时资源清理失败"
_INVALID_SUFFIX = "native history Source 后缀不合法"
_SHORT_WRITE = "native history Source 临时文件短写"


@dataclass(slots=True)
class _NativeSourceOutput:
    """由同 core 在文件出生前强持的单次物化 owner。"""

    _created: tuple[int, str] | None = field(default=None, init=False, repr=False)
    _close_attempted: bool = field(default=False, init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)
    _unlinked: bool = field(default=False, init=False, repr=False)
    _blocked: bool = field(default=False, init=False, repr=False)
    _retired: bool = field(default=False, init=False, repr=False)

    @property
    def blocked(self) -> bool:
        """返回关闭、删除或交接结果是否不确定。

        Args:
            无。
        Returns:
            不可恢复的本地资源不确定标志。
        Raises:
            无。
        """

        return self._blocked

    @property
    def retired(self) -> bool:
        """返回是否已经确认可交付或完全清理。

        Args:
            无。
        Returns:
            无阻断且已完成的本次物化状态。
        Raises:
            无。
        """

        return self._retired and not self._blocked


class _NativeSourceReader(Protocol):
    """同 core 的历史读取与实际本地 owner 登记窄接口。"""

    def _read_native_source_bytes(
        self, handle: SourceHandle | ProcessedHandle, name: str, reference: NativeFileVersionReference
    ) -> bytes:
        """重新验证 S1/context/policy 并返回资源已全部关闭的内容。

        Args:
            handle: 固定原位置。
            name: 固定文件名。
            reference: 固定完整历史引用。
        Returns:
            同一次有界读取的完整原始字节。
        Raises:
            BaseException: core 的准入、读取或清理错误原样传播。
        """

        ...

    def _register_native_source_output(self, owner: _NativeSourceOutput) -> None:
        """在任何本地资源出生前由同 core 登记实际 owner。

        Args:
            owner: 本次新建且尚无资源的 owner。
        Returns:
            无。
        Raises:
            BaseException: 准入或登记失败时传播，此时本地文件尚未创建。
        """

        ...

    def _release_native_source_output(self, owner: _NativeSourceOutput) -> None:
        """确认退役后撤销登记，异常路径仍须保留 core 强锚。

        Args:
            owner: 已经关闭且可交付或已清理的原 owner。
        Returns:
            无。
        Raises:
            BaseException: 交接失败时传播并由 core 保留不确定 owner。
        """

        ...


def _materialize_suffix(suffix: str | None) -> str:
    """校验临时后缀为单个 UTF-8 leaf 片段。

    Args:
        suffix: 可空的调用者后缀。
    Returns:
        不含路径分隔符或控制字符的后缀。
    Raises:
        ValueError: 后缀不是合法字符串或含路径/控制字符时抛出。
    """

    if suffix is None:
        return ""
    if not isinstance(suffix, str) or any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in suffix):
        raise ValueError(_INVALID_SUFFIX)
    try:
        suffix.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(_INVALID_SUFFIX) from exc
    return suffix


def _close_output(owner: _NativeSourceOutput) -> None:
    """只尝试一次关闭本次实际出生的 descriptor。

    Args:
        owner: 原登记的输出 owner。
    Returns:
        无。
    Raises:
        BaseException: 关闭失败时标记未知并传播，不重试关闭。
    """

    if owner._created is None or owner._close_attempted:
        return
    owner._close_attempted = True
    try:
        os.close(owner._created[0])
    except BaseException:
        owner._blocked = True
        raise
    owner._closed = True


def _remove_output(owner: _NativeSourceOutput) -> None:
    """删除未交付文件，失败保留原路径和未知状态。

    Args:
        owner: 持有实际创建结果的 owner。
    Returns:
        无。
    Raises:
        BaseException: 删除失败时标记未知并传播。
    """

    if owner._created is None or owner._unlinked:
        return
    try:
        os.unlink(owner._created[1])
    except BaseException:
        owner._blocked = True
        raise
    owner._unlinked = True


def _prefer_cleanup(primary: BaseException, cleanup: BaseException) -> BaseException:
    """在完成全部清理后保留最早控制异常的原实例。

    Args:
        primary: 已有主异常。
        cleanup: 后续清理异常。
    Returns:
        按控制异常优先级选定的原异常实例。
    Raises:
        无。
    """

    controls = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)
    selected = cleanup if not isinstance(primary, controls) and isinstance(cleanup, controls) else primary
    try:
        BaseException.add_note(selected, _CLEANUP_NOTE)
    except BaseException as note_error:
        if not isinstance(selected, controls) and isinstance(note_error, controls):
            return note_error
    return selected


def _cleanup_failed_output(
    reader: _NativeSourceReader, owner: _NativeSourceOutput, primary: BaseException
) -> BaseException:
    """尝试全部已出生资源的清理，仅确认完全退役后撤销登记。

    Args:
        reader: 原 core owner 登记接口。
        owner: 本次原始输出 owner。
        primary: 原始失败对象。
    Returns:
        保留控制优先级的最终异常实例。
    Raises:
        无。
    """

    for cleanup in (_close_output, _remove_output):
        try:
            cleanup(owner)
        except BaseException as exc:
            primary = _prefer_cleanup(primary, exc)
    if not owner._blocked:
        owner._retired = True
        try:
            reader._release_native_source_output(owner)
        except BaseException as exc:
            owner._blocked = True
            primary = _prefer_cleanup(primary, exc)
    return primary


def _write_output(owner: _NativeSourceOutput, content: bytes) -> None:
    """写入完整已验证字节，每次写入都必须精确完成。

    Args:
        owner: 持有实际 descriptor 的 owner。
        content: core 返回且远端资源已全部关闭的字节。
    Returns:
        无。
    Raises:
        OSError: 任一临时文件短写时抛出。
        BaseException: 本地写入或控制异常原样传播。
    """

    if owner._created is None:
        raise RuntimeError("native history Source 尚无输出文件")
    view = memoryview(content)
    for start in range(0, len(view), _WRITE_CHUNK_BYTES):
        chunk = view[start : start + _WRITE_CHUNK_BYTES]
        written = os.write(owner._created[0], chunk)
        if type(written) is not int or written != len(chunk):
            raise OSError(_SHORT_WRITE)


@dataclass(frozen=True, slots=True)
class NativeHistorySource:
    """固定 ref/context 的 Source；每次读取均由原 core 重新验证。

    Args:
        reader: 同 core 的历史读取和实际输出 owner 登记接口。
        handle: 原始 source/processed 位置。
        name: 原始规范文件名。
        reference: 原始完整历史引用。
        record: 构造前由 core 真实 S1 检验的完整记录。
        uri: 同次绑定检验后的规范 URI。
    """

    reader: _NativeSourceReader = field(repr=False, compare=False)
    handle: SourceHandle | ProcessedHandle
    name: str
    reference: NativeFileVersionReference
    record: NativeFileVersionRecordV1
    uri: str

    @property
    def media_type(self) -> str | None:
        """返回原记录媒体类型。

        Args:
            无。
        Returns:
            原始记录媒体类型或空值。
        Raises:
            无。
        """

        return self.record.content_type

    @property
    def content_length(self) -> int:
        """返回原记录精确字节长度。

        Args:
            无。
        Returns:
            经过 S1 检验的原始长度。
        Raises:
            无。
        """

        return self.record.byte_length

    @property
    def etag(self) -> str | None:
        """返回空 ETag，不把原始摘要冒充未持久的 HTTP ETag。

        Args:
            无。
        Returns:
            空值。
        Raises:
            无。
        """

        return None

    def open(self) -> BinaryIO:
        """每次重新检验原历史引用后返回调用者拥有的独立流。

        Args:
            无。
        Returns:
            可 seek、由调用者关闭的 BytesIO。
        Raises:
            BaseException: 原 core 的准入、读取或资源错误原样传播。
        """

        return io.BytesIO(self.reader._read_native_source_bytes(self.handle, self.name, self.reference))

    def materialize(self, suffix: str | None = None) -> Path:
        """在远端资源全部关闭后物化调用者拥有的本地路径。

        Args:
            suffix: 可空的单 leaf 后缀。
        Returns:
            已关闭 descriptor 的本地文件；成功后由调用者删除。
        Raises:
            ValueError: 后缀不合法时在读取前拒绝。
            BaseException: 读取或本地失败经完整清理后传播；未知 owner 仍由 core 强持。
        """

        safe_suffix = _materialize_suffix(suffix)
        content = self.reader._read_native_source_bytes(self.handle, self.name, self.reference)
        owner = _NativeSourceOutput()
        self.reader._register_native_source_output(owner)
        release_started = False
        try:
            owner._created = tempfile.mkstemp(suffix=safe_suffix)
            _write_output(owner, content)
            _close_output(owner)
            path = Path(owner._created[1])
            owner._retired = True
            release_started = True
            self.reader._release_native_source_output(owner)
            return path
        except BaseException as exc:
            owner._retired = False
            if release_started:
                owner._blocked = True
            raise _cleanup_failed_output(self.reader, owner, exc)
