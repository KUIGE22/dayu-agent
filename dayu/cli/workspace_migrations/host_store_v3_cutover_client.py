"""核对 Host V3 切换子端继承的原描述符并交换固定首帧。"""

import errno
import os
import select
import socket
import stat
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from struct import Struct
from time import monotonic_ns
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
_CHILD_WINDOW_NS = 30_000_000_000
_CHILD_LEAF_MAX_BYTES = 128 * 1024
_POLL_SLICE_MS = 25
_NS_PER_MS = 1_000_000
_NATIVE_INT = Struct("=i")
_LINUX_MSG_CMSG_CLOEXEC = 0x40000000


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


def _child_remaining_ns(deadline: int) -> int:
    """计算同一子端生命周期的尚余时间。

    Args:
        deadline: 子端入口建立的绝对 monotonic 截止值。
    Returns:
        本次尚余的正纳秒数。
    Raises:
        _CutoverInheritedFdError: 当前时间达到截止或范围不可能。
    """
    remaining = deadline - monotonic_ns()
    if not 0 < remaining <= _CHILD_WINDOW_NS:
        raise _CutoverInheritedFdError()
    return remaining


def _child_poll(endpoint: socket.socket, event: int, deadline: int) -> int:
    """有界等待原描述符的单一读或写就绪事件。

    Args:
        endpoint: 子端已验证的唯一继承 socket。
        event: 本步指定的读或写事件。
        deadline: 本次入口原绝对截止。
    Returns:
        该 socket 的实际就绪掩码，保留正常 HUP。
    Raises:
        _CutoverInheritedFdError: 截止、未知掩码或非预期描述符。
        OSError: 原生 poll 失败。
    """
    fd = endpoint.fileno()
    poller = select.poll()
    poller.register(fd, event)
    while True:
        remaining = _child_remaining_ns(deadline)
        timeout = min(_POLL_SLICE_MS, (remaining + _NS_PER_MS - 1) // _NS_PER_MS)
        events = poller.poll(timeout)
        _child_remaining_ns(deadline)
        if not events:
            continue
        (observed_fd, masks), = events
        if observed_fd != fd or not masks or masks & ~(event | select.POLLHUP):
            raise _CutoverInheritedFdError()
        return masks


def _close_received_child_rights(ancillary: list[tuple[int, int, bytes]]) -> None:
    """只清本次内核实交给子进程的全部描述符。

    Args:
        ancillary: 本次真实 recvmsg 的原控制项。
    Returns:
        无。完成对全部完整整数槽的归责关闭。
    Raises:
        _CutoverInheritedFdError: 至少一个受交描述符的关闭无法证明。
    """
    seen: set[int] = set()
    failed = False
    for level, kind, native in ancillary:
        if (level, kind) != (socket.SOL_SOCKET, socket.SCM_RIGHTS):
            continue
        complete = len(native) - (len(native) % _NATIVE_INT.size)
        for (fd,) in _NATIVE_INT.iter_unpack(native[:complete]):
            if fd in seen:
                continue
            seen.add(fd)
            if fd < 0:
                failed = True
                continue
            try:
                os.close(fd)
            except OSError:
                failed = True
    if failed:
        raise _CutoverInheritedFdError()


def _receive_child_packet(endpoint: socket.socket, cap: int, deadline: int) -> bytes:
    """消费原子端 socket 上的一条有界消息并清理非预期控制项。

    Args:
        endpoint: 唯一继承的原 SEQPACKET。
        cap: 本步骤的消息上界。
        deadline: 本次入口原绝对截止。
    Returns:
        单条完整消息的原始字节，另由调用方判断 HUP。
    Raises:
        _CutoverInheritedFdError: 截断、控制项、地址或时间非法。
        OSError: 原生接收失败。
    """
    _child_remaining_ns(deadline)
    # Darwin 的 Python 不声明该 Linux 专属原生标记。
    cloexec_flag = getattr(socket, "MSG_CMSG_CLOEXEC", None)
    if not isinstance(cloexec_flag, int) or cloexec_flag != _LINUX_MSG_CMSG_CLOEXEC:
        raise _CutoverInheritedFdError()
    payload, ancillary, flags, address = endpoint.recvmsg(
        cap, socket.CMSG_SPACE(_NATIVE_INT.size), socket.MSG_DONTWAIT | cloexec_flag,
    )
    _close_received_child_rights(ancillary)
    _child_remaining_ns(deadline)
    if ancillary or flags not in (0, cloexec_flag) or address not in (None, "", b""):
        raise _CutoverInheritedFdError()
    return payload


def _child_leaf_stamp(info: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    """提取本次真实原文件字节读取必须保持不变的文件身份。

    Args:
        info: 路径或持有 FD 的原 stat。
    Returns:
        设备、inode、类型与精确内容代际。
    Raises:
        无。
    """
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _child_leaf_sha256(deadline: int) -> bytes:
    """从实际脚本路径的单一受持文件证实原 #7 裸 SHA。

    Args:
        deadline: 本次入口原绝对截止。
    Returns:
        同 inode 的完整原文件裸 SHA-256。
    Raises:
        _CutoverInheritedFdError: 路径、文件代、固定上界、EOF 或时间不合。
        OSError: 路径或原生文件读取失败。
    """
    _child_remaining_ns(deadline)
    path = __file__
    if not os.path.isabs(path) or os.path.realpath(path, strict=True) != path:
        raise _CutoverInheritedFdError()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        identity = os.fstat(fd)
        if (
            not stat.S_ISREG(identity.st_mode) or identity.st_nlink != 1
            or not 1 <= identity.st_size <= _CHILD_LEAF_MAX_BYTES or os.get_inheritable(fd)
        ):
            raise _CutoverInheritedFdError()
        digest = sha256()
        remaining = identity.st_size
        while remaining:
            _child_remaining_ns(deadline)
            chunk = os.read(fd, remaining)
            if not chunk:
                raise _CutoverInheritedFdError()
            digest.update(chunk)
            remaining -= len(chunk)
        stamp = _child_leaf_stamp(identity)
        if (
            os.read(fd, 1)
            or _child_leaf_stamp(os.fstat(fd)) != stamp
            or _child_leaf_stamp(os.stat(path, follow_symlinks=False)) != stamp
        ):
            raise _CutoverInheritedFdError()
        _child_remaining_ns(deadline)
        return digest.digest()
    finally:
        os.close(fd)


def _run_cutover_first_frame_child_v1(argv: Sequence[str]) -> None:
    """验证继承后，在同一个原 socket 接受挑战、发首帧并等待父关闭。

    Args:
        argv: 唯一的继承 bootstrap 描述符参数。
    Returns:
        无。已观察到该父端实际关闭且无跟随数据。
    Raises:
        _CutoverInheritedFdError: 当前 Linux 私有子入口的任一条件失效。
    """
    deadline = monotonic_ns() + _CHILD_WINDOW_NS
    with _read_inherited_bootstrap_fd_v1(argv) as (endpoint, proof):
        if sys.platform != "linux":
            raise _CutoverInheritedFdError()
        try:
            # 先确认原继承与 CLOEXEC，再加载无业务副作用的纯帧合同。
            from dayu.contracts.host_store_v3_cutover_first_frame import (
                HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1,
                HostStoreCutoverFirstFrameV1,
                decode_host_store_cutover_challenge_v1,
                encode_host_store_cutover_first_frame_v1,
            )

            digest = _child_leaf_sha256(deadline)
            if _child_poll(endpoint, select.POLLIN, deadline) != select.POLLIN:
                raise _CutoverInheritedFdError()
            challenge = decode_host_store_cutover_challenge_v1(
                _receive_child_packet(endpoint, HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1, deadline)
            )
            frame = encode_host_store_cutover_first_frame_v1(HostStoreCutoverFirstFrameV1(
                cutover_execution_id=challenge.cutover_execution_id,
                nonce=challenge.nonce,
                pid=os.getpid(),
                client_file_sha256=digest,
                bootstrap_fd=proof.fd,
                fd_device=proof.st_dev,
                fd_inode=proof.st_ino,
                sockaddr_family=int(proof.sockaddr_family),
                socket_type=int(proof.socket_type),
                cloexec_flags=int(proof.inherited_cloexec) | (int(proof.restored_cloexec) << 1),
            ))
            if _child_poll(endpoint, select.POLLOUT, deadline) != select.POLLOUT:
                raise _CutoverInheritedFdError()
            _child_remaining_ns(deadline)
            if endpoint.send(frame, socket.MSG_DONTWAIT) != len(frame):
                raise _CutoverInheritedFdError()
            # 活对端的空 SEQPACKET 也会读到零字节，必须先有内核 HUP。
            if not _child_poll(endpoint, select.POLLIN, deadline) & select.POLLHUP:
                raise _CutoverInheritedFdError()
            if _receive_child_packet(endpoint, 1, deadline):
                raise _CutoverInheritedFdError()
        except (AttributeError, ImportError, OSError, OverflowError, ValueError):
            raise _CutoverInheritedFdError() from None


if __name__ == "__main__":
    try:
        _run_cutover_first_frame_child_v1(sys.argv[1:])
    except _CutoverInheritedFdError:
        print(_PLATFORM_INVALID, file=sys.stderr)
        raise SystemExit(2) from None
    raise SystemExit(0)
