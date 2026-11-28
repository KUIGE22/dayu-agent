"""核对受控 Linux 进程的时间视图、原生对象、逐线程凭据和文件描述符。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
import ctypes
import errno
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import select
import selectors
from shutil import copyfile
import signal
import socket
import stat as stat_module
from struct import Struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, get_native_id
from time import monotonic, monotonic_ns, sleep
from typing import IO, Literal, ParamSpec, TypedDict
import unittest
from unittest.mock import Mock, patch

from dayu import process_liveness as source
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1,
    OfficialLauncherEvidenceError,
    OfficialLauncherEvidenceErrorCodeV1,
)
from dayu.process_liveness import (
    _LINUX_TASK_ALIGNMENT as _ALIGNMENT,
    _LINUX_TASK_ARCH as _ARCH,
    _LINUX_TASK_BATCH_BYTES as _BATCH_BYTES,
    _LINUX_TASK_DIRENT as _DIRENT,
    _LINUX_TASK_DOT_SLOTS as _DOT_SLOTS,
    _LINUX_TASK_DT_DIR as _DT_DIR,
    _LINUX_TASK_DT_LNK as _DT_LNK,
    _LINUX_TASK_DT_UNKNOWN as _DT_UNKNOWN,
    _LINUX_TASK_FD_LIMIT as _FD_LIMIT,
    _LINUX_TASK_KERNEL as _KERNEL,
    _LINUX_TASK_LIBC_VERSION as _LIBC_VERSION,
    _LINUX_TASK_MAX_I31 as _MAX_I31,
    _LINUX_TASK_MAX_U32 as _MAX_U32,
    _LINUX_TASK_METADATA_LIMIT as _METADATA_LIMIT,
)


_Mode = Literal["shared", "different-object", "filesystem-credentials", "leader-exit", "self"]
_CAP_CREDENTIALS = (1 << 6) | (1 << 7)
_CLONE_FILES = 0x00000400
_CLONE_NEWNS = 0x00020000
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
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
_DIRECTORY_FLAGS = _FILE_FLAGS | os.O_DIRECTORY
_BOOTSTRAP = (
    'import runpy,sys; sys.path.insert(0,sys.argv[1]); del sys.argv[:2]; runpy.run_path(sys.argv[0],run_name="__main__")'
)
_FIXTURE = Path(__file__).resolve()
_SOURCE_ROOT = _FIXTURE.parents[2]
_EPOCH = "a" * 64
_NATIVE_DEADLINE_NS = 8_000_000_000
_UNPRIVILEGED_ID = 65534
_META_TIME_OFFSET = 120
_META_CHILD_READY = b"CWD_CHANGED\n"
_META_CHDIR = b"change-cwd\n"
_META_ECHO = b"SYNTHETIC_READY\n"
_META_EXEC_READY = b"EXEC_READY\n"
_META_EXEC = b"E"
_META_NAMESPACE_TIMEOUT = 12.0
_META_NAMESPACE_WIRE_LIMIT = 640
_META_OWNED_ROOT = "/opt"
_META_UNSHARE = "/usr/bin/unshare"
_META_PR_SET_SUBREAPER = 36
_META_HELD_ALLOWANCE = 32
_SelfTaskMode = Literal["stable", "split", "fd-drift"]
_SELF_TASK_START = b"start-self-task\n"
_SELF_TASK_PHASE = b"SELF_TABLE\n"
_SELF_TASK_FRAME_SIZE = 130
_SELF_TASK_OUTCOMES: dict[_SelfTaskMode, str] = {
    "stable": "SAMPLE_ACCEPTED", "split": "TASK_FD_TABLE_DIVERGENT", "fd-drift": "FD_DRIFT",
}
_SelfMetadataMode = Literal["stable", "cwd-drift"]
_SELF_METADATA_CWD = "合成路径 (deleted)"
_SELF_METADATA_CHANGED = "已变更目录"
_SELF_METADATA_DRIFT = b"SELF_CWD_CHANGED\n"
_SELF_METADATA_CONFIRM = b"SELF_CWD_VERIFIED\n"
_OpenArguments = ParamSpec("_OpenArguments")
_META_NS_CASES = {
    "clock": b"CLOCK_VIEW_VERIFIED\n",
    "pid-inherited": b"PROCFS_DOMAIN_UNPROVEN\n",
    "pid-private": b"PRIVATE_PID_VIEW_VERIFIED\n",
    "reparent": b"PROCESS_DRIFT\n",
    "fd-graft": b"PROCFS_DOMAIN_UNPROVEN\n",
    "execute-only": b"EXE_UNPROVEN\n",
}


class _ClockViewWitness(TypedDict):
    """自有进程间通过受控管道传递的时间视图比较输入。"""

    boot_id: str
    btime: int
    time_namespace: tuple[int, int]
    ticks_per_second: int
    ticks: int
    parent_ticks: int
    target_create: str
    parent_create: str
    parent_pid: int
    boot_digest: str
    target_start_digest: str
    parent_start_digest: str


class _MetadataFdTracker:
    """在原生测试中记录真实持有数量，交还后确认没有遗留。"""

    def __init__(self) -> None:
        """初始化独立计数和真实 close，无返回和异常。"""
        self.live: set[int] = set()
        self.peak = 0
        self.opened = 0
        self.closed = 0
        self._close = os.close

    def opening(self, opener: Callable[_OpenArguments, int]) -> Callable[_OpenArguments, int]:
        """为 opener 记录实际返回的 FD，保持参数和错误不变。"""
        def observed(*args: _OpenArguments.args, **kwargs: _OpenArguments.kwargs) -> int:
            """调用真正 opener 并记录活跃 FD，打开失误原样抛出。"""
            fd = opener(*args, **kwargs)
            assert fd not in self.live
            self.live.add(fd)
            self.opened += 1
            self.peak = max(self.peak, len(self.live))
            return fd

        return observed

    def closing(self, fd: int) -> None:
        """关闭真实 fd 并从追踪表移除，重复关闭或原生错误时拒绝。"""
        assert fd in self.live
        self._close(fd)
        self.live.remove(fd)
        self.closed += 1


class _FixtureClock:
    """只给自有夹具使用的单调时钟和固定合成代。"""

    def monotonic_epoch_identity_sha256(self) -> str:
        """返回合成代，无参数和预期异常。"""
        return _EPOCH

    def now_monotonic_ns(self) -> int:
        """返回当前纳秒，无参数和预期异常。"""
        return monotonic_ns()

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """S2 没有等待路径，任何等待调用都作为夹具错误拒绝。"""
        raise AssertionError("unexpected wait")


class _FixtureCancellation:
    """普通合成采样中保持可用的取消能力。"""

    def raise_if_cancelled(self) -> None:
        """未取消时返回，无参数和异常。"""


def _controls() -> source._LinuxTaskControls:
    """返回有界夹具 controls，无参数和异常。"""
    return source._LinuxTaskControls(monotonic_ns() + _NATIVE_DEADLINE_NS, _EPOCH, _FixtureClock(), _FixtureCancellation())


@lru_cache(maxsize=1)
def _fixture_libc() -> ctypes.CDLL:
    """返回只供负控夹具使用的 Linux 绑定，缺少符号时抛原生错误。"""
    lib = ctypes.CDLL(None, use_errno=True)
    lib.unshare.argtypes = (ctypes.c_int,)
    lib.unshare.restype = ctypes.c_int
    lib.pthread_exit.argtypes = (ctypes.c_void_p,)
    lib.pthread_exit.restype = None
    for getter in (lib.getresuid, lib.getresgid):
        getter.argtypes = (ctypes.POINTER(ctypes.c_uint),) * 3
        getter.restype = ctypes.c_int
    for setter in (lib.setfsuid, lib.setfsgid):
        setter.argtypes = (ctypes.c_uint,)
        setter.restype = ctypes.c_int
    return lib


def _parse_dirents(packet: bytes, *, allow_zero: bool) -> tuple[int, ...]:
    """从真实解码器投影测试关心的数字槽，畸形时传播固定错误。"""
    return tuple(slot for slot in source._linux_decode_dirents(packet, allow_zero=allow_zero) if slot >= 0)


def _fixture_capabilities() -> int:
    """读取自有 runner 的能力位，缺项时抛固定错误。"""
    data = Path("/proc/self/status").read_bytes()
    (bits,) = source._linux_fields(data, frozenset({b"CapEff"}), "ABI_UNSUPPORTED")[b"CapEff"]
    return int(bits, 16)


def _native_preflight(*, unprivileged: bool = False) -> None:
    """核验该合成 runner 的原生 profile 与权限，失配抛固定错误。"""
    source._linux_profile(_controls())
    expected_id = _UNPRIVILEGED_ID if unprivileged else 0
    lib = _fixture_libc()
    for getter in (lib.getresuid, lib.getresgid):
        ids = (ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint())
        if getter(*(ctypes.byref(value) for value in ids)) != 0 or any(value.value != expected_id for value in ids):
            raise source._LinuxTaskSourceError("ABI_UNSUPPORTED")
    capabilities = _fixture_capabilities()
    if unprivileged:
        if os.getgroups() or capabilities:
            raise source._LinuxTaskSourceError("ABI_UNSUPPORTED")
    elif capabilities & _CAP_CREDENTIALS != _CAP_CREDENTIALS:
        raise source._LinuxTaskSourceError("ABI_UNSUPPORTED")


def _account_matches(rows: tuple[source._LinuxTaskRow, ...], account: int) -> bool:
    """返回任一已知合成线程的四个 UID 是否含 account，无外部 I/O。"""
    return any(account in task.uids for task in rows)


def _fixture_task(path: Path, tid: int, pid: int) -> source._LinuxTaskRow:
    """从自有进程 path 的身份叶取对照记录，失配时抛异常。"""
    return source._linux_parse_task((path / "status").read_bytes(), (path / "stat").read_bytes(),
                       expected_tid=tid, expected_tgid=pid)



def _parse_ready(line: bytes, expected_pid: int | None) -> tuple[int, int]:
    """核对受控完整就绪行与 PID，返回 pid/tid，语法失配时抛固定错误。"""
    code = "TASK_ROSTER_UNPROVEN"
    if not line.endswith(b"\n") or len(line) > _READY_BYTES:
        raise source._LinuxTaskSourceError(code)
    parts = line[:-1].split(b" ")
    if len(parts) != 3 or parts[0] != b"READY":
        raise source._LinuxTaskSourceError(code)
    pid = source._linux_decimal(parts[1], 1, _MAX_I31, code)
    tid = source._linux_decimal(parts[2], 1, _MAX_I31, code)
    if expected_pid is not None and pid != expected_pid:
        raise source._LinuxTaskSourceError(code)
    return pid, tid


def _read_fixture_line(stdout: IO[bytes], limit: int) -> bytes:
    """在共同截止内读取单行有界握手，时限、截断或多行失配时拒绝。"""
    code = "TASK_ROSTER_UNPROVEN"
    deadline = monotonic() + _READY_SECONDS
    message = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stdout, selectors.EVENT_READ)
        while len(message) < limit:
            remaining = deadline - monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise source._LinuxTaskSourceError(code)
            block = os.read(stdout.fileno(), limit - len(message))
            if not block or monotonic() > deadline:
                raise source._LinuxTaskSourceError(code)
            message.extend(block)
            if b"\n" in message:
                if message.endswith(b"\n") and message.count(b"\n") == 1:
                    return bytes(message)
                break
    raise source._LinuxTaskSourceError(code)


def _read_ready(stdout: IO[bytes], expected_pid: int | None) -> tuple[int, int]:
    """读取并核对有界进程就绪行，有预期 PID 时要求精确相同。"""
    return _parse_ready(_read_fixture_line(stdout, _READY_BYTES), expected_pid)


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
        raise source._LinuxTaskSourceError("RESOURCE_CLOSE_FAILED")


@contextmanager
def _owned_child(mode: _Mode, workspace: Path) -> Iterator[subprocess.Popen[bytes]]:
    """启动仅用合成管道的自有子进程 mode，泄漏或回收异常时失败。"""
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", _BOOTSTRAP, str(_SOURCE_ROOT), str(_FIXTURE), "--child", mode, str(workspace)],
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


def _profile_worker(mode: _Mode, input_fd: int, finished: Event, ready: Event, tids: list[int]) -> None:
    """根据合成 mode 设置本线程，记录就绪 TID，失败通过线程状态报出。"""
    try:
        if mode == "different-object":
            assert _fixture_libc().unshare(_CLONE_FILES) == 0
            os.dup2(input_fd, _SLOT, inheritable=False)
        elif mode == "filesystem-credentials":
            lib = _fixture_libc()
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
    with source._linux_holding() as handles:
        input_fd = os.open(workspace / _ORIGINAL, _FILE_FLAGS)
        handles.append(input_fd)
        if mode == "different-object":
            with source._linux_holding() as noise:
                noise.append(os.open(workspace / _NOISE, _FILE_FLAGS))
                os.dup2(noise[0], _SLOT, inheritable=False)
        else:
            os.dup2(input_fd, _SLOT, inheritable=False)
        handles.append(_SLOT)
        ready, finished = Event(), Event()
        tids: list[int] = []
        thread = Thread(target=_profile_worker, args=(mode, input_fd, finished, ready, tids), daemon=True)
        thread.start()
        assert ready.wait(_READY_SECONDS) and len(tids) == 1
        print(f"READY {os.getpid()} {tids[0]}", flush=True)
        if mode == "leader-exit":
            assert sys.stdin.buffer.readline() == _EXIT_LEADER
            finished.set()
            _fixture_libc().pthread_exit(None)
            raise AssertionError("leader pthread_exit returned")
        assert sys.stdin.buffer.readline() == _RELEASE
        finished.set()
        thread.join(_READY_SECONDS)
        assert not thread.is_alive()


def _wait_zombie(leader: Path, pid: int) -> None:
    """在有界时间内确认已持 leader 的状态，等待超时则标记夹具失败。"""
    deadline = monotonic() + _READY_SECONDS
    while not _fixture_task(leader, pid, pid).dead:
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
        raise source._LinuxTaskSourceError("RESOURCE_CLOSE_FAILED")
    return remaining


def _wait_output(
    child: subprocess.Popen[bytes], *, max_stdout: int = 0, timeout: float = _REAP_SECONDS,
) -> bytes:
    """在共同截止内收取最多 max_stdout 字节并回收 child，协议失配时拒绝。"""
    assert child.stdin is not None and child.stdout is not None and child.stderr is not None
    code = "RESOURCE_CLOSE_FAILED"
    deadline = monotonic() + timeout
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
                    raise source._LinuxTaskSourceError(code)
                for key, _ in events:
                    _shutdown_remaining(deadline)
                    reading_result = key.data is True and not output.endswith(b"\n")
                    available = max_stdout - len(output) if reading_result else 0
                    # 额外读取至多一个字节，用来判定越界或在完整报文后核对 EOF。
                    block = os.read(key.fd, available + 1)
                    if len(block) > available or b"\n" in block[:-1]:
                        raise source._LinuxTaskSourceError(code)
                    if block:
                        output.extend(block)
                    else:
                        selector.unregister(key.fd)
        if child.wait(timeout=_shutdown_remaining(deadline)) != 0:
            raise source._LinuxTaskSourceError(code)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise source._LinuxTaskSourceError(code) from error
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
        raise source._LinuxTaskSourceError(code) from error
    if type(batches) is not int or not 2 <= batches <= _SELF_MAX_BATCHES or payload != _self_payload(batches):
        raise source._LinuxTaskSourceError(code)
    return result


def _run_task_fixture(mode: _Mode, workspace: Path) -> str:
    """运行受控双线程 mode，核实际源结果和独立真值，返回固定结果。"""
    original = source._linux_stat_identity((workspace / _ORIGINAL).stat())
    noise = source._linux_stat_identity((workspace / _NOISE).stat())
    expected = {
        "different-object": "TASK_FD_TABLE_DIVERGENT",
        "filesystem-credentials": "TASK_CREDENTIALS_DIVERGENT",
        "leader-exit": "TASK_ROSTER_UNPROVEN",
    }
    with _owned_child(mode, workspace) as child:
        assert child.stdout is not None
        pid, tid = _read_ready(child.stdout, child.pid)
        assert tid != pid
        leader = Path(_PROC) / str(pid)
        worker = leader / "task" / str(tid)
        assert _fixture_task(leader, pid, pid).ppid == os.getpid()

        if mode == "leader-exit":
            _write_control(child, _EXIT_LEADER)
            _wait_zombie(leader, pid)
        try:
            sample = source._read_linux_task_source(pid=pid, controls=_controls())
        except source._LinuxTaskSourceError as error:
            assert error.code == expected.get(mode)
            outcome = error.code
        else:
            assert mode == "shared"
            assert tuple(row.tid for row in sample.tasks) == tuple(sorted((pid, tid)))
            assert all(row.ppid == os.getpid() and not row.dead for row in sample.tasks)
            assert source._LinuxFdRow(_SLOT, original) in sample.table
            outcome = "SAMPLE_ACCEPTED"

        if mode == "filesystem-credentials":
            head, sibling = _fixture_task(leader, pid, pid), _fixture_task(worker, tid, pid)
            assert head.uids == head.gids == (0, 0, 0, 0)
            assert sibling.uids == (0, 0, 0, _RELATED_UID)
            assert sibling.gids == (0, 0, 0, _RELATED_GID)
            assert _account_matches((head, sibling), _RELATED_UID)
            assert not _account_matches((head,), _RELATED_UID)
        elif mode in {"different-object", "leader-exit"}:
            assert source._linux_stat_identity((worker / "fd" / str(_SLOT)).stat()) == original
            if mode == "different-object":
                assert source._linux_stat_identity((leader / "fd" / str(_SLOT)).stat()) == noise

        assert child.poll() is None
        _write_control(child, _RELEASE)
        assert _wait_output(child) == b""
    return outcome


def _self_snapshot(inventory: int, expected: frozenset[int], batches: list[int]) -> tuple[source._LinuxFdRow, ...]:
    """沿已持 inventory 核对 expected 数字槽，记录批次并拒绝未知描述符。"""
    actual = source._linux_getdents64

    def trace(fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
        """记录同一个 fd 上 buffer 的原生读取大小，传播原错误。"""
        size = actual(fd, buffer)
        batches.append(size)
        return size

    with patch.object(source, "_linux_getdents64", side_effect=trace):
        slots = source._linux_read_numeric_directory(inventory, limit=_FD_LIMIT, allow_zero=True, controls=_controls())
    assert frozenset(slots) == expected
    return tuple(source._linux_slot_stat(inventory, slot, _controls()) for slot in slots)


def _self_fixture(workspace: Path) -> None:
    """核对自有合成 FD 的两轮原生快照与临时副本，失败时抛断言。"""
    assert all(stat_module.S_ISFIFO(os.fstat(fd).st_mode) for fd in _STDIO)
    pid = os.getpid()
    print(f"READY {pid} {pid}", flush=True)
    assert sys.stdin.buffer.readline() == _RELEASE
    with source._linux_holding() as handles:
        controls = _controls()
        root, _ = source._linux_proc_root(handles, controls)
        own, _ = source._linux_open_proc_slot(
            handles, root, str(pid), controls, directory=True, code="PROCFS_UNVERIFIED",
        )
        inventory, _ = source._linux_open_proc_slot(
            handles, own, "fd", controls, directory=True, code="FD_UNREADABLE",
        )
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
        with unittest.TestCase().assertRaisesRegex(source._LinuxTaskSourceError, "^FD_GONE$"):
            source._linux_slot_stat(inventory, next(iter(transient)), controls)
        batches_b: list[int] = []
        second = _self_snapshot(inventory, expected, batches_b)
        assert len(batches_a) >= 3 and batches_a[-1] == batches_b[-1] == 0
        assert batches_a == batches_b and all(size > 0 for size in batches_a[:-1])
        assert {entry.number for entry in first} == expected
        assert first == second
        assert source._linux_slot_stat(inventory, inventory, controls).stat_identity == source._linux_stat_identity(os.fstat(inventory))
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


def _fixture_fd_identity(info: os.stat_result) -> source._LinuxTaskIdentity:
    """由独立 stat 结果投影已知合成对象的九项原生字段，无额外 I/O。"""
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid,
        info.st_gid, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def _self_task_parent_table(directory: Path) -> tuple[source._LinuxFdRow, ...]:
    """仅由独立合成父进程读取已暂停子线程的完整 FD 表，槽或 stat 失配时拒绝。"""
    names = os.listdir(directory)
    assert all(name.isascii() and name.isdigit() and str(int(name)) == name for name in names)
    return tuple(
        source._LinuxFdRow(number, _fixture_fd_identity((directory / str(number)).stat()))
        for number in sorted(map(int, names))
    )


def _self_task_table_digest(table: tuple[source._LinuxFdRow, ...]) -> bytes:
    """为私有父子夹具管道编码完整表的摘要，无 I/O。"""
    rows = [(entry.number, entry.stat_identity) for entry in table]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("ascii")).hexdigest().encode("ascii")


def _self_task_read_control(size: int) -> bytes:
    """有界读取独立父进程一次送达的固定长度控制，无新建 FD。"""
    poll = select.poll()
    poll.register(0, select.POLLIN)
    assert poll.poll(int(_READY_SECONDS * 1000))
    control = os.read(0, size + 1)
    assert len(control) == size and control.endswith(b"\n")
    return control


def _self_task_receive(oracle: socket.socket, size: int) -> bytes:
    """在固定期限读满一条已知尺寸的 oracle 帧，EOF 或超期拒绝。"""
    deadline = monotonic() + _READY_SECONDS
    frame = bytearray()
    while len(frame) < size:
        remaining = deadline - monotonic()
        assert remaining > 0
        oracle.settimeout(remaining)
        chunk = oracle.recv(size - len(frame))
        assert chunk
        frame.extend(chunk)
    return bytes(frame)


def _self_task_ask_parent(oracle: socket.socket) -> tuple[bytes, bytes]:
    """暂停自有扫描，等待独立父进程的两个固定长度摘要，无新建 FD。"""
    oracle.settimeout(_READY_SECONDS)
    oracle.sendall(_SELF_TASK_PHASE)
    frame = _self_task_receive(oracle, _SELF_TASK_FRAME_SIZE)
    assert frame.endswith(b"\n")
    leader, worker = frame[:-1].split(b" ")
    assert len(leader) == len(worker) == 64
    return leader, worker


def _check_self_task_body(
    *, mode: _SelfTaskMode, worker: int, ambient: frozenset[int], replacement: int,
    split_files: Callable[[], None], oracle: socket.socket,
) -> None:
    """从实际调用者执行私有生产入口，验证原生时序、原始表和计费，失配时拒绝。"""
    pid, caller = os.getpid(), get_native_id()
    assert caller == (worker if mode == "stable" else pid)
    source_pid = Path(_PROC) / str(pid) / "task"
    assert not _fixture_task(source_pid / str(pid), pid, pid).dead
    raw_slots = (_STDIO | ambient)
    held_allowance = _META_HELD_ALLOWANCE + 8
    budget = source._StrictProcessReadBudgetV1(available_held_fds=held_allowance)
    start_visits = budget.remaining_descriptor_visits
    tracker = _MetadataFdTracker()
    sample_once = source._linux_sample
    open_observer = source._linux_open_metadata_observer
    owned_dup2 = os.dup2
    observed_names: list[bool] = []
    slot_counts: list[int] = []
    actual_tids: list[int] = []
    stable_table: list[tuple[source._LinuxFdRow, ...]] = []
    sample_entries = 0
    checkpoints = _controls()

    def observer_witness(
        handles: list[int], root: int, observer_pid: int, controls: source._LinuxCheckpoint,
        *, before: source._LinuxMetadataObserver | None = None,
    ) -> source._LinuxMetadataObserver:
        """运行真实 observer witness 并独立检查 fresh/原 fdinfo 所属 TID。"""
        observed = open_observer(handles, root, observer_pid, controls, before=before)
        assert (observed.pid, observed.tid, get_native_id()) == (pid, caller, caller)
        assert _fixture_fd_identity(os.fstat(observed.info))[:2] == _fixture_fd_identity(
            (source_pid / str(caller) / "fdinfo").stat(),
        )[:2]
        observed_names.append(before is not None)
        return observed

    def run_sample(
        target: int,
        read: Callable[[], tuple[source._LinuxTaskRow, ...]],
        scan: Callable[[source._LinuxTaskRow, int], tuple[source._LinuxFdRow, ...]],
        controls: source._LinuxCheckpoint,
    ) -> source._LinuxTaskSample:
        """在真实预持完成后协调 oracle 和变更，再执行真实双轮比较。"""
        nonlocal sample_entries
        sample_entries += 1
        assert target == pid and budget.available_held_fds == 0
        expect_slots = raw_slots | tracker.live
        assert not raw_slots.intersection(tracker.live)
        operations = (tracker.opened, tracker.closed)
        expected = _self_task_ask_parent(oracle)
        if mode == "split":
            split_files()
            expected = _self_task_ask_parent(oracle)

        def observed_scan(row: source._LinuxTaskRow, remaining: int) -> tuple[source._LinuxFdRow, ...]:
            """执行实扫并逐项对齐独立父 oracle、所有 FD 和本轮实际计费。"""
            before = budget.remaining_descriptor_visits
            result = scan(row, remaining)
            if not actual_tids:
                assert row.tid == pid
            assert row.tid in (pid, worker)
            assert {entry.number for entry in result} == expect_slots
            assert _self_task_table_digest(result) == expected[row.tid == worker]
            assert budget.remaining_descriptor_visits == before - 3 * len(result)
            assert (tracker.opened, tracker.closed) == operations
            actual_tids.append(row.tid)
            slot_counts.append(len(result))
            if mode == "stable":
                stable_table.append(result)
            return result

        def between_rounds() -> None:
            """仅在真实 A 扫描及 roster 复核完成后获取 B 的独立见证。"""
            nonlocal expected
            assert (tracker.opened, tracker.closed) == operations
            if len(actual_tids) == 2:
                assert mode != "split"
                if mode == "fd-drift":
                    owned_dup2(replacement, _SLOT, inheritable=False)
                expected = _self_task_ask_parent(oracle)

        return sample_once(pid, read, observed_scan, controls, recheck_metadata_view=between_rounds)

    with (
        patch("os.open", tracker.opening(os.open)),
        patch.object(source, "_linux_openat2_bytes", tracker.opening(source._linux_openat2_bytes)),
        patch.object(source, "_linux_pidfd_open", tracker.opening(source._linux_pidfd_open)),
        patch("os.close", tracker.closing),
        patch("os.dup", side_effect=AssertionError("unexpected descriptor duplicate")),
        patch("os.dup2", side_effect=AssertionError("unexpected descriptor duplicate")),
        patch.object(source, "_linux_open_metadata_observer", side_effect=observer_witness),
        patch.object(source, "_linux_sample", side_effect=run_sample),
    ):
        try:
            accepted = source._read_linux_self_task_source(controls=checkpoints, budget=budget)
        except source._LinuxTaskSourceError as error:
            assert mode != "stable" and error.code == _SELF_TASK_OUTCOMES[mode]
        else:
            assert mode == "stable" and caller != pid
            assert tuple(row.tid for row in accepted.tasks) == (pid, worker)
            assert stable_table == [accepted.table] * 4
            assert source._LinuxFdRow(_SLOT, _fixture_fd_identity(os.fstat(_SLOT))) in accepted.table
            assert os.fstat(_SLOT).st_nlink == 0
    assert sample_entries == 1 and observed_names == ([False, True] if mode == "stable" else [False])
    assert actual_tids == [pid, worker] * (1 if mode == "split" else 2)
    assert start_visits - budget.remaining_descriptor_visits == 3 * sum(slot_counts)
    assert budget.available_held_fds == held_allowance
    assert tracker.opened == tracker.closed and not tracker.live and 0 < tracker.peak <= held_allowance


def _self_task_child(workspace: Path, mode: _SelfTaskMode, oracle: socket.socket) -> None:
    """启动唯一自有合成 worker，控制 split 后释放复制表并有界回收。"""
    owned_dup2 = os.dup2
    with source._linux_holding() as handles:
        original = workspace / _ORIGINAL
        initial = os.open(original, _FILE_FLAGS)
        handles.append(initial)
        alternate = os.open(workspace / _NOISE, _FILE_FLAGS)
        handles.append(alternate)
        os.dup2(initial, _SLOT, inheritable=False)
        handles.append(_SLOT)
        original.unlink()
        assert os.fstat(_SLOT).st_nlink == 0
        ready, begin, split_done, stop = (Event() for _ in range(4))
        tids: list[int] = []
        failures: list[Exception] = []

        def split() -> None:
            """要求已存活的 worker 执行一次明确分叉，收到完成后继续实际扫描。"""
            assert mode == "split"
            begin.set()
            assert split_done.wait(_READY_SECONDS) and not failures

        def observe() -> None:
            """以真实 caller 运行正常入口并仅使用已开的两份合成数据文件。"""
            _check_self_task_body(
                mode=mode, worker=tids[0], ambient=frozenset(handles) | {oracle.fileno()}, replacement=alternate,
                split_files=split, oracle=oracle,
            )

        def worker_body() -> None:
            """稳定模式直接观察，分叉模式仅替换自己的既有目标槽并等待退出。"""
            tids.append(get_native_id())
            ready.set()
            try:
                assert begin.wait(_CHILD_WAIT)
                if stop.is_set():
                    return
                if mode == "stable":
                    observe()
                elif mode == "split":
                    assert _fixture_libc().unshare(_CLONE_FILES) == 0
                    owned_dup2(alternate, _SLOT, inheritable=False)
                    split_done.set()
                    assert stop.wait(_CHILD_WAIT)
            except Exception as error:
                failures.append(error)
            finally:
                split_done.set()

        worker = Thread(target=worker_body, daemon=True)
        worker.start()
        try:
            assert ready.wait(_READY_SECONDS) and len(tids) == 1 and tids[0] != os.getpid()
            print(f"READY {os.getpid()} {tids[0]}", flush=True)
            assert _self_task_read_control(len(_SELF_TASK_START)) == _SELF_TASK_START
            if mode == "stable":
                begin.set()
                worker.join(_CHILD_WAIT)
                assert not worker.is_alive()
            else:
                observe()
        finally:
            stop.set()
            begin.set()
            worker.join(_READY_SECONDS)
            assert not worker.is_alive()
        if failures:
            raise failures[0]
    print(_SELF_TASK_OUTCOMES[mode], flush=True)


def _run_native_self_task(workspace: Path, mode: _SelfTaskMode) -> str:
    """用独立自有父进程核对每轮完整 FD，并只接收预期固定回执。"""
    (workspace / _ORIGINAL).write_bytes(b"owned unlinked fixture")
    (workspace / _NOISE).write_bytes(b"owned non-target fixture")
    alternate = _fixture_fd_identity((workspace / _NOISE).stat())
    oracle, inherited = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    command = _metadata_command("--self-task-child", str(workspace), mode, str(inherited.fileno()))
    with oracle, inherited, _metadata_process(command, cwd=workspace, pass_fds=(inherited.fileno(),)) as child:
        inherited.close()
        assert child.stdout is not None
        pid, worker = _read_ready(child.stdout, child.pid)
        _write_control(child, _SELF_TASK_START)
        raw = Path(_PROC) / str(pid) / "task"
        first: tuple[source._LinuxFdRow, ...] = ()
        for phase in range(2):
            assert _self_task_receive(oracle, len(_SELF_TASK_PHASE)) == _SELF_TASK_PHASE
            leader_table = _self_task_parent_table(raw / str(pid) / "fd")
            worker_table = _self_task_parent_table(raw / str(worker) / "fd")
            assert child.poll() is None
            original_slot = next(entry for entry in leader_table if entry.number == _SLOT)
            if phase == 0:
                assert not (workspace / _ORIGINAL).exists() and original_slot.stat_identity[3] == 0
                assert original_slot.stat_identity[:2] != alternate[:2]
                assert leader_table == worker_table
                first = leader_table
            else:
                replacement = tuple(
                    source._LinuxFdRow(_SLOT, alternate) if entry.number == _SLOT else entry for entry in first
                )
                assert leader_table == (replacement if mode == "fd-drift" else first)
                assert worker_table == (first if mode == "stable" else replacement)
            frame = _self_task_table_digest(leader_table) + b" " + _self_task_table_digest(worker_table) + b"\n"
            assert len(frame) == _SELF_TASK_FRAME_SIZE
            oracle.settimeout(_READY_SECONDS)
            oracle.sendall(frame)
        expected = _SELF_TASK_OUTCOMES[mode]
        line = expected.encode("ascii") + b"\n"
        assert _wait_output(child, max_stdout=len(line)) == line
        return expected


def _native_self_task() -> None:
    """用固定无特权身份运行三种 self task 情形，收尾后仅输出固定回执。"""
    _native_preflight(unprivileged=True)
    with TemporaryDirectory(prefix="dayu-p3-self-task-") as tmp:
        workspace = Path(tmp)
        cases: tuple[_SelfTaskMode, ...] = ("stable", "split", "fd-drift")
        results = {mode: _run_native_self_task(workspace, mode) for mode in cases}
    assert not workspace.exists()
    print(json.dumps({
        "cases": results, "case_count": len(cases), "nonleader_observer_verified": True,
        "synthetic_only": True, "processes_reaped": True, "temporary_root_removed": True,
    }, sort_keys=True), flush=True)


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


def _native_unprivileged() -> None:
    """以约定的无特权账户执行本进程的自有子进程用例，失配时拒绝。"""
    _native_preflight(unprivileged=True)
    with TemporaryDirectory(prefix="dayu-p3-unprivileged-") as tmp:
        workspace = Path(tmp)
        (workspace / _ORIGINAL).write_bytes(b"synthetic original")
        (workspace / _NOISE).write_bytes(b"synthetic alternate")
        outcome = _run_task_fixture("shared", workspace)
    assert not workspace.exists() and outcome == "SAMPLE_ACCEPTED"
    ids = _UNPRIVILEGED_ID
    print(json.dumps({
        "case": outcome, "uids": [ids] * 3, "gids": [ids] * 3, "supplementary_groups": [],
        "effective_capabilities": 0, "synthetic_only": True,
        "processes_reaped": True, "temporary_root_removed": True,
    }, sort_keys=True), flush=True)


def _verify_mount_boundary(pid: int, leaf: Path, graft: Path) -> None:
    """在夹具命名空间替换自有进程的 leaf，核对拒绝及卸载后的原身份。"""
    original, replacement = leaf.stat(), graft.stat()
    assert (original.st_dev, original.st_ino) != (replacement.st_dev, replacement.st_ino)
    try:
        subprocess.run(
            ["/bin/mount", "--bind", str(graft), str(leaf)],
            check=True, stdin=subprocess.DEVNULL, timeout=_REAP_SECONDS, env=_CONTROLLED_ENV,
        )
        mounted = leaf.stat()
        assert (mounted.st_dev, mounted.st_ino, stat_module.S_IFMT(mounted.st_mode)) == (
            replacement.st_dev, replacement.st_ino, stat_module.S_IFMT(replacement.st_mode),
        )
        # 即使挂载源是真实 procfs 常规文件，读取也会在跨挂载的 openat2 被阻止。
        with unittest.TestCase().assertRaisesRegex(source._LinuxTaskSourceError, "^PROCFS_UNVERIFIED$"):
            source._read_linux_task_source(pid=pid, controls=_controls())
    finally:
        # 命令可能在内核完成 bind 后超时，也要按叶身份判定并解除该次挂载。
        current = leaf.stat()
        if (current.st_dev, current.st_ino) != (original.st_dev, original.st_ino):
            assert (current.st_dev, current.st_ino) == (replacement.st_dev, replacement.st_ino)
            subprocess.run(
                ["/bin/umount", str(leaf)],
                check=True, stdin=subprocess.DEVNULL, timeout=_REAP_SECONDS, env=_CONTROLLED_ENV,
            )
            restored = leaf.stat()
            assert (restored.st_dev, restored.st_ino) == (original.st_dev, original.st_ino)


def _enter_private_mount_namespace() -> None:
    """为本夹具新建挂载命名空间并切断传播，失配时拒绝后续挂载。"""
    own_mount_namespace = Path("/proc/self/ns/mnt")
    original = own_mount_namespace.stat()
    if _fixture_libc().unshare(_CLONE_NEWNS) != 0:
        raise source._LinuxTaskSourceError("PROCFS_UNVERIFIED")
    current = own_mount_namespace.stat()
    if (current.st_dev, current.st_ino) == (original.st_dev, original.st_ino):
        raise source._LinuxTaskSourceError("PROCFS_UNVERIFIED")
    subprocess.run(
        ["/bin/mount", "--make-rprivate", "/"],
        check=True, stdin=subprocess.DEVNULL, timeout=_REAP_SECONDS, env=_CONTROLLED_ENV,
    )
    mountinfo = Path("/proc/self/mountinfo").read_bytes().splitlines()
    if not mountinfo or any(
        field.startswith((b"shared:", b"master:"))
        for mount in mountinfo for field in mount.partition(b" - ")[0].split()[6:]
    ):
        raise source._LinuxTaskSourceError("PROCFS_UNVERIFIED")


def _native_mount_boundary() -> None:
    """在本夹具新建的私有挂载命名空间核对叶拒绝及资源回收。"""
    _native_preflight()
    _enter_private_mount_namespace()
    with TemporaryDirectory(prefix="dayu-p3-mount-boundary-") as tmp:
        workspace = Path(tmp)
        (workspace / _ORIGINAL).write_bytes(b"synthetic original")
        fifo = workspace / _NOISE
        os.mkfifo(fifo, 0o600)
        with _owned_child("shared", workspace) as child:
            assert child.stdout is not None
            pid, _ = _read_ready(child.stdout, child.pid)
            task = Path(_PROC) / str(pid) / "task" / str(pid)
            observed = source._read_linux_task_source(pid=pid, controls=_controls())
            assert any(row.tid == pid for row in observed.tasks)

            _verify_mount_boundary(pid, task / "status", task / "stat")
            _verify_mount_boundary(pid, task / "status", fifo)
            assert child.poll() is None
            _write_control(child, _RELEASE)
            assert _wait_output(child) == b""
    assert not workspace.exists()
    print(json.dumps({
        "ordinary_proc_leaf_opened": True, "same_proc_filesystem_bind_rejected": True,
        "synthetic_fifo_bind_rejected": True, "processes_reaped": True, "temporary_root_removed": True,
    }, sort_keys=True), flush=True)


def _metadata_command(*arguments: str) -> tuple[str, ...]:
    """为固定合成模式构造无站点配置的 Python 命令，无外部 I/O。"""
    return (sys.executable, "-I", "-B", "-c", _BOOTSTRAP, str(_SOURCE_ROOT), str(_FIXTURE), *arguments)


@contextmanager
def _metadata_process(
    command: tuple[str, ...], *, cwd: Path = Path("/"), pass_fds: tuple[int, ...] = (),
) -> Iterator[subprocess.Popen[bytes]]:
    """从空环境启动合成命令，结束时有界回收，保留主异常。"""
    child = subprocess.Popen(
        command, cwd=cwd, env={}, close_fds=True, pass_fds=pass_fds, bufsize=0,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    failed = False
    try:
        yield child
    except BaseException:
        failed = True
        raise
    finally:
        _reap_child(child, primary_failure=failed)


def _metadata_target(workspace: Path, alternate: Path) -> None:
    """在合成目录持有文件和两线程，按固定管道协议允许 cwd 变更。"""
    with source._linux_holding() as handles:
        input_fd = os.open(workspace / _ORIGINAL, _FILE_FLAGS)
        handles.append(input_fd)
        os.dup2(input_fd, _SLOT, inheritable=False)
        handles.append(_SLOT)
        ready, finished = Event(), Event()
        tids: list[int] = []
        thread = Thread(target=_profile_worker, args=("shared", input_fd, finished, ready, tids), daemon=True)
        thread.start()
        try:
            assert ready.wait(_READY_SECONDS) and len(tids) == 1
            print(f"READY {os.getpid()} {tids[0]}", flush=True)
            control = sys.stdin.buffer.readline(_READY_BYTES)
            if control == _META_CHDIR:
                os.chdir(alternate)
                sys.stdout.buffer.write(_META_CHILD_READY)
                sys.stdout.buffer.flush()
                control = sys.stdin.buffer.readline(_READY_BYTES)
            assert control == _RELEASE
        finally:
            finished.set()
            thread.join(_READY_SECONDS)
        assert not thread.is_alive()


def _metadata_exec_target(replacement: Path) -> None:
    """等待一次管道命令后执行自有 ELF，控制协议错误时拒绝切换。"""
    assert os.write(1, _META_EXEC_READY) == len(_META_EXEC_READY)
    assert os.read(0, 1) == _META_EXEC
    os.execve(replacement, (str(replacement),), {})


def _read_metadata(
    pid: int, budget: source._StrictProcessReadBudgetV1 | None = None,
) -> source._LinuxProcessMetadataSample:
    """从真实局部元数据入口读取自有 PID，失败时传播固定观察错误。"""
    if budget is None:
        budget = source._StrictProcessReadBudgetV1()
    return source._read_linux_metadata_source(pid=pid, controls=_controls(), budget=budget)


def _read_metadata_with_fd_peak(
    pid: int, budget: source._StrictProcessReadBudgetV1,
) -> source._LinuxProcessMetadataSample:
    """原样执行实际元数据采集并核对同一次观察的真实持有容量。"""
    tracker = _MetadataFdTracker()
    with (
        patch("os.open", tracker.opening(os.open)),
        patch.object(source, "_linux_openat2_bytes", tracker.opening(source._linux_openat2_bytes)),
        patch.object(source, "_linux_pidfd_open", tracker.opening(source._linux_pidfd_open)),
        patch("os.close", tracker.closing),
    ):
        sample = _read_metadata(pid, budget)
    assert 0 < tracker.peak <= _META_HELD_ALLOWANCE and not tracker.live
    return sample


def _fixture_identity_digest(domain: bytes, fields: dict[str, str | int]) -> str:
    """独立计算给定的 BOOT 或 START 帧摘要，字段格式失配时抛异常。"""
    body = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("ascii")
    return hashlib.sha256(domain + b"\0" + len(body).to_bytes(4, "big") + body).hexdigest()


def _verify_native_identities(sample: source._LinuxProcessMetadataSample, pid: int, ppid: int) -> None:
    """从自有子进程及实际父的原生字段核对类型化身份，任何不符时拒绝。"""
    proc = Path(_PROC)
    boot_token = (proc / "sys/kernel/random/boot_id").read_bytes().removesuffix(b"\n").decode("ascii")
    btime = int(next(line.split()[1] for line in (proc / "stat").read_bytes().splitlines() if line.startswith(b"btime ")))
    hz = os.sysconf("SC_CLK_TCK")
    boot = _fixture_identity_digest(
        b"DAYU_F0_CORE_PROCESS_BOOT_V1", {"native_boot_token": boot_token, "os_family": "LINUX"},
    )
    for start, credentials, expected_pid in (
        (sample.start, sample.credentials, pid), (sample.parent.start, sample.parent.credentials, ppid),
    ):
        directory = proc / str(expected_pid)
        stat_fields = (directory / "stat").read_bytes().rsplit(b")", 1)[1].split()
        ticks = int(stat_fields[19])
        if expected_pid == pid:
            assert int(stat_fields[1]) == ppid
        created = (btime + ticks / hz).hex()
        expected_start = _fixture_identity_digest(
            b"DAYU_F0_CORE_PROCESS_START_V1",
            {"boot_identity_sha256": boot, "create_time_ieee754_hex": created, "os_family": "LINUX", "pid": expected_pid},
        )
        assert (start.os_family, start.pid, start.boot_identity_sha256) == ("LINUX", expected_pid, boot)
        assert (start.create_time_ieee754_hex, start.kernel_start_token, start.process_start_identity_sha256) == (
            created, f"LINUX_TICKS:{ticks}", expected_start,
        )
        status = (directory / "status").read_bytes().splitlines()
        uids = tuple(map(int, next(line for line in status if line.startswith(b"Uid:")).split()[1:]))
        gids = tuple(map(int, next(line for line in status if line.startswith(b"Gid:")).split()[1:]))
        assert (credentials.real_uid, credentials.effective_uid, credentials.saved_uid, credentials.fs_uid) == uids
        assert (credentials.real_gid, credentials.effective_gid, credentials.saved_gid, credentials.fs_gid) == gids


def _retained_start_bytes(sample: source._LinuxProcessMetadataSample) -> int:
    """按目标及父启动字段的字节计实际留存量，无 I/O。"""
    return sum(
        len(field.encode("ascii"))
        for start in (sample.start, sample.parent.start)
        for field in (
            start.os_family, start.boot_identity_sha256, start.create_time_ieee754_hex,
            start.kernel_start_token, start.process_start_identity_sha256,
        )
    )


def _check_native_self_metadata(
    *, mode: _SelfMetadataMode, ambient: frozenset[int], oracle: socket.socket, workspace: Path,
    change_cwd: Callable[[], None],
) -> None:
    """执行真实同次 self A/B，复证父、句柄窗口、完整 FD 和独立元数据。"""
    pid, caller, ppid = os.getpid(), get_native_id(), os.getppid()
    assert caller != pid and not _fixture_task(Path(_PROC) / str(pid), pid, pid).dead
    tasks = Path(_PROC) / str(pid) / "task"
    parent_path = Path(_PROC) / str(ppid)
    cwd = workspace / _SELF_METADATA_CWD
    staged = Path(sys.executable).resolve(strict=True)
    staged_info = _fixture_fd_identity(staged.stat())
    data = staged.read_bytes()
    assert data[:7] == b"\x7fELF\x02\x01\x01" and int.from_bytes(data[18:20], "little") == 183
    digest = hashlib.sha256(data).hexdigest()
    executable_size = len(data)
    assert executable_size == staged_info[6]
    available = _META_HELD_ALLOWANCE + 8
    budget = source._StrictProcessReadBudgetV1(available_held_fds=available)
    visits, exe_bytes = budget.remaining_descriptor_visits, budget.remaining_executable_bytes
    retained = budget.remaining_retained_metadata_bytes
    tracker = _MetadataFdTracker()
    parents: list[source._LinuxPidHold] = []
    observers: list[source._LinuxMetadataObserver] = []
    tables: list[tuple[source._LinuxFdRow, ...]] = []
    spent: list[int] = []
    root_checks: list[int] = []
    held: frozenset[int] | None = None
    raw_window = False
    rounds = 0
    rechecks = 0
    entries = 0
    read_count = 0
    terminal_exe = 0
    original_sample = source._linux_sample
    original_parent = source._linux_hold_pid
    original_observer = source._linux_open_metadata_observer
    original_root = source._linux_fresh_root
    original_executable = source._linux_metadata_executable
    original_reader = source._linux_read_executable
    original_exe_hold = source._linux_hold_executable

    def trace_open(opener: Callable[_OpenArguments, int]) -> Callable[_OpenArguments, int]:
        """保留正常 opener，同时禁止在原始 FD 窗口开启句柄。"""
        opened = tracker.opening(opener)

        def call(*args: _OpenArguments.args, **kwargs: _OpenArguments.kwargs) -> int:
            """在允许的阶段转发实际打开，拒绝窗口内的打开。"""
            assert not raw_window
            return opened(*args, **kwargs)

        return call

    def trace_close(fd: int) -> None:
        """只允许窗口外关闭，两个轮次完成前原锚不得被回收或复用。"""
        assert not raw_window and (held is None or fd not in held)
        tracker.closing(fd)

    def parent_hold(
        handles: list[int], root: int, target: int, controls: source._LinuxCheckpoint, *,
        code: source._LinuxTaskCode,
    ) -> source._LinuxPidHold:
        """保留真实 PID 获取并记录实际父的两个原生持有者。"""
        result = original_parent(handles, root, target, controls, code=code)
        if target == ppid:
            assert not entries and not parents
            assert _fixture_fd_identity(os.fstat(result.directory))[:2] == _fixture_fd_identity(parent_path.stat())[:2]
            parents.append(result)
        return result

    def observer(
        handles: list[int], root: int, target: int, controls: source._LinuxCheckpoint, *,
        before: source._LinuxMetadataObserver | None = None,
    ) -> source._LinuxMetadataObserver:
        """经真实原生核验登记当前非 leader，记录初次和唯一末次结果。"""
        result = original_observer(handles, root, target, controls, before=before)
        assert (target, result.pid, result.tid) == (pid, pid, caller)
        assert before is (observers[0] if observers else None)
        observers.append(result)
        return result

    def fresh_root(handles: list[int], scope: source._LinuxTaskScope, controls: source._LinuxCheckpoint) -> int:
        """只有真实 B 后允许唯一的 fresh root 核验。"""
        assert rounds == rechecks == 2 and not raw_window
        result = original_root(handles, scope, controls)
        root_checks.append(result)
        return result

    def executable(
        target: int, observer_fds: int, controls: source._LinuxCheckpoint, current_budget: source._StrictProcessReadBudgetV1,
        *, expected: source._LinuxTaskIdentity | None = None,
    ) -> tuple[source._LinuxTaskIdentity, str, source._LinuxExecutableArchitecture]:
        """确认 A/B 读取前使用当前 TID 的真实 fd 和 fdinfo 两个目录。"""
        assert observer_fds == observers[0].fds and current_budget is budget
        for name, handle in (("fd", observer_fds), ("fdinfo", observers[0].info)):
            info, path = os.fstat(handle), (tasks / str(caller) / name).stat()
            assert (info.st_dev, info.st_ino, stat_module.S_IFMT(info.st_mode)) == (
                path.st_dev, path.st_ino, stat_module.S_IFMT(path.st_mode),
            )
        assert not raw_window
        return original_executable(target, observer_fds, controls, current_budget, expected=expected)

    def read_exe(
        fd: int, size: int, controls: source._LinuxCheckpoint, current_budget: source._StrictProcessReadBudgetV1,
    ) -> tuple[str, source._LinuxExecutableArchitecture]:
        """逐轮实际读取已有普通 FD 的完整字节并核对合成 ELF 与费用。"""
        nonlocal read_count
        assert not raw_window and current_budget is budget and read_count == rounds
        assert size == executable_size and _fixture_fd_identity(os.fstat(fd)) == staged_info
        balance = budget.remaining_executable_bytes
        result = original_reader(fd, size, controls, current_budget)
        assert result == (digest, "ARM64") and budget.remaining_executable_bytes == balance - size
        read_count += 1
        return result

    def hold_exe(
        handles: list[int], target: int, controls: source._LinuxCheckpoint, *,
        expected: source._LinuxTaskIdentity | None,
    ) -> tuple[int, os.stat_result]:
        """正常保持每轮运行对象，并识别 B 后无内容读的唯一 O_PATH。"""
        nonlocal terminal_exe
        result = original_exe_hold(handles, target, controls, expected=expected)
        if rechecks == 2:
            assert expected == staged_info
            terminal_exe += 1
        return result

    def sample(
        target: int, read: Callable[[], tuple[source._LinuxTaskRow, ...]],
        scan: Callable[[source._LinuxTaskRow, int], tuple[source._LinuxFdRow, ...]],
        controls: source._LinuxCheckpoint, *,
        capture_metadata: Callable[[source._LinuxTaskRow], None],
        recheck_metadata_view: Callable[[], None],
    ) -> source._LinuxTaskSample:
        """原样走生产单次采样，包裹真实 capture、FD/roster 和时间回调。"""
        nonlocal entries, held, raw_window
        entries += 1
        assert target == pid and entries == 1 and len(parents) == len(observers) == 1
        held = frozenset(tracker.live)
        parent = parents[0]
        assert {parent.pidfd, parent.directory}.issubset(held)
        assert budget.available_held_fds == 0 and not ambient.intersection(held)
        parent_inodes = tuple(_fixture_fd_identity(os.fstat(fd))[:2] for fd in (parent.pidfd, parent.directory))
        expected: tuple[bytes, bytes] | None = None

        def capture(leader: source._LinuxTaskRow) -> None:
            """实际读取之后仅允许同一持有集，父端此时才取原始 FD 真值。"""
            nonlocal rounds, raw_window, expected
            assert leader.ppid == ppid and tracker.live == held
            openings, closings = tracker.opened, tracker.closed
            capture_metadata(leader)
            assert tracker.live == held and tracker.opened - openings == tracker.closed - closings > 0
            assert tuple(_fixture_fd_identity(os.fstat(fd))[:2] for fd in (parent.pidfd, parent.directory)) == parent_inodes
            rounds += 1
            raw_window = True
            expected = _self_task_ask_parent(oracle)

        def scan_row(row: source._LinuxTaskRow, remaining: int) -> tuple[source._LinuxFdRow, ...]:
            """实际逐线程核对完整父 oracle、精确已持集合与本次消耗。"""
            assert raw_window and expected is not None and held is not None and tracker.live == held
            balance = budget.remaining_descriptor_visits
            result = scan(row, remaining)
            assert {entry.number for entry in result} == _STDIO | ambient | held
            assert _self_task_table_digest(result) == expected[row.tid == caller]
            assert budget.remaining_descriptor_visits == balance - 3 * len(result)
            tables.append(result)
            spent.append(3 * len(result))
            return result

        def recheck() -> None:
            """转发真实时间复验，A 完成后才触发合成 cwd 变化。"""
            nonlocal rechecks, raw_window
            assert raw_window and len(tables) == 2 * rounds and tracker.live == held
            raw_window = False
            recheck_metadata_view()
            assert tracker.live == held
            rechecks += 1
            if mode == "cwd-drift" and rechecks == 1:
                change_cwd()
                oracle.settimeout(_READY_SECONDS)
                oracle.sendall(_SELF_METADATA_DRIFT)
                assert _self_task_receive(oracle, len(_SELF_METADATA_CONFIRM)) == _SELF_METADATA_CONFIRM

        try:
            return original_sample(target, read, scan_row, controls, capture_metadata=capture, recheck_metadata_view=recheck)
        finally:
            raw_window = False
            held = None

    with (
        patch("os.open", trace_open(os.open)),
        patch.object(source, "_linux_openat2_bytes", trace_open(source._linux_openat2_bytes)),
        patch.object(source, "_linux_pidfd_open", trace_open(source._linux_pidfd_open)),
        patch("os.close", trace_close),
        patch("os.dup", side_effect=AssertionError("unexpected descriptor duplicate")),
        patch("os.dup2", side_effect=AssertionError("unexpected descriptor duplicate")),
        patch.object(source, "_linux_hold_pid", side_effect=parent_hold),
        patch.object(source, "_linux_open_metadata_observer", side_effect=observer),
        patch.object(source, "_linux_fresh_root", side_effect=fresh_root),
        patch.object(source, "_linux_metadata_executable", side_effect=executable),
        patch.object(source, "_linux_read_executable", side_effect=read_exe),
        patch.object(source, "_linux_hold_executable", side_effect=hold_exe),
        patch.object(source, "_linux_sample", side_effect=sample),
    ):
        try:
            result = source._read_linux_self_metadata_source(controls=_controls(), budget=budget)
        except source.StrictProcessObservationErrorV1 as error:
            assert mode == "cwd-drift" and error.detail_code == "PROCESS_DRIFT" and error.pid == pid
            assert error.tid is None and error.fd is None
            assert rounds == rechecks == 1 and len(tables) == 2 and len(observers) == 1
            assert not root_checks and terminal_exe == 0 and budget.remaining_retained_metadata_bytes == retained
        else:
            assert mode == "stable" and rounds == rechecks == 2 and len(observers) == 2 and len(root_checks) == 1
            assert terminal_exe == 1 and tables == [result.task_source.table] * 4
            assert tuple(row.tid for row in result.task_source.tasks) == tuple(sorted((pid, caller)))
            assert result.cwd_path == cwd and result.metadata.cwd_vnode == _fixture_fd_identity(cwd.stat())
            assert (
                result.metadata.executable_vnode, result.metadata.executable_full_bytes_sha256,
                result.metadata.executable_architecture,
            ) == (staged_info, digest, "ARM64")
            assert budget.remaining_retained_metadata_bytes == retained - len(os.fsencode(cwd)) - _retained_start_bytes(result)
            _verify_native_identities(result, pid, ppid)
    assert entries == 1 and len(parents) == 1 and read_count == 2
    assert budget.remaining_executable_bytes == exe_bytes - 2 * executable_size
    assert budget.remaining_descriptor_visits == visits - sum(spent)
    assert tracker.opened == tracker.closed and not tracker.live and 0 < tracker.peak <= available
    assert budget.available_held_fds == available


def _self_metadata_child(workspace: Path, mode: _SelfMetadataMode, oracle: socket.socket) -> None:
    """由非 leader 调用正常入口，经独立存活 leader 控制 cwd 并有界收尾。"""
    with source._linux_holding() as handles:
        original = workspace / _ORIGINAL
        role_fd = os.open(original, _FILE_FLAGS)
        handles.append(role_fd)
        os.dup2(role_fd, _SLOT, inheritable=False)
        handles.extend((_SLOT, os.open(workspace / _NOISE, _FILE_FLAGS)))
        original.unlink()
        assert os.fstat(_SLOT).st_nlink == 0
        ready, begin, mutate, mutated = (Event() for _ in range(4))
        tids: list[int] = []
        failures: list[Exception] = []

        def change_cwd() -> None:
            """等待真实 leader 完成目录切换，无新增描述符。"""
            mutate.set()
            assert mutated.wait(_READY_SECONDS)
            assert Path.cwd() == workspace / _SELF_METADATA_CHANGED

        def worker_body() -> None:
            """发布 worker TID 后通过真实非 leader 自观测。"""
            tids.append(get_native_id())
            ready.set()
            try:
                assert begin.wait(_READY_SECONDS)
                _check_native_self_metadata(
                    mode=mode, ambient=frozenset(handles) | {oracle.fileno()}, oracle=oracle, workspace=workspace,
                    change_cwd=change_cwd,
                )
            except Exception as error:
                failures.append(error)
            finally:
                mutate.set()

        worker = Thread(target=worker_body, daemon=True)
        worker.start()
        try:
            assert ready.wait(_READY_SECONDS) and len(tids) == 1 and tids[0] != os.getpid()
            print(f"READY {os.getpid()} {tids[0]}", flush=True)
            assert _self_task_read_control(len(_SELF_TASK_START)) == _SELF_TASK_START
            begin.set()
            if mode == "cwd-drift":
                assert mutate.wait(_READY_SECONDS) and not failures
                os.chdir(workspace / _SELF_METADATA_CHANGED)
                mutated.set()
        finally:
            begin.set()
            mutated.set()
            worker.join(_CHILD_WAIT)
            assert not worker.is_alive()
        if failures:
            raise failures[0]
    print("SAMPLE_ACCEPTED" if mode == "stable" else "PROCESS_DRIFT", flush=True)


def _run_native_self_metadata(workspace: Path, executable: Path, mode: _SelfMetadataMode) -> str:
    """作为真实父提供 raw oracle 和 cwd 独立证据，仅接收固定结果。"""
    (workspace / _ORIGINAL).write_bytes(b"owned metadata role")
    (workspace / _NOISE).write_bytes(b"owned unrelated object")
    cwd, changed = workspace / _SELF_METADATA_CWD, workspace / _SELF_METADATA_CHANGED
    cwd.mkdir()
    changed.mkdir()
    oracle, inherited = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    command = _metadata_command("--self-metadata-child", str(workspace), mode, str(inherited.fileno()))
    command = (str(executable), *command[1:])
    with oracle, inherited, _metadata_process(command, cwd=cwd, pass_fds=(inherited.fileno(),)) as child:
        inherited.close()
        assert child.stdout is not None
        pid, worker = _read_ready(child.stdout, child.pid)
        proc = Path(_PROC) / str(pid)
        _write_control(child, _SELF_TASK_START)
        first: tuple[source._LinuxFdRow, ...] | None = None
        for _ in range(2 if mode == "stable" else 1):
            assert _self_task_receive(oracle, len(_SELF_TASK_PHASE)) == _SELF_TASK_PHASE
            assert (proc / "cwd").resolve(strict=True) == cwd
            assert _fixture_fd_identity((proc / "exe").stat()) == _fixture_fd_identity(executable.stat())
            assert _fixture_task(proc, pid, pid).ppid == os.getpid()
            leader_table = _self_task_parent_table(proc / "task" / str(pid) / "fd")
            worker_table = _self_task_parent_table(proc / "task" / str(worker) / "fd")
            slot = next(entry for entry in leader_table if entry.number == _SLOT)
            assert leader_table == worker_table and slot.stat_identity[3] == 0
            assert not (workspace / _ORIGINAL).exists()
            assert first is None or first == leader_table
            first = leader_table
            frame = _self_task_table_digest(leader_table) + b" " + _self_task_table_digest(worker_table) + b"\n"
            assert len(frame) == _SELF_TASK_FRAME_SIZE and child.poll() is None
            oracle.settimeout(_READY_SECONDS)
            oracle.sendall(frame)
        if mode == "cwd-drift":
            assert _self_task_receive(oracle, len(_SELF_METADATA_DRIFT)) == _SELF_METADATA_DRIFT
            assert (proc / "cwd").resolve(strict=True) == changed
            oracle.settimeout(_READY_SECONDS)
            oracle.sendall(_SELF_METADATA_CONFIRM)
        expected = "SAMPLE_ACCEPTED" if mode == "stable" else "PROCESS_DRIFT"
        line = expected.encode("ascii") + b"\n"
        assert _wait_output(child, max_stdout=len(line)) == line
        return expected


def _native_self_metadata() -> None:
    """运行两种无特权同次元数据合成情形，清理后输出固定 JSON。"""
    _native_preflight(unprivileged=True)
    with TemporaryDirectory(prefix="dayu-p3-self-metadata-") as tmp:
        workspace = Path(tmp)
        staged = workspace / "owned-observer"
        copyfile(Path(sys.executable).resolve(strict=True), staged)
        staged.chmod(0o700)
        cases: tuple[_SelfMetadataMode, ...] = ("stable", "cwd-drift")
        results = {}
        for mode in cases:
            case_root = workspace / mode
            case_root.mkdir()
            results[mode] = _run_native_self_metadata(case_root, staged, mode)
    assert not workspace.exists()
    print(json.dumps({
        "cases": results, "case_count": len(cases), "nonleader_observer_verified": True,
        "stable_parent_and_full_exe_verified": True, "raw_windows_clean": True,
        "synthetic_only": True, "processes_reaped": True, "temporary_root_removed": True,
    }, sort_keys=True), flush=True)


def _verify_metadata_target(
    child: subprocess.Popen[bytes], tid: int, observed: source._LinuxProcessMetadataSample, workspace: Path,
) -> None:
    """将返回的父子、时钟投影及双线程文件表与合成夹具的真值对齐。"""
    pid, ppid = child.pid, os.getpid()
    metadata = observed.metadata
    assert metadata.target == _fixture_task(Path(_PROC) / str(pid), pid, pid)
    assert metadata.parent == _fixture_task(Path(_PROC) / str(ppid), ppid, ppid)
    assert metadata.target.ppid == ppid and not metadata.target.dead and not metadata.parent.dead
    assert metadata.view.ticks_per_second == os.sysconf("SC_CLK_TCK")
    assert metadata.target_create_time_ieee754_hex == (
        metadata.view.boot_time + metadata.target.start_ticks / metadata.view.ticks_per_second
    ).hex()
    assert metadata.parent_create_time_ieee754_hex == (
        metadata.view.boot_time + metadata.parent.start_ticks / metadata.view.ticks_per_second
    ).hex()
    _verify_native_identities(observed, pid, ppid)
    assert tuple(row.tid for row in observed.task_source.tasks) == tuple(sorted((pid, tid)))
    assert source._LinuxFdRow(_SLOT, source._linux_stat_identity((workspace / _ORIGINAL).stat())) in (
        observed.task_source.table
    )


def _native_metadata_normal_and_deleted(workspace: Path) -> None:
    """用真实观测读 NFC cwd，并验证删除后两个候选路径都无法替代旧 inode。"""
    literal = workspace / "合成目录 (deleted)"
    literal.mkdir()
    budget = source._StrictProcessReadBudgetV1()
    descriptor_limit = budget.remaining_descriptor_visits
    held_limit = budget.available_held_fds
    retained_limit = budget.remaining_retained_metadata_bytes
    command = _metadata_command("--metadata-target", str(workspace), str(literal))
    with _metadata_process(command, cwd=literal) as child:
        assert child.stdout is not None
        _, tid = _read_ready(child.stdout, child.pid)
        assert tid != child.pid
        pre = _read_metadata_with_fd_peak(child.pid, budget)
        _verify_metadata_target(child, tid, pre, workspace)
        assert pre.cwd_path == literal
        assert pre.metadata.cwd_vnode == source._linux_stat_identity(literal.stat())
        assert pre.metadata.executable_vnode == source._linux_stat_identity(Path(sys.executable).stat())
        assert budget.available_held_fds == held_limit
        pre_retained = _retained_start_bytes(pre) + len(os.fsencode(literal))
        assert budget.remaining_retained_metadata_bytes == retained_limit - pre_retained
        slots = len(pre.task_source.table)
        assert budget.remaining_descriptor_visits == descriptor_limit - 2 * 2 * slots * 3
        old_device, old_ino, *_ = pre.metadata.cwd_vnode

        literal.rmdir()
        literal.mkdir()
        full_hint_collision = literal.with_name(literal.name + " (deleted)")
        full_hint_collision.mkdir()
        assert all(
            (candidate.stat().st_dev, candidate.stat().st_ino) != (old_device, old_ino)
            for candidate in (literal, full_hint_collision)
        )
        post = _read_metadata(child.pid, budget)
        anchored = (Path(_PROC) / str(child.pid) / "cwd").stat()
        assert anchored.st_nlink == 0
        assert (anchored.st_dev, anchored.st_ino) == (old_device, old_ino)
        assert post.cwd_path is None and post.metadata.cwd_vnode == source._linux_stat_identity(anchored)
        assert budget.remaining_retained_metadata_bytes == retained_limit - pre_retained - _retained_start_bytes(post)
        _write_control(child, _RELEASE)
        assert _wait_output(child) == b""


def _native_metadata_exe_replaced(workspace: Path) -> None:
    """替换运行文件的字面路径，核对旧对象身份、摘要和完整读取预算。"""
    executable, alternate = workspace / "owned-echo", workspace / "owned-replacement"
    copyfile("/usr/bin/cat", executable)
    copyfile("/usr/bin/false", alternate)
    executable.chmod(0o700)
    alternate.chmod(0o700)
    original = executable.stat()
    original_digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    replacement_digest = hashlib.sha256(alternate.read_bytes()).hexdigest()
    assert original_digest != replacement_digest
    budget = source._StrictProcessReadBudgetV1()
    with _metadata_process((str(executable),), cwd=workspace) as child:
        assert child.stdout is not None
        _write_control(child, _META_ECHO)
        assert _read_fixture_line(child.stdout, len(_META_ECHO)) == _META_ECHO
        before = _read_metadata(child.pid, budget)
        assert before.metadata.executable_full_bytes_sha256 == original_digest
        assert before.metadata.executable_architecture == "ARM64"
        available = budget.remaining_executable_bytes
        os.replace(alternate, executable)
        replacement = executable.stat()
        assert (original.st_dev, original.st_ino) != (replacement.st_dev, replacement.st_ino)
        observed = _read_metadata(child.pid, budget)
        live_exe = (Path(_PROC) / str(child.pid) / "exe").stat()
        assert live_exe.st_nlink == 0 and (live_exe.st_dev, live_exe.st_ino) == (original.st_dev, original.st_ino)
        assert observed.metadata.executable_vnode == source._linux_stat_identity(live_exe)
        assert observed.metadata.executable_full_bytes_sha256 == original_digest
        assert observed.metadata.executable_full_bytes_sha256 != replacement_digest
        assert observed.metadata.executable_architecture == "ARM64"
        assert budget.remaining_executable_bytes == available - 2 * original.st_size
        assert _wait_output(child) == b""


def _after_metadata_round_a(operation: Callable[[], None]) -> Callable[[source._LinuxMetadataCapture], None]:
    """包裹生产 post-A 视图复验，只在真实检查成功后扰动自有目标一次。"""
    recheck = source._LinuxMetadataCapture.recheck_view
    triggered = False

    def apply_once(capture: source._LinuxMetadataCapture) -> None:
        """先调用 capture 的原生复验，再注入第一次成功后的受控动作。"""
        nonlocal triggered
        recheck(capture)
        if not triggered:
            triggered = True
            operation()

    return apply_once


def _change_owned_cwd(child: subprocess.Popen[bytes], expected: Path) -> None:
    """由合成管道令 child 切换 cwd 后独立验证 inode，未确认时拒绝返回。"""
    assert child.stdout is not None
    _write_control(child, _META_CHDIR)
    assert _read_fixture_line(child.stdout, len(_META_CHILD_READY)) == _META_CHILD_READY
    new_cwd = (Path(_PROC) / str(child.pid) / "cwd").stat()
    target = expected.stat()
    assert (new_cwd.st_dev, new_cwd.st_ino) == (target.st_dev, target.st_ino)


def _native_metadata_cwd_drift(workspace: Path) -> None:
    """真实 A 通过后才改变 cwd，核对 B 拒绝并回收各受控引用。"""
    before, after = workspace / "before-cwd", workspace / "after-cwd"
    before.mkdir()
    after.mkdir()
    command = _metadata_command("--metadata-target", str(workspace), str(after))
    with _metadata_process(command, cwd=before) as child:
        assert child.stdout is not None
        _read_ready(child.stdout, child.pid)
        with (
            patch.object(
                source._LinuxMetadataCapture, "recheck_view",
                _after_metadata_round_a(lambda: _change_owned_cwd(child, after)),
            ),
            unittest.TestCase().assertRaisesRegex(source.StrictProcessObservationErrorV1, "^PROCESS_DRIFT$"),
        ):
            _read_metadata(child.pid)
        _write_control(child, _RELEASE)
        assert _wait_output(child) == b""


def _native_metadata_exec_drift(workspace: Path) -> None:
    """在真实 A 轮后切换同 PID 的运行对象，B 读前拒绝且只扣 A。"""
    replacement = workspace / "owned-exec-successor"
    copyfile("/usr/bin/cat", replacement)
    replacement.chmod(0o700)
    after = replacement.stat()
    budget = source._StrictProcessReadBudgetV1()
    available = budget.remaining_executable_bytes
    command = _metadata_command("--metadata-exec-target", str(replacement))
    with _metadata_process(command, cwd=workspace) as child:
        assert child.stdout is not None
        assert _read_fixture_line(child.stdout, len(_META_EXEC_READY)) == _META_EXEC_READY
        proc = Path(_PROC) / str(child.pid)
        before = (proc / "exe").stat()
        row = _fixture_task(proc, child.pid, child.pid)
        assert (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)

        def exec_after_a() -> None:
            """令自有目标替换映像后通过新映像回声和原生 inode 确认。"""
            assert child.stdout is not None
            _write_control(child, _META_EXEC)
            _write_control(child, _META_ECHO)
            assert _read_fixture_line(child.stdout, len(_META_ECHO)) == _META_ECHO
            live = (proc / "exe").stat()
            assert (live.st_dev, live.st_ino) == (after.st_dev, after.st_ino)
            assert _fixture_task(proc, child.pid, child.pid) == row
            assert child.poll() is None

        with (
            patch.object(source._LinuxMetadataCapture, "recheck_view", _after_metadata_round_a(exec_after_a)),
            unittest.TestCase().assertRaisesRegex(source.StrictProcessObservationErrorV1, "^EXE_SOURCE_MISMATCH$"),
        ):
            _read_metadata(child.pid, budget)
        assert budget.remaining_executable_bytes == available - before.st_size
        assert _wait_output(child) == b""


def _native_metadata_fd_graft() -> None:
    """在独立挂载命名空间绑入合成 fd 目录，验证真实入口在内容读取前拒绝。"""
    _native_preflight()
    _enter_private_mount_namespace()
    with TemporaryDirectory(prefix="dayu-p3-observer-fd-graft-") as tmp:
        workspace = Path(tmp)
        target = workspace / "synthetic-fd-directory"
        target.mkdir()
        thread = Path(_PROC) / str(os.getpid()) / "task" / str(get_native_id())
        slot = thread / "fd"
        original = slot.stat()
        bound = target.stat()
        with _metadata_process(("/usr/bin/cat",), cwd=workspace) as child:
            assert child.stdout is not None
            _write_control(child, _META_ECHO)
            assert _read_fixture_line(child.stdout, len(_META_ECHO)) == _META_ECHO
            try:
                subprocess.run(
                    ("/bin/mount", "--bind", str(target), str(slot)),
                    check=True, stdin=subprocess.DEVNULL, timeout=_REAP_SECONDS, env=_CONTROLLED_ENV,
                )
                graft = slot.stat()
                assert (graft.st_dev, graft.st_ino) == (bound.st_dev, bound.st_ino)
                with source._linux_holding() as fds:
                    fds.append(os.open(thread, _DIRECTORY_FLAGS))
                    with unittest.TestCase().assertRaises(OSError) as failure:
                        target_fd = source._linux_openat2(fds[0], "fd", _DIRECTORY_FLAGS)
                        fds.append(target_fd)
                    assert failure.exception.errno == errno.EXDEV
                budget = source._StrictProcessReadBudgetV1()
                available = budget.remaining_executable_bytes
                with (
                    patch.object(source, "_linux_read_executable", wraps=source._linux_read_executable) as read,
                    unittest.TestCase().assertRaisesRegex(
                        source.StrictProcessObservationErrorV1, "^PROCFS_DOMAIN_UNPROVEN$",
                    ),
                ):
                    _read_metadata(child.pid, budget)
                read.assert_not_called()
                assert budget.remaining_executable_bytes == available
            finally:
                current = slot.stat()
                if (current.st_dev, current.st_ino) == (bound.st_dev, bound.st_ino):
                    subprocess.run(
                        ("/bin/umount", str(slot)),
                        check=True, stdin=subprocess.DEVNULL, timeout=_REAP_SECONDS, env=_CONTROLLED_ENV,
                    )
            restored = slot.stat()
            assert (restored.st_dev, restored.st_ino) == (original.st_dev, original.st_ino)
            assert _wait_output(child) == b""
    assert not workspace.exists()


def _native_metadata_execute_only() -> None:
    """由无特权所有者执行只授执行位的合成 ELF，并核对读取拒绝和零内容计费。"""
    assert os.getuid() == os.geteuid() == _UNPRIVILEGED_ID
    assert os.getgid() == os.getegid() == _UNPRIVILEGED_ID and not os.getgroups()
    with TemporaryDirectory(prefix="dayu-p3-execute-only-") as tmp:
        workspace = Path(tmp)
        executable = workspace / "owned-execute-only"
        copyfile("/usr/bin/cat", executable)
        executable.chmod(0o700)
        with _metadata_process((str(executable),), cwd=workspace) as child:
            assert child.stdout is not None
            _write_control(child, _META_ECHO)
            assert _read_fixture_line(child.stdout, len(_META_ECHO)) == _META_ECHO
            before = _read_metadata(child.pid)
            executable.chmod(0o100)
            live = (Path(_PROC) / str(child.pid) / "exe").stat()
            assert (live.st_dev, live.st_ino) == before.metadata.executable_vnode[:2]
            assert stat_module.S_IMODE(live.st_mode) == 0o100
            budget = source._StrictProcessReadBudgetV1()
            available = budget.remaining_executable_bytes
            actual_open = os.open
            denied: list[int | None] = []
            reader_flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY

            def open_observed(name: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
                """透传真正的系统调用，记录数字 alias 普通打开的实际拒绝。"""
                try:
                    return actual_open(name, flags, mode, dir_fd=dir_fd)
                except PermissionError as error:
                    if flags == reader_flags and dir_fd is not None and name.isascii() and name.isdecimal():
                        denied.append(error.errno)
                    raise

            with (
                patch("os.open", side_effect=open_observed),
                patch.object(source, "_linux_read_executable", wraps=source._linux_read_executable) as read,
                unittest.TestCase().assertRaisesRegex(source.StrictProcessObservationErrorV1, "^EXE_UNPROVEN$"),
            ):
                _read_metadata(child.pid, budget)
            assert denied == [errno.EACCES]
            read.assert_not_called()
            assert budget.remaining_executable_bytes == available
            assert _wait_output(child) == b""
    assert not workspace.exists()


def _run_metadata_namespace(
    case: str, *, arguments: tuple[str, ...] = (), prefix: tuple[str, ...] = (), payload: bytes = b"",
) -> None:
    """运行子观察者并验证仅有预期的固定回执，超界或退出错误时拒绝。"""
    expected = _META_NS_CASES[case]
    command = (*prefix, *_metadata_command("--metadata-observer", case, *arguments))
    with _metadata_process(command) as observer:
        if payload:
            _write_control(observer, payload)
        assert _wait_output(observer, max_stdout=len(expected), timeout=_META_NAMESPACE_TIMEOUT) == expected


def _native_metadata_clock_view(workspace: Path) -> None:
    """在另一个测试 time namespace 观察同一自有目标，核对偏移与绝对时间。"""
    command = _metadata_command("--metadata-target", str(workspace), str(workspace))
    with _metadata_process(command, cwd=workspace) as target:
        assert target.stdout is not None
        _read_ready(target.stdout, target.pid)
        sample = _read_metadata(target.pid)
        _verify_native_identities(sample, target.pid, os.getpid())
        baseline = sample.metadata
        witness: _ClockViewWitness = {
            "boot_id": baseline.view.boot_id, "btime": baseline.view.boot_time,
            "time_namespace": baseline.view.time_namespace, "ticks_per_second": baseline.view.ticks_per_second,
            "ticks": baseline.target.start_ticks, "parent_ticks": baseline.parent.start_ticks,
            "target_create": baseline.target_create_time_ieee754_hex,
            "parent_create": baseline.parent_create_time_ieee754_hex, "parent_pid": os.getpid(),
            "boot_digest": sample.start.boot_identity_sha256,
            "target_start_digest": sample.start.process_start_identity_sha256,
            "parent_start_digest": sample.parent.start.process_start_identity_sha256,
        }
        payload = json.dumps(witness, sort_keys=True).encode("ascii") + b"\n"
        assert len(payload) <= _META_NAMESPACE_WIRE_LIMIT
        offset = str(_META_TIME_OFFSET)
        _run_metadata_namespace(
            "clock", arguments=(str(target.pid),), payload=payload,
            prefix=(_META_UNSHARE, "--time", "--fork", "--kill-child", "--monotonic", offset, "--boottime", offset),
        )
        _write_control(target, _RELEASE)
        assert _wait_output(target) == b""


def _metadata_nested_clock(pid: int) -> None:
    """用真实 metadata 在当前新 time namespace 验证固定协议内的合成见证。"""
    # 只接受所属父通过受控 stdin 发送的一行，回执不输出这些原生元数据。
    line = sys.stdin.buffer.readline(_META_NAMESPACE_WIRE_LIMIT + 1)
    assert len(line) <= _META_NAMESPACE_WIRE_LIMIT and line.endswith(b"\n")
    witness: _ClockViewWitness = json.loads(line)
    sample = _read_metadata(pid)
    observed = sample.metadata
    assert observed.view.boot_id == witness["boot_id"]
    assert observed.view.time_namespace != tuple(witness["time_namespace"])
    assert observed.view.ticks_per_second == witness["ticks_per_second"]
    assert observed.view.boot_time - witness["btime"] == -_META_TIME_OFFSET
    assert observed.target.start_ticks - witness["ticks"] == _META_TIME_OFFSET * witness["ticks_per_second"]
    assert observed.target_create_time_ieee754_hex == witness["target_create"]
    assert observed.parent_create_time_ieee754_hex == witness["parent_create"]
    assert observed.parent.tid == observed.target.ppid == witness["parent_pid"]
    _verify_native_identities(sample, pid, witness["parent_pid"])
    for start, earlier_digest, earlier_ticks in (
        (sample.start, witness["target_start_digest"], witness["ticks"]),
        (sample.parent.start, witness["parent_start_digest"], witness["parent_ticks"]),
    ):
        assert start.boot_identity_sha256 == witness["boot_digest"]
        assert start.process_start_identity_sha256 == earlier_digest
        assert start.kernel_start_token != f"LINUX_TICKS:{earlier_ticks}"


def _metadata_nested_pid_view(private: bool) -> None:
    """检查隔离 PID 视图下的真实路径，错挂载必须先于目标查找拒绝。"""
    assert os.getpid() == 1
    if not private:
        # 最大有符号值远高于该客体 pid_max，证明拒绝在任何目标查找前发生。
        with (
            patch.object(source, "_linux_pidfd_open", wraps=source._linux_pidfd_open) as opened,
            patch.object(source, "_linux_open_proc_slot", wraps=source._linux_open_proc_slot) as proc,
            unittest.TestCase().assertRaisesRegex(source.StrictProcessObservationErrorV1, "^PROCFS_DOMAIN_UNPROVEN$"),
        ):
            _read_metadata(_MAX_I31)
        opened.assert_not_called()
        assert all(entry.args[2] != str(_MAX_I31) for entry in proc.call_args_list)
        return
    with TemporaryDirectory(prefix="dayu-p3-private-pid-", dir=_META_OWNED_ROOT) as tmp:
        workspace = Path(tmp)
        (workspace / _ORIGINAL).write_bytes(b"synthetic metadata fixture")
        with _metadata_process(_metadata_command("--metadata-target", tmp, tmp), cwd=workspace) as child:
            assert child.stdout is not None
            _, tid = _read_ready(child.stdout, child.pid)
            observed = _read_metadata(child.pid)
            _verify_metadata_target(child, tid, observed, workspace)
            assert observed.metadata.parent.tid == 1
            _write_control(child, _RELEASE)
            assert _wait_output(child) == b""
    assert not workspace.exists()


def _metadata_adopted(read_fd: int) -> None:
    """通知已就绪并等待自有 subreaper 关闭管道，EOF 后正常退出。"""
    try:
        print(f"READY {os.getpid()} {get_native_id()}", flush=True)
        assert os.read(read_fd, 1) == b""
    finally:
        os.close(read_fd)


def _metadata_intermediate_parent(read_fd: int) -> None:
    """启动自有目标并将生命周期交给主观察者，以 EOF 触发确定的 reparent。"""
    target = subprocess.Popen(
        _metadata_command("--metadata-adopted", str(read_fd)),
        env={}, cwd="/", close_fds=True, pass_fds=(read_fd,),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
    )
    os.close(read_fd)
    handed_off = False
    try:
        assert target.stdout is not None
        pid, tid = _read_ready(target.stdout, target.pid)
        print(f"READY {pid} {tid}", flush=True)
        handed_off = True
        assert sys.stdin.buffer.read(1) == b""
    finally:
        if handed_off:
            assert target.stdout is not None
            target.stdout.close()
        else:
            _reap_child(target, primary_failure=True)


def _reap_adopted_target(pid: int, pidfd: int, *, primary_failure: bool) -> None:
    """在 pidfd 可读后回收确切自有目标，必要时只经 pidfd 终止。"""
    with selectors.DefaultSelector() as selector:
        selector.register(pidfd, selectors.EVENT_READ)
        if not selector.select(_REAP_SECONDS):
            send_signal = _fixture_libc().pidfd_send_signal
            send_signal.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint)
            send_signal.restype = ctypes.c_int
            assert send_signal(pidfd, signal.SIGKILL, None, 0) == 0
            assert selector.select(_REAP_SECONDS)
        waited, status = os.waitpid(pid, 0)
    assert waited == pid
    if not primary_failure:
        assert os.waitstatus_to_exitcode(status) == 0


def _adopt_metadata_target(
    parent: subprocess.Popen[bytes], proc: Path, pid: int, original: source._LinuxTaskRow,
) -> None:
    """在 A 轮核对全部通过后回收中间父并复核同一目标已迁父。"""
    assert _wait_output(parent) == b""
    current = _fixture_task(proc, pid, pid)
    assert original.ppid == parent.pid and current.ppid == os.getpid() != original.ppid
    assert current.start_ticks == original.start_ticks and not current.dead


def _metadata_nested_reparent() -> None:
    """以无特权 subreaper 在真实 A/B 边界触发迁父和固定拒绝。"""
    _native_preflight(unprivileged=True)
    prctl = _fixture_libc().prctl
    prctl.argtypes = (ctypes.c_int,) + (ctypes.c_ulong,) * 4
    prctl.restype = ctypes.c_int
    assert prctl(_META_PR_SET_SUBREAPER, 1, 0, 0, 0) == 0
    read_fd, write_fd = os.pipe()
    pidfd: int | None = None
    adopted_pid: int | None = None
    failed = False
    try:
        with _metadata_process(_metadata_command("--metadata-parent", str(read_fd)), pass_fds=(read_fd,)) as parent:
            assert parent.stdout is not None
            pid, tid = _read_ready(parent.stdout, None)
            assert pid == tid and pid > 1 and pid not in (os.getpid(), parent.pid)
            adopted_pid, pidfd = pid, source._linux_pidfd_open(pid)
            target = Path(_PROC) / str(pid)
            original = _fixture_task(target, pid, pid)
            with (
                patch.object(
                    source._LinuxMetadataCapture, "recheck_view",
                    _after_metadata_round_a(lambda: _adopt_metadata_target(parent, target, pid, original)),
                ),
                unittest.TestCase().assertRaisesRegex(source.StrictProcessObservationErrorV1, "^PROCESS_DRIFT$"),
            ):
                _read_metadata(pid)
            assert parent.returncode == 0
    except BaseException:
        failed = True
        raise
    finally:
        os.close(read_fd)
        os.close(write_fd)
        if pidfd is not None and adopted_pid is not None:
            try:
                _reap_adopted_target(adopted_pid, pidfd, primary_failure=failed)
            finally:
                os.close(pidfd)


def _metadata_observer(case: str, arguments: tuple[str, ...]) -> None:
    """执行固定子观察模式并只传递无身份的固定回执。"""
    if case == "clock":
        (pid,) = arguments
        _metadata_nested_clock(int(pid))
    else:
        assert not arguments
        if case in ("pid-inherited", "pid-private"):
            _metadata_nested_pid_view(private=case == "pid-private")
        elif case == "reparent":
            _metadata_nested_reparent()
        elif case == "fd-graft":
            _native_metadata_fd_graft()
        elif case == "execute-only":
            _native_metadata_execute_only()
        else:
            raise AssertionError("unsupported metadata observer case")
    sys.stdout.buffer.write(_META_NS_CASES[case])
    sys.stdout.buffer.flush()


def _native_metadata() -> None:
    """运行同一原生元数据入口的隔离合成场景，所有合成资源回收后输出。"""
    _native_preflight()
    with TemporaryDirectory(prefix="dayu-p3-metadata-", dir=_META_OWNED_ROOT) as temp:
        workspace = Path(temp)
        (workspace / _ORIGINAL).write_bytes(b"synthetic metadata fixture")
        _native_metadata_normal_and_deleted(workspace)
        _native_metadata_exe_replaced(workspace)
        _native_metadata_clock_view(workspace)
        _native_metadata_cwd_drift(workspace)
        _native_metadata_exec_drift(workspace)
    assert not workspace.exists()
    common = (_META_UNSHARE, "--pid", "--fork", "--kill-child")
    _run_metadata_namespace("pid-inherited", prefix=common)
    _run_metadata_namespace("pid-private", prefix=(*common, "--mount", "--propagation", "private", "--mount-proc"))
    unprivileged = ("/usr/bin/setpriv", "--reuid=65534", "--regid=65534", "--clear-groups")
    _run_metadata_namespace("reparent", prefix=unprivileged)
    _run_metadata_namespace("fd-graft")
    _run_metadata_namespace("execute-only", prefix=unprivileged)
    cases = {
        "native_view_and_nfc_cwd": "SAMPLE_ACCEPTED",
        "deleted_cwd_keeps_original_vnode": "SAMPLE_ACCEPTED",
        "replaced_exe_keeps_running_vnode": "SAMPLE_ACCEPTED",
        "stable_alternate_clock_view": "SAMPLE_ACCEPTED",
        "inherited_proc_view": "PROCFS_DOMAIN_UNPROVEN",
        "private_proc_view": "SAMPLE_ACCEPTED",
        "cwd_changes_between_rounds": "PROCESS_DRIFT",
        "parent_changes_between_rounds": "PROCESS_DRIFT",
        "executable_changes_between_rounds": "EXE_SOURCE_MISMATCH",
        "observer_fd_graft": "PROCFS_DOMAIN_UNPROVEN",
        "execute_only_executable": "EXE_UNPROVEN",
    }
    print(json.dumps({
        "cases": cases, "case_count": len(cases), "synthetic_only": True,
        "processes_reaped": True, "temporary_root_removed": True,
        "typed_target_and_parent_identities_verified": True,
        "stable_start_digest_with_view_local_ticks": True,
    }, sort_keys=True), flush=True)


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
            with self.subTest(packet=packet), self.assertRaisesRegex(source._LinuxTaskSourceError, "^FD_FORMAT_INVALID$"):
                _parse_dirents(packet, allow_zero=False)

    def test_first_dirent_cannot_swallow_an_adjacent_slot(self) -> None:
        """先接受相邻记录及非零 padding，再拒绝吞并后续记录的对齐长度。"""
        first, second = _record(b"2"), _record(b"3")
        self.assertEqual(_parse_dirents(first + second, allow_zero=False), (2, 3))
        _, _, _, kind = _DIRENT.unpack_from(first)
        inflated = _DIRENT.pack(1, -17, len(first) + len(second), kind) + first[_DIRENT.size:]
        with self.assertRaisesRegex(source._LinuxTaskSourceError, "^FD_FORMAT_INVALID$"):
            _parse_dirents(inflated + second, allow_zero=False)

    def test_short_batches_continue_to_actual_eof(self) -> None:
        """用非满短批和真实零返回分别验证排序、seek 和 EOF。"""
        packets = iter((_record(b"7"), _record(b"2"), b""))

        def read(_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
            """写入下一合成批给 buffer 并返回其长度，穷尽时抛异常。"""
            packet = next(packets)
            buffer[:len(packet)] = packet
            return len(packet)

        with patch("os.lseek", return_value=0) as seek, patch.object(source, "_linux_getdents64", side_effect=read) as native:
            self.assertEqual(source._linux_read_numeric_directory(8, limit=2, allow_zero=False, controls=_controls()), (2, 7))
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
                patch.object(source, "_linux_getdents64", return_value=size),
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"),
            ):
                source._linux_read_numeric_directory(8, limit=2, allow_zero=allow_zero, controls=_controls())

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
                patch.object(source, "_linux_getdents64", side_effect=read),
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"),
            ):
                source._linux_read_numeric_directory(8, limit=1, allow_zero=False, controls=_controls())

    def test_status_and_stat_agree_on_identity_and_allow_scheduler_changes(self) -> None:
        """接受 comm 的括号、未变身份和不同瞬时状态，保留第四项凭据。"""
        task = source._linux_parse_task(*_task_fixture(uids=b"0 0 0 65020", gids=b"0 0 0 65021"),
                           expected_tid=12, expected_tgid=12)
        self.assertEqual(task, source._LinuxTaskRow(12, 12, 5, 12345, (0, 0, 0, 65020), (0, 0, 0, 65021), False))
        self.assertNotIn(_RELATED_UID, task.uids[:3])
        self.assertTrue(_account_matches((task,), _RELATED_UID))
        self.assertFalse(_account_matches((task,), _RELATED_GID))

    def test_both_task_sources_reject_states_outside_linux_68_profile(self) -> None:
        """分别向 status 和 stat 注入非选定 profile 状态码。"""
        for state in (b"W", b"K", b"x", b"Q", b"RR"):
            for status_state, stat_state in ((state, b"S"), (b"S", state)):
                with (
                    self.subTest(status=status_state, stat=stat_state),
                    self.assertRaisesRegex(source._LinuxTaskSourceError, "^TASK_ROSTER_UNPROVEN$"),
                ):
                    source._linux_parse_task(*_task_fixture(status_state=status_state, stat_state=stat_state),
                                expected_tid=12, expected_tgid=12)

    def test_zombie_and_dead_states_are_detected_from_either_source(self) -> None:
        """任一来源的 Z 或 X 都使任务失去健康状态。"""
        for status_state, stat_state in ((b"Z", b"S"), (b"S", b"Z"), (b"X", b"S"), (b"S", b"X")):
            self.assertTrue(source._linux_parse_task(*_task_fixture(status_state=status_state, stat_state=stat_state),
                                        expected_tid=12, expected_tgid=12).dead)

    def test_all_four_credentials_are_required(self) -> None:
        """逐一拒绝两源凭据的少项、多项、溢出和非规范十进制。"""
        for values in (b"0 0 0", b"0 0 0 0 0", b"0 0 0 4294967296", b"0 0 0 00"):
            for uids, gids in ((values, b"0 0 0 0"), (b"0 0 0 0", values)):
                with self.subTest(uids=uids, gids=gids), self.assertRaisesRegex(
                    source._LinuxTaskSourceError, "^CREDENTIALS_UNPROVEN$",
                ):
                    source._linux_parse_task(*_task_fixture(uids=uids, gids=gids), expected_tid=12, expected_tgid=12)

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
                source._LinuxTaskSourceError, "^TASK_ROSTER_UNPROVEN$",
            ):
                source._linux_parse_task(first, second, expected_tid=12, expected_tgid=12)
        with self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_LIMIT$"):
            source._linux_parse_task(status.ljust(_METADATA_LIMIT + 1), proc_stat, expected_tid=12, expected_tgid=12)

    def test_roster_and_table_changes_map_to_their_exact_failure(self) -> None:
        """区分任务漂移、同轮 FD 表分叉和两轮 FD 表漂移。"""
        leader = source._LinuxTaskRow(12, 12, 5, 8, (0, 0, 0, 0), (0, 0, 0, 0), False)
        worker = source._LinuxTaskRow(13, 12, 5, 9, leader.uids, leader.gids, False)
        initial = (leader, worker)
        original, alternate = (source._LinuxFdRow(3, (1,)),), (source._LinuxFdRow(3, (2,)),)
        for rosters, tables, code in (
            ((initial, (leader,)), (original, original), "TASK_ROSTER_DRIFT"),
            ((initial,), (original, alternate), "TASK_FD_TABLE_DIVERGENT"),
            ((initial, initial, initial), (original, original, alternate, alternate), "FD_DRIFT"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"):
                source._linux_sample(12, Mock(side_effect=rosters), Mock(side_effect=tables), _controls())

    def test_credential_or_leader_failure_precedes_fd_scan(self) -> None:
        """对同 TID 集的凭据分叉和已死主线程拒绝扫描文件表。"""
        zeros: source._LinuxTaskIds = (0, 0, 0, 0)
        leader = source._LinuxTaskRow(12, 12, 5, 8, zeros, zeros, False)
        worker = source._LinuxTaskRow(13, 12, 5, 9, (0, 0, 0, _RELATED_UID), zeros, False)
        dead_leader = source._LinuxTaskRow(12, 12, 5, 8, zeros, zeros, True)
        scan = Mock()
        for rows, code in (
            ((leader, worker), "TASK_CREDENTIALS_DIVERGENT"),
            ((dead_leader, worker), "TASK_ROSTER_UNPROVEN"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"):
                source._linux_sample(12, Mock(return_value=rows), scan, _controls())
        scan.assert_not_called()

    def test_control_order_and_safe_errors(self) -> None:
        """核对取消优先、时钟规则和固定异常不保留底层原因。"""
        for cancellation_failure, epoch, now, code, calls in (
            (OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="synthetic"),
             _EPOCH, 1, "CANCELLED", (0, 0)),
            (RuntimeError("synthetic"), _EPOCH, 1, "CONTROL_FAILED", (0, 0)),
            (None, "invalid", 1, "CLOCK_INVALID", (1, 0)),
            (None, "b" * 64, 1, "CLOCK_EPOCH_DRIFT", (1, 0)),
            (None, _EPOCH, True, "CLOCK_INVALID", (1, 1)),
            (None, _EPOCH, 100, "DEADLINE_EXCEEDED", (1, 1)),
        ):
            with self.subTest(code=code):
                clock, cancellation = Mock(), Mock()
                clock.monotonic_epoch_identity_sha256.return_value = epoch
                clock.now_monotonic_ns.return_value = now
                cancellation.raise_if_cancelled.side_effect = cancellation_failure
                controls = source._LinuxTaskControls(100, _EPOCH, clock, cancellation)
                with self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$") as failure:
                    controls.check()
                self.assertIsNone(failure.exception.__context__)
                self.assertIsNone(failure.exception.__cause__)
                cancellation.raise_if_cancelled.assert_called_once_with()
                self.assertEqual(
                    (clock.monotonic_epoch_identity_sha256.call_count, clock.now_monotonic_ns.call_count), calls,
                )

    def test_unsupported_libc_query_is_fixed_and_post_cancel_has_priority(self) -> None:
        """未知 libc 配置键产生固定码，且同次后置取消优先于配置错误。"""
        for want_cancel, code in ((False, "ABI_UNSUPPORTED"), (True, "CANCELLED")):
            config = Mock(side_effect=ValueError("synthetic unknown libc configuration name"))
            cancellation = Mock()

            def check_after_query() -> None:
                """仅在本轮配置操作之后提交合成取消。"""
                if want_cancel and config.called:
                    raise OfficialLauncherEvidenceError(
                        OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="synthetic post-query",
                    )

            cancellation.raise_if_cancelled.side_effect = check_after_query
            controls = source._LinuxTaskControls(
                monotonic_ns() + _NATIVE_DEADLINE_NS, _EPOCH, _FixtureClock(), cancellation,
            )
            with (
                self.subTest(code=code), patch("sys.platform", "linux"), patch("os.getpid", return_value=11),
                patch("os.uname"), patch("os.confstr", config), patch("os.open") as opened,
                patch.object(source, "_linux_libc") as libc, patch.object(source, "_linux_pidfd_open") as pidfd,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$") as failure,
            ):
                source._read_linux_task_source(pid=12, controls=controls)
            config.assert_called_once_with("CS_GNU_LIBC_VERSION")
            self.assertIsNone(failure.exception.__context__)
            self.assertIsNone(failure.exception.__cause__)
            opened.assert_not_called()
            libc.assert_not_called()
            pidfd.assert_not_called()

    def test_mount_namespace_creation_failure_precedes_mount_and_child(self) -> None:
        """从旧命名空间拆分失败时，挂载命令和合成子进程均未启动。"""
        for outcome in (-1, 0):
            with (
                self.subTest(outcome=outcome), patch(f"{__name__}._native_preflight"),
                patch(f"{__name__}._fixture_libc") as libc, patch.object(Path, "stat", return_value=Mock()),
                patch("subprocess.run") as command, patch(f"{__name__}._owned_child") as child,
                self.assertRaisesRegex(source._LinuxTaskSourceError, "^PROCFS_UNVERIFIED$"),
            ):
                libc.return_value.unshare.return_value = outcome
                _native_mount_boundary()
            libc.return_value.unshare.assert_called_once_with(_CLONE_NEWNS)
            command.assert_not_called()
            child.assert_not_called()

    def test_partial_bind_before_timeout_is_unmounted(self) -> None:
        """模拟 bind 成功后命令超时，最后按已挂载叶身份解除并验证恢复。"""
        original = os.stat_result((stat_module.S_IFREG, 51, 8, 1, 0, 0, 0, 0, 0, 0))
        graft = os.stat_result((stat_module.S_IFIFO, 52, 9, 1, 0, 0, 0, 0, 0, 0))
        leaf, replacement = Path("/synthetic/proc/status"), Path("/synthetic/graft")
        timeout = subprocess.TimeoutExpired("synthetic bind", _REAP_SECONDS)
        for attached in (True, False):
            stats = (original, graft, graft, original) if attached else (original, graft, original)
            with (
                self.subTest(attached=attached), patch.object(Path, "stat", side_effect=stats) as probe,
                patch("subprocess.run", side_effect=(timeout, None)) as command,
                patch.object(source, "_read_linux_task_source") as read,
                self.assertRaises(subprocess.TimeoutExpired),
            ):
                _verify_mount_boundary(12, leaf, replacement)
            read.assert_not_called()
            self.assertEqual(probe.call_count, len(stats))
            expected = [["/bin/mount", "--bind", str(replacement), str(leaf)]]
            if attached:
                expected.append(["/bin/umount", str(leaf)])
            self.assertEqual([entry.args[0] for entry in command.call_args_list], expected)

    def test_malformed_input_and_full_self_do_not_open_proc(self) -> None:
        """核对非法输入无系统调用，自身目标在绑定或打开 proc 前拒绝。"""
        epoch = _EPOCH
        for pid, deadline, expected, code, calls in (
            (True, 10, epoch, "INPUT_INVALID", 0),
            (0, 10, epoch, "INPUT_INVALID", 0),
            (12, False, epoch, "INPUT_INVALID", 0),
            (12, 10, "bad", "INPUT_INVALID", 0),
            (12, 10, epoch, "SELF_UNPROVEN", 1),
        ):
            clock = Mock()
            clock.monotonic_epoch_identity_sha256.return_value = epoch
            clock.now_monotonic_ns.return_value = 1
            controls = source._LinuxTaskControls(deadline, expected, clock, Mock())
            with (
                self.subTest(code=code), patch("os.getpid", return_value=12) as getpid,
                patch.object(source, "_linux_libc") as libc, patch("os.open") as opened,
                patch.object(source, "_linux_pidfd_open") as pidfd,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"),
            ):
                source._read_linux_task_source(pid=pid, controls=controls)
            self.assertEqual(getpid.call_count, calls)
            libc.assert_not_called()
            opened.assert_not_called()
            pidfd.assert_not_called()

    def test_same_operation_post_cancel_overrides_native_failure(self) -> None:
        """同时注入底层失败和后置取消，只公开安全取消码。"""
        cancellation = Mock()
        cancellation.raise_if_cancelled.side_effect = (None, OfficialLauncherEvidenceError(
            OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="synthetic-control",
        ))
        controls = source._LinuxTaskControls(monotonic_ns() + _NATIVE_DEADLINE_NS, _EPOCH, _FixtureClock(), cancellation)
        operation = Mock(side_effect=OSError(errno.ENOENT, "synthetic-native"))
        with self.assertRaisesRegex(source._LinuxTaskSourceError, "^CANCELLED$") as failure:
            source._linux_native(controls, operation, code="FD_UNREADABLE", flavor="slot")
        operation.assert_called_once_with()
        self.assertIsNone(failure.exception.__context__)
        self.assertIsNone(failure.exception.__cause__)

    def test_post_control_registers_handle_before_cleanup(self) -> None:
        """模拟打开 FD 之后正好超时，已登记 FD 仍被关闭一次。"""
        clock = Mock()
        clock.monotonic_epoch_identity_sha256.return_value = _EPOCH
        clock.now_monotonic_ns.side_effect = (99, 100)
        controls = source._LinuxTaskControls(100, _EPOCH, clock, Mock())
        with patch("os.close") as close, self.assertRaisesRegex(source._LinuxTaskSourceError, "^DEADLINE_EXCEEDED$"):
            with source._linux_holding() as handles:
                source._linux_native(controls, lambda: 19, code="FD_UNREADABLE", register=handles.append)
        close.assert_called_once_with(19)
        self.assertEqual(clock.now_monotonic_ns.call_count, 2)

    def test_leaf_type_or_path_boundaries_precede_content_read(self) -> None:
        """在读取内容前分别拒绝非 ordinary 叶、跨挂载和符号链接。"""
        for err, expected in ((errno.EXDEV, "PROCFS_UNVERIFIED"), (errno.ELOOP, "PROCFS_UNVERIFIED"),
                              (errno.ENOSYS, "ABI_UNSUPPORTED"), (None, "PROCFS_UNVERIFIED")):
            with (
                self.subTest(err=err), patch.object(source, "_linux_openat2", return_value=12) as opener,
                patch("os.fstat") as native_stat, patch("os.read") as read, patch("os.close") as close,
            ):
                native_stat.return_value.st_mode = stat_module.S_IFIFO
                if err is not None:
                    opener.side_effect = OSError(err, "synthetic native source")
                with self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$") as failure:
                    source._linux_read_at(8, "status", _controls(), code="TASK_ROSTER_UNPROVEN")
            read.assert_not_called()
            self.assertIsNone(failure.exception.__context__)
            if err is None:
                close.assert_called_once_with(12)
            else:
                native_stat.assert_not_called()
                close.assert_not_called()

    def test_magic_link_rechecks_type_and_identity(self) -> None:
        """核对目标只在链接验证后访问，链接交换报 FD_DRIFT。"""
        before, target, changed = (Mock() for _ in range(3))
        before.st_mode = changed.st_mode = stat_module.S_IFLNK | 0o777
        before.st_dev = changed.st_dev = 4
        before.st_ino, changed.st_ino = 10, 11
        with patch("os.stat", side_effect=(before, target, changed)) as native:
            with self.assertRaisesRegex(source._LinuxTaskSourceError, "^FD_DRIFT$"):
                source._linux_slot_stat(8, 3, _controls())
        self.assertEqual([call.kwargs["follow_symlinks"] for call in native.call_args_list], [False, True, False])
        before.st_mode = stat_module.S_IFREG
        with patch("os.stat", return_value=before) as native:
            with self.assertRaisesRegex(source._LinuxTaskSourceError, "^FD_FORMAT_INVALID$"):
                source._linux_slot_stat(8, 3, _controls())
        native.assert_called_once_with("3", dir_fd=8, follow_symlinks=False)

    def test_descriptor_budget_is_reserved_before_each_slot(self) -> None:
        """在下一槽首次 metadata 访问前拒绝耗尽预算。"""
        expected = source._linux_parse_task(*_task_fixture(), expected_tid=12, expected_tgid=12)
        controls = _controls()
        with (
            patch.object(source, "_linux_open_proc_slot", return_value=(8, Mock())),
            patch.object(source, "_linux_task_at", return_value=expected),
            patch.object(source, "_linux_read_numeric_directory", return_value=(4, 5)),
            patch.object(source, "_linux_slot_stat", return_value=source._LinuxFdRow(4, (1,))) as entry,
            self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_LIMIT$"),
        ):
            source._linux_scan_table(7, controls, expected, remaining=5)
        entry.assert_called_once_with(8, 4, controls)

    def test_all_threads_consume_three_slots_of_budget_per_metadata_triplet(self) -> None:
        """两轮共享表也必须为每线程每个槽分别计费。"""
        leader = source._linux_parse_task(*_task_fixture(), expected_tid=12, expected_tgid=12)
        worker = source._linux_parse_task(*_task_fixture(tid=13), expected_tid=13, expected_tgid=12)
        row = source._LinuxFdRow(4, (1,))
        scan = Mock(return_value=(row,))
        sample = source._linux_sample(12, Mock(return_value=(leader, worker)), scan, _controls())
        self.assertEqual(sample.table, (row,))
        self.assertEqual([item.args[0].tid for item in scan.call_args_list], [12, 13, 12, 13])
        self.assertEqual([item.args[1] for item in scan.call_args_list], [131070, 131067, 131064, 131061])

    def test_final_controls_check_runs_after_all_native_resources_close(self) -> None:
        """完整观测的最后一次超期检查发生在成功关闭全部句柄之后。"""
        clock = Mock()
        clock.monotonic_epoch_identity_sha256.return_value = _EPOCH
        closed: list[int] = []
        controls = source._LinuxTaskControls(100, _EPOCH, clock, Mock())
        clock.now_monotonic_ns.side_effect = lambda: 100 if len(closed) == 8 else 99

        def open_root(handles: list[int], _controls: source._LinuxTaskControls) -> tuple[int, tuple[int, int]]:
            """登记合成根 FD 后返回身份，无异常。"""
            fd = 3 + len(handles)
            handles.append(fd)
            return fd, (51, 52)

        def open_slot(
            handles: list[int], _parent: int, _name: str, _controls: source._LinuxTaskControls, *,
            directory: bool, code: source._LinuxTaskCode,
        ) -> tuple[int, os.stat_result]:
            """登记合成 proc 目录 FD 并返回不变身份，无异常。"""
            assert directory and code
            fd = 3 + len(handles)
            handles.append(fd)
            return fd, os.stat_result((stat_module.S_IFDIR, 52, 51, 0, 0, 0, 0, 0, 0, 0))

        with (
            patch("os.getpid", return_value=11),
            patch.object(source, "_linux_profile"),
            patch.object(source, "_linux_proc_root", side_effect=open_root),
            patch.object(source, "_linux_open_proc_slot", side_effect=open_slot),
            patch.object(source, "_linux_pidfd_open", return_value=6),
            patch.object(source, "_linux_verify_pidfd"),
            patch.object(source, "_linux_sample", return_value=source._LinuxTaskSample((), ())),
            patch("os.close", side_effect=closed.append),
            self.assertRaisesRegex(source._LinuxTaskSourceError, "^DEADLINE_EXCEEDED$"),
        ):
            source._read_linux_task_source(pid=12, controls=controls)
        self.assertEqual(closed, [10, 9, 8, 7, 6, 5, 4, 3])

    def test_target_stat_errno(self) -> None:
        """核对数字槽 stat 的原生消失和无权读取映射。"""
        for number, code in (
            (errno.ENOENT, "FD_GONE"), (errno.ESRCH, "FD_GONE"), (errno.EACCES, "FD_UNREADABLE"),
        ):
            with (
                self.subTest(number=number), patch("os.stat", side_effect=OSError(number, "synthetic")) as native,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{code}$"),
            ):
                source._linux_slot_stat(8, 3, _controls())
            native.assert_called_once_with("3", dir_fd=8, follow_symlinks=False)

    def test_cleanup_closes_every_fd_and_preserves_primary_error(self) -> None:
        """中间一个 close 失败时仍关闭其余句柄，并保留原异常。"""
        for original, expected in ((None, "RESOURCE_CLOSE_FAILED"), ("FD_GONE", "FD_GONE")):
            with (
                self.subTest(original=original),
                patch("os.close", side_effect=(None, OSError(errno.EIO, "synthetic"), None)) as close,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"),
            ):
                with source._linux_holding() as handles:
                    handles.extend((3, 4, 5))
                    if original is not None:
                        raise source._LinuxTaskSourceError("FD_GONE")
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
                    with self.assertRaisesRegex(source._LinuxTaskSourceError, "^TASK_ROSTER_UNPROVEN$"):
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
                with self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_CLOSE_FAILED$"):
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
            with self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_CLOSE_FAILED$"):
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
            with self.subTest(payload=payload), self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_CLOSE_FAILED$"):
                _decode_self_output(payload)

    def test_owned_process_is_killed_only_if_running_and_always_reaped(self) -> None:
        """就绪失败后关闭已有传输，对自有运行进程终止并且仅有界等待一次。"""
        for exit_code in (None, 2):
            with self.subTest(exit_code=exit_code), patch("subprocess.Popen") as spawn:
                child = spawn.return_value
                child.poll.return_value = exit_code
                with self.assertRaisesRegex(source._LinuxTaskSourceError, "^TASK_ROSTER_UNPROVEN$"):
                    with _owned_child("shared", Path("/synthetic")):
                        raise source._LinuxTaskSourceError("TASK_ROSTER_UNPROVEN")
                child.wait.assert_called_once_with(timeout=_REAP_SECONDS)
                self.assertEqual(child.kill.call_count, int(exit_code is None))
                self.assertIs(spawn.call_args.kwargs["close_fds"], True)
                self.assertEqual(spawn.call_args.kwargs["stdout"], subprocess.PIPE)
                for stream in (child.stdin, child.stdout, child.stderr):
                    stream.close.assert_called_once_with()


class TestMetadataSourceContracts(unittest.TestCase):
    """以纯合成输入验证相同进程元数据实现的边界。"""

    def test_boot_projection_requires_canonical_bytes(self) -> None:
        """保留完整 UUID 与唯一 btime，畸形大小写、行数和数值拒绝。"""
        boot = b"12345678-a19c-4321-a321-ffeeaabbcc00\n"
        self.assertEqual(source._linux_parse_boot_id(boot), boot[:-1].decode("ascii"))
        self.assertEqual(source._linux_parse_boot_time(b"cpu 1 2 3\nbtime 1700000000\nprocesses 19\n"), 1700000000)
        for bad in (boot[:-1], boot.upper(), b" " + boot, boot + b"\n", b"\0" + boot):
            with self.subTest(rule="boot_id"), self.assertRaisesRegex(source._LinuxTaskSourceError, "^BOOT_UNPROVEN$"):
                source._linux_parse_boot_id(bad)
        for bad in (
            b"", b"btime 1\nbtime 2\n", b"btime 0001\n", b"btime +1\n", b"btime 0\n",
            b"btime 1 2\n", b"btime 1700000000", b"btime 17x\n",
        ):
            with self.subTest(rule="btime"), self.assertRaisesRegex(source._LinuxTaskSourceError, "^BOOT_UNPROVEN$"):
                source._linux_parse_boot_time(bad)

    def test_namespace_status_requires_singleton_native_projection(self) -> None:
        """同名数字也须证明只有当前 PID 层，缺失、重名和错身份拒绝。"""
        leader = b"Pid:\t12\nTgid:\t12\nNSpid:\t12\nNStgid:\t12\n"
        worker = b"Pid:\t13\nTgid:\t12\nNSpid:\t13\nNStgid:\t12\n"
        source._linux_verify_pid_view_status(leader, pid=12, tid=12)
        source._linux_verify_pid_view_status(worker, pid=12, tid=13)
        for bad in (
            worker.replace(b"NSpid:\t13", b"NSpid:\t13\t13"),
            worker.replace(b"NStgid:\t12", b"NStgid:\t12\t12"),
            worker.removesuffix(b"NStgid:\t12\n"),
            worker + b"NSpid:\t13\n",
            worker.replace(b"NSpid:\t13", b"NSpid:\t013"),
            worker.replace(b"Pid:\t13", b"Pid:\t12", 1),
            worker.replace(b"Tgid:\t12", b"Tgid:\t99", 1),
        ):
            with self.subTest(rule="pid_view"), self.assertRaisesRegex(
                source._LinuxTaskSourceError, "^PROCFS_DOMAIN_UNPROVEN$",
            ):
                source._linux_verify_pid_view_status(bad, pid=12, tid=13)

    def test_mismatched_namespace_is_rejected_before_target_lookup(self) -> None:
        """用真实观察者验证拒绝多层向量，所有先前登记的 FD 均关闭。"""
        leader = b"Pid:\t12\nTgid:\t12\nNSpid:\t12\nNStgid:\t12\n"
        worker = b"Pid:\t13\nTgid:\t12\nNSpid:\t13\t13\nNStgid:\t12\n"

        def root(handles: list[int], controls: source._LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
            """登记合成 root 后返回固定身份，无原生打开。"""
            handles.append(40)
            return 40, (4, 5)

        def link(
            handles: list[int], directory: int, name: str, controls: source._LinuxCheckpoint,
            code: source._LinuxTaskCode,
        ) -> tuple[int, tuple[int, int, int]]:
            """登记固定合成链接，无原生打开，未知链接断言失败。"""
            assert directory == 40 and name in ("self", "thread-self") and code == "PROCFS_DOMAIN_UNPROVEN"
            handle = 41 if name == "self" else 42
            handles.append(handle)
            return handle, (4, handle, stat_module.S_IFLNK)

        def slot(
            handles: list[int], parent: int, name: str, controls: source._LinuxCheckpoint, *,
            directory: bool, code: source._LinuxTaskCode,
        ) -> tuple[int, os.stat_result]:
            """登记合成数字目录链，只接受真实步骤所预期的输入。"""
            assert directory is True and code == "PROCFS_DOMAIN_UNPROVEN"
            handle = {(40, "12"): 43, (43, "task"): 44, (44, "13"): 45}[parent, name]
            handles.append(handle)
            return handle, os.stat_result((stat_module.S_IFDIR, handle, 4, 1, 0, 0, 0, 0, 0, 0))

        budget = source._StrictProcessReadBudgetV1()
        held_limit = budget.available_held_fds
        with (
            patch.object(source, "_linux_observer_pid", return_value=12),
            patch.object(source, "_linux_metadata_profile"),
            patch.object(source.threading, "get_native_id", return_value=13),
            patch.object(source, "_linux_proc_root", side_effect=root),
            patch.object(source, "_linux_metadata_hold_link", side_effect=link),
            patch.object(source, "_linux_metadata_hint", side_effect=(b"12", b"12/task/13")),
            patch.object(source, "_linux_open_proc_slot", side_effect=slot),
            patch.object(source, "_linux_read_at", side_effect=(leader, worker)),
            patch.object(source, "_linux_hold_pid") as hold,
            patch("os.close") as close,
            self.assertRaisesRegex(source.StrictProcessObservationErrorV1, "^PROCFS_DOMAIN_UNPROVEN$"),
        ):
            _read_metadata(45, budget)
        hold.assert_not_called()
        self.assertEqual([entry.args for entry in close.call_args_list], [(44,), (43,), (42,), (41,), (45,), (40,)])
        self.assertEqual(budget.available_held_fds, held_limit)

    def test_fresh_root_does_not_reclassify_a_clock_error(self) -> None:
        """复验根时仅重映射来源失证，取消和时间代仍保持原固定码。"""
        view = source._LinuxMetadataView("12345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100)
        before = source._LinuxMetadataObserver(12, 13, 9, 10, 11, view, 14)
        codes: tuple[tuple[source._LinuxTaskCode, source._LinuxTaskCode], ...] = (
            ("PROCFS_DOMAIN_UNPROVEN", "PROCFS_DRIFT"), ("PROCFS_UNVERIFIED", "PROCFS_DRIFT"),
            ("CLOCK_EPOCH_DRIFT", "CLOCK_EPOCH_DRIFT"), ("CANCELLED", "CANCELLED"),
        )
        for initial, final in codes:
            with (
                self.subTest(code=initial),
                patch.object(source.threading, "get_native_id", return_value=13),
                patch.object(source, "_linux_observer_witness", side_effect=source._LinuxTaskSourceError(initial)),
                patch.object(source, "_linux_metadata_boot_view") as boot,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{final}$"),
            ):
                source._linux_open_metadata_observer([], 40, 12, _controls(), before=before)
            boot.assert_not_called()

    def test_cwd_hint_keeps_literal_nfc_utf8_and_rejects_noncanonical_paths(self) -> None:
        """接受根和字面目录，拒绝无效 UTF-8、分量及归一化别名。"""
        for valid in ("/", "/合成/é (deleted)", "/single space ", "/a/.../b"):
            with self.subTest(valid=valid):
                self.assertEqual(source._linux_cwd_text(valid.encode("utf-8")), valid)
        for raw in (
            b"", b"relative", b"//absolute", b"/one//two", b"/one/", b"/one/./two", b"/one/../two",
            b"/bad\xff", b"/bad\0", b"/line\nbreak", "/e\u0301".encode(), "/zero\u200b".encode(),
        ):
            with self.subTest(rule="cwd_hint"):
                self.assertIsNone(source._linux_cwd_text(raw))

    def test_optional_cwd_refusal_keeps_cleanup_errors_visible(self) -> None:
        """越挂载可降级，关闭失败须传播，已有取消时仍保留取消。"""
        descriptor = 42
        vnode = os.stat_result((stat_module.S_IFDIR, 81, 4, 2, 0, 0, 0, 0, 0, 0))
        cases = (
            (False, None, None),
            (True, None, "RESOURCE_CLOSE_FAILED"),
            (True, source._LinuxTaskSourceError("CANCELLED"), "CANCELLED"),
        )
        for close_fails, checkpoint_error, expected in cases:
            checkpoint = Mock(spec=source._LinuxCheckpoint)
            checkpoint.check.side_effect = (None, None, None, checkpoint_error)
            with (
                self.subTest(close_fails=close_fails, expected=expected),
                patch("os.open", return_value=descriptor),
                patch.object(source, "_linux_openat2_bytes", side_effect=OSError(errno.EXDEV, "synthetic mount")),
                patch("os.fstat") as identity,
                patch("os.close", side_effect=OSError(errno.EIO, "synthetic close") if close_fails else None) as close,
            ):
                if expected is None:
                    self.assertIsNone(source._linux_prove_cwd_path(b"/mountpoint", vnode, checkpoint))
                else:
                    with self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"):
                        source._linux_prove_cwd_path(b"/mountpoint", vnode, checkpoint)
            identity.assert_not_called()
            close.assert_called_once_with(descriptor)

    def test_retained_path_is_charged_as_utf8_before_construction(self) -> None:
        """最终路径按 UTF-8 原字节一次计费，额度不足时不构造 Path。"""
        candidate = "/合成/é"
        byte_count = len(candidate.encode("utf-8"))
        budget = source._StrictProcessReadBudgetV1(remaining_retained_metadata_bytes=byte_count)
        with patch.object(source, "Path", wraps=Path) as path_factory:
            self.assertIsNone(source._linux_retain_cwd(None, budget))
            path_factory.assert_not_called()
            self.assertEqual(source._linux_retain_cwd(candidate, budget), Path(candidate))
            path_factory.assert_called_once_with(candidate)
        self.assertEqual(budget.remaining_retained_metadata_bytes, 0)
        budget = source._StrictProcessReadBudgetV1(remaining_retained_metadata_bytes=byte_count - 1)
        with (
            patch.object(source, "Path", wraps=Path) as path_factory,
            self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_LIMIT$"),
        ):
            source._linux_retain_cwd(candidate, budget)
        path_factory.assert_not_called()
        self.assertEqual(budget.remaining_retained_metadata_bytes, byte_count - 1)

    def test_raw_utf8_segments_reach_openat2_and_match_final_vnode(self) -> None:
        """逐分量验证字面 UTF-8，遇 symlink、跨挂载和 inode 不同均不认路径。"""
        raw = "/合成/é (deleted)".encode("utf-8")
        expected_flags = os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC | 0x200000
        vnode = os.stat_result((stat_module.S_IFDIR, 81, 4, 2, 0, 0, 0, 0, 0, 0))
        other = os.stat_result((stat_module.S_IFDIR, 82, 4, 2, 0, 0, 0, 0, 0, 0))
        for opened, found, expected in (
            ((41, 42), vnode, raw.decode("utf-8")), ((41, 42), other, None),
            ((41, OSError(errno.ELOOP, "synthetic symlink")), vnode, None),
            ((41, OSError(errno.EXDEV, "synthetic mount")), vnode, None),
        ):
            with (
                self.subTest(expected=expected), patch.object(os, "O_PATH", 0x200000, create=True),
                patch("os.open", return_value=40) as root,
                patch.object(source, "_linux_openat2_bytes", side_effect=opened) as components,
                patch("os.fstat", return_value=found) as identity, patch("os.close") as close,
            ):
                self.assertEqual(source._linux_prove_cwd_path(raw, vnode, _controls()), expected)
            root.assert_called_once_with("/", expected_flags)
            self.assertEqual([entry.args for entry in components.call_args_list], [
                (40, "合成".encode("utf-8"), expected_flags), (41, "é (deleted)".encode("utf-8"), expected_flags),
            ])
            opened_leaf = type(opened[-1]) is int
            self.assertEqual([entry.args for entry in close.call_args_list], [(40,), (41,), (42,)] if opened_leaf else [(40,), (41,)])
            self.assertEqual(identity.call_count, int(opened_leaf))

    def test_native_read_limits_require_eof_and_one_rejection_byte(self) -> None:
        """64 KiB 与 128 字节正文到上限后仍核 EOF，额外一个字节即拒绝。"""
        for limit in (_METADATA_LIMIT, 128):
            chunks = tuple(b"x" * min(_BATCH_BYTES, limit - index) for index in range(0, limit, _BATCH_BYTES))
            with patch("os.read", side_effect=(*chunks, b"")) as read:
                self.assertEqual(source._linux_read_bounded(17, limit, _controls(), "BOOT_UNPROVEN"), b"x" * limit)
            self.assertEqual(read.call_args.args, (17, 1))
            with (
                patch("os.read", side_effect=(*chunks, b"x")) as read,
                self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_LIMIT$"),
            ):
                source._linux_read_bounded(17, limit, _controls(), "BOOT_UNPROVEN")
            self.assertEqual(read.call_args.args, (17, 1))

    def test_held_link_limit_does_not_truncate(self) -> None:
        """原生 readlinkat 边界等值接受，超过 4096 字节拒绝。"""
        limit = 4096

        def fill(fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
            """在合成原生缓冲装入精确上限并返回长度。"""
            assert fd == 19 and len(buffer) == limit + 1
            buffer.value = b"x" * limit
            return limit

        with patch.object(source, "_linux_metadata_readlink", side_effect=fill):
            self.assertEqual(source._linux_metadata_hint(19, _controls(), "CWD_UNPROVEN", limit), b"x" * limit)
        with (
            patch.object(source, "_linux_metadata_readlink", return_value=limit + 1),
            self.assertRaisesRegex(source._LinuxTaskSourceError, "^RESOURCE_LIMIT$"),
        ):
            source._linux_metadata_hint(19, _controls(), "CWD_UNPROVEN", limit)

    def test_held_capacity_is_reserved_before_any_proc_access(self) -> None:
        """不足预留容量时不触发任何进程读取，预算仍为调用前状态。"""
        budget = source._StrictProcessReadBudgetV1(available_held_fds=_META_HELD_ALLOWANCE - 1)
        with (
            patch.object(source, "_linux_observer_pid") as observer,
            patch.object(source, "_linux_proc_root") as root,
            self.assertRaisesRegex(source.StrictProcessObservationErrorV1, "^RESOURCE_LIMIT$"),
        ):
            _read_metadata(_MAX_I31, budget)
        observer.assert_not_called()
        root.assert_not_called()
        self.assertEqual(budget.available_held_fds, _META_HELD_ALLOWANCE - 1)

    def test_parent_zero_and_self_never_open_parent_handles(self) -> None:
        """目标没有可信父身份时拒绝，在父来源失证前不打开任何句柄。"""
        view = source._LinuxMetadataView("12345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100)
        observer = source._LinuxMetadataObserver(11, 11, 41, 42, 43, view, 47)
        scope = source._LinuxTaskScope(
            40, (4, 5), 41, source._LinuxPidHold(12, 44, 45, (4, 6)), 46, observer,
        )
        capture = source._LinuxMetadataCapture([], scope, _controls(), source._StrictProcessReadBudgetV1())
        for ppid in (0, 12):
            with (
                self.subTest(ppid=ppid), patch.object(source, "_linux_hold_pid") as hold,
                self.assertRaisesRegex(source._LinuxTaskSourceError, "^PARENT_UNPROVEN$"),
            ):
                capture._parent(ppid)
            hold.assert_not_called()
            self.assertIsNone(capture.parent)

    def test_shared_fd_visit_budget_is_charged_before_the_first_stat(self) -> None:
        """真实槽访问失败仍保留首次 3 项费用，额度不足的槽绝不访问。"""
        zeros: source._LinuxTaskIds = (0, 0, 0, 0)
        row = source._LinuxTaskRow(12, 12, 5, 8, zeros, zeros, False)
        for available in (2, 3):
            budget = source._StrictProcessReadBudgetV1(remaining_descriptor_visits=available)
            expected = "RESOURCE_LIMIT" if available == 2 else "FD_GONE"
            with (
                self.subTest(available=available),
                patch.object(source, "_linux_open_proc_slot", side_effect=((40, None), (41, None))),
                patch.object(source, "_linux_task_at", return_value=row),
                patch.object(source, "_linux_read_numeric_directory", return_value=(3,)),
                patch.object(source, "_linux_slot_stat", side_effect=source._LinuxTaskSourceError("FD_GONE")) as stat_slot,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"),
            ):
                source._linux_scan_table(39, _controls(), row, 3, budget=budget)
            self.assertEqual(stat_slot.call_count, int(available == 3))
            self.assertEqual(budget.remaining_descriptor_visits, 0 if available == 3 else 2)

    def test_mixed_scan_interleaves_metadata_with_original_roster_and_fd(self) -> None:
        """验证 A/B 元数据均走原有 FD 和 roster，底层失败终止后续全部步骤。"""
        zeros: source._LinuxTaskIds = (0, 0, 0, 0)
        leader = source._LinuxTaskRow(12, 12, 5, 8, zeros, zeros, False)
        worker = source._LinuxTaskRow(13, 12, 5, 9, zeros, zeros, False)
        rows = leader, worker
        table = (source._LinuxFdRow(4, (1,)),)
        expected = ["roster", leader, 12, 13, "roster", "view", leader, 12, 13, "roster", "view"]
        for fail in (False, True):
            trace: list[str | int | source._LinuxTaskRow] = []

            def roster() -> tuple[source._LinuxTaskRow, ...]:
                """记录一次真正注入的 roster 读取并返回固定合成任务。"""
                trace.append("roster")
                return rows

            def scan(row: source._LinuxTaskRow, remaining: int) -> tuple[source._LinuxFdRow, ...]:
                """记录逐线程 FD 扫描，并可在第一个真实扫描点拒绝。"""
                assert remaining >= 3
                trace.append(row.tid)
                if fail:
                    raise source._LinuxTaskSourceError("FD_GONE")
                return table

            def read() -> source._LinuxTaskSample:
                """从生产共享入口执行注入的两轮，原固定错误原样传播。"""
                return source._linux_sample(
                    12, roster, scan, _controls(),
                    capture_metadata=trace.append, recheck_metadata_view=lambda: trace.append("view"),
                )
            if fail:
                with self.assertRaisesRegex(source._LinuxTaskSourceError, "^FD_GONE$"):
                    read()
                self.assertEqual(trace, expected[:3])
            else:
                self.assertEqual(read(), source._LinuxTaskSample(rows, table))
                self.assertEqual(trace, expected)

    def test_retention_is_not_refunded_on_close_or_final_control_failure(self) -> None:
        """已计最终文字后失败不退款，所有持有额度只归还一次。"""
        name = "/合成"
        encoded = len(name.encode("utf-8"))
        for trigger in ("RESOURCE_CLOSE_FAILED", "DEADLINE_EXCEEDED"):
            budget = source._StrictProcessReadBudgetV1(
                available_held_fds=_META_HELD_ALLOWANCE, remaining_retained_metadata_bytes=encoded,
            )
            controls = Mock()
            controls.check.side_effect = source._LinuxTaskSourceError("DEADLINE_EXCEEDED")
            capture = Mock()

            def finish(tasks: source._LinuxTaskSample) -> tuple[source._LinuxMetadataRound, Path | None]:
                """沿用真实留存函数模拟已验证轮次的最终 Path 计费。"""
                assert budget.available_held_fds == 0
                return Mock(spec=source._LinuxMetadataRound), source._linux_retain_cwd(name, budget)

            def hold(
                handles: list[int], pid: int, observer: int, checkpoint: source._LinuxCheckpoint, *, metadata: bool,
            ) -> Mock:
                """单独登记一个合成 FD，拒绝绕过元数据预留。"""
                assert metadata is True and budget.available_held_fds == 0
                handles.append(40)
                return Mock(spec=source._LinuxTaskScope)

            capture.finish.side_effect = finish
            with (
                self.subTest(trigger=trigger), patch.object(source, "_linux_observer_pid", return_value=11),
                patch.object(source, "_linux_metadata_profile"),
                patch.object(source, "_linux_observation_scope", side_effect=hold),
                patch.object(source, "_linux_sample"),
                patch.object(source, "_LinuxMetadataCapture", return_value=capture),
                patch.object(source, "_linux_build_start_identities") as adapt,
                patch("os.close", side_effect=OSError("synthetic close") if trigger == "RESOURCE_CLOSE_FAILED" else None) as close,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{trigger}$"),
            ):
                source._linux_collect_metadata(12, controls, budget)
            adapt.assert_not_called()
            close.assert_called_once_with(40)
            self.assertEqual(budget.available_held_fds, _META_HELD_ALLOWANCE)
            self.assertEqual(budget.remaining_retained_metadata_bytes, 0)
            self.assertEqual(controls.check.call_count, int(trigger == "DEADLINE_EXCEEDED"))

    def test_time_namespace_drift_precedes_btime_change(self) -> None:
        """跨时间视图同时变化时优先报告时钟代，单独的 boot 漂移另拒绝。"""
        boot = "12345678-a19c-4321-a321-ffeeaabbcc00"
        before = source._LinuxMetadataView(boot, (4, 10), 200, 100)
        source._linux_compare_metadata_view(before, before)
        for after, expected in (
            (source._LinuxMetadataView(boot, (4, 11), 80, 100), "CLOCK_EPOCH_DRIFT"),
            (source._LinuxMetadataView(boot, (4, 10), 80, 100), "BOOT_DRIFT"),
            (source._LinuxMetadataView("02345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100), "BOOT_DRIFT"),
        ):
            with self.subTest(code=expected), self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"):
                source._linux_compare_metadata_view(before, after)

    def test_native_profile_failure_has_no_partial_metadata(self) -> None:
        """在不支持的 profile 上拒绝启动源读取，只返回固定观察错误。"""
        with (
            patch.object(source, "_linux_profile", side_effect=source._LinuxTaskSourceError("ABI_UNSUPPORTED")),
            patch.object(source, "_linux_proc_root") as opened,
            patch.object(source, "_linux_pidfd_open") as pidfd,
            self.assertRaisesRegex(source.StrictProcessObservationErrorV1, "^ABI_UNSUPPORTED$") as failure,
        ):
            _read_metadata(_MAX_I31)
        self.assertEqual(failure.exception.pid, _MAX_I31)
        self.assertIsNone(failure.exception.tid)
        self.assertIsNone(failure.exception.fd)
        self.assertIsNone(failure.exception.__context__)
        self.assertIsNone(failure.exception.__cause__)
        opened.assert_not_called()
        pidfd.assert_not_called()


def _elf_header(
    *, ident: bytes = b"\x7fELF\x02\x01\x01", kind: int = 3, machine: int = 183, version: int = 1,
    header_size: int = 64, entry_size: int = 56, offset: int = 64, entries: int = 1,
) -> bytes:
    """按 Linux ELF64 ABI 构造指定字段的纯合成头，无外部读取。"""
    return Struct("<16sHHIQQQIHHHHHH").pack(
        ident, kind, machine, version, 0, offset, 0, 0, header_size, entry_size, entries, 0, 0, 0,
    )


def _exe_stat(
    *, inode: int = 302, mode: int = stat_module.S_IFREG | 0o700, size: int = 120, changed_ns: int = 9,
) -> os.stat_result:
    """生成可独立改变 inode、类型、字节数或纳秒时间的 synthetic fstat 结果。"""
    return os.stat_result(
        (mode, inode, 4, 0, 65534, 65534, size, 0, 0, 0),
        {"st_mtime_ns": 8, "st_ctime_ns": changed_ns},
    )


class TestSelfTaskSourceContracts(unittest.TestCase):
    """用受控原生数据替身验证 self 私有入口、真实比较和全部资产回收。"""

    def _run_case(self, case: str, error: str | None, consumed: int) -> None:
        """执行指定合成变化，核最先拒绝码、真实 slot 计费和关闭。"""
        raw_leader, raw_worker = _task_fixture(tid=12), _task_fixture(tid=13, tgid=12)
        leader = source._linux_parse_task(*raw_leader, expected_tid=12, expected_tgid=12)
        worker = source._linux_parse_task(*raw_worker, expected_tid=13, expected_tgid=12)
        budget = source._StrictProcessReadBudgetV1(
            available_held_fds={"base-limit": 31, "task-limit": 39}.get(case, 40),
            remaining_descriptor_visits=5 if case == "shared-limit" else 100,
        )
        available, visits = budget.available_held_fds, budget.remaining_descriptor_visits
        controls = _controls()
        original_check = controls.check
        view = source._LinuxMetadataView("12345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100)
        observer = source._LinuxMetadataObserver(12, 13, 44, 41, 4, view, 42)
        target = source._LinuxPidHold(12, 46, 45, (4, 45))
        scope = source._LinuxTaskScope(40, (4, 40), 44, target, 47, observer)
        dirs = {(47, "12"): 80, (47, "13"): 84, (62, "task"): 63, (63, "12"): 90, (63, "13"): 94}
        for task_fd in (80, 84, 90, 94):
            dirs.update({(task_fd, name): task_fd + index for index, name in enumerate(("fd", "status", "stat"), 1)})
        opens: list[int] = []
        closes: list[int] = []
        rewinds: list[int] = []
        operations: list[str] = []
        slot_reads: list[tuple[int, bool]] = []
        target_reads: list[int] = []
        leaves: dict[int, bytes] = dict(zip((82, 83, 86, 87), (*raw_leader, *raw_worker), strict=True))

        def register(handles: list[int], *fds: int) -> None:
            """登记模拟成功实际获取的 fd，对象生命周期交由真实生产栈。"""
            handles.extend(fds)
            opens.extend(fds)
            operations.extend(("open",) * len(fds))

        def scope_open(
            handles: list[int], pid: int, observer_pid: int, current: source._LinuxCheckpoint, *, metadata: bool,
        ) -> source._LinuxTaskScope:
            """供应已验 native root/observer 范围，核对第一个预留已经扣除。"""
            assert (pid, observer_pid, current, metadata) == (12, 12, controls, True)
            assert budget.available_held_fds == available - 32
            register(handles, *range(40, 48))
            return scope

        def open_slot(
            handles: list[int], parent: int, name: str, current: source._LinuxCheckpoint, *,
            directory: bool, code: source._LinuxTaskCode,
        ) -> tuple[int, os.stat_result]:
            """模拟经约束的数字或已知原生叶打开，只接受合成 slot 字典。"""
            assert current is controls and code == "TASK_ROSTER_DRIFT"
            fd = dirs[parent, name]
            if parent == 47:
                assert budget.available_held_fds == 0
            if case == "prepare-leaf" and fd == 86:
                raise source._LinuxTaskSourceError("PROCFS_UNVERIFIED")
            register(handles, fd)
            return fd, _exe_stat(inode=fd, mode=stat_module.S_IFDIR if directory else stat_module.S_IFREG)

        def numeric(
            directory: int, *, limit: int, allow_zero: bool, controls: source._LinuxCheckpoint,
        ) -> tuple[int, ...]:
            """提供准备完成后的 roster 或实际扫描的固定 FD 槽。"""
            assert set(range(80, 88)).issubset(opens)
            if directory == 47:
                assert not allow_zero and limit > 1
                operations.append("roster")
                return (12,) if case == "roster-missing" else (12, 13)
            assert allow_zero and directory in (81, 85)
            operations.append("scan")
            return (7,)

        def rewind(fd: int, offset: int, whence: int) -> int:
            """验证只在已持 status/stat 上复读，并可模拟非法返回位置。"""
            assert fd in (82, 83, 86, 87) and (offset, whence) == (0, os.SEEK_SET)
            rewinds.append(fd)
            return int(case == "rewind" and fd == 86)

        def read_leaf(fd: int, limit: int, current: source._LinuxCheckpoint, code: source._LinuxTaskCode) -> bytes:
            """供应固定原生内容，覆盖同数字源的叶数据失配。"""
            assert rewinds[-1] == fd and code == "TASK_ROSTER_DRIFT"
            data = leaves[fd]
            return data.replace(b"12345", b"12346") if case == "roster-row" and fd == 87 else data

        def slot_stat(name: str, *, dir_fd: int, follow_symlinks: bool) -> os.stat_result:
            """独立模拟原三次原生 stat，覆盖实际不存在、表分叉和轮间漂移。"""
            assert name == "7" and dir_fd in (81, 85)
            slot_reads.append((dir_fd, follow_symlinks))
            if not follow_symlinks:
                return _exe_stat(inode=300, mode=stat_module.S_IFLNK)
            target_reads.append(dir_fd)
            if case == "fd-gone":
                raise FileNotFoundError(errno.ENOENT, "synthetic slot")
            divergent = case == "split" and dir_fd == 85
            changed = case.startswith("drift") and len(target_reads) >= 3
            return _exe_stat(inode=302 if divergent or changed else 301)

        def fresh_root(handles: list[int], current: source._LinuxTaskScope, check: source._LinuxCheckpoint) -> int:
            """在 B 完整读完后登记 fresh root，先行复验属于生产控制。"""
            assert current is scope and check is controls and target_reads == [81, 85] * 2
            register(handles, 60)
            return 60

        def fresh_observer(
            handles: list[int], root: int, pid: int, check: source._LinuxCheckpoint, *,
            before: source._LinuxMetadataObserver,
        ) -> source._LinuxMetadataObserver:
            """返回 fresh fdinfo，核对已证真实 caller 构造的 before。"""
            assert (root, pid, check, before) == (60, 12, controls, observer)
            register(handles, 61)
            return source._LinuxMetadataObserver(12, 13, 61, 41, 4, view, 42)

        def reopen_pid(
            handles: list[int], root: int, hold: source._LinuxPidHold, current: source._LinuxCheckpoint, *,
            code: source._LinuxTaskCode,
        ) -> int:
            """登记同已持 target 的 fresh 数字槽，输入不合时拒绝。"""
            assert (root, hold, current, code) == (60, target, controls, "PROCFS_DRIFT")
            register(handles, 62)
            return 62

        def fstat(fd: int) -> os.stat_result:
            """为同代对象提供相同 inode，可单独扰动每种 fresh 来源。"""
            inode = 47 if fd == 63 else fd - 10 if fd >= 90 else fd
            if fd == {"fresh-root": 63, "fresh-task": 94, "fresh-fd": 95,
                      "fresh-status": 96, "fresh-stat": 97}.get(case):
                inode += 100
            kind = stat_module.S_IFREG if fd in (82, 83, 86, 87, 92, 93, 96, 97) else stat_module.S_IFDIR
            return _exe_stat(inode=inode, mode=kind)

        def close(fd: int) -> None:
            """核对每次 close 正好对应一个 acquired FD，合成失败保持原始优先级。"""
            assert fd in opens and fd not in closes
            closes.append(fd)
            if (case, fd) in (("close", 97), ("drift-close", 87)):
                raise OSError(errno.EIO, "synthetic close")

        def checkpoint() -> None:
            """保留普通真实控制，关闭并退额后才注入 terminal 失效。"""
            original_check()
            if case == "late" and opens and budget.available_held_fds == available:
                assert sorted(closes) == sorted(opens)
                raise source._LinuxTaskSourceError("DEADLINE_EXCEEDED")

        with (
            patch.object(source, "_linux_metadata_profile"),
            patch("os.getpid", return_value=True if case == "bad-pid" else 12),
            patch.object(source.threading, "get_native_id", return_value=14 if case == "caller-drift" else 13),
            patch.object(source._LinuxTaskControls, "check", side_effect=checkpoint),
            patch.object(source, "_linux_observation_scope", side_effect=scope_open),
            patch.object(source, "_linux_roster", return_value=(leader,) if case == "caller-missing" else (leader, worker)),
            patch.object(source, "_linux_open_proc_slot", side_effect=open_slot),
            patch.object(source, "_linux_read_numeric_directory", side_effect=numeric),
            patch.object(source, "_linux_read_bounded", side_effect=read_leaf),
            patch.object(source, "_linux_fresh_root", side_effect=fresh_root),
            patch.object(source, "_linux_open_metadata_observer", side_effect=fresh_observer),
            patch.object(source, "_linux_verify_pidfd") as verify_pidfd,
            patch.object(source, "_linux_reopen_pid", side_effect=reopen_pid),
            patch.object(source, "_LINUX_TASK_STAT_LIMIT", 5 if case == "internal-limit" else 100),
            patch("os.lseek", side_effect=rewind), patch("os.stat", side_effect=slot_stat),
            patch("os.fstat", side_effect=fstat), patch("os.close", side_effect=close),
        ):
            if error is None:
                result = source._read_linux_self_task_source(controls=controls, budget=budget)
                self.assertEqual(result, source._LinuxTaskSample(
                    (leader, worker), (source._LinuxFdRow(7, _fixture_fd_identity(_exe_stat(inode=301))),),
                ))
                verify_pidfd.assert_called_once_with(61, 46, 12, controls)
            else:
                with self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{error}$"):
                    source._read_linux_self_task_source(controls=controls, budget=budget)
        self.assertEqual(budget.available_held_fds, available)
        self.assertEqual(budget.remaining_descriptor_visits, visits - consumed)
        self.assertEqual(sorted(closes), sorted(opens))
        self.assertEqual(len(target_reads), consumed // 3)
        if error is None:
            start = operations.index("roster")
            window = operations[start:operations.index("open", start)]
            self.assertEqual(window, ["roster", "scan", "scan", "roster", "scan", "scan", "roster"])
            self.assertEqual(target_reads, [81, 85] * 2)
            self.assertEqual(slot_reads, [(fd, follow) for fd in target_reads for follow in (False, True, False)])
            self.assertEqual(closes, [93, 92, 91, 90, 97, 96, 95, 94, 63, 62, 61, 60, *range(87, 79, -1), *range(47, 39, -1)])
        if case in ("base-limit", "bad-pid", "task-limit", "caller-missing"):
            self.assertEqual(opens, list(range(40, 48)) if case in ("task-limit", "caller-missing") else [])

    def test_self_preparation_rejects_before_any_table_read(self) -> None:
        """基额或逐任务少一、caller 缺失、叶失证和原 roster 漂移须先拒绝。"""
        for case, code in (
            ("bad-pid", "SELF_UNPROVEN"), ("caller-missing", "SELF_UNPROVEN"),
            ("base-limit", "RESOURCE_LIMIT"), ("task-limit", "RESOURCE_LIMIT"),
            ("prepare-leaf", "TASK_ROSTER_DRIFT"), ("rewind", "TASK_ROSTER_DRIFT"),
            ("roster-missing", "TASK_ROSTER_DRIFT"), ("roster-row", "TASK_ROSTER_DRIFT"),
        ):
            with self.subTest(case=case):
                self._run_case(case, code, 0)

    def test_self_true_double_round_and_failure_accounting(self) -> None:
        """实际双轮保持跨 TID/轮比较并覆盖两种 visits 限额与失败计费。"""
        for case, code, consumed in (
            ("stable", None, 12), ("shared-limit", "RESOURCE_LIMIT", 3), ("internal-limit", "RESOURCE_LIMIT", 3),
            ("fd-gone", "FD_GONE", 3), ("split", "TASK_FD_TABLE_DIVERGENT", 6),
            ("drift", "FD_DRIFT", 12), ("drift-close", "FD_DRIFT", 12),
        ):
            with self.subTest(case=case):
                self._run_case(case, code, consumed)

    def test_self_final_fresh_names_and_close_priority(self) -> None:
        """末次 caller、同号复验对象、关闭与晚控制分支均禁止返回之前的样本。"""
        for case in ("fresh-root", "fresh-task", "fresh-fd", "fresh-status", "fresh-stat"):
            with self.subTest(case=case):
                self._run_case(case, "TASK_ROSTER_DRIFT", 12)
        self._run_case("caller-drift", "SELF_UNPROVEN", 12)
        self._run_case("close", "RESOURCE_CLOSE_FAILED", 12)
        self._run_case("late", "DEADLINE_EXCEEDED", 12)


class TestSelfMetadataSourceContracts(unittest.TestCase):
    """经真实私有入口和同一次 `_linux_sample` 验证组合错误与计费。"""

    def _run_case(self, case: str, expected: str | None, read_rounds: int, scanned_rows: int) -> None:
        """只替换受控 native 源，校验真实父生命周期、两轮原始计费与末次证据。"""
        ids: source._LinuxTaskIds = (65534, 65534, 65534, 65534)
        leader = source._LinuxTaskRow(12, 12, 5, 100, ids, ids, False)
        worker = source._LinuxTaskRow(13, 12, 5, 300, ids, ids, False)
        parent = source._LinuxTaskRow(5, 5, 1, 20, ids, ids, False)
        changed_parent = source._LinuxTaskRow(5, 5, 1, 21, ids, ids, False)
        dead_parent = source._LinuxTaskRow(5, 5, 1, 20, ids, ids, True)
        view = source._LinuxMetadataView("12345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100)
        before_observer = source._LinuxMetadataObserver(12, 13, 41, 42, 4, view, 43)
        after_observer = source._LinuxMetadataObserver(12, 13, 61, 42, 4, view, 43)
        target = source._LinuxPidHold(12, 44, 45, (4, 45))
        parent_hold = source._LinuxPidHold(5, 48, 49, (4, 49))
        scope = source._LinuxTaskScope(40, (4, 40), 41, target, 46, before_observer)
        held = {12: source._LinuxSelfTaskHold(leader, 50, 51, 52, 53),
                13: source._LinuxSelfTaskHold(worker, 54, 55, 56, 57)}
        path = "/合成"
        cwd = source._linux_stat_identity(_exe_stat(inode=401, mode=stat_module.S_IFDIR))
        size = 120
        executable = source._linux_stat_identity(_exe_stat(inode=402, size=size))
        data = _elf_header() + b"c" * 56
        budget = source._StrictProcessReadBudgetV1(
            available_held_fds={"base-limit": 31, "task-limit": 39}.get(case, 40),
            remaining_descriptor_visits=100, remaining_executable_bytes=size * 2,
        )
        available, retained = budget.available_held_fds, budget.remaining_retained_metadata_bytes
        opens: list[int] = []
        closes: list[int] = []
        parent_reads: list[int] = []
        fresh_names: list[tuple[int, str, int]] = []
        original_check = source._LinuxMetadataControls.check

        def register(handles: list[int], *fds: int) -> None:
            """向持有范围登记已取得的合成 native 句柄，无 I/O。"""
            handles.extend(fds)
            opens.extend(fds)

        def scope_sources(
            handles: list[int], pid: int, caller_pid: int, controls: source._LinuxCheckpoint, *, metadata: bool,
        ) -> source._LinuxTaskScope:
            """提供已核本域锚，并证明首次 native open 前的 base 扣额。"""
            assert (pid, caller_pid, metadata) == (12, 12, True) and budget.available_held_fds == available - 32
            register(handles, *range(40, 47))
            return scope

        def prepare(
            handles: list[int], root: int, rows: tuple[source._LinuxTaskRow, ...], controls: source._LinuxCheckpoint,
        ) -> dict[int, source._LinuxSelfTaskHold]:
            """登记预先验证的八个真实类型替身，核无跳过 TID。"""
            assert root == 46 and rows == (leader, worker) and budget.available_held_fds == 0
            register(handles, *range(50, 58))
            return held

        def attach_parent(
            handles: list[int], root: int, pid: int, controls: source._LinuxCheckpoint, *, code: source._LinuxTaskCode,
        ) -> source._LinuxPidHold:
            """只承认实际 PPID 的两个初次持有者，记录先于 A 的登记。"""
            assert (root, pid, code) == (40, 5, "PARENT_UNPROVEN") and not parent_reads and 48 not in opens
            register(handles, 48, 49)
            return parent_hold

        def task_at(fd: int, tid: int, pid: int, controls: source._LinuxCheckpoint) -> source._LinuxTaskRow:
            """在同一 parent FD 注入准备/A/B/末次各自可观察的真实行变化。"""
            if (fd, tid, pid) == (45, 12, 12):
                return leader
            assert (fd, tid, pid) == (49, 5, 5) and 48 not in closes and 49 not in closes
            parent_reads.append(fd)
            if case == "parent-prep":
                return dead_parent
            if len(parent_reads) == {"parent-a": 2, "parent-b": 3, "parent-final": 4}.get(case):
                return changed_parent
            return parent

        def numbers(fd: int, *, limit: int, allow_zero: bool, controls: source._LinuxCheckpoint) -> tuple[int, ...]:
            """提供真实扫描所用的最低层数字源之一。"""
            assert {48, 49, *range(50, 58)}.issubset(opens) and 48 not in closes and 49 not in closes
            if fd == 46:
                assert not allow_zero
                return (12, 13)
            assert fd in (51, 55) and allow_zero
            return (7,)

        def running_object(
            target: int, fds: int, controls: source._LinuxCheckpoint, current: source._StrictProcessReadBudgetV1,
            *, expected: source._LinuxTaskIdentity | None = None,
        ) -> tuple[source._LinuxTaskIdentity, str, source._LinuxExecutableArchitecture]:
            """用真正内容 reader 和私有 shared budget，后续固定终态见证单独隔离。"""
            assert (target, fds, current) == (45, 43, budget)
            assert expected == (None if len(parent_reads) == 2 else executable)
            digest, arch = source._linux_read_executable(99, size, controls, current)
            return executable, digest, arch

        def reopen(
            handles: list[int], root: int, hold: source._LinuxPidHold, controls: source._LinuxCheckpoint, *,
            code: source._LinuxTaskCode,
        ) -> int:
            """确认原父/目标进入各自末次核验，并可注入父不可达。"""
            assert root == 60 and hold in (target, parent_hold)
            if hold == parent_hold and case == "parent-reopen":
                assert code == "PROCESS_DRIFT"
                raise source._LinuxTaskSourceError("PROCESS_DRIFT")
            fd = 62 if hold == target else 63
            register(handles, fd)
            return fd

        def root_again(handles: list[int], current: source._LinuxTaskScope, controls: source._LinuxCheckpoint) -> int:
            """核复验仍绑定原 scope，并登记供两条 fresh PID 链共用的根。"""
            assert current is scope
            if case in ("fresh-root", "close-with-root-drift"):
                raise source._LinuxTaskSourceError("PROCFS_DRIFT")
            register(handles, 60)
            return 60

        def observer_again(
            handles: list[int], root: int, pid: int, controls: source._LinuxCheckpoint, *,
            before: source._LinuxMetadataObserver,
        ) -> source._LinuxMetadataObserver:
            """核复验 current TID 使用同一个根，并登记其实际 fdinfo 替身。"""
            assert (root, pid, before) == (60, 12, before_observer)
            register(handles, 61)
            return after_observer

        def open_fresh_slot(
            handles: list[int], directory_fd: int, name: str, controls: source._LinuxCheckpoint, *,
            directory: bool, code: source._LinuxTaskCode,
        ) -> tuple[int, os.stat_result]:
            """由真实 fresh target PID 取 task 根，再用相同数字 TID 和四个原生名字复验。"""
            assert code == "TASK_ROSTER_DRIFT"
            if name == "task":
                assert directory_fd == 62 and 62 in opens and 63 in opens
                fd = 70
            elif directory_fd == 70:
                fd = {"12": 80, "13": 84}[name]
            else:
                assert directory_fd in (80, 84)
                fd = directory_fd + {"fd": 1, "status": 2, "stat": 3}[name]
            info = fresh_stat(fd)
            assert stat_module.S_ISDIR(info.st_mode) is directory
            register(handles, fd)
            fresh_names.append((directory_fd, name, fd))
            return fd, info

        def fresh_stat(fd: int) -> os.stat_result:
            """固定原生类型与同代 inode，仅扰动相同 TID 或同名 status 的 fresh 对象。"""
            inode = 46 if fd == 70 else fd - 30 if fd >= 80 else fd
            if (case, fd) in (("fresh-tid", 84), ("fresh-leaf", 86)):
                inode += 900
            leaf = fd in (52, 53, 56, 57, 82, 83, 86, 87)
            return _exe_stat(inode=inode, mode=stat_module.S_IFREG if leaf else stat_module.S_IFDIR)

        def close(fd: int) -> None:
            """检查每个 scope 已登记 FD 只关闭一次，并可报告真实失败。"""
            assert fd in opens and fd not in closes
            closes.append(fd)
            if fd == 49 and case in ("close", "close-with-root-drift"):
                raise OSError(errno.EIO, "synthetic close")

        def check(current: source._LinuxMetadataControls) -> None:
            """保留真实 controls，在 scope 全关闭返额后注入 late 拒绝。"""
            original_check(current)
            if case == "late" and opens and budget.available_held_fds == available:
                assert len(closes) == len(opens)
                raise source._LinuxTaskSourceError("DEADLINE_EXCEEDED")

        opath_error = source._LinuxTaskSourceError("EXE_SOURCE_MISMATCH") if case == "fresh-exe" else None
        with ExitStack() as stack:
            for replacement in (
                patch.object(source, "_linux_metadata_profile"), patch("os.getpid", return_value=12),
                patch.object(source.threading, "get_native_id", return_value=14 if case == "fresh-caller" else 13),
                patch.object(source._LinuxMetadataControls, "check", autospec=True, side_effect=check),
                patch.object(source, "_linux_observation_scope", side_effect=scope_sources),
                patch.object(source, "_linux_roster", return_value=(leader, worker)),
                patch.object(source, "_linux_prepare_self_tasks", side_effect=prepare),
                patch.object(source, "_linux_hold_pid", side_effect=attach_parent),
                patch.object(source, "_linux_task_at", side_effect=task_at),
                patch.object(source, "_linux_verify_pidfd"),
                patch.object(source, "_linux_read_numeric_directory", side_effect=numbers),
                patch.object(source, "_linux_read_held_self_task", side_effect=lambda task, _: task.row),
                patch.object(source._LinuxMetadataCapture, "_time", return_value=view.time_namespace),
                patch.object(source, "_linux_metadata_boot_view", return_value=view),
                patch.object(source, "_linux_metadata_cwd", return_value=(cwd, "a" * 64, path)),
                patch.object(source, "_linux_metadata_executable", side_effect=running_object),
                patch.object(source, "_linux_reopen_pid", side_effect=reopen),
                patch.object(source, "_linux_open_proc_slot", side_effect=open_fresh_slot),
                patch("os.fstat", side_effect=fresh_stat),
                patch("os.close", side_effect=close),
            ):
                stack.enter_context(replacement)
            slot = stack.enter_context(patch.object(source, "_linux_slot_stat", return_value=source._LinuxFdRow(7, (4, 7))))
            sample = stack.enter_context(patch.object(source, "_linux_sample", wraps=source._linux_sample))
            fresh_root = stack.enter_context(patch.object(source, "_linux_fresh_root", side_effect=root_again))
            fresh_observer = stack.enter_context(patch.object(source, "_linux_open_metadata_observer", side_effect=observer_again))
            terminal = stack.enter_context(patch.object(source, "_linux_hold_executable", side_effect=opath_error))
            read = stack.enter_context(patch("os.read", side_effect=(data[:64], data[64:]) * 2))
            if expected is None:
                result = source._read_linux_self_metadata_source(controls=_controls(), budget=budget)
                self.assertEqual(result.task_source.tasks, (leader, worker))
                self.assertEqual(result.parent.start.pid, parent.tid)
                self.assertEqual(result.cwd_path, Path(path))
                self.assertEqual(len(parent_reads), 4)
                self.assertEqual((fresh_root.call_count, fresh_observer.call_count, terminal.call_count), (1, 1, 1))
            else:
                with self.assertRaisesRegex(source.StrictProcessObservationErrorV1, f"^{expected}$") as failure:
                    source._read_linux_self_metadata_source(controls=_controls(), budget=budget)
                self.assertEqual((failure.exception.pid, failure.exception.tid, failure.exception.fd), (12, None, None))
                self.assertIsNone(failure.exception.__context__)
            self.assertEqual(sample.call_count, int(case not in ("parent-prep", "base-limit", "task-limit")))
            self.assertEqual((read.call_count, slot.call_count), (read_rounds * 2, scanned_rows))
        if case in ("parent-prep", "parent-a", "parent-b", "parent-final"):
            self.assertEqual(len(parent_reads), ("parent-prep", "parent-a", "parent-b", "parent-final").index(case) + 1)
        self.assertEqual(budget.remaining_executable_bytes, size * (2 - read_rounds))
        self.assertEqual(budget.remaining_descriptor_visits, 100 - 3 * scanned_rows)
        self.assertEqual(budget.available_held_fds, available)
        self.assertEqual(sorted(closes), sorted(opens))
        self.assertEqual([fd for fd in closes if fd < 80], [fd for fd in reversed(opens) if fd < 80])
        if case in ("stable", "fresh-tid", "fresh-leaf"):
            self.assertEqual(fresh_names, [
                (62, "task", 70),
                (70, "12", 80), (80, "fd", 81), (80, "status", 82), (80, "stat", 83),
                (70, "13", 84), (84, "fd", 85), (84, "status", 86), (84, "stat", 87),
            ])
            self.assertEqual([fd for fd in closes if fd >= 80], [83, 82, 81, 80, 87, 86, 85, 84])
        if case in ("close", "late") or expected is None:
            self.assertLessEqual(budget.remaining_retained_metadata_bytes, retained - len(os.fsencode(path)))
        else:
            self.assertEqual(budget.remaining_retained_metadata_bytes, retained)

    def test_parent_phases_and_scarce_budget_keep_exact_spend(self) -> None:
        """父预持、A/B、末次与预算失败保持真实顺序和精确费用。"""
        for case, code, rounds, scanned in (
            ("base-limit", "RESOURCE_LIMIT", 0, 0), ("task-limit", "RESOURCE_LIMIT", 0, 0),
            ("parent-prep", "PARENT_UNPROVEN", 0, 0), ("parent-a", "PROCESS_DRIFT", 0, 0),
            ("parent-b", "PROCESS_DRIFT", 1, 2), ("parent-final", "PROCESS_DRIFT", 2, 4),
            ("parent-reopen", "PROCESS_DRIFT", 2, 4),
        ):
            with self.subTest(case=case):
                self._run_case(case, code, rounds, scanned)

    def test_one_final_chain_closes_before_return_or_late_rejection(self) -> None:
        """用同一真实比较完成正例、末链及关闭拒绝，保留已消耗读费。"""
        for case, code in (
            ("stable", None), ("fresh-root", "PROCFS_DRIFT"), ("fresh-caller", "SELF_UNPROVEN"),
            ("fresh-tid", "TASK_ROSTER_DRIFT"), ("fresh-leaf", "TASK_ROSTER_DRIFT"),
            ("fresh-exe", "EXE_SOURCE_MISMATCH"),
            ("close", "RESOURCE_CLOSE_FAILED"), ("late", "DEADLINE_EXCEEDED"),
            ("close-with-root-drift", "PROCFS_DRIFT"),
        ):
            with self.subTest(case=case):
                self._run_case(case, code, 2, 4)


class TestExecutableSourceContracts(unittest.TestCase):
    """用可移植合成字节和 OS 边界替身核对完整运行文件证据。"""

    def test_elf64_layout_and_machine_wire_mapping(self) -> None:
        """匹配两种线格式，拒绝超文件表、错误标志及截断头。"""
        decode = source._linux_executable_elf_architecture
        self.assertEqual(source._LINUX_EXECUTABLE_ELF_HEADER.size, 64)
        self.assertEqual(decode(_elf_header(kind=2), 120), "ARM64")
        self.assertEqual(decode(_elf_header(machine=62), 120), "X86_64")
        for bad, size in (
            (_elf_header(ident=b"\x00ELF\x02\x01\x01"), 120),
            (_elf_header(ident=b"\x7fELF\x01\x01\x01"), 120),
            (_elf_header(ident=b"\x7fELF\x02\x02\x01"), 120),
            (_elf_header(ident=b"\x7fELF\x02\x01\x00"), 120),
            (_elf_header(kind=1), 120), (_elf_header(version=2), 120),
            (_elf_header(machine=3), 120), (_elf_header(header_size=63), 120),
            (_elf_header(entry_size=55), 120), (_elf_header(offset=63), 120),
            (_elf_header(offset=2**64 - 1), 120), (_elf_header(entries=0), 120),
            (_elf_header(entries=65535), 4_000_000), (_elf_header(entries=2), 175),
            (_elf_header(), 119), (_elf_header()[:-1], 120),
        ):
            with self.assertRaisesRegex(source._LinuxTaskSourceError, "^EXE_UNSAFE$"):
                decode(bad, size)

    def test_content_reads_observe_exact_bounds_and_shared_budget(self) -> None:
        """正短读和完整块按实扣费，预算用完后下次拒绝且没有 EOF 试探。"""
        block = source._LINUX_EXECUTABLE_READ_BLOCK
        data = _elf_header() + b"a" * block + b"synthetic-end"
        size = len(data)
        budget = source._StrictProcessReadBudgetV1(remaining_executable_bytes=size)
        with patch("os.read", side_effect=(data[:60], data[60:64], data[64:64 + block], data[64 + block:])) as read:
            result = source._linux_read_executable(33, size, _controls(), budget)
            self.assertEqual(result, (hashlib.sha256(data).hexdigest(), "ARM64"))
            self.assertEqual(budget.remaining_executable_bytes, 0)
            with self.assertRaisesRegex(source._LinuxTaskSourceError, "^EXE_LIMIT$"):
                source._linux_read_executable(33, size, _controls(), budget)
        self.assertEqual([entry.args for entry in read.call_args_list], [(33, 64), (33, 4), (33, block), (33, 13)])

    def test_bounded_read_rejects_unproven_format_eof_and_control(self) -> None:
        """尺寸拒绝前不读，读完头部或拒绝的实际字节留在共享预算。"""
        limit = source._LINUX_EXECUTABLE_FILE_LIMIT
        for size, available, expected in (
            (63, limit, "EXE_UNSAFE"), (limit + 1, limit + 1, "EXE_LIMIT"), (120, 119, "EXE_LIMIT"),
        ):
            budget = source._StrictProcessReadBudgetV1(remaining_executable_bytes=available)
            with (
                self.subTest(size=size), patch("os.read") as read,
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"),
            ):
                source._linux_read_executable(33, size, _controls(), budget)
            read.assert_not_called()
            self.assertEqual(budget.remaining_executable_bytes, available)
        for chunks, checks, expected, remaining in (
            ((_elf_header(machine=62),), (None, None), "EXE_UNSAFE", 56),
            ((b"partial", b""), (None, None, None, None), "EXE_SOURCE_MISMATCH", 113),
            ((b"partial",), (None, source._LinuxTaskSourceError("CANCELLED")), "CANCELLED", 113),
            ((OSError(errno.EIO, "synthetic"),), (None, None), "EXE_UNPROVEN", 120),
        ):
            budget = source._StrictProcessReadBudgetV1(remaining_executable_bytes=120)
            controls = Mock()
            controls.check.side_effect = checks
            with (
                self.subTest(result=expected), patch("os.read", side_effect=chunks),
                self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"),
            ):
                source._linux_read_executable(33, 120, controls, budget)
            self.assertEqual(budget.remaining_executable_bytes, remaining)

    def test_alias_fstat_and_held_lifetime_boundaries(self) -> None:
        """使用生产 alias 校验与真实读循环，验证每个拒绝点的读费和逆序关闭。"""
        original = _exe_stat()
        link = _exe_stat(inode=303, mode=stat_module.S_IFLNK)
        swapped = _exe_stat(inode=304, mode=stat_module.S_IFLNK)
        data = _elf_header() + b"\x00" * 56
        identity = source._linux_stat_identity(original)
        cases = (
            ("ok", None, (33, 32, 31, 35, 34, 30), 0),
            ("initial-nonfile", "EXE_UNSAFE", (30,), 120),
            ("second-vnode", "EXE_SOURCE_MISMATCH", (30,), 120),
            ("permission", "EXE_UNPROVEN", (31, 30), 120),
            ("alias-before", "EXE_SOURCE_MISMATCH", (32, 31, 34, 30), 120),
            ("reader-before", "EXE_SOURCE_MISMATCH", (32, 31, 34, 30), 120),
            ("held-after", "EXE_SOURCE_MISMATCH", (32, 31, 34, 30), 0),
            ("alias-after", "EXE_SOURCE_MISMATCH", (33, 32, 31, 34, 30), 0),
            ("target-after", "EXE_SOURCE_MISMATCH", (33, 32, 31, 35, 34, 30), 0),
            ("close-only", "RESOURCE_CLOSE_FAILED", (33, 32, 31, 35, 34, 30), 0),
            ("primary-before-close", "EXE_SOURCE_MISMATCH", (32, 31, 34, 30), 120),
        )
        for case, expected, closed, remaining in cases:
            budget = source._StrictProcessReadBudgetV1(remaining_executable_bytes=120)
            controls = _controls()
            initial = _exe_stat(mode=stat_module.S_IFDIR) if case == "initial-nonfile" else original
            refreshed = _exe_stat(changed_ns=11) if case == "target-after" else original
            actual_exe = iter(((30, initial), (35, refreshed)))
            held_stats = iter((original, _exe_stat(size=121) if case == "held-after" else original))
            changed_reader = case in ("reader-before", "primary-before-close")
            fstats = {
                31: link, 32: swapped if case == "alias-before" else link,
                33: swapped if case == "alias-after" else link,
                34: _exe_stat(changed_ns=10) if changed_reader else original,
            }

            def hold(
                handles: list[int], directory: int, name: str, checkpoint: source._LinuxCheckpoint,
                code: source._LinuxTaskCode,
            ) -> tuple[int, os.stat_result, bytes]:
                """登记真实算法请求的待校验 O_PATH 替身，额外请求断言失败。"""
                assert directory == 20 and name == "exe" and checkpoint is controls
                held, info = next(actual_exe)
                handles.append(held)
                return held, info, b""

            def fstat(fd: int) -> os.stat_result:
                """对 O_PATH 与 reader 独立返回 native 字段替身。"""
                return next(held_stats) if fd == 30 else fstats[fd]

            def close_fd(fd: int) -> None:
                """合成 FD 不交给系统，单点闭合失败用于核对优先级。"""
                if (case, fd) in (("close-only", 35), ("primary-before-close", 32)):
                    raise OSError(errno.EIO, "synthetic close")

            with (
                self.subTest(case=case), patch.object(source, "_linux_hold_magic_target", side_effect=hold),
                patch.object(source, "_linux_openat2", side_effect=(31, 32, 33)) as nofollow,
                patch.object(source, "_linux_require_fs_type"),
                patch("os.fstat", side_effect=fstat),
                patch("os.open", return_value=34, side_effect=PermissionError(errno.EACCES, "synthetic")
                      if case == "permission" else None) as open_reader,
                patch("os.read", side_effect=(data[:64], data[64:])) as read,
                patch("os.close", side_effect=close_fd) as close,
            ):
                prior = source._linux_stat_identity(_exe_stat(inode=305)) if case == "second-vnode" else None
                if expected is None:
                    self.assertEqual(
                        source._linux_metadata_executable(20, 21, controls, budget, expected=prior),
                        (identity, hashlib.sha256(data).hexdigest(), "ARM64"),
                    )
                else:
                    with self.assertRaisesRegex(source._LinuxTaskSourceError, f"^{expected}$"):
                        source._linux_metadata_executable(20, 21, controls, budget, expected=prior)
                self.assertEqual(read.call_count, 2 if remaining == 0 else 0)
                self.assertEqual(budget.remaining_executable_bytes, remaining)
                self.assertEqual(tuple(entry.args[0] for entry in close.call_args_list), closed)
                if case in ("initial-nonfile", "second-vnode"):
                    nofollow.assert_not_called()
                    open_reader.assert_not_called()
                else:
                    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY
                    open_reader.assert_called_once_with("30", flags, dir_fd=21)
                    self.assertTrue(all(entry.args[:2] == (21, "30") for entry in nofollow.call_args_list))

    def test_final_sample_reopens_executable_with_opath_only(self) -> None:
        """最终复证只取固定 exe 的 O_PATH，变化时拒绝且无需再读取文件内容。"""
        view = source._LinuxMetadataView("12345678-a19c-4321-a321-ffeeaabbcc00", (4, 10), 200, 100)
        observer = source._LinuxMetadataObserver(11, 11, 41, 42, 43, view, 47)
        target = source._LinuxPidHold(12, 44, 45, (4, 6))
        scope = source._LinuxTaskScope(40, (4, 5), 41, target, 46, observer)
        budget = source._StrictProcessReadBudgetV1(remaining_executable_bytes=1)
        capture = source._LinuxMetadataCapture([], scope, _controls(), budget)
        ids: source._LinuxTaskIds = (65534, 65534, 65534, 65534)
        leader = source._LinuxTaskRow(12, 12, 11, 8, ids, ids, False)
        parent = source._LinuxTaskRow(11, 11, 10, 4, ids, ids, False)
        info = _exe_stat()
        executable = source._linux_stat_identity(info)
        snapshot = source._LinuxMetadataRound(
            view, leader, parent, "0x1.0p+8", "0x1.0p+8", executable, "a" * 64, executable, "b" * 64, "ARM64",
        )
        capture.snapshot = snapshot
        capture.parent = source._LinuxPidHold(11, 48, 49, (4, 7))
        tasks = source._LinuxTaskSample((leader,), ())
        link = _exe_stat(mode=stat_module.S_IFLNK)
        for drift in (False, True):
            latest = _exe_stat(inode=307) if drift else info
            with (
                self.subTest(drift=drift), patch.object(source, "_linux_fresh_root", return_value=50),
                patch.object(source, "_linux_open_metadata_observer", return_value=observer),
                patch.object(source, "_linux_verify_pidfd"), patch.object(source, "_linux_reopen_pid"),
                patch.object(source, "_linux_check_roster"), patch.object(capture, "_target", return_value=leader),
                patch.object(capture, "_parent", return_value=parent),
                patch.object(source, "_linux_openat2", side_effect=(51, 53)) as nofollow,
                patch.object(source, "_linux_require_fs_type"), patch("os.fstat", side_effect=(link, latest, link)),
                patch("os.open", return_value=52) as open_target, patch("os.read") as read, patch("os.close") as close,
            ):
                if drift:
                    with self.assertRaisesRegex(source._LinuxTaskSourceError, "^EXE_SOURCE_MISMATCH$"):
                        capture.finish(tasks)
                else:
                    self.assertEqual(capture.finish(tasks), (snapshot, None))
            opath = source._LINUX_METADATA_O_PATH
            open_target.assert_called_once_with("exe", opath | os.O_CLOEXEC, dir_fd=target.directory)
            self.assertEqual(
                [entry.args for entry in nofollow.call_args_list],
                [(target.directory, "exe", opath | os.O_NOFOLLOW | os.O_CLOEXEC)] * 2,
            )
            read.assert_not_called()
            self.assertEqual([entry.args for entry in close.call_args_list], [(53,), (51,), (52,)])
            self.assertEqual(budget.remaining_executable_bytes, 1)


if __name__ == "__main__":
    native_cases = {
        "--native": _native,
        "--native-unprivileged": _native_unprivileged,
        "--native-mount-boundary": _native_mount_boundary,
        "--native-metadata": _native_metadata,
        "--native-self-task": _native_self_task,
        "--native-self-metadata": _native_self_metadata,
    }
    if len(sys.argv) == 2 and sys.argv[1] in native_cases:
        try:
            native_cases[sys.argv[1]]()
        except source._LinuxTaskSourceError as error:
            raise SystemExit(error.code) from None
        except source.StrictProcessObservationErrorV1 as error:
            raise SystemExit(error.detail_code) from None
    elif len(sys.argv) == 4 and sys.argv[1] == "--metadata-target":
        _metadata_target(Path(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--metadata-exec-target":
        _metadata_exec_target(Path(sys.argv[2]))
    elif len(sys.argv) == 5 and sys.argv[1] == "--self-task-child":
        self_mode = sys.argv[3]
        if self_mode not in ("stable", "split", "fd-drift"):
            raise SystemExit("invalid self task fixture mode")
        oracle_fd = int(sys.argv[4])
        assert oracle_fd > 2
        with socket.socket(fileno=oracle_fd) as oracle:
            assert oracle.family == socket.AF_UNIX and oracle.type == socket.SOCK_STREAM
            _self_task_child(Path(sys.argv[2]), self_mode, oracle)
    elif len(sys.argv) == 5 and sys.argv[1] == "--self-metadata-child":
        metadata_mode = sys.argv[3]
        if metadata_mode not in ("stable", "cwd-drift"):
            raise SystemExit("invalid self metadata fixture mode")
        oracle_fd = int(sys.argv[4])
        assert oracle_fd > 2
        with socket.socket(fileno=oracle_fd) as oracle:
            assert oracle.family == socket.AF_UNIX and oracle.type == socket.SOCK_STREAM
            _self_metadata_child(Path(sys.argv[2]), metadata_mode, oracle)
    elif len(sys.argv) == 3 and sys.argv[1] == "--metadata-parent":
        _metadata_intermediate_parent(int(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--metadata-adopted":
        _metadata_adopted(int(sys.argv[2]))
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "--metadata-observer":
        _metadata_observer(sys.argv[2], tuple(sys.argv[3:]))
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
