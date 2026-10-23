"""工作区级文件仓储与格式迁移互斥锁。

本模块在 POSIX 本地文件系统上为同一工作区提供进程内共享句柄和跨进程
flock；exclusive lease 仅用于后续迁移入口。
"""

from __future__ import annotations

import os
import asyncio
import io
import errno
import stat
import sys
import threading
from pathlib import Path
from types import TracebackType
from typing import Literal, TextIO

from dayu.file_lock import (
    acquire_shared_text_file_lock,
    acquire_text_file_lock,
    is_lock_contention_error,
    release_text_file_lock,
)

_LOCK_FILENAME = ".dayu-fins-schema.lock"
_LOCK_MODE = 0o600
_LOCK_REGION_BYTES = 1
_LOCK_NAME = "workspace schema fence"
_NOTE_CLEANUP_FAILED = "工作区 schema fence 清理阶段发生异常。"
_NOTE_RELEASE_FAILED = "工作区 schema fence 释放阶段发生异常。"
_PROCESS_PID = os.getpid()
_SUPPORTED_POSIX = os.name == "posix" and sys.platform in {"darwin", "linux"}
_FenceMode = Literal["shared", "exclusive"]


class WorkspaceFenceError(RuntimeError):
    """工作区 schema fence 的固定安全错误。"""


class _WorkspaceState:
    """单个 canonical 工作区的实际锁 owner 状态。"""

    def __init__(self) -> None:
        """创建空闲状态。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.owner_pid = os.getpid()
        self.lock_acquired = False
        self.cleanup_phase: Literal["pending", "running", "finished"] = "pending"
        self.condition = threading.Condition(threading.RLock())
        self.stream: TextIO | None = None
        self.raw_file: io.FileIO | None = None
        self.raw_fd: int | None = None
        self.mode: _FenceMode | None = None
        self.shared_count = 0
        self.acquiring = False
        self.releasing = False
        self.poisoned = False
        self.generation = 0


class WorkspaceFenceHandle:
    """由 fence manager 创建并持有的共享或排他锁句柄。"""

    def __init__(self, state: _WorkspaceState, generation: int, mode: _FenceMode) -> None:
        """初始化实际锁句柄。

        Args:
            state: 锁定工作区的强 owner 状态。
            generation: 该锁生命周期的代号。
            mode: 句柄持有的锁模式。

        Returns:
            无。

        Raises:
            无。
        """

        self._state = state
        self._generation = generation
        self._mode: _FenceMode = mode
        self._released = False
        self._release_guard = threading.Lock()

    def __enter__(self) -> WorkspaceFenceHandle:
        """进入仍有效的锁作用域。

        Args:
            无。

        Returns:
            当前锁句柄。

        Raises:
            WorkspaceFenceError: 句柄已释放或 owner 已失效时抛出。
            BaseException: 准入失败先撤销本句柄，再按原控制流优先级透传。
        """

        _ensure_process_owner(self._state.owner_pid)
        try:
            with self._state.condition:
                if self._released or self._state.poisoned or self._state.generation != self._generation:
                    raise WorkspaceFenceError("workspace_schema_fence_poisoned")
            return self
        except BaseException as admission_error:
            # with 尚未准入时不会调用 __exit__；此临时 handle 仍负责撤销自身引用。
            try:
                try:
                    _cleanup_failed_acquisition(self._state, self, self._generation)
                finally:
                    # 逻辑撤销中断会回退计数；只有未确认时才由同一 generation 接管。
                    if not self._released:
                        _cleanup_failed_acquisition(self._state, self, self._generation)
            except BaseException as cleanup_error:
                try:
                    selected = _prefer_cleanup_exception(admission_error, cleanup_error, _NOTE_CLEANUP_FAILED)
                except BaseException as diagnostic_error:
                    selected = _prefer_cleanup_exception(
                        _prefer_cleanup_exception(admission_error, cleanup_error, _NOTE_CLEANUP_FAILED),
                        diagnostic_error,
                        _NOTE_CLEANUP_FAILED,
                    )
                assert selected is not None
                raise selected
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """退出作用域并释放一层锁引用。

        Args:
            exc_type: 作用域异常类型。
            exc_value: 作用域异常实例。
            traceback: 作用域异常回溯。

        Returns:
            无。

        Raises:
            BaseException: 没有原异常时透传释放失败；控制流清理错误优先于普通原错误。
        """

        del exc_type, traceback
        try:
            self.release()
        except BaseException as cleanup_error:
            try:
                selected = _prefer_cleanup_exception(exc_value, cleanup_error, _NOTE_RELEASE_FAILED)
            except BaseException as diagnostic_error:
                selected = _prefer_cleanup_exception(
                    _prefer_cleanup_exception(exc_value, cleanup_error, _NOTE_RELEASE_FAILED),
                    diagnostic_error,
                    _NOTE_RELEASE_FAILED,
                )
            if selected is not None and selected is not exc_value:
                raise selected

    def release(self) -> None:
        """释放共享引用或最后一个实际 OS 锁。

        Args:
            无。

        Returns:
            无。

        Raises:
            WorkspaceFenceError: 句柄状态不一致时抛出。
            BaseException: 底层解锁、关闭失败或逻辑引用撤销被控制流中断时抛出。
        """

        _ensure_process_owner(self._state.owner_pid)
        with self._release_guard:
            if self._released:
                return
            state = self._state
            cleanup_needed = False
            error: BaseException | None = None
            try:
                try:
                    with state.condition:
                        if state.poisoned or state.generation != self._generation or state.mode != self._mode:
                            raise WorkspaceFenceError("workspace_schema_fence_poisoned")
                        if self._mode == "shared" and state.shared_count > 1:
                            previous_count = state.shared_count
                            try:
                                self._released = True
                                state.shared_count = previous_count - 1
                            except BaseException:
                                self._released = False
                                state.shared_count = previous_count
                                raise
                            return
                        if state.releasing or state.acquiring:
                            raise WorkspaceFenceError("workspace_schema_fence_busy")
                        # caller 的 finally 已生效，包含 Condition 的真实退出。
                        cleanup_needed = True
                        state.cleanup_phase = "pending"
                        state.releasing = True
                    error = _cleanup_workspace_owner(state, self._generation)
                except BaseException as release_error:
                    try:
                        error = release_error
                    except BaseException as capture_error:
                        error = _prefer_cleanup_exception(release_error, capture_error, _NOTE_RELEASE_FAILED)
            finally:
                if cleanup_needed:
                    # 未进入 helper 的 OS 清理保护时，责任始终仍在 caller。
                    try:
                        cleanup = _cleanup_workspace_owner(state, self._generation, poison_on_success=True)
                    except BaseException as cleanup_error:
                        cleanup = cleanup_error
                    try:
                        error = _prefer_cleanup_exception(error, cleanup, _NOTE_CLEANUP_FAILED)
                    except BaseException as diagnostic_error:
                        error = _prefer_cleanup_exception(
                            _prefer_cleanup_exception(error, cleanup, _NOTE_CLEANUP_FAILED),
                            diagnostic_error,
                            _NOTE_CLEANUP_FAILED,
                        )
            if error is not None:
                raise error
            self._released = True


_REGISTRY_LOCK = threading.RLock()
_WORKSPACE_STATES: dict[str, _WorkspaceState] = {}


def ensure_workspace_fence_supported() -> None:
    """拒绝当前实现无法安全锁定的平台。

    Args:
        无。

    Returns:
        平台受支持时返回无。

    Raises:
        WorkspaceFenceError: 当前平台不具备本实现要求的 POSIX 文件锁能力时抛出。
    """

    _ensure_process_owner(_PROCESS_PID)
    if not _SUPPORTED_POSIX:
        raise WorkspaceFenceError("workspace_schema_fence_unsupported")


def acquire_workspace_shared_fence(workspace_root: Path) -> WorkspaceFenceHandle:
    """获取 canonical 工作区的共享 schema fence。

    Args:
        workspace_root: 已存在的工作区目录。

    Returns:
        持有共享锁的句柄。

    Raises:
        WorkspaceFenceError: 平台不支持、工作区不安全或锁正被排他持有时抛出。
        OSError: 锁文件访问或 OS 锁获取失败时抛出。
        BaseException: 安全获取过程中发生控制流中断时透传。
    """

    return _acquire_workspace_fence(workspace_root, "shared")


def acquire_workspace_exclusive_fence(workspace_root: Path) -> WorkspaceFenceHandle:
    """非阻塞获取 canonical 工作区的排他 schema fence。

    Args:
        workspace_root: 已存在的工作区目录。

    Returns:
        持有排他锁的句柄。

    Raises:
        WorkspaceFenceError: 平台不支持、工作区不安全或锁正在使用时抛出。
        OSError: 锁文件访问失败时抛出。
        BaseException: 安全获取过程中发生控制流中断时透传。
    """

    return _acquire_workspace_fence(workspace_root, "exclusive")


def _acquire_workspace_fence(workspace_root: Path, mode: _FenceMode) -> WorkspaceFenceHandle:
    """执行有 owner 注册和失败清理保护的锁获取。

    Args:
        workspace_root: 已存在的工作区目录。
        mode: 要获取的共享或排他模式。

    Returns:
        持有锁的句柄。

    Raises:
        WorkspaceFenceError: owner 忙、poisoned 或路径不安全时抛出。
        OSError: 锁文件或 OS 锁操作失败时抛出。
        BaseException: 获取期间发生控制流中断时透传。
    """

    ensure_workspace_fence_supported()
    canonical_root = workspace_root.resolve(strict=False)
    registry_key = os.fspath(canonical_root)
    with _REGISTRY_LOCK:
        state = _WORKSPACE_STATES.get(registry_key)
        if state is None:
            state = _WorkspaceState()
            _WORKSPACE_STATES[registry_key] = state
    owns_acquisition = False
    generation = 0
    reserved_handle: WorkspaceFenceHandle | None = None
    handle: WorkspaceFenceHandle | None = None
    primary: BaseException | None = None
    try:
        with state.condition:
            while state.acquiring or state.releasing:
                if mode == "exclusive":
                    raise WorkspaceFenceError("workspace_schema_fence_busy")
                state.condition.wait()
            if state.poisoned:
                raise WorkspaceFenceError("workspace_schema_fence_poisoned")
            if state.mode is not None:
                if mode == "shared" and state.mode == "shared":
                    # 先构造可能失败的句柄，再授予引用；返回仍在同一个保护范围内。
                    generation = state.generation
                    handle = WorkspaceFenceHandle(state, generation, mode)
                    previous_count = state.shared_count
                    try:
                        reserved_handle = handle
                        state.shared_count = previous_count + 1
                        return handle
                    except BaseException:
                        state.shared_count = previous_count
                        reserved_handle = None
                        raise
                raise WorkspaceFenceError("workspace_schema_fence_busy")
            generation = state.generation + 1
            state.generation = generation
            owns_acquisition = True
            state.acquiring = True
            state.cleanup_phase = "pending"
            state.mode = mode
        if not canonical_root.is_dir():
            raise WorkspaceFenceError("workspace_schema_fence_unsafe_lock")
        # 每个出生结果直接进入 registry 强持有的 slot；转换期间不另开竞争 fd。
        state.raw_fd = _open_lock_file(canonical_root)
        file_info = os.fstat(state.raw_fd)
        _validate_lock_file(file_info)
        state.raw_file = _open_raw_file(state.raw_fd, "r+")
        state.raw_fd = None
        state.stream = _wrap_text_file(state.raw_file)
        state.raw_file = None
        _acquire_os_lock(state.stream, mode)
        state.lock_acquired = True
        handle = WorkspaceFenceHandle(state, state.generation, mode)
        with state.condition:
            state.shared_count = 1 if mode == "shared" else 0
            state.acquiring = False
            state.condition.notify_all()
            # 此 return 位于失败保护中；没有成功 finally 后的 selector/交付步骤。
            return handle
    except BaseException as acquisition_error:
        try:
            try:
                primary = acquisition_error
            except BaseException as capture_error:
                primary = _prefer_cleanup_exception(acquisition_error, capture_error, _NOTE_CLEANUP_FAILED)
        finally:
            if owns_acquisition or reserved_handle is not None:
                try:
                    try:
                        _cleanup_failed_acquisition(state, handle, generation)
                    finally:
                        # 只读取本句柄的确认；原 generation 与共享状态由 helper 在 Condition 内原子校验。
                        if handle is None or not handle._released:
                            _cleanup_failed_acquisition(state, handle, generation)
                except BaseException as cleanup_error:
                    try:
                        primary = _prefer_cleanup_exception(
                            acquisition_error if primary is None else primary, cleanup_error, _NOTE_CLEANUP_FAILED
                        )
                    except BaseException as diagnostic_error:
                        primary = _prefer_cleanup_exception(
                            _prefer_cleanup_exception(
                                acquisition_error if primary is None else primary, cleanup_error, _NOTE_CLEANUP_FAILED
                            ),
                            diagnostic_error,
                            _NOTE_CLEANUP_FAILED,
                        )
        assert primary is not None
        # 分类和 note 处理在真实资源清理完成后，不承担资源交接职责。
        if mode == "exclusive" and isinstance(primary, OSError) and is_lock_contention_error(primary):
            raise WorkspaceFenceError("workspace_schema_fence_busy") from primary
        if isinstance(primary, OSError) and primary.errno in {
            errno.EACCES,
            errno.EISDIR,
            errno.ELOOP,
            errno.ENOTDIR,
            errno.EPERM,
        }:
            raise WorkspaceFenceError("workspace_schema_fence_unsafe_lock") from primary
        raise primary


def _ensure_process_owner(owner_pid: int) -> None:
    """在触碰继承锁与描述符之前拒绝 fork 子进程。

    Args:
        owner_pid: 模块或资源创建进程的 PID。

    Returns:
        当前进程是 owner 时返回无。

    Raises:
        WorkspaceFenceError: 当前进程继承了其他进程的 owner 时抛出。
    """

    if os.getpid() != _PROCESS_PID or os.getpid() != owner_pid:
        raise WorkspaceFenceError("workspace_schema_fence_forked")


def _cleanup_failed_acquisition(state: _WorkspaceState, handle: WorkspaceFenceHandle | None, generation: int) -> None:
    """清理未交付的实际 owner，由 caller 显式合并本次异常。

    Args:
        state: 本次未成功交付的工作区 owner。
        handle: 已构造但未交付的句柄；构造失败时为无。
        generation: 本次获取所注册的原 owner 代号。

    Returns:
        无；成功撤销 grant 或结束实际 owner。

    Raises:
        BaseException: 清理失败时由 caller 按显式原异常选择优先级。
    """

    with state.condition:
        if state.generation != generation or state.cleanup_phase != "pending":
            return
        if handle is not None and handle._released:
            return
        if state.mode == "shared" and state.shared_count > 1 and handle is not None:
            # 返回中断后若已有其他线程取得合法引用，只撤销本次未交付引用。
            previous_count = state.shared_count
            try:
                handle._released = True
                state.shared_count = previous_count - 1
            except BaseException:
                handle._released = False
                state.shared_count = previous_count
                raise
            return
        state.acquiring = True
    cleanup = _cleanup_workspace_owner(state, generation)
    if cleanup is not None:
        raise cleanup


def _cleanup_workspace_owner(
    state: _WorkspaceState, generation: int, *, poison_on_success: bool = False
) -> BaseException | None:
    """依序解锁、关闭唯一资源并始终收敛 owner 与通知等待者。

    Args:
        state: 当前 acquiring 或 releasing 的强 owner 状态。
        generation: 只允许接管的原 owner 代号。
        poison_on_success: release 接管前已中断时，即使后续清理确认仍保留 poisoned owner。

    Returns:
        按发生顺序和控制流优先级合并的清理错误；成功时为无。

    Raises:
        BaseException: 清理错误捕获点自身被中断时，在后续清理后透传。
    """

    errors: list[BaseException] = []
    claimed = False
    unlock_confirmed = False
    close_confirmed = False
    try:
        try:
            with state.condition:
                if state.generation != generation or state.cleanup_phase != "pending":
                    return None
                # 校验与 claim 在同一 Condition 内；finally 已建立，退出 mutex 后才做 OS I/O。
                claimed = True
                state.cleanup_phase = "running"
                unlock_confirmed = not state.lock_acquired
            if state.lock_acquired:
                if state.stream is None or state.mode is None:
                    raise WorkspaceFenceError("workspace_schema_fence_poisoned")
                _release_os_lock(state.stream, state.mode)
            unlock_confirmed = True
        except BaseException as error:
            try:
                errors.append(error)
            except BaseException as capture_error:
                errors.extend((error, capture_error))
    finally:
        if claimed:
            try:
                try:
                    if state.stream is not None:
                        state.stream.close()
                    elif state.raw_file is not None:
                        state.raw_file.close()
                    elif state.raw_fd is not None:
                        os.close(state.raw_fd)
                    close_confirmed = True
                except BaseException as error:
                    try:
                        errors.append(error)
                    except BaseException as capture_error:
                        errors.extend((error, capture_error))
            finally:
                with state.condition:
                    try:
                        if unlock_confirmed and close_confirmed and not poison_on_success:
                            state.stream = None
                            state.raw_file = None
                            state.raw_fd = None
                            state.mode = None
                            state.shared_count = 0
                            state.lock_acquired = False
                            state.poisoned = False
                        else:
                            state.poisoned = True
                    finally:
                        state.acquiring = False
                        state.releasing = False
                        state.cleanup_phase = "finished"
                        state.condition.notify_all()
    selected: BaseException | None = None
    try:
        # 此处整份 errors 已发生；后继 fold 中断不能越过尚未 fold 的原控制流。
        for error in errors:
            if _is_control_flow(error):
                selected = error
                break
        for error in errors:
            selected = _prefer_cleanup_exception(selected, error, _NOTE_CLEANUP_FAILED)
    except BaseException as merge_error:
        for error in errors:
            if _is_control_flow(error):
                return error
        return merge_error if _is_control_flow(merge_error) or not errors else errors[0]
    return selected


def _open_lock_file(workspace_root: Path) -> int:
    """以 no-follow 与非阻塞标志出生锁文件描述符。

    Args:
        workspace_root: canonical 工作区目录。

    Returns:
        新建或打开的锁文件描述符。

    Raises:
        OSError: 锁文件不能安全打开时抛出。
    """

    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    if sys.platform in {"darwin", "linux"}:
        flags |= os.O_CLOEXEC
    return os.open(workspace_root / _LOCK_FILENAME, flags, _LOCK_MODE)


def _wrap_text_file(raw_file: io.FileIO) -> TextIO:
    """把唯一 raw FileIO owner 包装为 UTF-8 文本锁文件流。

    Args:
        raw_file: 已通过安全 opener 和 fstat 校验的 raw 文件 owner。

    Returns:
        接管 raw file descriptor 的文本流。

    Raises:
        OSError: 文本包装初始化失败时抛出。
        ValueError: raw file 已关闭或无效时抛出。
    """

    return io.TextIOWrapper(raw_file, encoding="utf-8", newline="")


def _open_raw_file(fd: int, mode: str) -> io.FileIO:
    """把已验证 fd 转为有明确生命周期的 raw owner。

    Args:
        fd: 安全 opener 返回的文件描述符。
        mode: raw file 打开模式。

    Returns:
        接管 fd 的 raw file owner。

    Raises:
        OSError: raw file 初始化失败时抛出。
        ValueError: fd 或 mode 无效时抛出。
    """

    return io.FileIO(fd, mode)


def _validate_lock_file(file_info: os.stat_result) -> None:
    """校验锁文件是当前用户拥有的 regular 0600 文件。

    Args:
        file_info: 已打开 fd 的 fstat 结果。

    Returns:
        校验通过时返回无。

    Raises:
        WorkspaceFenceError: 文件类型、owner 或权限不符合要求时抛出。
    """

    if not stat.S_ISREG(file_info.st_mode) or file_info.st_uid != os.getuid():
        raise WorkspaceFenceError("workspace_schema_fence_unsafe_lock")
    if stat.S_IMODE(file_info.st_mode) != _LOCK_MODE:
        raise WorkspaceFenceError("workspace_schema_fence_unsafe_lock")


def _acquire_os_lock(stream: TextIO, mode: _FenceMode) -> None:
    """通过既有 typed lock 原语获取指定模式。

    Args:
        stream: 已验证的锁文件文本流。
        mode: 共享或排他模式。

    Returns:
        加锁成功时返回无。

    Raises:
        OSError: OS 锁获取失败时抛出。
    """

    if mode == "shared":
        acquire_shared_text_file_lock(stream, blocking=True, region_bytes=_LOCK_REGION_BYTES, lock_name=_LOCK_NAME)
    else:
        acquire_text_file_lock(stream, blocking=False, region_bytes=_LOCK_REGION_BYTES, lock_name=_LOCK_NAME)


def _release_os_lock(stream: TextIO, mode: _FenceMode) -> None:
    """释放已知成功获取的 POSIX 文件锁。

    Args:
        stream: 已持锁的文件流。
        mode: 原锁模式，POSIX release 统一解锁。

    Returns:
        解锁成功时返回无。

    Raises:
        OSError: OS 解锁失败时抛出。
    """

    del mode
    release_text_file_lock(stream, region_bytes=_LOCK_REGION_BYTES, lock_name=_LOCK_NAME)


def _prefer_cleanup_exception(
    primary: BaseException | None,
    cleanup: BaseException | None,
    note: str,
) -> BaseException | None:
    """按控制流优先级合并主错误和清理错误。

    Args:
        primary: 获取、释放或调用方原始异常。
        cleanup: 清理阶段异常。
        note: 附加到主异常的固定安全说明。

    Returns:
        应向外传播的异常；两者均无时返回无。

    Raises:
        无。
    """

    try:
        if cleanup is None:
            return primary
        if primary is None:
            return cleanup
        selected = cleanup if _is_control_flow(cleanup) and not _is_control_flow(primary) else primary
        _add_fixed_note(selected, note)
        return selected
    except BaseException as diagnostic_error:
        # 分类、选优与 note 都是两输入之后的纯诊断；单次中断不能覆盖已知首控制流。
        if primary is not None and _is_control_flow(primary):
            return primary
        if cleanup is not None and _is_control_flow(cleanup):
            return cleanup
        if _is_control_flow(diagnostic_error):
            return diagnostic_error
        return primary if primary is not None else cleanup if cleanup is not None else diagnostic_error


def _is_control_flow(error: BaseException) -> bool:
    """判断异常是否为必须保留身份的控制流异常。

    Args:
        error: 待判断异常。

    Returns:
        KeyboardInterrupt、SystemExit、GeneratorExit 或 asyncio.CancelledError 时返回真。

    Raises:
        无。
    """

    return isinstance(error, (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError))


def _add_fixed_note(error: BaseException, note: str) -> None:
    """添加不含外部数据的固定 cleanup note。

    Args:
        error: 接收说明的异常。
        note: 固定阶段说明。

    Returns:
        无。

    Raises:
        无。
    """

    error.add_note(note)
