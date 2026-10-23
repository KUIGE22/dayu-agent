"""同批次候选 session 的私有 Source 适配层。

view 只保存已核验的固定元信息。每次输出重新经过实际 core 校验，在读取前
使用同 session 的共享本地账本预留额度；输出的真实清理由 session owner 执行。
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from dayu.engine.processors.source import Source
from dayu.fins.domain.document_models import BatchToken, SourceHandle
from dayu.fins.domain.file_history import NativeHistoryError, NativeHistoryErrorCode

from ._native_history_private_storage import (
    _OutputReservation,
    _SessionOutputOwner,
    _select_error,
    _validate_suffix,
)


@dataclass(frozen=True, slots=True)
class _NativeCandidateInfo:
    """实际 core 从 durable target 或冻结 before 中核验的候选元信息。"""

    uri: str
    media_type: str | None
    content_length: int
    etag: str | None


class _NativeCandidateReaderProtocol(Protocol):
    """候选 view 所需的实际 core 窄读取协议。"""

    def _native_candidate_operation(
        self,
        token: BatchToken,
        owner: _SessionOutputOwner,
    ) -> AbstractContextManager[None]:
        """连续保护一次输出出生。参数为原token/session；返回实际guard上下文；过期拒绝。"""
        ...

    def _native_candidate_info(
        self, token: BatchToken, handle: SourceHandle, name: str, owner: _SessionOutputOwner
    ) -> _NativeCandidateInfo:
        """核验 session 与来源。参数：原 token、句柄、文件名及 owner。返回：固定元信息。

        Raises:
            NativeHistoryError: token、session、guard 或候选来源无效。
        """

        ...

    def _read_native_candidate_bytes(
        self, token: BatchToken, handle: SourceHandle, name: str, owner: _SessionOutputOwner
    ) -> bytes:
        """执行一次实际读取。参数：原 token、句柄、文件名及 owner。返回：核验后的 bytes。

        Raises:
            BaseException: 实际读取、准入或资源退出失败时保留原错误。
        """

        ...


@dataclass(frozen=True, slots=True)
class _NativeBatchCandidateSource:
    """绑定同 session 输出 owner 的固定候选 view，不缓存候选内容。"""

    _reader: _NativeCandidateReaderProtocol
    _token: BatchToken
    _owner: _SessionOutputOwner
    _handle: SourceHandle
    _name: str
    _info: _NativeCandidateInfo

    @property
    def uri(self) -> str:
        """返回固定 URI。参数：无。返回：创建 view 时的 URI。异常：无。"""

        return self._info.uri

    @property
    def media_type(self) -> str | None:
        """返回固定媒体类型。参数：无。返回：可空类型。异常：无。"""

        return self._info.media_type

    @property
    def content_length(self) -> int:
        """返回固定长度。参数：无。返回：核验后的字节长度。异常：无。"""

        return self._info.content_length

    @property
    def etag(self) -> str | None:
        """返回固定 etag。参数：无。返回：可空摘要标识。异常：无。"""

        return self._info.etag

    def _read_reserved(self) -> tuple[_OutputReservation, bytes]:
        """重核并先预留后读取。参数：无。返回：原预留与 bytes。异常：校验或读取错误。

        只有 core 读取的错误会撤回尚未出生的本地输出预留；输出构造与清理错误
        由实际 owner 保全，不能在适配层猜测资源是否已经出生。
        """

        if self._owner.closed:
            raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
        current = self._reader._native_candidate_info(self._token, self._handle, self._name, self._owner)
        if current != self._info:
            raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
        reservation = self._owner.reserve(current.content_length)
        try:
            content = self._reader._read_native_candidate_bytes(self._token, self._handle, self._name, self._owner)
        except BaseException as error:
            try:
                reservation.cancel_unborn()
            except BaseException as cleanup:
                raise _select_error(error, cleanup)
            raise
        return reservation, content

    def open(self) -> BinaryIO:
        """创建一次独立输出流。参数：无。返回：session 强持的二进制流。

        Raises:
            BaseException: 来源失效、容量不足、读取或流构造失败。
        """

        with self._reader._native_candidate_operation(self._token, self._owner):
            reservation, content = self._read_reserved()
            return self._owner.open_bytes(reservation, content)

    def materialize(self, suffix: str | None = None) -> Path:
        """创建一次 session 私有输出文件。

        Args:
            suffix: 可空的单叶后缀；在校验、收费和读取前先做纯校验。

        Returns:
            由 session owner 在退出时删除的固定根内文件路径。

        Raises:
            BaseException: 后缀、来源、容量、读取、写入或耐久确认失败。
        """

        ending = _validate_suffix(suffix)
        with self._reader._native_candidate_operation(self._token, self._owner):
            reservation, content = self._read_reserved()
            return self._owner.materialize(reservation, content, ending)


class _NativeBatchCandidateReader:
    """同一实际 token 与 session owner 下的候选 view 发行器。"""

    def __init__(self, reader: _NativeCandidateReaderProtocol, token: BatchToken, owner: _SessionOutputOwner) -> None:
        """绑定实际读取者。参数：core 窄协议、原 token 与共享 owner。返回：无。异常：无。"""

        self._reader = reader
        self._token = token
        self._owner = owner

    def get_source(self, handle: SourceHandle, name: str) -> Source:
        """只发行零收费 view，不读取或出生输出资源。

        Args:
            handle: 实际 core 校验的源文件句柄。
            name: 对应文件名。

        Returns:
            保存固定元信息、每次输出重新校验的 Source。

        Raises:
            NativeHistoryError: session 已关闭、token 或候选来源无效。
        """

        if self._owner.closed:
            raise NativeHistoryError(NativeHistoryErrorCode.CONFLICT)
        info = self._reader._native_candidate_info(self._token, handle, name, self._owner)
        return _NativeBatchCandidateSource(self._reader, self._token, self._owner, handle, name, info)
