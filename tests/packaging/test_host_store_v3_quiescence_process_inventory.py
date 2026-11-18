"""核对受控 Linux 进程的任务目录、逐线程凭据和文件描述符元数据。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
import errno
from functools import lru_cache
import json
import os
from pathlib import Path
import selectors
import stat as stat_module
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, get_native_id
from time import monotonic, monotonic_ns, sleep
from typing import IO, Literal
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



def _parse_ready(line: bytes, expected_pid: int) -> tuple[int, int]:
    """核对受控完整就绪行与 PID，返回 pid/tid，语法失配时抛固定错误。"""
    code = "TASK_ROSTER_UNPROVEN"
    if not line.endswith(b"\n") or len(line) > _READY_BYTES:
        raise source._LinuxTaskSourceError(code)
    parts = line[:-1].split(b" ")
    if len(parts) != 3 or parts[0] != b"READY":
        raise source._LinuxTaskSourceError(code)
    pid = source._linux_decimal(parts[1], 1, _MAX_I31, code)
    tid = source._linux_decimal(parts[2], 1, _MAX_I31, code)
    if pid != expected_pid:
        raise source._LinuxTaskSourceError(code)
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
                raise source._LinuxTaskSourceError(code)
            block = os.read(stdout.fileno(), _READY_BYTES - len(message))
            if not block or monotonic() > deadline:
                raise source._LinuxTaskSourceError(code)
            message.extend(block)
            if b"\n" in message:
                return _parse_ready(bytes(message), expected_pid)
    raise source._LinuxTaskSourceError(code)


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


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in {"--native", "--native-unprivileged", "--native-mount-boundary"}:
        native_cases = {
            "--native": _native,
            "--native-unprivileged": _native_unprivileged,
            "--native-mount-boundary": _native_mount_boundary,
        }
        try:
            native_cases[sys.argv[1]]()
        except source._LinuxTaskSourceError as error:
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
