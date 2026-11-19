"""仅以标准库核对 Host V3 切换子进程继承的私有描述符。"""

import errno
import os
import socket
import stat
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

_PLATFORM_INVALID = "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"
_BOOTSTRAP_FD_PREFIX = "--inherited-bootstrap-fd="
_FIRST_PRIVATE_FD = 3
_FD_MAX = (1 << 31) - 1
_FD_MAX_DIGITS = 10
_MAX_LIVE_FDS = 4
_FD_INVENTORY_CAPACITY = _MAX_LIVE_FDS + 1
_LINUX_FD_DIRECTORY = "/proc/self/fd"
_DARWIN_LIBPROC = "/usr/lib/libproc.dylib"
_DARWIN_PROC_PIDLISTFDS = 1
_DARWIN_FDINFO_BYTES = 8


class _CutoverInheritedFdError(RuntimeError):
    """表示未能核实唯一私有继承描述符。"""

    def __init__(self) -> None:
        """提供不含系统细节的固定错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_PLATFORM_INVALID)


@dataclass(frozen=True, slots=True)
class HostStoreV3CutoverInheritedFdReadbackV1:
    """保存原描述符的本地内核读回值。"""

    fd: int
    st_dev: int
    st_ino: int
    sockaddr_family: int
    socket_type: int
    inherited_cloexec: Literal[False] = False
    restored_cloexec: Literal[True] = True


def _parse_fd_number(text: str) -> int:
    """解析有界规范的 nonnegative POSIX 描述符编号。

    Args:
        text: 入口或已冻结目录格式中的十进制名称。
    Returns:
        可传给 POSIX 的描述符值。
    Raises:
        _CutoverInheritedFdError: 字节、拼写或范围失配。
    """
    if not (
        type(text) is str and 1 <= len(text) <= _FD_MAX_DIGITS and text.isascii()
        and text.isdecimal() and (len(text) == 1 or text[0] != "0")
    ):
        raise _CutoverInheritedFdError()
    fd = int(text)
    if fd > _FD_MAX:
        raise _CutoverInheritedFdError()
    return fd


def _parse_bootstrap_argv(argv: Sequence[str]) -> int:
    """从子进程唯一业务选项读原描述符编号。

    Args:
        argv: 去掉解释器或脚本名后的原生参数。
    Returns:
        指定且不占用标准流的描述符编号。
    Raises:
        _CutoverInheritedFdError: 参数不唯一或描述符编号无效。
    """
    if (
        len(argv) != 1 or type(argv[0]) is not str or len(argv[0]) > len(_BOOTSTRAP_FD_PREFIX) + _FD_MAX_DIGITS
        or not argv[0].startswith(_BOOTSTRAP_FD_PREFIX)
    ):
        raise _CutoverInheritedFdError()
    fd = _parse_fd_number(argv[0][len(_BOOTSTRAP_FD_PREFIX):])
    if fd < _FIRST_PRIVATE_FD:
        raise _CutoverInheritedFdError()
    return fd


def _linux_live_fds() -> set[int]:
    """枚举本进程活 FD，确认唯一消失的条目是本次目录扫描句柄。

    Args:
        无。仅适用于没有其它线程或 FD 所有者的子进程入口段。
    Returns:
        已实际读回 F_GETFD 的活动描述符。
    Raises:
        _CutoverInheritedFdError: 目录、快照、存活数量或 syscall 不成立。
        OSError: 原生错误由调用方固定分类。
    """
    import fcntl

    discovered: set[int] = set()
    with os.scandir(_LINUX_FD_DIRECTORY) as entries:
        for entry in entries:
            if len(discovered) == _FD_INVENTORY_CAPACITY:
                raise _CutoverInheritedFdError()
            fd = _parse_fd_number(entry.name)
            if fd in discovered:
                raise _CutoverInheritedFdError()
            discovered.add(fd)
    live: set[int] = set()
    vanished = 0
    for fd in discovered:
        try:
            fcntl.fcntl(fd, fcntl.F_GETFD)
        except OSError as error:
            if error.errno != errno.EBADF:
                raise
            vanished += 1
        else:
            live.add(fd)
    if vanished != 1:
        raise _CutoverInheritedFdError()
    return live


def _darwin_live_fds() -> set[int]:
    """从 Darwin libproc 的定长缓冲读取本进程完整描述符集合。

    Args:
        无。
    Returns:
        未饱和且无重复的 FD 集合。
    Raises:
        _CutoverInheritedFdError: ABI、长度或成员不成立。
        OSError: 加载系统 libproc 失败。
    """
    import ctypes

    class _DarwinProcFdInfo(ctypes.Structure):
        """对应 libproc 的两个原生定长字段。"""

        _fields_ = [("fd", ctypes.c_int32), ("fdtype", ctypes.c_uint32)]

    if ctypes.sizeof(_DarwinProcFdInfo) != _DARWIN_FDINFO_BYTES:
        raise _CutoverInheritedFdError()
    entries = (_DarwinProcFdInfo * _FD_INVENTORY_CAPACITY)()
    library = ctypes.CDLL(_DARWIN_LIBPROC, use_errno=True)
    list_fds = library.proc_pidinfo
    list_fds.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    list_fds.restype = ctypes.c_int
    capacity = ctypes.sizeof(entries)
    reported = list_fds(os.getpid(), _DARWIN_PROC_PIDLISTFDS, 0, entries, capacity)
    if not 0 < reported < capacity or reported % _DARWIN_FDINFO_BYTES:
        raise _CutoverInheritedFdError()
    count = reported // _DARWIN_FDINFO_BYTES
    live = {item.fd for item in entries[:count]}
    if len(live) != count or any(fd < 0 for fd in live):
        raise _CutoverInheritedFdError()
    return live


def _verify_selected_socket(endpoint: socket.socket, fd: int) -> os.stat_result:
    """验证非路径端点的原生 family/type 和原描述符身份。

    Args:
        endpoint: 刚采用命令行指定 FD 的 owning socket。
        fd: 本次唯一归属的原描述符。
    Returns:
        该 FD 的内核 stat readback。
    Raises:
        _CutoverInheritedFdError: 原生 socket 事实不匹配。
        OSError: 系统查询失败，由 caller 固定分类。
    """
    name = endpoint.getsockname()
    identity = os.fstat(fd)
    if (
        not ((type(name) is str and name == "") or (type(name) is bytes and name == b""))
        or endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_SEQPACKET
        or not stat.S_ISSOCK(identity.st_mode)
    ):
        raise _CutoverInheritedFdError()
    return identity


def _close_selected_fd(fd: int, endpoint: socket.socket | None) -> None:
    """由当前唯一 owner 关闭所选描述符，不再次尝试同一号码。

    Args:
        fd: 已被证明打开且收归本次上下文的描述符。
        endpoint: 若已成功采用原描述符，则是唯一 owning socket。
    Returns:
        无。
    Raises:
        _CutoverInheritedFdError: 原生关闭结果不成立。
    """
    try:
        if endpoint is None:
            os.close(fd)
        else:
            endpoint.close()
    except OSError:
        raise _CutoverInheritedFdError() from None


@contextmanager
def _read_inherited_bootstrap_fd_v1(
    argv: Sequence[str],
) -> Iterator[tuple[socket.socket, HostStoreV3CutoverInheritedFdReadbackV1]]:
    """在直系子进程入口核验并恢复唯一继承描述符的 CLOEXEC。

    Args:
        argv: 唯一的 inherited-bootstrap-fd 业务参数。
    Yields:
        当前上下文持有的原端点及本地只读回执。
    Raises:
        _CutoverInheritedFdError: 平台、原生核查或归责清理失败。
    """
    platform_name = sys.platform
    if platform_name not in ("linux", "darwin"):
        raise _CutoverInheritedFdError()
    fd = _parse_bootstrap_argv(argv)
    try:
        import fcntl

        original = fcntl.fcntl(fd, fcntl.F_GETFD)
    except (AttributeError, ImportError, OSError):
        raise _CutoverInheritedFdError() from None

    # F_GETFD 已证实 selected FD 打开。此时起 raw owner 负责每条失败路径。
    endpoint: socket.socket | None = None
    try:
        try:
            if original & fcntl.FD_CLOEXEC:
                raise _CutoverInheritedFdError()
            live = _linux_live_fds() if platform_name == "linux" else _darwin_live_fds()
            if {candidate for candidate in live if candidate >= _FIRST_PRIVATE_FD} != {fd}:
                raise _CutoverInheritedFdError()
            adopted = socket.socket(fileno=fd)
            if adopted.fileno() != fd:
                adopted.detach()
                raise _CutoverInheritedFdError()
            endpoint = adopted
            identity = _verify_selected_socket(endpoint, fd)
            fcntl.fcntl(fd, fcntl.F_SETFD, original | fcntl.FD_CLOEXEC)
            if not fcntl.fcntl(fd, fcntl.F_GETFD) & fcntl.FD_CLOEXEC:
                raise _CutoverInheritedFdError()
            proof = HostStoreV3CutoverInheritedFdReadbackV1(
                fd, identity.st_dev, identity.st_ino, socket.AF_UNIX, socket.SOCK_SEQPACKET,
            )
        except (AttributeError, ImportError, OSError):
            raise _CutoverInheritedFdError() from None
        yield endpoint, proof
    finally:
        _close_selected_fd(fd, endpoint)
