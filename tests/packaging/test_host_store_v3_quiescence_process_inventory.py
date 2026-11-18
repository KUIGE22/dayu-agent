"""核对受控 Linux 进程的任务目录、逐线程凭据和文件描述符元数据。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import errno
from functools import lru_cache
import json
import os
from pathlib import Path
import select
import selectors
import stat as stat_module
from struct import Struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, get_native_id
from time import monotonic, sleep
from typing import IO, Literal
import unittest
from unittest.mock import Mock, patch


_Code = Literal[
    "ABI_UNSUPPORTED", "PROCFS_UNVERIFIED", "PROCFS_DRIFT", "RESOURCE_LIMIT",
    "TASK_ROSTER_UNPROVEN", "TASK_ROSTER_DRIFT", "CREDENTIALS_UNPROVEN",
    "TASK_CREDENTIALS_DIVERGENT", "TASK_FD_TABLE_DIVERGENT", "FD_FORMAT_INVALID",
    "FD_UNREADABLE", "FD_GONE", "FD_DRIFT", "RESOURCE_CLOSE_FAILED",
]
_Mode = Literal["shared", "different-object", "filesystem-credentials", "leader-exit", "self"]
_Identity = tuple[int, ...]
_Ids = tuple[int, int, int, int]

_DIRENT = Struct("<QqHB")
_FS_TYPE = Struct("<q")
_ALIGNMENT = 8
_MIN_DIRENT = 24
_DT_UNKNOWN, _DT_DIR, _DT_LNK = 0, 4, 10
_DOT_SLOTS = {b".": -1, b"..": -2}
_PROC_SUPER_MAGIC = 0x9FA0
_MAX_I31 = (1 << 31) - 1
_MAX_U32 = (1 << 32) - 1
_MAX_U64 = (1 << 64) - 1
_BATCH_BYTES = 4096
_STATFS_BYTES = 256
_METADATA_LIMIT = 65536
_TASK_LIMIT = 4096
_FD_LIMIT = 65535
_STAT_LIMIT = 131070
_START_INDEX = 19
_STATES = frozenset(bytes((state,)) for state in b"RSDTtXZPI")
_DEAD = {b"X", b"Z"}
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
_DIRECTORY_FLAGS = _FILE_FLAGS | os.O_DIRECTORY
_VANISHED = {errno.ENOENT, errno.ESRCH}
_READ_FIELDS = frozenset({b"Pid", b"Tgid", b"PPid", b"State", b"Uid", b"Gid"})
_KERNEL = "6.8.0-117-generic"
_ARCH = "aarch64"
_LIBC_VERSION = "glibc 2.39"
_CAP_CREDENTIALS = (1 << 6) | (1 << 7)
_CLONE_FILES = 0x00000400
_READY_BYTES = 32
_READY_SECONDS = 8.0
_REAP_SECONDS = 5.0
_CHILD_WAIT = 15.0
_CONTROLLED_FDS = 192
_STDIO = frozenset({0, 1, 2})
_SELF_DIRECTORY_FDS = 3
_SELF_MAX_BATCHES = _CONTROLLED_FDS + len(_STDIO) + _SELF_DIRECTORY_FDS + len(_DOT_SLOTS)
_SLOT = 511
_RELATED_UID = 65020
_RELATED_GID = 65021
_CONTROLLED_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
_RELEASE = b"release-worker\n"
_EXIT_LEADER = b"exit-leader\n"
_PROC = "/proc"
_ORIGINAL = "synthetic-original"
_NOISE = "synthetic-noise"


@dataclass(frozen=True, slots=True)
class _Task:
    """同一 held 任务目录中核对过的身份和凭据。"""

    tid: int
    tgid: int
    ppid: int
    start_ticks: int
    uids: _Ids
    gids: _Ids
    dead: bool


@dataclass(frozen=True, slots=True)
class _Fd:
    """数字槽和从目标对象直接取得的 stat 身份。"""

    number: int
    stat_identity: _Identity


class _TaskReadError(RuntimeError):
    """局部观察失败的固定错误类别。"""

    def __init__(self, code: _Code) -> None:
        """存储固定码 code，无返回值，不转换底层错误文本。"""
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class _Sample:
    """局部成功观测中的排序任务和逐任务文件表。"""

    tasks: tuple[_Task, ...]
    tables: tuple[tuple[_Fd, ...], ...]


def _decimal(raw: bytes, minimum: int, maximum: int, code: _Code) -> int:
    """校验 raw 的规范十进制和范围，返回整数，失配抛出 code。"""
    if (
        not raw.isdigit() or len(raw) > len(str(maximum))
        or (len(raw) > 1 and raw.startswith(b"0"))
    ):
        raise _TaskReadError(code)
    value = int(raw)
    if not minimum <= value <= maximum:
        raise _TaskReadError(code)
    return value


def _decode_dirents(packet: bytes, *, allow_zero: bool) -> tuple[int, ...]:
    """解析 packet，保留点记录用于跨批查重，畸形记录抛固定错误。"""
    names: set[bytes] = set()
    slots: list[int] = []
    offset = 0
    while offset < len(packet):
        remaining = len(packet) - offset
        if remaining < _MIN_DIRENT:
            raise _TaskReadError("FD_FORMAT_INVALID")
        _, _, length, kind = _DIRENT.unpack_from(packet, offset)
        if not _MIN_DIRENT <= length <= remaining or length % _ALIGNMENT:
            raise _TaskReadError("FD_FORMAT_INVALID")
        name, nul, _ = packet[offset + _DIRENT.size:offset + length].partition(b"\0")
        raw_length = _DIRENT.size + len(name) + 1
        aligned_length = (raw_length + _ALIGNMENT - 1) // _ALIGNMENT * _ALIGNMENT
        if not nul or length != aligned_length or name in names:
            raise _TaskReadError("FD_FORMAT_INVALID")
        offset += length
        names.add(name)
        if name in _DOT_SLOTS:
            if kind != _DT_DIR:
                raise _TaskReadError("FD_FORMAT_INVALID")
            slots.append(_DOT_SLOTS[name])
            continue
        if kind not in {_DT_UNKNOWN, _DT_LNK if allow_zero else _DT_DIR}:
            raise _TaskReadError("FD_FORMAT_INVALID")
        slots.append(_decimal(name, 0 if allow_zero else 1, _MAX_I31, "FD_FORMAT_INVALID"))
    return tuple(slots)


def _parse_dirents(packet: bytes, *, allow_zero: bool) -> tuple[int, ...]:
    """返回 packet 的实际数字槽，allow_zero 决定预期类型，畸形时拒绝。"""
    return tuple(slot for slot in _decode_dirents(packet, allow_zero=allow_zero) if slot >= 0)


@lru_cache(maxsize=1)
def _libc() -> ctypes.CDLL:
    """返回固定 Linux profile 的 libc 绑定，缺少符号时抛 ABI_UNSUPPORTED。"""
    try:
        lib = ctypes.CDLL(None, use_errno=True)
        lib.getdents64.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)
        lib.getdents64.restype = ctypes.c_ssize_t
        lib.fstatfs.argtypes = (ctypes.c_int, ctypes.c_void_p)
        lib.fstatfs.restype = ctypes.c_int
        lib.unshare.argtypes = (ctypes.c_int,)
        lib.unshare.restype = ctypes.c_int
        lib.pthread_exit.argtypes = (ctypes.c_void_p,)
        lib.pthread_exit.restype = None
        lib.pidfd_open.argtypes = (ctypes.c_int, ctypes.c_uint)
        lib.pidfd_open.restype = ctypes.c_int
        for get_ids in (lib.getresuid, lib.getresgid):
            get_ids.argtypes = (ctypes.POINTER(ctypes.c_uint),) * 3
            get_ids.restype = ctypes.c_int
        for setter in (lib.setfsuid, lib.setfsgid):
            setter.argtypes = (ctypes.c_uint,)
            setter.restype = ctypes.c_int
    except (AttributeError, OSError) as error:
        raise _TaskReadError("ABI_UNSUPPORTED") from error
    return lib


def _getdents64(held_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
    """将 held_fd 的一批记录读入 buffer，返回 libc 字节数或负错误。"""
    return int(_libc().getdents64(held_fd, buffer, len(buffer)))


def _read_numeric_directory(held_fd: int, *, limit: int, allow_zero: bool) -> tuple[int, ...]:
    """复用 held_fd 读至 EOF，返回排序数字槽，超 limit 或源失败时抛固定错误。"""
    code: _Code = "FD_UNREADABLE" if allow_zero else "TASK_ROSTER_UNPROVEN"
    try:
        if os.lseek(held_fd, 0, os.SEEK_SET) != 0:
            raise _TaskReadError(code)
    except OSError as error:
        raise _TaskReadError(code) from error

    buffer = ctypes.create_string_buffer(_BATCH_BYTES)
    seen: set[int] = set()
    # 两个点记录可各占一批，最后一次调用必须实际读到零。
    for batch in range(limit + 3):
        size = _getdents64(held_fd, buffer)
        if size == 0:
            return tuple(sorted(slot for slot in seen if slot >= 0))
        if size < 0:
            raise _TaskReadError(code)
        if size > len(buffer):
            raise _TaskReadError("FD_FORMAT_INVALID")
        if batch == limit + 2:
            raise _TaskReadError("RESOURCE_LIMIT")
        present = _decode_dirents(buffer.raw[:size], allow_zero=allow_zero)
        if not seen.isdisjoint(present):
            raise _TaskReadError("FD_FORMAT_INVALID")
        seen.update(present)
        if len(seen) - sum(slot in seen for slot in _DOT_SLOTS.values()) > limit:
            raise _TaskReadError("RESOURCE_LIMIT")
    raise AssertionError("unreachable EOF bound")


def _fields(data: bytes, keys: frozenset[bytes], code: _Code) -> dict[bytes, tuple[bytes, ...]]:
    """返回 data 中指定 keys 的单值记录，缺失或重复抛出 code。"""
    fields: dict[bytes, tuple[bytes, ...]] = {}
    for line in data.split(b"\n"):
        key, separator, values = line.partition(b":")
        if key in keys:
            if not separator or key in fields:
                raise _TaskReadError(code)
            fields[key] = tuple(values.split())
    if fields.keys() != keys:
        raise _TaskReadError(code)
    return fields


def _one_number(fields: tuple[bytes, ...], minimum: int, maximum: int, code: _Code) -> int:
    """将单个字段解析为指定范围内整数，字段缺失或额外时抛出 code。"""
    if len(fields) != 1:
        raise _TaskReadError(code)
    return _decimal(fields[0], minimum, maximum, code)


def _credentials(values: tuple[bytes, ...]) -> _Ids:
    """提取 values 的四项真实、有效、保存和文件系统 ID，失配抛固定错误。"""
    code = "CREDENTIALS_UNPROVEN"
    if len(values) != 4:
        raise _TaskReadError(code)
    real, effective, saved, filesystem = (_decimal(value, 0, _MAX_U32, code) for value in values)
    return real, effective, saved, filesystem


def _parse_task(status: bytes, stat: bytes, *, expected_tid: int, expected_tgid: int) -> _Task:
    """核对 status/stat 和期望 TID/TGID，返回同一任务身份，失配时抛固定错误。"""
    if max(len(status), len(stat)) > _METADATA_LIMIT:
        raise _TaskReadError("RESOURCE_LIMIT")
    code = "TASK_ROSTER_UNPROVEN"
    fields = _fields(status, _READ_FIELDS, code)
    tid = _one_number(fields[b"Pid"], 1, _MAX_I31, code)
    tgid = _one_number(fields[b"Tgid"], 1, _MAX_I31, code)
    ppid = _one_number(fields[b"PPid"], 0, _MAX_I31, code)
    lead, opening, _ = stat.partition(b" (")
    prefix, closing, raw_tail = stat.rpartition(b") ")
    tail = raw_tail.split()
    if (
        tid != expected_tid or tgid != expected_tgid or not opening or not closing
        or len(prefix) < len(lead) + len(opening) or len(tail) <= _START_INDEX
        or _decimal(lead, 1, _MAX_I31, code) != tid
        or _decimal(tail[1], 0, _MAX_I31, code) != ppid
        or not fields[b"State"] or fields[b"State"][0] not in _STATES or tail[0] not in _STATES
    ):
        raise _TaskReadError(code)
    return _Task(tid, tgid, ppid, _decimal(tail[_START_INDEX], 0, _MAX_U64, code),
                 _credentials(fields[b"Uid"]), _credentials(fields[b"Gid"]),
                 fields[b"State"][0] in _DEAD or tail[0] in _DEAD)


def _close_all(fds: list[int], *, primary_failure: bool) -> None:
    """逐个关闭 fds，保留已有 primary failure，否则报告关闭失败。"""
    close_failed = False
    for fd in reversed(fds):
        try:
            os.close(fd)
        except OSError:
            close_failed = True
    if close_failed and not primary_failure:
        raise _TaskReadError("RESOURCE_CLOSE_FAILED")


@contextmanager
def _holding() -> Iterator[list[int]]:
    """提供本层已拥有的 FD 列表，异常时完成清理后重抛 primary。"""
    fds: list[int] = []
    failed = False
    try:
        yield fds
    except BaseException:
        failed = True
        raise
    finally:
        _close_all(fds, primary_failure=failed)


def _read_owned(fd: int) -> bytes:
    """读取所持 fd 至 EOF，返回有界内容，超额或读取失败时抛异常。"""
    content = bytearray()
    while block := os.read(fd, min(_BATCH_BYTES, _METADATA_LIMIT + 1 - len(content))):
        content.extend(block)
        if len(content) > _METADATA_LIMIT:
            raise _TaskReadError("RESOURCE_LIMIT")
    return bytes(content)


def _read_at(parent: int | None, name: str) -> bytes:
    """无链接打开 parent 下的 name，返回元数据，源失败时传播异常。"""
    with _holding() as handles:
        fd = os.open(name, _FILE_FLAGS, dir_fd=parent)
        handles.append(fd)
        return _read_owned(fd)


def _native_preflight() -> None:
    """核对隔离客体的 ABI 和观察者凭据，失配时抛 ABI_UNSUPPORTED。"""
    host = os.uname()
    try:
        if (
            host.sysname != "Linux" or host.release != _KERNEL or host.machine != _ARCH
            or sys.byteorder != "little" or ctypes.sizeof(ctypes.c_long) != 8
            or os.confstr("CS_GNU_LIBC_VERSION") != _LIBC_VERSION
        ):
            raise _TaskReadError("ABI_UNSUPPORTED")
        lib = _libc()
        for get_ids in (lib.getresuid, lib.getresgid):
            ids = (ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint())
            if get_ids(*(ctypes.byref(value) for value in ids)) != 0 or any(value.value for value in ids):
                raise _TaskReadError("ABI_UNSUPPORTED")
        fields = _fields(_read_at(None, "/proc/self/status"), frozenset({b"CapEff"}), "ABI_UNSUPPORTED")
        (bits,) = fields[b"CapEff"]
        if int(bits, 16) & _CAP_CREDENTIALS != _CAP_CREDENTIALS:
            raise _TaskReadError("ABI_UNSUPPORTED")
    except (AttributeError, OSError, ValueError) as error:
        raise _TaskReadError("ABI_UNSUPPORTED") from error


def _proc_directory(handles: list[int], parent: int | None, name: str, code: _Code) -> int:
    """持有 procfs 下的目录 name 到 handles，返回其 FD，无法核验时拒绝。"""
    try:
        fd = os.open(name, _DIRECTORY_FLAGS, dir_fd=parent)
    except OSError as error:
        raise _TaskReadError(code) from error
    handles.append(fd)
    buffer = ctypes.create_string_buffer(_STATFS_BYTES)
    if _libc().fstatfs(fd, buffer) != 0 or _FS_TYPE.unpack_from(buffer.raw)[0] != _PROC_SUPER_MAGIC:
        raise _TaskReadError("PROCFS_UNVERIFIED")
    return fd


def _directory_identity(fd: int) -> tuple[int, int]:
    """返回已持目录 fd 的设备号和 inode，源失败时拒绝。"""
    try:
        item = os.fstat(fd)
    except OSError as error:
        raise _TaskReadError("PROCFS_DRIFT") from error
    return item.st_dev, item.st_ino


def _task_at(task: int, tid: int, pid: int) -> _Task:
    """从同一持有目录 task 返回目标 tid/pid，源失败时抛固定错误。"""
    try:
        return _parse_task(_read_at(task, "status"), _read_at(task, "stat"), expected_tid=tid, expected_tgid=pid)
    except OSError as error:
        raise _TaskReadError("TASK_ROSTER_UNPROVEN") from error


def _roster(root: int, pid: int) -> tuple[_Task, ...]:
    """完整读取受控任务目录 root 的 pid，返回排序任务，源失败时拒绝。"""
    result: list[_Task] = []
    for tid in _read_numeric_directory(root, limit=_TASK_LIMIT, allow_zero=False):
        with _holding() as handles:
            task = _proc_directory(handles, root, str(tid), "TASK_ROSTER_UNPROVEN")
            result.append(_task_at(task, tid, pid))
    return tuple(result)


def _stat_identity(item: os.stat_result) -> _Identity:
    """投影 item 的九项原生身份字段，无额外 I/O 或异常转换。"""
    return (
        item.st_dev, item.st_ino, item.st_mode, item.st_nlink, item.st_uid,
        item.st_gid, item.st_size, item.st_mtime_ns, item.st_ctime_ns,
    )


def _slot_stat(directory: int, number: int) -> _Fd:
    """对 directory 的数字槽 number 执行 stat，保留消失与无法读取的区别。"""
    try:
        item = os.stat(str(number), dir_fd=directory, follow_symlinks=True)
    except OSError as error:
        code: _Code = "FD_GONE" if error.errno in _VANISHED else "FD_UNREADABLE"
        raise _TaskReadError(code) from error
    return _Fd(number, _stat_identity(item))


def _scan_table(root: int, expected: _Task, remaining: int) -> tuple[_Fd, ...]:
    """核 expected 身份后读取 root 下的 FD 表，超出剩余 stat 预算时拒绝。"""
    with _holding() as handles:
        task = _proc_directory(handles, root, str(expected.tid), "TASK_ROSTER_DRIFT")
        try:
            observed = _task_at(task, expected.tid, expected.tgid)
        except _TaskReadError as error:
            if error.code == "TASK_ROSTER_UNPROVEN":
                raise _TaskReadError("TASK_ROSTER_DRIFT") from error
            raise
        if observed != expected:
            raise _TaskReadError("TASK_ROSTER_DRIFT")
        directory = _proc_directory(handles, task, "fd", "FD_UNREADABLE")
        slots = _read_numeric_directory(directory, limit=_FD_LIMIT, allow_zero=True)
        if len(slots) > remaining:
            raise _TaskReadError("RESOURCE_LIMIT")
        return tuple(_slot_stat(directory, slot) for slot in slots)


def _account_matches(rows: tuple[_Task, ...], account: int) -> bool:
    """返回 rows 任一 TID 的四个 UID 是否含 account，无 I/O 或额外异常。"""
    return any(account in task.uids for task in rows)


def _check_roster(initial: tuple[_Task, ...], read: Callable[[], tuple[_Task, ...]]) -> None:
    """重读任务并核对 initial，任务源消失或身份变化时抛漂移错误。"""
    try:
        current = read()
    except _TaskReadError as error:
        if error.code in {"TASK_ROSTER_UNPROVEN", "CREDENTIALS_UNPROVEN"}:
            raise _TaskReadError("TASK_ROSTER_DRIFT") from error
        raise
    if current != initial:
        raise _TaskReadError("TASK_ROSTER_DRIFT")


def _sample(
    pid: int, read: Callable[[], tuple[_Task, ...]], scan: Callable[[_Task, int], tuple[_Fd, ...]],
) -> _Sample:
    """用 read/scan 采集 pid 的局部双轮证据，一致性或资源失配时拒绝。"""
    initial = read()
    if not any(row.tid == pid for row in initial) or any(row.dead for row in initial):
        raise _TaskReadError("TASK_ROSTER_UNPROVEN")
    if any((row.uids, row.gids) != (initial[0].uids, initial[0].gids) for row in initial):
        raise _TaskReadError("TASK_CREDENTIALS_DIVERGENT")

    passes: list[tuple[tuple[_Fd, ...], ...]] = []
    remaining = _STAT_LIMIT
    for _ in range(2):
        tables: list[tuple[_Fd, ...]] = []
        for row in initial:
            table = scan(row, remaining)
            remaining -= len(table)
            if remaining < 0:
                raise _TaskReadError("RESOURCE_LIMIT")
            tables.append(table)
        if any(table != tables[0] for table in tables):
            raise _TaskReadError("TASK_FD_TABLE_DIVERGENT")
        passes.append(tuple(tables))
        _check_roster(initial, read)
    if passes[0] != passes[1]:
        raise _TaskReadError("FD_DRIFT")
    return _Sample(initial, passes[0])


def _verify_pidfd(info_dir: int, pidfd: int, pid: int) -> None:
    """用持有的 info_dir 核对 pidfd 的受控 pid 和存活状态，失配时拒绝。"""
    code = "PROCFS_DRIFT"
    try:
        fields = _fields(_read_at(info_dir, str(pidfd)), frozenset({b"Pid"}), code)
        poller = select.poll()
        poller.register(pidfd, select.POLLIN)
        if _one_number(fields[b"Pid"], 1, _MAX_I31, code) != pid or poller.poll(0):
            raise _TaskReadError(code)
    except OSError as error:
        raise _TaskReadError(code) from error


def _observe(root: int, target: int, tasks: int, info_dir: int, pidfd: int, pid: int) -> _Sample:
    """通过同一持有来源观察已拥有的 pid，返回局部证据，身份或表漂移时拒绝。"""
    root_id = _directory_identity(root)
    target_id = _directory_identity(target)
    _verify_pidfd(info_dir, pidfd, pid)
    sample = _sample(pid, lambda: _roster(tasks, pid), lambda row, budget: _scan_table(tasks, row, budget))
    _verify_pidfd(info_dir, pidfd, pid)
    with _holding() as handles:
        current = _proc_directory(handles, root, str(pid), "PROCFS_DRIFT")
        if _directory_identity(root) != root_id or _directory_identity(current) != target_id:
            raise _TaskReadError("PROCFS_DRIFT")
    return sample


def _parse_ready(line: bytes, expected_pid: int) -> tuple[int, int]:
    """核对受控完整就绪行与 PID，返回 pid/tid，语法失配时抛固定错误。"""
    code = "TASK_ROSTER_UNPROVEN"
    if not line.endswith(b"\n") or len(line) > _READY_BYTES:
        raise _TaskReadError(code)
    parts = line[:-1].split(b" ")
    if len(parts) != 3 or parts[0] != b"READY":
        raise _TaskReadError(code)
    pid = _decimal(parts[1], 1, _MAX_I31, code)
    tid = _decimal(parts[2], 1, _MAX_I31, code)
    if pid != expected_pid:
        raise _TaskReadError(code)
    return pid, tid


def _read_ready(stdout: IO[bytes], expected_pid: int) -> tuple[int, int]:
    """在一次截止内读取 stdout 的有界握手，协议或时限失配时拒绝。"""
    code = "TASK_ROSTER_UNPROVEN"
    deadline = monotonic() + _READY_SECONDS
    message = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stdout, selectors.EVENT_READ)
        while len(message) < _READY_BYTES:
            remaining = deadline - monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise _TaskReadError(code)
            block = os.read(stdout.fileno(), _READY_BYTES - len(message))
            if not block or monotonic() > deadline:
                raise _TaskReadError(code)
            message.extend(block)
            if b"\n" in message:
                return _parse_ready(bytes(message), expected_pid)
    raise _TaskReadError(code)


def _reap_child(child: subprocess.Popen[bytes], *, primary_failure: bool) -> None:
    """关闭 child 的自有传输，必要时终止并有界回收，保留已有异常。"""
    failed = False
    for stream in (child.stdin, child.stdout, child.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                failed = True
    if child.poll() is None:
        try:
            child.kill()
        except OSError:
            failed = True
    try:
        child.wait(timeout=_REAP_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        failed = True
    if failed and not primary_failure:
        raise _TaskReadError("RESOURCE_CLOSE_FAILED")


@contextmanager
def _owned_child(mode: _Mode, workspace: Path) -> Iterator[subprocess.Popen[bytes]]:
    """启动仅用合成管道的自有子进程 mode，泄漏或回收异常时失败。"""
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--child", mode, str(workspace)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        close_fds=True, bufsize=0, cwd="/", env=_CONTROLLED_ENV,
    )
    failed = False
    try:
        yield child
    except BaseException:
        failed = True
        raise
    finally:
        _reap_child(child, primary_failure=failed)


def _profile_worker(mode: _Mode, source: int, finished: Event, ready: Event, tids: list[int]) -> None:
    """根据合成 mode 设置本线程，记录就绪 TID，失败通过线程状态报出。"""
    try:
        if mode == "different-object":
            assert _libc().unshare(_CLONE_FILES) == 0
            os.dup2(source, _SLOT, inheritable=False)
        elif mode == "filesystem-credentials":
            lib = _libc()
            assert lib.setfsgid(_RELATED_GID) == 0 and lib.setfsgid(_MAX_U32) == _RELATED_GID
            assert lib.setfsuid(_RELATED_UID) == 0 and lib.setfsuid(_MAX_U32) == _RELATED_UID
        tids.append(get_native_id())
    finally:
        ready.set()
    assert finished.wait(_CHILD_WAIT)
    if mode == "leader-exit":
        assert sys.stdin.buffer.readline() == _RELEASE
        os._exit(0)


def _fixture_child(mode: _Mode, workspace: Path) -> None:
    """在 workspace 运行受控双线程 mode，夹具异常时终止本子进程。"""
    with _holding() as handles:
        source = os.open(workspace / _ORIGINAL, _FILE_FLAGS)
        handles.append(source)
        if mode == "different-object":
            with _holding() as noise:
                noise.append(os.open(workspace / _NOISE, _FILE_FLAGS))
                os.dup2(noise[0], _SLOT, inheritable=False)
        else:
            os.dup2(source, _SLOT, inheritable=False)
        handles.append(_SLOT)
        ready, finished = Event(), Event()
        tids: list[int] = []
        thread = Thread(target=_profile_worker, args=(mode, source, finished, ready, tids), daemon=True)
        thread.start()
        assert ready.wait(_READY_SECONDS) and len(tids) == 1
        print(f"READY {os.getpid()} {tids[0]}", flush=True)
        if mode == "leader-exit":
            assert sys.stdin.buffer.readline() == _EXIT_LEADER
            finished.set()
            _libc().pthread_exit(None)
            raise AssertionError("leader pthread_exit returned")
        assert sys.stdin.buffer.readline() == _RELEASE
        finished.set()
        thread.join(_READY_SECONDS)
        assert not thread.is_alive()


def _wait_zombie(leader: int, pid: int) -> None:
    """在有界时间内确认已持 leader 的状态，等待超时则标记夹具失败。"""
    deadline = monotonic() + _READY_SECONDS
    while not _task_at(leader, pid, pid).dead:
        assert monotonic() < deadline
        sleep(0.025)


def _write_control(child: subprocess.Popen[bytes], control: bytes) -> None:
    """向自有 child 写固定 control 并刷新，传输失败时传播异常。"""
    assert child.stdin is not None
    written = child.stdin.write(control)
    assert written == len(control)
    child.stdin.flush()


def _shutdown_remaining(deadline: float) -> float:
    """返回同一收尾 deadline 的剩余秒数，达到截止时抛固定错误。"""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise _TaskReadError("RESOURCE_CLOSE_FAILED")
    return remaining


def _wait_output(child: subprocess.Popen[bytes], *, max_stdout: int = 0) -> bytes:
    """在共同截止内收取最多 max_stdout 字节并回收 child，协议失配时拒绝。"""
    assert child.stdin is not None and child.stdout is not None and child.stderr is not None
    code = "RESOURCE_CLOSE_FAILED"
    deadline = monotonic() + _REAP_SECONDS
    output = bytearray()
    try:
        stdin = child.stdin
        child.stdin = None
        stdin.close()
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ, True)
            selector.register(child.stderr, selectors.EVENT_READ, False)
            while selector.get_map():
                events = selector.select(_shutdown_remaining(deadline))
                if not events:
                    raise _TaskReadError(code)
                for key, _ in events:
                    _shutdown_remaining(deadline)
                    reading_result = key.data is True and not output.endswith(b"\n")
                    available = max_stdout - len(output) if reading_result else 0
                    # 额外读取至多一个字节，用来判定越界或在完整报文后核对 EOF。
                    block = os.read(key.fd, available + 1)
                    if len(block) > available or b"\n" in block[:-1]:
                        raise _TaskReadError(code)
                    if block:
                        output.extend(block)
                    else:
                        selector.unregister(key.fd)
        if child.wait(timeout=_shutdown_remaining(deadline)) != 0:
            raise _TaskReadError(code)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _TaskReadError(code) from error
    return bytes(output)


def _self_payload(data_batches: int) -> bytes:
    """以固定格式编码 data_batches 与两项合成计数，无 I/O。"""
    result = {"controlled_fds": _CONTROLLED_FDS, "data_batches": data_batches, "transient_listdir_fds": 1}
    return json.dumps(result, sort_keys=True).encode("ascii") + b"\n"


def _decode_self_output(payload: bytes) -> dict[str, int]:
    """解析 payload 的固定自观察报文，拒绝计数或原始字节失配。"""
    code = "RESOURCE_CLOSE_FAILED"
    try:
        result: dict[str, int] = json.loads(payload)
        batches = result["data_batches"]
    except (KeyError, TypeError, ValueError) as error:
        raise _TaskReadError(code) from error
    if type(batches) is not int or not 2 <= batches <= _SELF_MAX_BATCHES or payload != _self_payload(batches):
        raise _TaskReadError(code)
    return result


def _run_task_fixture(mode: _Mode, workspace: Path) -> str:
    """运行受控双线程 mode，核对局部结果和反例真值，返回该固定结果。"""
    original = _stat_identity((workspace / _ORIGINAL).stat())
    noise = _stat_identity((workspace / _NOISE).stat())
    expected = {
        "different-object": "TASK_FD_TABLE_DIVERGENT",
        "filesystem-credentials": "TASK_CREDENTIALS_DIVERGENT",
        "leader-exit": "TASK_ROSTER_UNPROVEN",
    }
    with _owned_child(mode, workspace) as child, _holding() as handles:
        assert child.stdout is not None
        pid, tid = _read_ready(child.stdout, child.pid)
        assert tid != pid
        pidfd = int(_libc().pidfd_open(pid, 0))
        if pidfd < 0:
            raise _TaskReadError("PROCFS_DRIFT")
        handles.append(pidfd)
        root = _proc_directory(handles, None, _PROC, "PROCFS_UNVERIFIED")
        observer = _proc_directory(handles, root, str(os.getpid()), "PROCFS_UNVERIFIED")
        info = _proc_directory(handles, observer, "fdinfo", "PROCFS_UNVERIFIED")
        leader = _proc_directory(handles, root, str(pid), "TASK_ROSTER_UNPROVEN")
        tasks = _proc_directory(handles, leader, "task", "TASK_ROSTER_UNPROVEN")
        worker = _proc_directory(handles, tasks, str(tid), "TASK_ROSTER_UNPROVEN")
        assert _task_at(leader, pid, pid).ppid == os.getpid()
        _verify_pidfd(info, pidfd, pid)

        if mode == "leader-exit":
            _write_control(child, _EXIT_LEADER)
            _wait_zombie(leader, pid)
        try:
            sample = _observe(root, leader, tasks, info, pidfd, pid)
        except _TaskReadError as error:
            assert error.code == expected.get(mode)
            outcome = error.code
        else:
            assert mode == "shared"
            assert tuple(row.tid for row in sample.tasks) == tuple(sorted((pid, tid)))
            assert all(row.ppid == os.getpid() and not row.dead for row in sample.tasks)
            assert all(_Fd(_SLOT, original) in table for table in sample.tables)
            outcome = "SAMPLE_ACCEPTED"

        if mode == "filesystem-credentials":
            head, sibling = _task_at(leader, pid, pid), _task_at(worker, tid, pid)
            assert head.uids == head.gids == (0, 0, 0, 0)
            assert sibling.uids == (0, 0, 0, _RELATED_UID)
            assert sibling.gids == (0, 0, 0, _RELATED_GID)
            assert _account_matches((head, sibling), _RELATED_UID)
            assert not _account_matches((head,), _RELATED_UID)
        elif mode in {"different-object", "leader-exit"}:
            worker_fd = _proc_directory(handles, worker, "fd", "FD_UNREADABLE")
            assert _slot_stat(worker_fd, _SLOT).stat_identity == original
            if mode == "different-object":
                head_fd = _proc_directory(handles, leader, "fd", "FD_UNREADABLE")
                assert _slot_stat(head_fd, _SLOT).stat_identity == noise

        _verify_pidfd(info, pidfd, pid)
        _write_control(child, _RELEASE)
        assert _wait_output(child) == b""
    return outcome


def _self_snapshot(inventory: int, expected: frozenset[int], batches: list[int]) -> tuple[_Fd, ...]:
    """沿已持 inventory 核对 expected 数字槽，记录批次并拒绝未知描述符。"""
    actual = _getdents64

    def trace(fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
        """记录同一个 fd 上 buffer 的原生读取大小，传播原错误。"""
        size = actual(fd, buffer)
        batches.append(size)
        return size

    with patch(f"{__name__}._getdents64", side_effect=trace):
        slots = _read_numeric_directory(inventory, limit=_FD_LIMIT, allow_zero=True)
    assert frozenset(slots) == expected
    return tuple(_slot_stat(inventory, slot) for slot in slots)


def _self_fixture(workspace: Path) -> None:
    """核对自有合成 FD 的两轮原生快照与临时副本，失败时抛断言。"""
    assert all(stat_module.S_ISFIFO(os.fstat(fd).st_mode) for fd in _STDIO)
    pid = os.getpid()
    print(f"READY {pid} {pid}", flush=True)
    assert sys.stdin.buffer.readline() == _RELEASE
    with _holding() as handles:
        root = _proc_directory(handles, None, _PROC, "PROCFS_UNVERIFIED")
        own = _proc_directory(handles, root, str(pid), "PROCFS_UNVERIFIED")
        inventory = _proc_directory(handles, own, "fd", "FD_UNREADABLE")
        for _ in range(_CONTROLLED_FDS):
            handles.append(os.open(workspace / _ORIGINAL, _FILE_FLAGS))
        expected = _STDIO.union(handles)
        batches_a: list[int] = []
        first = _self_snapshot(inventory, expected, batches_a)
        # 单独运行 listdir 负例。列表返回后临时复制的目录槽已经关闭。
        os.lseek(inventory, 0, os.SEEK_SET)
        standard = {int(name) for name in os.listdir(inventory)}
        transient = standard - expected
        assert expected < standard and len(transient) == 1
        with unittest.TestCase().assertRaisesRegex(_TaskReadError, "^FD_GONE$"):
            _slot_stat(inventory, next(iter(transient)))
        batches_b: list[int] = []
        second = _self_snapshot(inventory, expected, batches_b)
        assert len(batches_a) >= 3 and batches_a[-1] == batches_b[-1] == 0
        assert batches_a == batches_b and all(size > 0 for size in batches_a[:-1])
        assert {entry.number for entry in first} == expected
        assert first == second
        assert _slot_stat(inventory, inventory).stat_identity == _stat_identity(os.fstat(inventory))
    sys.stdout.buffer.write(_self_payload(len(batches_a) - 1))
    sys.stdout.buffer.flush()


def _run_self_fixture(workspace: Path) -> dict[str, int]:
    """通过隔离子进程运行 workspace 的自观察，返回固定计数，异常时失败。"""
    with _owned_child("self", workspace) as child:
        assert child.stdout is not None
        pid, tid = _read_ready(child.stdout, child.pid)
        assert pid == tid
        _write_control(child, _RELEASE)
        limit = len(_self_payload(_SELF_MAX_BATCHES))
        return _decode_self_output(_wait_output(child, max_stdout=limit))


def _native() -> None:
    """通过真实 Linux 接口运行五个自有夹具并输出无路径的归档记录。"""
    _native_preflight()
    with TemporaryDirectory(prefix="dayu-p3-task-source-") as tmp:
        workspace = Path(tmp)
        (workspace / _ORIGINAL).write_bytes(b"synthetic original")
        (workspace / _NOISE).write_bytes(b"synthetic alternate")
        cases: tuple[_Mode, ...] = ("shared", "different-object", "filesystem-credentials", "leader-exit")
        outcome = {mode: _run_task_fixture(mode, workspace) for mode in cases}
        self_check = _run_self_fixture(workspace)
    assert not workspace.exists()
    record = {
        "kernel": _KERNEL, "architecture": _ARCH, "glibc": _LIBC_VERSION,
        "cases": {**outcome, "self": self_check}, "case_count": len(cases) + 1,
        "synthetic_only": True, "processes_reaped": True, "temporary_root_removed": True,
    }
    print(json.dumps(record, sort_keys=True), flush=True)


def _record(
    name: bytes, kind: int = _DT_DIR, *, size: int | None = None, terminate: bool = True,
) -> bytes:
    """为可移植用例生成带 name、kind 和可注入长度的 ABI 字节。"""
    token = name + (b"\0" if terminate else b"")
    length = (_DIRENT.size + len(token) + _ALIGNMENT - 1) // _ALIGNMENT * _ALIGNMENT
    return _DIRENT.pack(1, -17, length if size is None else size, kind) + token.ljust(
        length - _DIRENT.size, b"\xa5",
    )


def _task_fixture(
    *, tid: int = 12, tgid: int = 12, ppid: int = 5,
    status_state: bytes = b"S", stat_state: bytes = b"R",
    uids: bytes = b"0 0 0 0", gids: bytes = b"0 0 0 0",
) -> tuple[bytes, bytes]:
    """构造指定身份、状态和凭据的两个源字节，无外部 I/O。"""
    status = (
        b"Pid:\t%d\nTgid:\t%d\nPPid:\t%d\nState:\t%s (synthetic)\nUid:\t%s\nGid:\t%s\n"
        % (tid, tgid, ppid, status_state, uids, gids)
    )
    tail = b" ".join((stat_state, str(ppid).encode(), *([b"0"] * 17), b"12345"))
    return status, b"%d (synthetic ) name () with blanks) %s\n" % (tid, tail)


class TestTaskSourceContracts(unittest.TestCase):
    """在不启动原生客体的主机验证相同局部读取链的失败契约。"""

    def test_records_preserve_numeric_slots_and_ignore_padding(self) -> None:
        """核对 opaque cookie、非零 padding、点记录和合法数字槽。"""
        dots = _record(b".") + _record(b"..")
        self.assertEqual(_parse_dirents(dots + _record(b"17") + _record(b"2", _DT_UNKNOWN),
                                        allow_zero=False), (17, 2))
        self.assertEqual(_parse_dirents(dots + _record(b"0", _DT_LNK), allow_zero=True), (0,))
        self.assertEqual(_parse_dirents(b"", allow_zero=True), ())

    def test_invalid_record_shapes_and_names_fail_closed(self) -> None:
        """对 ABI 长度、终止符、名字、类型和重复槽注入畸形记录。"""
        failures = (
            b"x" * _DIRENT.size, _record(b"2", size=0), _record(b"2", size=25),
            _record(b"2", size=32), _record(b"2", terminate=False), _record("３".encode()),
            _record(b"-3"), _record(b"03"), _record(b"0"), _record(b"2147483648"),
            _record(b"3", _DT_LNK), _record(b".", _DT_LNK),
            _record(b"1") + _record(b"1"),
        )
        for packet in failures:
            with self.subTest(packet=packet), self.assertRaisesRegex(_TaskReadError, "^FD_FORMAT_INVALID$"):
                _parse_dirents(packet, allow_zero=False)

    def test_first_dirent_cannot_swallow_an_adjacent_slot(self) -> None:
        """先接受相邻记录及非零 padding，再拒绝吞并后续记录的对齐长度。"""
        first, second = _record(b"2"), _record(b"3")
        self.assertEqual(_parse_dirents(first + second, allow_zero=False), (2, 3))
        _, _, _, kind = _DIRENT.unpack_from(first)
        inflated = _DIRENT.pack(1, -17, len(first) + len(second), kind) + first[_DIRENT.size:]
        with self.assertRaisesRegex(_TaskReadError, "^FD_FORMAT_INVALID$"):
            _parse_dirents(inflated + second, allow_zero=False)

    def test_short_batches_continue_to_actual_eof(self) -> None:
        """用非满短批和真实零返回分别验证排序、seek 和 EOF。"""
        packets = iter((_record(b"7"), _record(b"2"), b""))

        def read(_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
            """写入下一合成批给 buffer 并返回其长度，穷尽时抛异常。"""
            packet = next(packets)
            buffer[:len(packet)] = packet
            return len(packet)

        with patch("os.lseek", return_value=0) as seek, patch(f"{__name__}._getdents64", side_effect=read) as native:
            self.assertEqual(_read_numeric_directory(8, limit=2, allow_zero=False), (2, 7))
        seek.assert_called_once_with(8, 0, os.SEEK_SET)
        self.assertEqual(native.call_count, 3)

    def test_native_length_and_source_failures_are_distinct(self) -> None:
        """用超缓冲和负返回验证格式错误和各类目录的读取错误。"""
        for size, allow_zero, code in (
            (_BATCH_BYTES + 1, True, "FD_FORMAT_INVALID"),
            (-1, True, "FD_UNREADABLE"), (-1, False, "TASK_ROSTER_UNPROVEN"),
        ):
            with (
                self.subTest(code=code), patch("os.lseek", return_value=0),
                patch(f"{__name__}._getdents64", return_value=size),
                self.assertRaisesRegex(_TaskReadError, f"^{code}$"),
            ):
                _read_numeric_directory(8, limit=2, allow_zero=allow_zero)

    def test_directory_budget_and_cross_batch_duplicates(self) -> None:
        """验证更换批次不重置数字槽唯一性或总量预算。"""
        for names, code in (
            ((b"2", b"2"), "FD_FORMAT_INVALID"), ((b".", b"."), "FD_FORMAT_INVALID"),
            ((b"2", b"3"), "RESOURCE_LIMIT"),
        ):
            packets = iter(_record(name) for name in names)

            def read(_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
                """将下一合成记录写入 buffer，返回真实长度。"""
                packet = next(packets)
                buffer[:len(packet)] = packet
                return len(packet)

            with (
                self.subTest(code=code), patch("os.lseek", return_value=0),
                patch(f"{__name__}._getdents64", side_effect=read),
                self.assertRaisesRegex(_TaskReadError, f"^{code}$"),
            ):
                _read_numeric_directory(8, limit=1, allow_zero=False)

    def test_status_and_stat_agree_on_identity_and_allow_scheduler_changes(self) -> None:
        """接受 comm 的括号、未变身份和不同瞬时状态，保留第四项凭据。"""
        task = _parse_task(*_task_fixture(uids=b"0 0 0 65020", gids=b"0 0 0 65021"),
                           expected_tid=12, expected_tgid=12)
        self.assertEqual(task, _Task(12, 12, 5, 12345, (0, 0, 0, 65020), (0, 0, 0, 65021), False))
        self.assertNotIn(_RELATED_UID, task.uids[:3])
        self.assertTrue(_account_matches((task,), _RELATED_UID))
        self.assertFalse(_account_matches((task,), _RELATED_GID))

    def test_both_task_sources_reject_states_outside_linux_68_profile(self) -> None:
        """分别向 status 和 stat 注入非选定 profile 状态码。"""
        for state in (b"W", b"K", b"x", b"Q", b"RR"):
            for status_state, stat_state in ((state, b"S"), (b"S", state)):
                with (
                    self.subTest(status=status_state, stat=stat_state),
                    self.assertRaisesRegex(_TaskReadError, "^TASK_ROSTER_UNPROVEN$"),
                ):
                    _parse_task(*_task_fixture(status_state=status_state, stat_state=stat_state),
                                expected_tid=12, expected_tgid=12)

    def test_zombie_and_dead_states_are_detected_from_either_source(self) -> None:
        """任一来源的 Z 或 X 都使任务失去健康状态。"""
        for status_state, stat_state in ((b"Z", b"S"), (b"S", b"Z"), (b"X", b"S"), (b"S", b"X")):
            self.assertTrue(_parse_task(*_task_fixture(status_state=status_state, stat_state=stat_state),
                                        expected_tid=12, expected_tgid=12).dead)

    def test_all_four_credentials_are_required(self) -> None:
        """逐一拒绝两源凭据的少项、多项、溢出和非规范十进制。"""
        for values in (b"0 0 0", b"0 0 0 0 0", b"0 0 0 4294967296", b"0 0 0 00"):
            for uids, gids in ((values, b"0 0 0 0"), (b"0 0 0 0", values)):
                with self.subTest(uids=uids, gids=gids), self.assertRaisesRegex(
                    _TaskReadError, "^CREDENTIALS_UNPROVEN$",
                ):
                    _parse_task(*_task_fixture(uids=uids, gids=gids), expected_tid=12, expected_tgid=12)

    def test_identity_and_metadata_bounds(self) -> None:
        """拒绝跨 PID/TGID、不同父 PID、重复字段和超长元数据。"""
        status, proc_stat = _task_fixture()
        for first, second in (
            (status.replace(b"Pid:\t12", b"Pid:\t13", 1), proc_stat),
            (status.replace(b"Tgid:\t12", b"Tgid:\t13"), proc_stat),
            (status.replace(b"PPid:\t5", b"PPid:\t6"), proc_stat),
            (status + b"Tgid: 12\n", proc_stat),
            (status, proc_stat.replace(b"12 (", b"13 (", 1)),
        ):
            with self.subTest(status=first, stat=second), self.assertRaisesRegex(
                _TaskReadError, "^TASK_ROSTER_UNPROVEN$",
            ):
                _parse_task(first, second, expected_tid=12, expected_tgid=12)
        with self.assertRaisesRegex(_TaskReadError, "^RESOURCE_LIMIT$"):
            _parse_task(status.ljust(_METADATA_LIMIT + 1), proc_stat, expected_tid=12, expected_tgid=12)

    def test_roster_and_table_changes_map_to_their_exact_failure(self) -> None:
        """区分任务漂移、同轮 FD 表分叉和两轮 FD 表漂移。"""
        leader = _Task(12, 12, 5, 8, (0, 0, 0, 0), (0, 0, 0, 0), False)
        worker = _Task(13, 12, 5, 9, leader.uids, leader.gids, False)
        initial = (leader, worker)
        original, alternate = (_Fd(3, (1,)),), (_Fd(3, (2,)),)
        for rosters, tables, code in (
            ((initial, (leader,)), (original, original), "TASK_ROSTER_DRIFT"),
            ((initial,), (original, alternate), "TASK_FD_TABLE_DIVERGENT"),
            ((initial, initial, initial), (original, original, alternate, alternate), "FD_DRIFT"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(_TaskReadError, f"^{code}$"):
                _sample(12, Mock(side_effect=rosters), Mock(side_effect=tables))

    def test_credential_or_leader_failure_precedes_fd_scan(self) -> None:
        """对同 TID 集的凭据分叉和已死主线程拒绝扫描文件表。"""
        zeros: _Ids = (0, 0, 0, 0)
        leader = _Task(12, 12, 5, 8, zeros, zeros, False)
        worker = _Task(13, 12, 5, 9, (0, 0, 0, _RELATED_UID), zeros, False)
        dead_leader = _Task(12, 12, 5, 8, zeros, zeros, True)
        scan = Mock()
        for rows, code in (
            ((leader, worker), "TASK_CREDENTIALS_DIVERGENT"),
            ((dead_leader, worker), "TASK_ROSTER_UNPROVEN"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(_TaskReadError, f"^{code}$"):
                _sample(12, Mock(return_value=rows), scan)
        scan.assert_not_called()

    def test_target_stat_errno(self) -> None:
        """核对数字槽 stat 的原生消失和无权读取映射。"""
        for number, code in (
            (errno.ENOENT, "FD_GONE"), (errno.ESRCH, "FD_GONE"), (errno.EACCES, "FD_UNREADABLE"),
        ):
            with (
                self.subTest(number=number), patch("os.stat", side_effect=OSError(number, "synthetic")) as native,
                self.assertRaisesRegex(_TaskReadError, f"^{code}$"),
            ):
                _slot_stat(8, 3)
            native.assert_called_once_with("3", dir_fd=8, follow_symlinks=True)

    def test_cleanup_closes_every_fd_and_preserves_primary_error(self) -> None:
        """中间一个 close 失败时仍关闭其余句柄，并保留原异常。"""
        for original, expected in ((None, "RESOURCE_CLOSE_FAILED"), ("FD_GONE", "FD_GONE")):
            with (
                self.subTest(original=original),
                patch("os.close", side_effect=(None, OSError(errno.EIO, "synthetic"), None)) as close,
                self.assertRaisesRegex(_TaskReadError, f"^{expected}$"),
            ):
                with _holding() as handles:
                    handles.extend((3, 4, 5))
                    if original is not None:
                        raise _TaskReadError("FD_GONE")
            self.assertEqual([entry.args[0] for entry in close.call_args_list], [5, 4, 3])

    def test_bounded_readiness(self) -> None:
        """用分片握手对照超时、截断、超长、非法 PID 与尾随报文。"""
        stdout = Mock()
        stdout.fileno.return_value = 8
        for blocks, readable, expected in (
            ((b"READ", b"Y 12 13\n"), True, (12, 13)),
            ((), False, None), ((b"READY 12", b""), True, None),
            ((b"x" * _READY_BYTES,), True, None), ((b"READY 99 13\n",), True, None),
            ((b"READY 12 13\nextra",), True, None), ((b"READY 12 \xff\n",), True, None),
        ):
            with (
                self.subTest(blocks=blocks),
                patch("selectors.DefaultSelector") as factory,
                patch("os.read", side_effect=blocks) as read,
            ):
                factory.return_value.__enter__.return_value.select.return_value = readable
                if expected is None:
                    with self.assertRaisesRegex(_TaskReadError, "^TASK_ROSTER_UNPROVEN$"):
                        _read_ready(stdout, 12)
                else:
                    self.assertEqual(_read_ready(stdout, 12), expected)
                self.assertEqual(read.call_count, len(blocks))

    def test_shutdown_accepts_bounded_stdout_and_empty_stderr_through_eof(self) -> None:
        """核对空收尾和分片报文的实际读限、两路 EOF 及有界退出。"""
        stdout = selectors.SelectorKey(8, 8, selectors.EVENT_READ, True)
        stderr = selectors.SelectorKey(9, 9, selectors.EVENT_READ, False)
        payload = _self_payload(2)
        limit = len(_self_payload(_SELF_MAX_BATCHES))
        for cap, blocks in (
            (0, ((stdout, b"", 1), (stderr, b"", 1))),
            (limit, ((stdout, payload[:9], limit + 1), (stderr, b"", 1),
                     (stdout, payload[9:], limit - 9 + 1), (stdout, b"", 1))),
        ):
            with (
                self.subTest(cap=cap), patch("selectors.DefaultSelector") as factory,
                patch("os.read", side_effect=[block for _, block, _ in blocks]) as read,
            ):
                selector = factory.return_value.__enter__.return_value
                pending = {stdout.fd, stderr.fd}
                selector.get_map.side_effect = lambda: pending
                selector.unregister.side_effect = pending.remove
                selector.select.side_effect = [[(key, selectors.EVENT_READ)] for key, _, _ in blocks]
                child = Mock()
                child.wait.return_value = 0
                stdin = child.stdin
                out = _wait_output(child, max_stdout=cap)
                self.assertEqual(out, payload if cap else b"")
                self.assertEqual([item.args for item in read.call_args_list],
                                 [(key.fd, length) for key, _, length in blocks])
                stdin.close.assert_called_once_with()
                self.assertIsNone(child.stdin)
                self.assertFalse(pending)
                child.wait.assert_called_once()
                self.assertGreater(child.wait.call_args.kwargs["timeout"], 0)
                self.assertLessEqual(child.wait.call_args.kwargs["timeout"], _REAP_SECONDS)

    def test_shutdown_rejects_tail_streams_and_timeout_with_bounded_reap(self) -> None:
        """尾随、超长、stderr 或超时触发固定失败，随后终止并回收自有进程。"""
        stdout = selectors.SelectorKey(8, 8, selectors.EVENT_READ, True)
        stderr = selectors.SelectorKey(9, 9, selectors.EVENT_READ, False)
        payload = _self_payload(2)
        limit = len(_self_payload(_SELF_MAX_BATCHES))
        for cap, blocks in (
            (0, ((stdout, b"x", 1),)),
            (limit, ((stderr, b"e", 1),)),
            (limit, ((stdout, payload.ljust(limit + 1), limit + 1),)),
            (limit, ((stdout, payload + b"x", limit + 1),)),
            (limit, ((stdout, payload, limit + 1), (stdout, b"x", 1))),
            (limit, ()),
        ):
            with (
                self.subTest(cap=cap, blocks=blocks), patch("subprocess.Popen") as spawn,
                patch("selectors.DefaultSelector") as factory,
                patch("os.read", side_effect=[block for _, block, _ in blocks]) as read,
            ):
                selector = factory.return_value.__enter__.return_value
                selector.get_map.return_value = {stdout.fd: stdout, stderr.fd: stderr}
                selector.select.side_effect = [[(key, selectors.EVENT_READ)] for key, _, _ in blocks] or [[]]
                child = spawn.return_value
                child.poll.return_value = None
                streams = child.stdin, child.stdout, child.stderr
                with self.assertRaisesRegex(_TaskReadError, "^RESOURCE_CLOSE_FAILED$"):
                    with _owned_child("self", Path("/synthetic")) as running:
                        _wait_output(running, max_stdout=cap)
                self.assertEqual([item.args for item in read.call_args_list],
                                 [(key.fd, length) for key, _, length in blocks])
                for stream in streams:
                    stream.close.assert_called_once_with()
                child.kill.assert_called_once_with()
                child.wait.assert_called_once_with(timeout=_REAP_SECONDS)

    def test_shutdown_counts_output_and_wait_against_one_deadline(self) -> None:
        """管道按时 EOF 后，退出等待只获得初始五秒内剩余的时间。"""
        stdout = selectors.SelectorKey(8, 8, selectors.EVENT_READ, True)
        stderr = selectors.SelectorKey(9, 9, selectors.EVENT_READ, False)
        with (
            patch(f"{__name__}.monotonic", side_effect=(10.0, 11.0, 12.0, 13.0, 14.0)),
            patch("selectors.DefaultSelector") as factory, patch("os.read", return_value=b""),
        ):
            selector = factory.return_value.__enter__.return_value
            selector.get_map.side_effect = ({8: stdout, 9: stderr}, {})
            selector.select.return_value = [(stdout, selectors.EVENT_READ), (stderr, selectors.EVENT_READ)]
            child = Mock()
            child.wait.side_effect = subprocess.TimeoutExpired("synthetic", 1.0)
            with self.assertRaisesRegex(_TaskReadError, "^RESOURCE_CLOSE_FAILED$"):
                _wait_output(child)
            selector.select.assert_called_once_with(4.0)
            child.wait.assert_called_once_with(timeout=1.0)

    def test_self_output_requires_exact_wire_shape(self) -> None:
        """已知摘要须恰有规范字节和合法计数，拒绝填充、重复或非整数。"""
        valid = _self_payload(2)
        self.assertEqual(_decode_self_output(valid)["data_batches"], 2)
        for payload in (
            valid + b" ", valid[:-1], valid.replace(b'"data_batches": 2', b'"data_batches": true'),
            valid.replace(b'"data_batches": 2', b'"data_batches": 2, "data_batches": 2'),
            _self_payload(1), _self_payload(_SELF_MAX_BATCHES + 1), b'{}\n',
        ):
            with self.subTest(payload=payload), self.assertRaisesRegex(_TaskReadError, "^RESOURCE_CLOSE_FAILED$"):
                _decode_self_output(payload)

    def test_owned_process_is_killed_only_if_running_and_always_reaped(self) -> None:
        """就绪失败后关闭已有传输，对自有运行进程终止并且仅有界等待一次。"""
        for exit_code in (None, 2):
            with self.subTest(exit_code=exit_code), patch("subprocess.Popen") as spawn:
                child = spawn.return_value
                child.poll.return_value = exit_code
                with self.assertRaisesRegex(_TaskReadError, "^TASK_ROSTER_UNPROVEN$"):
                    with _owned_child("shared", Path("/synthetic")):
                        raise _TaskReadError("TASK_ROSTER_UNPROVEN")
                child.wait.assert_called_once_with(timeout=_REAP_SECONDS)
                self.assertEqual(child.kill.call_count, int(exit_code is None))
                self.assertIs(spawn.call_args.kwargs["close_fds"], True)
                self.assertEqual(spawn.call_args.kwargs["stdout"], subprocess.PIPE)
                for stream in (child.stdin, child.stdout, child.stderr):
                    stream.close.assert_called_once_with()


if __name__ == "__main__":
    if sys.argv[1:] == ["--native"]:
        try:
            _native()
        except _TaskReadError as error:
            raise SystemExit(error.code) from None
    elif len(sys.argv) == 4 and sys.argv[1] == "--child":
        _, _, mode, path = sys.argv
        if mode == "self":
            _self_fixture(Path(path))
        elif mode in ("shared", "different-object", "filesystem-credentials", "leader-exit"):
            _fixture_child(mode, Path(path))
        else:
            raise SystemExit("invalid synthetic child mode")
    else:
        unittest.main()
