"""真实 OS writer lease、native 连续操作及释放互锁。

只有本模块的实际获取路径可以登记 acquisition。登记同时强持资源，获取或
释放未知时不允许同工作区替代者；fork 继承资源只隔离保留，不能作为新准入。
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock, RLock, get_ident
from typing import TYPE_CHECKING, TextIO

import dayu.file_lock as file_lock_module

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

    from dayu.fins.domain.file_history import NativeHistoryPolicy

    from ._fs_storage_core import FsStorageCore
    from .s3_file_store import S3FileStore

_FINS_WRITER_LOCK_FILENAME = "fins_writer.lock"
_FINS_WRITER_INFO_FILENAME = "fins_writer.json"
_LOCK_NAME = "Fins 单 writer lease"
_REJECTED = "writer lease 状态不允许此操作"
_CONTROL_ERRORS = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)


class WriterLeaseError(RuntimeError):
    """writer lease 获取、准入或释放失败。"""


@dataclass(eq=False)
class _NativeCoreBinding:
    """单次 acquisition 唯一 core 与精确配置的强身份绑定。"""

    core: FsStorageCore
    policy: NativeHistoryPolicy
    store: S3FileStore
    client: S3Client


@dataclass(eq=False)
class _AcquisitionOwner:
    """资源出生前登记的私有获取与释放进度，不保存异常栈。"""

    workspace: Path
    creator_pid: int
    stream: TextIO | None = None
    lease: WriterLease | None = None
    acquired: bool = False
    release_started: bool = False
    unlock_complete: bool = False
    stream_close_complete: bool = False
    release_indeterminate: bool = False
    released: bool = False
    release_lock: RLock = field(default_factory=RLock)
    state_lock: Lock = field(default_factory=Lock)
    guard_thread: int | None = None
    guard_depth: int = 0
    outer_frame: _NativeOuterFrame | None = None
    core_binding: _NativeCoreBinding | None = None


@dataclass(eq=False)
class _NativeOuterFrame:
    """真实最外层操作身份；退出事实仅由 lease 上下文登记。"""

    _owner: _AcquisitionOwner
    _exited: bool = False

    @property
    def exited(self) -> bool:
        """返回真实退出事实。参数：无。返回：退出状态。异常：无。"""

        return self._exited

    @property
    def acquisition(self) -> _AcquisitionOwner:
        """返回私有获取身份。参数：无。返回：强持的获取 owner。异常：无。"""

        return self._owner

    @property
    def creator_pid(self) -> int:
        """返回不可变来源 PID。参数：无。返回：实际获取者 PID。异常：无。"""

        return self._owner.creator_pid


_owners: dict[Path, _AcquisitionOwner] = {}
_registry_lock = Lock()
_acquisition_lock = Lock()
_isolated_owners: tuple[_AcquisitionOwner, ...] = ()


def _after_fork_child() -> None:
    """隔离继承强根并重建本地锁。参数：无。返回：无。异常：无。"""

    global _owners, _registry_lock, _acquisition_lock, _isolated_owners
    # 不碰继承 mutex，也不关闭任何继承 fd；以前隔离的 owner 继续强持。
    _isolated_owners = (*_isolated_owners, *_owners.values())
    _owners = {}
    _registry_lock = Lock()
    _acquisition_lock = Lock()


if os.name == "posix":
    os.register_at_fork(after_in_child=_after_fork_child)


def _prefer_error(primary: BaseException | None, new: BaseException) -> BaseException:
    """选择需传播的原异常。参数：已有及新异常。返回：原控制对象优先。异常：无。"""

    if primary is None or (not isinstance(primary, _CONTROL_ERRORS) and isinstance(new, _CONTROL_ERRORS)):
        return new
    return primary


def _forget_confirmed_owner(owner: _AcquisitionOwner) -> None:
    """移除确认释放登记。参数：真实 owner。返回：无。异常：登记不符时拒绝。"""

    with _registry_lock:
        if _owners.get(owner.workspace) is not owner:
            raise WriterLeaseError(_REJECTED)
        del _owners[owner.workspace]


def _close_owner_stream(owner: _AcquisitionOwner) -> None:
    """确认一次真实关闭。参数：资源 owner。返回：无。异常：关闭错误原样抛出。"""

    stream = owner.stream
    if stream is None or owner.stream_close_complete:
        return
    # 上次 close 抛出后即使流已 closed，也不能再 close 伪造成功证据。
    if stream.closed:
        raise WriterLeaseError(_REJECTED)
    stream.close()
    if not stream.closed:
        raise WriterLeaseError(_REJECTED)
    owner.stream_close_complete = True


@dataclass(eq=False)
class WriterLease:
    """已获取的 writer lease；公开诊断字段不能授予 native 权限。"""

    lock_stream: TextIO
    info_path: Path
    pid: int
    hostname: str
    _released: bool = field(default=False, init=False, repr=False)
    _binding: _AcquisitionOwner | None = field(default=None, init=False, repr=False)

    def _creator_owner(self) -> _AcquisitionOwner:
        """先核创建进程。参数：无。返回：真实 owner。异常：无登记或继承对象拒绝。"""

        owner = self._binding
        # 必须在触碰任何可能由 fork 继承的锁之前执行。
        if owner is None or owner.creator_pid != os.getpid():
            raise WriterLeaseError(_REJECTED)
        return owner

    def _require_live_owner(self, owner: _AcquisitionOwner) -> None:
        """核真实资源登记。参数：私有 owner。返回：无。异常：身份或状态不符拒绝。"""

        with _registry_lock:
            registered = _owners.get(owner.workspace) is owner
        if (
            not registered
            or owner.lease is not self
            or owner.stream is not self.lock_stream
            or not owner.acquired
            or owner.released
            or owner.release_indeterminate
            or owner.stream_close_complete
            or self.lock_stream.closed
        ):
            raise WriterLeaseError(_REJECTED)

    def _require_native_acquisition(self, workspace_root: Path) -> None:
        """核 native 装配来源。参数：工作区路径。返回：无。异常：来源不符拒绝。"""

        owner = self._creator_owner()
        if workspace_root.resolve() != owner.workspace:
            raise WriterLeaseError(_REJECTED)
        with owner.state_lock:
            self._require_live_owner(owner)
            if owner.release_started:
                raise WriterLeaseError(_REJECTED)

    def _bind_native_core(
        self,
        workspace_root: Path,
        *,
        core: FsStorageCore,
        policy: NativeHistoryPolicy,
        store: S3FileStore,
        client: S3Client,
    ) -> None:
        """登记唯一 native core。参数：工作区及精确资源身份。返回：无。异常：冲突拒绝。"""

        self._require_native_acquisition(workspace_root)
        owner = self._creator_owner()
        with owner.state_lock:
            self._require_live_owner(owner)
            if owner.release_started:
                raise WriterLeaseError(_REJECTED)
            binding = owner.core_binding
            if binding is None:
                owner.core_binding = _NativeCoreBinding(core, policy, store, client)
            elif (
                binding.core is not core
                or binding.policy is not policy
                or binding.store is not store
                or binding.client is not client
            ):
                raise WriterLeaseError(_REJECTED)

    def _current_native_outer_frame(self) -> _NativeOuterFrame:
        """读取当前实际 frame。参数：无。返回：当前 frame。异常：guard 外或未知时拒绝。"""

        owner = self._creator_owner()
        with owner.state_lock:
            self._require_live_owner(owner)
            frame = owner.outer_frame
            if owner.guard_thread != get_ident() or owner.guard_depth == 0 or frame is None:
                raise WriterLeaseError(_REJECTED)
            return frame

    @contextmanager
    def native_operation(self) -> Iterator[None]:
        """连续持有 native 操作互锁。参数：无。返回：上下文。异常：准入或退出失败抛出。"""

        owner = self._creator_owner()
        thread = get_ident()
        with owner.state_lock:
            self._require_live_owner(owner)
            if owner.release_started and owner.guard_thread != thread:
                raise WriterLeaseError(_REJECTED)
        try:
            owner.release_lock.acquire()
        except BaseException:
            owner.release_indeterminate = True
            raise
        entered = False
        frame: _NativeOuterFrame | None = None
        error: BaseException | None = None
        outer = False
        try:
            with owner.state_lock:
                self._require_live_owner(owner)
                nested = owner.guard_thread == thread and owner.guard_depth > 0
                if owner.release_started and not nested:
                    raise WriterLeaseError(_REJECTED)
                if not nested:
                    frame = _NativeOuterFrame(owner)
                    owner.outer_frame = frame
                    owner.guard_thread = thread
                    outer = True
                else:
                    frame = owner.outer_frame
                owner.guard_depth += 1
                entered = True
            yield
        except BaseException as exc:
            error = exc
        finally:
            try:
                if entered:
                    with owner.state_lock:
                        owner.guard_depth -= 1
                        if outer:
                            owner.guard_thread = None
                            owner.outer_frame = None
                owner.release_lock.release()
                # 只有真实 RLock.release 正常返回才允许 N7 观察到退出。
                if outer and frame is not None:
                    frame._exited = True
            except BaseException as exc:
                owner.release_indeterminate = True
                error = _prefer_error(error, exc)
        if error is not None:
            raise error

    def release(self) -> None:
        """按进度释放并确认关闭。参数：无。返回：无。异常：失败保留 owner 并抛出。"""

        owner = self._creator_owner()
        with owner.state_lock:
            if owner.released and self._released:
                return
            if owner.lease is not self or owner.stream is not self.lock_stream:
                raise WriterLeaseError(_REJECTED)
            if owner.guard_thread == get_ident() and owner.guard_depth:
                raise WriterLeaseError(_REJECTED)
            owner.release_started = True
        error: BaseException | None = None
        try:
            owner.release_lock.acquire()
        except BaseException:
            owner.release_indeterminate = True
            raise
        try:
            if owner.released:
                return
            stream = owner.stream
            try:
                if not owner.unlock_complete:
                    if stream is None or stream.closed:
                        raise WriterLeaseError(_REJECTED)
                    file_lock_module.release_text_file_lock(stream, lock_name=_LOCK_NAME)
                    owner.unlock_complete = True
            except BaseException as exc:
                error = exc
            try:
                _close_owner_stream(owner)
            except BaseException as exc:
                error = _prefer_error(error, exc)
            if not owner.unlock_complete or not owner.stream_close_complete:
                error = _prefer_error(error, WriterLeaseError(_REJECTED))
        finally:
            try:
                owner.release_lock.release()
            except BaseException as exc:
                error = _prefer_error(error, exc)
        if error is not None:
            owner.release_indeterminate = True
            if isinstance(error, OSError):
                raise WriterLeaseError("writer lease 释放失败") from error
            raise error
        # 退出 mutex 也确认后才撤登记，避免关停控制错误产生替代 owner。
        with owner.state_lock:
            if owner.released:
                return
            owner.released = True
            self._released = True
            _forget_confirmed_owner(owner)


def acquire_writer_lease(workspace_root: Path) -> WriterLease:
    """获取真实排他 lease。参数：工作区。返回：已登记 lease。异常：获取或清理失败抛出。"""

    workspace = workspace_root.resolve()
    owner = _AcquisitionOwner(workspace, os.getpid())
    with _acquisition_lock:
        with _registry_lock:
            if workspace in _owners:
                raise WriterLeaseError("已有其他 writer 进程持有工作区")
            _owners[workspace] = owner
    error: BaseException | None = None
    lock_attempted = False
    try:
        dayu_root = workspace / ".dayu"
        dayu_root.mkdir(parents=True, exist_ok=True)
        owner.stream = (dayu_root / _FINS_WRITER_LOCK_FILENAME).open("a+", encoding="utf-8")
        lock_attempted = True
        file_lock_module.acquire_text_file_lock(owner.stream, blocking=False, lock_name=_LOCK_NAME)
        owner.acquired = True
        hostname = socket.gethostname()
        info_path = dayu_root / _FINS_WRITER_INFO_FILENAME
        try:
            info_path.write_text(
                json.dumps({"pid": owner.creator_pid, "hostname": hostname}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
        lease = WriterLease(owner.stream, info_path, owner.creator_pid, hostname)
        owner.lease = lease
        lease._binding = owner
        return lease
    except BaseException as exc:
        error = exc
    # 未知加锁也须在同一 owner 下清理；不能让新 acquire 绕开残留。
    try:
        if lock_attempted and owner.stream is not None:
            file_lock_module.release_text_file_lock(owner.stream, lock_name=_LOCK_NAME)
        owner.unlock_complete = True
    except BaseException as exc:
        error = _prefer_error(error, exc)
        owner.release_indeterminate = True
    try:
        _close_owner_stream(owner)
    except BaseException as exc:
        error = _prefer_error(error, exc)
        owner.release_indeterminate = True
    if not owner.release_indeterminate:
        _forget_confirmed_owner(owner)
    if isinstance(error, OSError):
        if file_lock_module.is_lock_contention_error(error):
            raise WriterLeaseError("已有其他 writer 进程持有工作区") from error
        raise WriterLeaseError("writer lease 获取失败") from error
    if error is not None:
        raise error
    raise WriterLeaseError(_REJECTED)
