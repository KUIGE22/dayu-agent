"""宿主 SQLite 规范父目录上的进程私有代际围栏。"""

from __future__ import annotations

import errno
import fcntl
import os
import stat
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenancePersistenceError,
    HostStoreMaintenanceScopeV1,
    HostStorePrivateCreationUmaskAuthorityV1,
    _PATH_CAP_WITH_NUL,
    _path_bytes,
    _query_limit,
    _read_child,
    _require_private_creation,
    _scope_from_stat,
    _stat_identity,
    _validate_leaf,
    _validate_parent,
)
from dayu.workspace_paths import build_host_store_default_path

_LOCK_NAME = ".host_store_schema_generation.lock"
_INVALID = "HOST_STORE_SCHEMA_GENERATION_FENCE_INVALID"
_BUSY = "HOST_STORE_SCHEMA_GENERATION_FENCE_BUSY"
_PRIVATE_MODE = 0o600
_PATH_FLAGS = os.O_NOFOLLOW | os.O_CLOEXEC
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | _PATH_FLAGS
_LOCK_FLAGS = os.O_RDWR | os.O_NONBLOCK | _PATH_FLAGS
_RETRY_NS = 10_000_000
_NS_PER_SECOND = 1_000_000_000
_FD_MUTEX = threading.Lock()
_OWNED_FDS: set[int] = set()


class HostStoreSchemaFenceMode(StrEnum):
    """围栏允许的共享或独占模式。"""

    SHARED = "SHARED"
    EXCLUSIVE = "EXCLUSIVE"


class HostStoreSchemaFenceError(RuntimeError):
    """围栏错误只携带固定诊断。"""


def _detach_in_child() -> None:
    """仅关闭 fork 后的当前 FD 副本并重置子进程登记。

    Args:
        无。fork 前已经锁住 FD 登记。
    Returns:
        无。
    Raises:
        无。关闭错误不触发父进程的显式解锁。
    """
    try:
        for fd in _OWNED_FDS:
            try:
                os.close(fd)
            except OSError:
                continue
        _OWNED_FDS.clear()
    finally:
        _FD_MUTEX.release()


# open 与登记必须在 fork 前屏障的同一临界区完成。
os.register_at_fork(before=_FD_MUTEX.acquire, after_in_parent=_FD_MUTEX.release, after_in_child=_detach_in_child)


def _close_owned(fd: int, owner_pid: int) -> None:
    """释放当前进程准确登记的 FD。

    Args:
        fd: 已登记的描述符。
        owner_pid: 当时取得描述符的进程。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 活跃进程关闭描述符失败。
    """
    if os.getpid() != owner_pid:
        return
    with _FD_MUTEX:
        try:
            os.close(fd)
        except OSError:
            raise HostStoreSchemaFenceError(_INVALID) from None
        finally:
            _OWNED_FDS.remove(fd)


def _open_owned(
    stack: ExitStack, name: str, flags: int, *, dir_fd: int | None = None, mode: int = 0,
) -> int:
    """打开并登记围栏独占所有的描述符。

    Args:
        stack: 当前围栏的关闭栈。
        name: 固定系统根或已校验的目录项。
        flags: 已包含 no-follow 与 close-on-exec 的打开标志。
        dir_fd: 持有的父目录描述符。
        mode: 首次排他创建所用权限。
    Returns:
        已登记的描述符。
    Raises:
        OSError: 打开失败，交由调用处分类。
        HostStoreSchemaFenceError: 描述符不具有原子 close-on-exec。
    """
    with _FD_MUTEX:
        fd = os.open(name, flags, mode, dir_fd=dir_fd)
        try:
            if not (fcntl.fcntl(fd, fcntl.F_GETFD) & fcntl.FD_CLOEXEC):
                raise HostStoreSchemaFenceError(_INVALID)
            _OWNED_FDS.add(fd)
        except BaseException:
            os.close(fd)
            raise
    try:
        stack.callback(_close_owned, fd, os.getpid())
    except BaseException:
        _close_owned(fd, os.getpid())
        raise
    return fd


@dataclass(frozen=True, slots=True)
class _Directory:
    """从同一父 FD 持有的目录元数据。"""

    parent_fd: int | None
    name: str
    fd: int
    before: os.stat_result

    def verify(self) -> None:
        """核验路径条目与已打开目录的元数据。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreSchemaFenceError: 目录绑定已经漂移。
            OSError: 无法观察目录。
        """
        expected = _stat_identity(self.before)
        if self.parent_fd is not None:
            _require_exact_name(self.parent_fd, self.name)
        entry = os.stat(self.name, dir_fd=self.parent_fd, follow_symlinks=False)
        if _stat_identity(entry) != expected or _stat_identity(os.fstat(self.fd)) != expected:
            raise HostStoreSchemaFenceError(_INVALID)


def _bind_parent(
    stack: ExitStack, workspace_root: str, scope: HostStoreMaintenanceScopeV1,
) -> tuple[_Directory, ...]:
    """按原 F0 目录权限和长度规则逐级取得规范 DB 父目录。

    Args:
        stack: 目录资源的所有者。
        workspace_root: 归一化前的绝对 workspace 路径。
        scope: 原维护范围证据。
    Returns:
        自系统根到数据库直接父目录的有序绑定。
    Raises:
        HostStoreSchemaFenceError: 输入、scope 或目录绑定无效。
        HostStoreMaintenancePersistenceError: 违反原维护路径或目录规则。
        OSError: 无法观察或持有目录。
    """
    if workspace_root != "/":
        _path_bytes(workspace_root)
        if any(
            part in ("", ".", "..") or "\\" in part or any(ord(char) < 32 or ord(char) == 127 for char in part)
            for part in workspace_root[1:].split("/")
        ):
            raise HostStoreSchemaFenceError(_INVALID)
    path = build_host_store_default_path(Path(workspace_root))
    path_size = max(len(_path_bytes(str(path))), len(_path_bytes(str(path.parent / _LOCK_NAME)))) + 1
    if (
        type(scope) is not HostStoreMaintenanceScopeV1
        or path != scope.canonical_db_path
        or path.parent != scope.canonical_parent_path
        or path.name != scope.leaf_name
        or (scope.expected_uid, scope.expected_gid) != (os.geteuid(), os.getegid())
    ):
        raise HostStoreSchemaFenceError(_INVALID)

    root_fd = _open_owned(stack, "/", _DIRECTORY_FLAGS)
    root = _Directory(None, "/", root_fd, os.fstat(root_fd))
    directories = [root]
    _validate_parent(root.before, uid=scope.expected_uid, gid=scope.expected_gid, final_parent=False)
    _verify_path_limit(root.fd, path_size)
    parent_parts = path.parent.parts[1:]
    for position, part in enumerate(parent_parts, start=1):
        previous_fd = directories[-1].fd
        _verify_name_limit(previous_fd, part)
        _require_exact_name(previous_fd, part)
        before = os.stat(part, dir_fd=previous_fd, follow_symlinks=False)
        _validate_parent(
            before, uid=scope.expected_uid, gid=scope.expected_gid, final_parent=position == len(parent_parts),
        )
        current = _Directory(previous_fd, part, _open_owned(stack, part, _DIRECTORY_FLAGS, dir_fd=previous_fd), before)
        current.verify()
        directories.append(current)
    parent = directories[-1]
    _verify_path_limit(parent.fd, path_size)
    _verify_name_limit(parent.fd, scope.leaf_name)
    _verify_name_limit(parent.fd, _LOCK_NAME)
    return tuple(directories)


def _verify_path_limit(fd: int, path_size: int) -> None:
    """检查路径字节上限。

    Args:
        fd: 当前目录。
        path_size: 含 NUL 的路径字节数。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 路径超过该文件系统的上限。
        HostStoreMaintenancePersistenceError: 系统不提供可靠限制。
    """
    if path_size > min(_PATH_CAP_WITH_NUL, _query_limit(HOST_STORE_FILESYSTEM_LIMITS_V1, fd, "PC_PATH_MAX")):
        raise HostStoreSchemaFenceError(_INVALID)


def _verify_name_limit(fd: int, name: str) -> None:
    """检查单一目录项字节上限。

    Args:
        fd: 目录项的父目录。
        name: 已通过词法检查的单一名字。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 名字超过该文件系统的上限。
        HostStoreMaintenancePersistenceError: 系统不提供可靠限制。
    """
    if len(name.encode("utf-8")) > _query_limit(HOST_STORE_FILESYSTEM_LIMITS_V1, fd, "PC_NAME_MAX"):
        raise HostStoreSchemaFenceError(_INVALID)


def _require_exact_name(parent_fd: int, name: str) -> None:
    """保证大小写不敏感的文件系统也使用实际目录项名称。

    Args:
        parent_fd: 持有的实际父目录。
        name: 检查的规范目录项拼写。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 规范拼写没有在父目录出现。
        OSError: 无法读取父目录条目。
    """
    if name not in os.listdir(parent_fd):
        raise HostStoreSchemaFenceError(_INVALID)


def _verify_dirs(directories: tuple[_Directory, ...], scope: HostStoreMaintenanceScopeV1) -> None:
    """核验当前进程身份及整个目录链。

    Args:
        directories: 已经打开的原规范目录序列。
        scope: 原维护范围。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 进程或目录身份漂移。
        OSError: 无法观察目录。
    """
    if (os.geteuid(), os.getegid()) != (scope.expected_uid, scope.expected_gid):
        raise HostStoreSchemaFenceError(_INVALID)
    for directory in directories:
        directory.verify()


def _verify_scope(directories: tuple[_Directory, ...], scope: HostStoreMaintenanceScopeV1) -> None:
    """在入口处复核原 F0 作用域的完整物理字段。

    Args:
        directories: 从根到 DB 父目录的原路径绑定。
        scope: 原维护范围。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 作用域已失配。
        HostStoreMaintenancePersistenceError: 现有数据库叶元数据不合法。
        OSError: 无法重新观察源。
    """
    _verify_dirs(directories, scope)
    parent = directories[-1]
    leaf = _read_child(parent.fd, scope.leaf_name)
    if leaf is not None:
        _require_exact_name(parent.fd, scope.leaf_name)
        _validate_leaf(leaf, scope.expected_uid, scope.expected_gid)
    measured = _scope_from_stat(
        str(scope.canonical_db_path), os.fstat(parent.fd), leaf, scope.expected_uid, scope.expected_gid,
    )
    if measured != scope:
        raise HostStoreSchemaFenceError(_INVALID)
    _verify_dirs(directories, scope)


def _verify_lock_metadata(info: os.stat_result, scope: HostStoreMaintenanceScopeV1) -> None:
    """检查围栏永久锁文件的固定身份形态。

    Args:
        info: 刚从路径或 FD 读取的 stat。
        scope: 绑定 UID/GID 和父设备的维护范围。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 锁不为当前 owner 持有的单链接空文件。
    """
    if (
        not stat.S_ISREG(info.st_mode)
        or (info.st_uid, info.st_gid) != (scope.expected_uid, scope.expected_gid)
        or stat.S_IMODE(info.st_mode) != _PRIVATE_MODE
        or info.st_nlink != 1
        or info.st_size != 0
        or info.st_dev != scope.parent_st_dev
    ):
        raise HostStoreSchemaFenceError(_INVALID)


@dataclass(frozen=True, slots=True)
class _Lock:
    """永久锁的原始目录项身份及唯一 FD。"""

    fd: int
    before: os.stat_result

    def verify(self, parent_fd: int, scope: HostStoreMaintenanceScopeV1) -> None:
        """复核当前锁项、FD 与之前绑定的是同一 inode。

        Args:
            parent_fd: 已绑规范数据库父目录。
            scope: 原维护范围。
        Returns:
            无。
        Raises:
            HostStoreSchemaFenceError: 锁对象、能力或路径漂移。
            OSError: 无法观察或读回 FD。
        """
        _require_exact_name(parent_fd, _LOCK_NAME)
        entry = os.stat(_LOCK_NAME, dir_fd=parent_fd, follow_symlinks=False)
        current = os.fstat(self.fd)
        _verify_lock_metadata(entry, scope)
        _verify_lock_metadata(current, scope)
        identity = _stat_identity(self.before)
        if (
            _stat_identity(entry) != identity
            or _stat_identity(current) != identity
            or not (fcntl.fcntl(self.fd, fcntl.F_GETFD) & fcntl.FD_CLOEXEC)
        ):
            raise HostStoreSchemaFenceError(_INVALID)


def _remaining_ns(deadline_ns: int) -> int:
    """取得未超过围栏截止点的剩余单调时间。

    Args:
        deadline_ns: broker 已采样的绝对 deadline。
    Returns:
        正的剩余间隔。
    Raises:
        HostStoreSchemaFenceError: deadline 无效或超期。
    """
    if type(deadline_ns) is not int or deadline_ns <= 0:
        raise HostStoreSchemaFenceError(_INVALID)
    remaining = deadline_ns - time.monotonic_ns()
    if remaining <= 0:
        raise HostStoreSchemaFenceError(_BUSY)
    return remaining


def _wait_retry(deadline_ns: int) -> None:
    """在截止点前以固定粒度等候。

    Args:
        deadline_ns: 当前请求的绝对截止点。
    Returns:
        无。
    Raises:
        HostStoreSchemaFenceError: 已达截止点。
    """
    time.sleep(min(_RETRY_NS, _remaining_ns(deadline_ns)) / _NS_PER_SECOND)


def _open_lock(
    stack: ExitStack, directories: tuple[_Directory, ...], scope: HostStoreMaintenanceScopeV1,
    *, authority: HostStorePrivateCreationUmaskAuthorityV1 | None, deadline_ns: int,
) -> _Lock:
    """打开永久锁，只有独占 bootstrap 可按原父 FD 排他创建。

    Args:
        stack: 锁与目录 FD 的关闭栈。
        directories: 原规范目录链。
        scope: 已验证的维护范围。
        authority: 私有独占初始化入口下由原启动工厂取得的唯一凭据。
        deadline_ns: 创建与竞争使用的同一截止点。
    Returns:
        尚未加锁的已核验绑定。
    Raises:
        HostStoreSchemaFenceError: 锁缺失、绑定损坏或截止时间超期。
        OSError: 原生打开或 stat 失败。
    """
    parent_fd = directories[-1].fd
    while True:
        _remaining_ns(deadline_ns)
        _verify_dirs(directories, scope)
        before = _read_child(parent_fd, _LOCK_NAME)
        if before is not None:
            break
        if authority is None:
            raise HostStoreSchemaFenceError(_INVALID)
        _verify_scope(directories, scope)
        _require_private_creation(authority)
        _remaining_ns(deadline_ns)
        try:
            fd = _open_owned(
                stack, _LOCK_NAME, _LOCK_FLAGS | os.O_CREAT | os.O_EXCL, dir_fd=parent_fd, mode=_PRIVATE_MODE,
            )
        except FileExistsError:
            before = os.stat(_LOCK_NAME, dir_fd=parent_fd, follow_symlinks=False)
            break
        except FileNotFoundError:
            if sys.platform != "darwin":
                raise
            _wait_retry(deadline_ns)
        else:
            lock = _Lock(fd, os.fstat(fd))
            lock.verify(parent_fd, scope)
            return lock
    _require_exact_name(parent_fd, _LOCK_NAME)
    _verify_lock_metadata(before, scope)
    lock = _Lock(_open_owned(stack, _LOCK_NAME, _LOCK_FLAGS, dir_fd=parent_fd), before)
    lock.verify(parent_fd, scope)
    return lock


def _wait_lock(
    lock: _Lock, directories: tuple[_Directory, ...], scope: HostStoreMaintenanceScopeV1,
    mode: HostStoreSchemaFenceMode, deadline_ns: int,
) -> None:
    """在固定 inode 上进行有界的原生共享或独占竞争。

    Args:
        lock: 仍属于同一目录项的锁。
        directories: 待复核的原目录链。
        scope: 原维护范围。
        mode: 共享或独占。
        deadline_ns: 当前请求的绝对截止点。
    Returns:
        无。成功后锁由调用者持有。
    Raises:
        HostStoreSchemaFenceError: 元数据漂移或竞争超时。
        OSError: flock 无法完成。
    """
    flags = fcntl.LOCK_SH if mode is HostStoreSchemaFenceMode.SHARED else fcntl.LOCK_EX
    while True:
        _verify_dirs(directories, scope)
        lock.verify(directories[-1].fd, scope)
        _remaining_ns(deadline_ns)
        try:
            fcntl.flock(lock.fd, flags | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EINTR, errno.EAGAIN, errno.EWOULDBLOCK):
                raise
            _wait_retry(deadline_ns)
        else:
            return


@dataclass(slots=True)
class _Lifetime:
    """同一上下文的原进程、执行线程和唯一持有期。"""

    owner_pid: int
    owner_thread: threading.Thread
    active: bool = True


@dataclass(frozen=True, slots=True)
class HostStoreSchemaGenerationFence:
    """只由进程自己的上下文获取的围栏句柄。"""

    _lifetime: _Lifetime
    _directories: tuple[_Directory, ...]
    _scope: HostStoreMaintenanceScopeV1
    _lock: _Lock

    def recheck(self) -> None:
        """在事务、读回或目录同步边界复核仍持有的围栏。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreSchemaFenceError: 持有期、当前进程或目录项已经失效。
        """
        if (
            not self._lifetime.active
            or os.getpid() != self._lifetime.owner_pid
            or threading.current_thread() is not self._lifetime.owner_thread
        ):
            raise HostStoreSchemaFenceError(_INVALID)
        try:
            _verify_dirs(self._directories, self._scope)
            self._lock.verify(self._directories[-1].fd, self._scope)
            # 锁检查使用旧父 FD，仍须沿原目录项逐层向根确认可达。
            for directory in reversed(self._directories):
                directory.verify()
        except OSError:
            raise HostStoreSchemaFenceError(_INVALID) from None


@contextmanager
def _hold_fence(
    workspace_root: str, *, scope: HostStoreMaintenanceScopeV1, mode: HostStoreSchemaFenceMode,
    deadline_monotonic_ns: int, authority: HostStorePrivateCreationUmaskAuthorityV1 | None,
) -> Iterator[HostStoreSchemaGenerationFence]:
    """在唯一受控目录内持有围栏直到退出上下文。

    Args:
        workspace_root: broker 用的规范绝对 workspace 路径。
        scope: 原维护范围证据。
        mode: 共享或独占。
        deadline_monotonic_ns: 当前进程时钟域中的获取截止点。
        authority: 原启动凭据，仅私有独占首次创建入口传入。
    Yields:
        仅限当前进程和当前上下文使用的可复核句柄。
    Raises:
        HostStoreSchemaFenceError: 路径、范围、竞争或 FD 生命周期出错。
    """
    if type(mode) is not HostStoreSchemaFenceMode or (authority is not None and mode is not HostStoreSchemaFenceMode.EXCLUSIVE):
        raise HostStoreSchemaFenceError(_INVALID)

    _remaining_ns(deadline_monotonic_ns)
    lifetime = _Lifetime(os.getpid(), threading.current_thread())
    with ExitStack() as stack:
        try:
            directories = _bind_parent(stack, workspace_root, scope)
            _verify_scope(directories, scope)
            lock = _open_lock(stack, directories, scope, authority=authority, deadline_ns=deadline_monotonic_ns)
            _wait_lock(lock, directories, scope, mode, deadline_monotonic_ns)
        except (HostStoreMaintenancePersistenceError, OSError):
            raise HostStoreSchemaFenceError(_INVALID) from None

        held = HostStoreSchemaGenerationFence(lifetime, directories, scope, lock)
        try:
            try:
                _remaining_ns(deadline_monotonic_ns)
                _verify_scope(directories, scope)
                held.recheck()
                if authority is not None:
                    os.fsync(lock.fd)
                    os.fsync(directories[-1].fd)
                    held.recheck()
                _remaining_ns(deadline_monotonic_ns)
            except (HostStoreMaintenancePersistenceError, OSError):
                raise HostStoreSchemaFenceError(_INVALID) from None
            try:
                yield held
            finally:
                if os.getpid() == lifetime.owner_pid:
                    held.recheck()
        finally:
            lifetime.active = False
            if os.getpid() == lifetime.owner_pid:
                try:
                    fcntl.flock(lock.fd, fcntl.LOCK_UN)
                except OSError:
                    raise HostStoreSchemaFenceError(_INVALID) from None


@contextmanager
def acquire_host_store_schema_generation_fence(
    workspace_root: str, *, scope: HostStoreMaintenanceScopeV1, mode: HostStoreSchemaFenceMode,
    deadline_monotonic_ns: int,
) -> Iterator[HostStoreSchemaGenerationFence]:
    """在规范路径上获取已经发布的宿主围栏。

    Args:
        workspace_root: 归一化前的规范绝对 workspace 路径。
        scope: 原维护范围。
        mode: 当前操作在 broker 目录中固定的围栏模式。
        deadline_monotonic_ns: broker 采样的获取截止点。
    Yields:
        当前进程独有的生命周期句柄。
    Raises:
        HostStoreSchemaFenceError: 锁缺失、失效或未能在截止前取得。
    """
    with _hold_fence(
        workspace_root, scope=scope, mode=mode, deadline_monotonic_ns=deadline_monotonic_ns, authority=None,
    ) as held:
        yield held


@contextmanager
def _bootstrap_host_store_schema_generation_fence(
    workspace_root: str, *, scope: HostStoreMaintenanceScopeV1, deadline_monotonic_ns: int,
    private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
) -> Iterator[HostStoreSchemaGenerationFence]:
    """供唯一 broker 私下初始化并持有独占围栏。

    Args:
        workspace_root: 归一化前的规范绝对 workspace 路径。
        scope: 当前已证实的维护范围。
        deadline_monotonic_ns: broker 采样的获取截止点。
        private_creation_umask_authority: 原模块工厂给同一进程发放的启动凭据。
    Yields:
        同一进程持有的独占围栏。
    Raises:
        HostStoreSchemaFenceError: 目录、创建、同步或获取失败。
    """
    try:
        _require_private_creation(private_creation_umask_authority)
    except HostStoreMaintenancePersistenceError:
        raise HostStoreSchemaFenceError(_INVALID) from None
    with _hold_fence(
        workspace_root, scope=scope, mode=HostStoreSchemaFenceMode.EXCLUSIVE,
        deadline_monotonic_ns=deadline_monotonic_ns, authority=private_creation_umask_authority,
    ) as held:
        yield held
