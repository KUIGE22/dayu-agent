"""验证 Host V3 私有传输父端、真实继承及单叶离线打包证明。"""

import csv
import errno
import os
import select
import socket
import stat
import subprocess
import sys
import time
from base64 import urlsafe_b64encode
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from typing import Literal
from unittest.mock import patch
from tempfile import TemporaryDirectory
from struct import Struct
from zipfile import ZipFile

import pytest

from dayu import process_liveness
from dayu.contracts.official_launcher_evidence import HostStoreQuiescenceCancellationV1
from dayu.packaging.host_store_v3 import runtime_broker_handlers as handlers
from tests.cli.workspace_migrations.test_host_store_v3_cutover_client import _assert_direct_child
from test_host_store_v3_package_distribution import (
    _TOOL,
    _copy_source,
    _environment,
    _hold_source,
    _outside_forbidden,
    _read_fd,
    _recipe,
    _record,
    _run_stage,
    _tool_audit,
)

_PLATFORM_INVALID = "^HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID$"
_NATIVE_UNSUPPORTED = (errno.EPROTONOSUPPORT, errno.EPROTOTYPE, errno.EAFNOSUPPORT, errno.ENOSYS)
_TEST_LINUX_ATOMIC_FLAG = 0x80000
_CHILD_LEAF = "dayu/cli/workspace_migrations/host_store_v3_cutover_client.py"
_COMMON_CODEC = "dayu/contracts/host_store_v3_cutover_first_frame.py"
_SYNTHETIC_EPOCH = sha256(b"first-frame-test-local-monotonic").hexdigest()
_FIRST_FRAME_AUDIT = """import sys
forbidden = {'socket.__new__', 'socket.bind', 'socket.connect', 'sqlite3.connect', 'subprocess.Popen',
             'os.fork', 'os.forkpty', 'os.posix_spawn', 'os.exec'}
attempted = []
def audit(event, args):
    if event in forbidden:
        attempted.append(event)
        raise RuntimeError('unexpected resource')
sys.addaudithook(audit)
from dayu.contracts.host_store_v3_cutover_first_frame import HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1
assert HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1 == 115
assert not attempted
assert not any(name == 'dayu.host' or name == 'dayu.cli' or name.startswith('dayu.services') for name in sys.modules)
"""
_SOURCE_PARENT = Path("/Users/wsk/Documents/ChatGPT/投资agent/workspace/tmp")
_TRANSPORT_WORKTREES = (
    _SOURCE_PARENT / "Primary-Host-V3-Private-Transport-worktree-20261120",
    _SOURCE_PARENT / "Primary-Host-V3-Runtime-Slot-worktree-20261119",
)


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="requires native POSIX sockets")
def test_native_platform_matches_literal_socketpair_matrix() -> None:
    """比较真正内核矩阵与父端实现。Darwin 不支持时只验拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 内核矩阵与实现不一致或描述符泄漏。
    """
    import fcntl

    if sys.platform == "darwin":
        try:
            native_pair = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET, 0)
        except OSError as error:
            assert error.errno in _NATIVE_UNSUPPORTED
            with pytest.raises(handlers._CutoverPrivateSocketPlatformError, match=_PLATFORM_INVALID):
                with handlers._open_cutover_private_socket_pair_v1():
                    pytest.fail("unsupported Darwin socket unexpectedly yielded")
            return
        for endpoint in native_pair:
            endpoint.close()
    with handlers._open_cutover_private_socket_pair_v1() as (server, child):
        assert server.fileno() != child.fileno()
        for endpoint in (server, child):
            fd = endpoint.fileno()
            assert fd >= 3 and endpoint.getsockname() in ("", b"")
            assert endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_SEQPACKET
            assert fcntl.fcntl(fd, fcntl.F_GETFD) & fcntl.FD_CLOEXEC
    assert server.fileno() == child.fileno() == -1


@pytest.mark.skipif(sys.platform != "linux", reason="requires real Linux SEQPACKET")
def test_linux_direct_child_closes_exact_live_fd_without_application_imports() -> None:
    """在真实 Linux 仅传送实际 child 端，核实 parent 仍持原 server。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 真实继承读回、CLOEXEC、退出或清理失败。
    """
    with handlers._open_cutover_private_socket_pair_v1() as (server, child):
        before = os.fstat(server.fileno())
        assert before.st_ino != os.fstat(child.fileno()).st_ino
        _assert_direct_child(child, child.fileno(), branch="accept_without_ctypes", peer=server)
        after = os.fstat(server.fileno())
        assert (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
        assert not os.get_inheritable(server.fileno())
    assert server.fileno() == child.fileno() == -1


@pytest.mark.skipif(sys.platform != "linux", reason="requires real Linux SEQPACKET")
def test_linux_live_attempt_refuses_both_endpoints_and_wrong_post_bit() -> None:
    """实证双端误继承和未恢复 CLOEXEC 均提前清理。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 失败时仍活子未关闭选中 FD 或更改其它端。
    """
    with handlers._open_cutover_private_socket_pair_v1() as (server, child):
        _assert_direct_child(child, child.fileno(), branch="reject", extra_fd=server.fileno(), peer=server)
    with handlers._open_cutover_private_socket_pair_v1() as (server, child):
        _assert_direct_child(child, child.fileno(), branch="wrong_post", peer=server)


def test_linux_atomic_flags_and_no_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """受控观测确认 Linux 传入原子创建参数和仅一次 syscall。

    Args:
        monkeypatch: 只用于本次调用观察。
    Returns:
        无。
    Raises:
        AssertionError: 参数不精确或失败后尝试退回其它传输。
    """
    calls: list[tuple[int, int, int]] = []
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "linux")
        patch.setattr(socket, "SOCK_CLOEXEC", _TEST_LINUX_ATOMIC_FLAG, raising=False)

        def reject(family: int, kind: int, protocol: int) -> tuple[socket.socket, socket.socket]:
            """记录主动失败前的精确原生参数。

            Args:
                family: socket family。
                kind: socket type 及 flags。
                protocol: 协议号。
            Returns:
                无。固定注入创建失败。
            Raises:
                OSError: 合成平台拒绝。
            """
            calls.append((family, kind, protocol))
            raise OSError(errno.EPROTONOSUPPORT, "synthetic native matrix failure")

        patch.setattr(socket, "socketpair", reject)
        with pytest.raises(handlers._CutoverPrivateSocketPlatformError, match=_PLATFORM_INVALID) as found:
            with handlers._open_cutover_private_socket_pair_v1():
                pytest.fail("invalid atomic platform yielded")
        assert found.value.__cause__ is None
    assert calls == [(socket.AF_UNIX, socket.SOCK_SEQPACKET | _TEST_LINUX_ATOMIC_FLAG, 0)]


def test_platform_missing_cloexec_and_unknown_platform_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """保持未知系统和缺少原子 flags 的固定诊断。

    Args:
        monkeypatch: 单测范围的平台信息替换。
    Returns:
        无。
    Raises:
        AssertionError: 未知或能力不完整的系统未停止。
    """
    for platform in ("dayu-unsupported-synthetic", "linux"):
        with monkeypatch.context() as patch:
            patch.setattr(sys, "platform", platform)
            patch.delattr(socket, "SOCK_CLOEXEC", raising=False)
            with pytest.raises(handlers._CutoverPrivateSocketPlatformError, match=_PLATFORM_INVALID):
                with handlers._open_cutover_private_socket_pair_v1():
                    pytest.fail("missing required kernel support")


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="requires native POSIX fcntl")
def test_darwin_flag_sequence_attempts_both_closes_after_second_end_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """用真实受持测试 FD 检查逐端 flags 顺序及异常归责。

    Args:
        monkeypatch: 仅控制此处测试的调用观察和注入故障。
    Returns:
        无。
    Raises:
        AssertionError: 调用顺序、第二端核查或两端清理不符。
    """
    import fcntl

    server, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    server_fd, child_fd = server.fileno(), child.fileno()
    calls: list[tuple[int, int]] = []
    closed: list[int] = []
    original_fcntl, original_close = fcntl.fcntl, socket.socket.close
    with ExitStack() as owners:
        owners.callback(original_close, server)
        owners.callback(original_close, child)
        with monkeypatch.context() as patch:
            patch.setattr(sys, "platform", "darwin")
            # 只验证调用顺序与失败清理。内核对 stream 的成功不是 SEQPACKET 证据。
            patch.setattr(socket, "SOCK_SEQPACKET", socket.SOCK_STREAM)

            def captured_pair(family: int, kind: int, protocol: int) -> tuple[socket.socket, socket.socket]:
                """将真实测试 FD 对交由故障路径管理。

                Args:
                    family: 应等于 AF_UNIX。
                    kind: 此处仅用于控制调用顺序的受控映射。
                    protocol: 原协议号。
                Returns:
                    独立合成的真实 socketpair。
                Raises:
                    AssertionError: 测试宿主调用抽象不成立。
                """
                assert (family, kind, protocol) == (socket.AF_UNIX, socket.SOCK_STREAM, 0)
                return server, child

            def observed_fcntl(fd: int, command: int, flags: int = 0) -> int:
                """执行实际 fcntl，并让第二端第二次读取失败。

                Args:
                    fd: 当前被观察端。
                    command: 本次实际 fcntl 命令。
                    flags: 设置命令值或查询默认值。
                Returns:
                    真正的 fcntl 结果。
                Raises:
                    OSError: 模拟第二端 post-readback 失败。
                """
                calls.append((fd, command))
                if fd == child_fd and command == fcntl.F_GETFD and calls.count((fd, command)) == 2:
                    raise OSError(errno.EIO, "synthetic second endpoint refusal")
                return original_fcntl(fd, command, flags)

            def observed_close(endpoint: socket.socket) -> None:
                """实际关闭各端，第一端返回故障以验证后续 close。

                Args:
                    endpoint: 当前返回到 close 路径的唯一合成端点。
                Returns:
                    无。
                Raises:
                    OSError: 测试第一 close 的错误返回。
                """
                fd = endpoint.fileno()
                closed.append(fd)
                original_close(endpoint)
                if fd == child_fd:
                    raise OSError(errno.EIO, "synthetic close fault")

            patch.setattr(socket, "socketpair", captured_pair)
            patch.setattr(fcntl, "fcntl", observed_fcntl)
            patch.setattr(socket.socket, "close", observed_close)
            with pytest.raises(handlers._CutoverPrivateSocketPlatformError, match=_PLATFORM_INVALID):
                with handlers._open_cutover_private_socket_pair_v1():
                    pytest.fail("invalid second endpoint yielded")
    expected = (fcntl.F_GETFD, fcntl.F_SETFD, fcntl.F_GETFD)
    assert calls == [(fd, command) for fd in (server_fd, child_fd) for command in expected]
    assert closed == [child_fd, server_fd]
    for fd in (server_fd, child_fd):
        with pytest.raises(OSError) as captured:
            os.fstat(fd)
        assert captured.value.errno == errno.EBADF


@pytest.mark.integration
def test_exact_cutover_leaf_independent_offline_wheel(tmp_path: Path) -> None:
    """对真候选单独构建 wheel，精确核对安装后的新叶和未激活 console。

    Args:
        tmp_path: pytest 独占的本轮离线构建父目录。
    Returns:
        无。
    Raises:
        AssertionError: 源、wheel、安装叶、工具或未激活回执不一致。
        OSError: 隔离构建树创建或读写失败。
    """
    root = Path(__file__).absolute().parents[2]
    assert root in _TRANSPORT_WORKTREES and root.resolve() == root
    _outside_forbidden(tmp_path)
    _tool_audit()
    with TemporaryDirectory(prefix="cutover-leaf-wheel-", dir=tmp_path) as directory:
        stage = Path(directory)
        _outside_forbidden(stage)
        for name in ("source", "wheel", "venv", "home", "tmp", "xdg-cache", "pip-cache", "pip-build-tracker"):
            (stage / name).mkdir(mode=0o700)
        source_dir, wheel_dir, venv = stage / "source", stage / "wheel", stage / "venv"
        with _hold_source(root) as original:
            expected_files = {path: _read_fd(original.files[path]) for path in (_CHILD_LEAF, _COMMON_CODEC)}
            for path, raw in expected_files.items():
                assert [row.sha256 for row in original.rows if row.path == path] == [sha256(raw).hexdigest()]
            _copy_source(original, source_dir)
            with _hold_source(root) as second:
                assert second.rows == original.rows
            environment = _environment(stage)
            try:
                _run_stage((str(_TOOL), "-I", "-B", "-m", "venv", str(venv)), environment)
                _run_stage((
                    str(_TOOL), "-I", "-B", "-m", "pip", "wheel", "--no-deps", "--no-index",
                    "--no-build-isolation", "--disable-pip-version-check", "--no-cache-dir",
                    "--wheel-dir", str(wheel_dir), str(source_dir),
                ), environment)
                wheels = list(wheel_dir.glob("*.whl"))
                assert len(wheels) == 1
                with ZipFile(wheels[0]) as archive:
                    for path, raw in expected_files.items():
                        assert archive.namelist().count(path) == 1
                        assert archive.read(path) == raw
                _run_stage((
                    str(venv / "bin/python"), "-I", "-B", "-m", "pip", "install", "--no-deps", "--no-index",
                    "--disable-pip-version-check", "--no-cache-dir", "--no-compile", str(wheels[0]),
                ), environment)
                site_paths = tuple((venv / "lib").glob("python*/site-packages"))
                assert len(site_paths) == 1
                site = site_paths[0]
                records = tuple(site.glob("dayu_agent-*.dist-info/RECORD"))
                assert len(records) == 1
                with records[0].open(encoding="utf-8", newline="") as record:
                    rows = tuple(csv.reader(record))
                for path, raw in expected_files.items():
                    installed = site / path
                    assert not installed.is_symlink() and installed.read_bytes() == raw
                    token = urlsafe_b64encode(sha256(raw).digest()).rstrip(b"=").decode("ascii")
                    assert [row for row in rows if row[0] == path] == [[path, "sha256=" + token, str(len(raw))]]
                interpreter = venv / "bin/python"
                _run_stage((str(interpreter), "-I", "-B", "-c", _FIRST_FRAME_AUDIT), environment)
                if _qualified_installed_first_frame_profile():
                    installed_child = site / _CHILD_LEAF
                    expected_sha = sha256(expected_files[_CHILD_LEAF]).digest()
                    homedir = stage / "home"
                    for outcome in ("accept", "wrong_sender", "expired"):
                        _run_installed_cutover_first_frame(interpreter, installed_child, expected_sha, home=homedir, outcome=outcome)
                    wrong_sha = bytes((expected_sha[0] ^ 1,)) + expected_sha[1:]
                    _run_installed_cutover_first_frame(interpreter, installed_child, wrong_sha, home=homedir, outcome="reject")
                console = _record(_run_stage((str(venv / "bin/dayu-host-store-v3"),), environment))
                assert console["stdout"] == _recipe()["runtime_success_stdout"].replace("\\n", "\n")
                assert console["stderr"] == ""
            finally:
                with _hold_source(root) as postflight:
                    assert postflight.rows == original.rows
    assert not stage.exists()


class _SyntheticFirstFrameClock:
    """真实单调时间与本次合成测试的稳定代。"""

    def monotonic_epoch_identity_sha256(self) -> str:
        """返回稳定合成时钟代。无输入，无异常。"""
        return _SYNTHETIC_EPOCH

    def now_monotonic_ns(self) -> int:
        """返回原系统单调纳秒。无输入，无异常。"""
        return time.monotonic_ns()

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """父使用 poll。额外等待是测试失败。"""
        raise AssertionError("unexpected second waiting route")


class _SyntheticFirstFrameCancellation:
    """只用于没有取消的合成路径。"""

    def raise_if_cancelled(self) -> None:
        """不发出测试取消，无参数及结果。"""
        return None


def _qualified_installed_first_frame_profile() -> bool:
    """用产品原生 profile 检查，仅决定是否执行安装子端的 Linux 正向测试。

    Args:
        无。
    Returns:
        当前平台满足生产的原生观察合同。
    Raises:
        StrictProcessObservationErrorV1: 观察失败并非受测 ABI 不受支持。
    """
    if sys.platform != "linux" or os.geteuid() == 0:
        return False
    clock = _SyntheticFirstFrameClock()
    try:
        process_liveness.verify_linux_cutover_first_frame_profile_v1(
            deadline_monotonic_ns=clock.now_monotonic_ns() + 5_000_000_000,
            expected_monotonic_epoch_identity_sha256=_SYNTHETIC_EPOCH,
            clock=clock, cancellation=_SyntheticFirstFrameCancellation(),
        )
    except process_liveness.StrictProcessObservationErrorV1 as error:
        if error.detail_code != "ABI_UNSUPPORTED":
            raise
        return False
    return True


def _run_installed_cutover_first_frame(
    interpreter: Path, child_file: Path, child_sha: bytes, *, home: Path,
    outcome: Literal["accept", "reject", "wrong_sender", "expired"] = "accept",
) -> None:
    """让真实测试父直接 exec 已从真实 wheel/RECORD 独立核验的 #7。

    Args:
        interpreter: 独立验证的一次性 wheel 安装 venv 的实际解释器。
        child_file: 同一不可混淆安装中的 #7 绝对路径。
        child_sha: FIRST 比对所用独立摘要。拒绝用例传受控错误值。
        home: 已验独占的合成 HOME，避免 NSS 或 ambient site 的额外资源探测。
        outcome: 本次可实际到达的父端判定。
    Returns:
        确证 EOF/实际 child 回收、无其它派发和原父端清理。
    Raises:
        AssertionError: 合成试验未沿真实父/子路径完成。
    """
    home_stat = home.lstat()
    assert home.is_absolute() and stat.S_ISDIR(home_stat.st_mode) and stat.S_IMODE(home_stat.st_mode) == 0o700
    assert home_stat.st_uid == os.geteuid()
    executable = interpreter.resolve(strict=True)
    interpreter_stat = executable.stat()
    with executable.open("rb") as source:
        executable_sha = sha256(source.read()).digest()
    clock = _SyntheticFirstFrameClock()
    cancellation = _SyntheticFirstFrameCancellation()
    window_ns = 2_000_000_000 if outcome == "expired" else 15_000_000_000
    deadline = clock.now_monotonic_ns() + window_ns
    with handlers._open_cutover_private_socket_pair_v1() as (server, child), handlers._open_cutover_first_stdio_v1() as stdio:
        pending = handlers._queue_cutover_first_challenge_v1(
            server, child, cutover_execution_id=b"cutover-fixture1", deadline_monotonic_ns=deadline,
            expected_monotonic_epoch_identity_sha256=_SYNTHETIC_EPOCH, clock=clock, cancellation=cancellation,
        )
        child_fd = child.fileno()
        process: subprocess.Popen[bytes] = subprocess.Popen(
            (str(interpreter), "-I", "-B", str(child_file), f"--inherited-bootstrap-fd={child_fd}"),
            cwd="/", env={"HOME": str(home), "LANG": "C", "LC_ALL": "C"},
            stdin=stdio.fd, stdout=stdio.fd, stderr=stdio.fd,
            close_fds=True, pass_fds=(child_fd,),
        )
        try:
            if outcome == "wrong_sender":
                _requeue_first_as_test_parent(server, child, process.pid)
            child.close()
            values = {
                "expected_executable_sha256": executable_sha,
                "expected_executable_dev_inode": (interpreter_stat.st_dev, interpreter_stat.st_ino),
                "expected_uid": os.geteuid(), "expected_gid": os.getegid(),
            }
            if outcome != "accept":
                if outcome == "expired":
                    assert select.select((server,), (), (), 1)[0] == [server]
                    while (remaining := deadline - clock.now_monotonic_ns()) > 0:
                        time.sleep(remaining / 1_000_000_000)
                with patch.object(handlers, "_cutover_receive_first_frame", wraps=handlers._cutover_receive_first_frame) as reader:
                    with pytest.raises(handlers._CutoverPrivateSocketPlatformError, match=_PLATFORM_INVALID):
                        handlers._observe_cutover_first_frame_v1(
                            pending, process, stdio=stdio, expected_child_file_sha256=child_sha, **values,
                        )
                    assert reader.call_count == (0 if outcome == "expired" else 1)
                assert server.fileno() == -1
            else:
                observation = handlers._observe_cutover_first_frame_v1(
                    pending, process, stdio=stdio, expected_child_file_sha256=child_sha, **values,
                )
                assert observation.start.pid == process.pid and observation.parent.start.pid == os.getpid()
                assert observation.start.kernel_start_token.startswith("LINUX_TICKS:")
                assert tuple(entry.number for entry in observation.descriptors) == (0, 1, 2, child_fd)
                assert server.getsockname() in ("", b"") and server.getpeername() in ("", b"")
                assert server.getsockopt(socket.SOL_SOCKET, handlers._CUTOVER_PASSCRED) == 0
                assert not os.get_inheritable(server.fileno())
                server.close()
            # 过期路径未收取 FIRST，真实 Linux 以 reset 结束子端。
            assert process.wait(timeout=5) == (2 if outcome == "expired" else 0)
        finally:
            if process.returncode is None:
                server.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    assert server.fileno() == child.fileno() == -1


def _requeue_first_as_test_parent(server: socket.socket, child: socket.socket, pid: int) -> None:
    """保留真实 #7 子存活，用相同原 FIRST 达到内核发送进程的敌对负例。

    Args:
        server: 测试父拥有的真实保留端。
        child: 测试父尚未关闭的唯一 child-end 副本。
        pid: 原实际 Popen 直接子进程 PID。
    Returns:
        已从实际父进程向同一原通道排入相同 FIRST 内容。
    Raises:
        AssertionError: 原真实首帧或内核凭据未到达。
    """
    assert select.select((server,), (), (), 5)[0] == [server]
    ucred = Struct("=iII")
    raw, ancillary, flags, address = server.recvmsg(
        115, socket.CMSG_SPACE(ucred.size), socket.MSG_DONTWAIT | handlers._CUTOVER_RECEIVE_CLOEXEC,
    )
    assert len(raw) == 115 and flags in (0, handlers._CUTOVER_RECEIVE_CLOEXEC)
    assert address in (None, "", b"") and len(ancillary) == 1
    level, kind, data = ancillary[0]
    assert (level, kind) == (socket.SOL_SOCKET, handlers._CUTOVER_CREDENTIALS)
    assert ucred.unpack(data) == (pid, os.geteuid(), os.getegid())
    assert child.send(raw, socket.MSG_DONTWAIT) == len(raw)


@pytest.mark.parametrize(("platform", "uid", "detail", "qualified"), (
    ("darwin", 501, None, False), ("linux", 0, None, False), ("linux", 1000, None, True),
    ("linux", 1000, "ABI_UNSUPPORTED", False), ("linux", 1000, "DEADLINE_EXCEEDED", False),
))
def test_offline_wheel_only_gates_native_first_frame_for_exact_profile(
    monkeypatch: pytest.MonkeyPatch, platform: str, uid: int, detail: Literal["ABI_UNSUPPORTED", "DEADLINE_EXCEEDED"] | None,
    qualified: bool,
) -> None:
    """仅以正式 profile 的 ABI 拒绝关闭正向矩阵，保留其它故障。

    Args:
        monkeypatch: 局部选择平台及原 profile 的结果。
        platform: 测试入口的系统类别。
        uid: 测试入口的当前有效 UID。
        detail: 真实 profile 检查的分支诊断。
        qualified: 此平台能否运行真实正向。
    Returns:
        无。
    Raises:
        AssertionError: 意外屏蔽了 profile 故障或绕过原判定。
    """
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "geteuid", lambda: uid)
    error = (
        process_liveness.StrictProcessObservationErrorV1(detail_code=detail, pid=None, tid=None, fd=None)
        if detail else None
    )
    with patch.object(process_liveness, "verify_linux_cutover_first_frame_profile_v1", side_effect=error) as verify:
        if detail == "DEADLINE_EXCEEDED":
            with pytest.raises(process_liveness.StrictProcessObservationErrorV1, match="^DEADLINE_EXCEEDED$"):
                _qualified_installed_first_frame_profile()
        else:
            assert _qualified_installed_first_frame_profile() is qualified
        assert verify.call_count == int(platform == "linux" and uid != 0)
