"""验证真实切换子进程的 FD 入口和仍存活时的关闭归责。"""

import errno
import json
import os
import runpy
import select
import socket
import subprocess
import sys
import unittest
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager, nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from struct import pack
from time import monotonic_ns
from types import SimpleNamespace
from typing import Literal, TypeAlias, cast
from unittest.mock import Mock, patch

import pytest

from dayu.contracts import host_store_v3_cutover_first_frame as frames

_LEAF = Path(__file__).resolve().parents[3] / "dayu/cli/workspace_migrations/host_store_v3_cutover_client.py"
_PLATFORM_INVALID = "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"
_TIMEOUT = 8
_MARKER_CAP = 512
_Branch: TypeAlias = Literal[
    "accept", "accept_without_ctypes", "reject", "wrong_pre", "wrong_post", "enumeration", "inventory", "missing_ctypes",
    "regular",
]
_CHILD_SOURCE = r"""
import builtins, errno, fcntl, json, os, runpy, socket, sys

leaf, branch, selected, extra = %r, %r, %r, %r
assert sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode and "site" not in sys.modules
exact = ["-c", f"--inherited-bootstrap-fd={selected}"]
assert sys.argv == exact
original_import = builtins.__import__
ctypes_attempts = []

def without_ctypes(name, *args, **kwargs):
    if name == "ctypes":
        ctypes_attempts.append(name)
        raise ImportError("synthetic absent optional ctypes")
    return original_import(name, *args, **kwargs)

if branch in ("accept_without_ctypes", "missing_ctypes"):
    builtins.__import__ = without_ctypes
exports = runpy.run_path(leaf)
assert sys.argv == exact and "site" not in sys.modules
verify = exports["_read_inherited_bootstrap_fd_v1"]
rejection = exports["_CutoverInheritedFdError"]
original_fcntl = fcntl.fcntl
original_socket = socket.socket
adoption_errors = []

def observe_regular_adoption(*args, **kwargs):
    assert not args and kwargs == {"fileno": selected}
    try:
        return original_socket(*args, **kwargs)
    except OSError as exc:
        adoption_errors.append(exc.errno)
        assert original_fcntl(selected, fcntl.F_GETFD) == 0
        raise

def identity(fd):
    facts = os.fstat(fd)
    return (facts.st_dev, facts.st_ino, original_fcntl(fd, fcntl.F_GETFD))

def fail_inventory():
    raise OSError(errno.EIO, "synthetic fd inventory failure")

def ignore_restore(fd, command, *args):
    if fd == selected and command == fcntl.F_SETFD:
        return 0
    return original_fcntl(fd, command, *args)

extra_before = None if extra is None else identity(extra)
standard_before = [identity(fd) for fd in range(3)]
if branch == "regular":
    socket.socket = observe_regular_adoption
elif branch == "wrong_pre":
    original_fcntl(selected, fcntl.F_SETFD, fcntl.FD_CLOEXEC)
elif branch == "wrong_post":
    fcntl.fcntl = ignore_restore
elif branch == "enumeration":
    inventory_name = "_linux_live_fds" if sys.platform == "linux" else "_darwin_live_fds"
    verify.__wrapped__.__globals__[inventory_name] = fail_inventory
elif branch == "inventory":
    inventory = exports["_darwin_live_fds"]()
    assert {fd for fd in inventory if fd >= 3} == {selected}

seen = None
expect_accept = branch in ("accept", "accept_without_ctypes")
try:
    with verify(sys.argv[1:]) as (endpoint, proof):
        assert expect_accept
        assert endpoint.fileno() == proof.fd == selected
        assert proof.inherited_cloexec is False and proof.restored_cloexec is True
        assert not os.get_inheritable(selected)
        st_dev, st_ino, _ = identity(selected)
        assert (proof.st_dev, proof.st_ino) == (st_dev, st_ino)
        seen = [proof.st_dev, proof.st_ino]
except rejection as exc:
    assert not expect_accept and str(exc) == "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"
    assert exc.__cause__ is None
else:
    assert expect_accept
assert ctypes_attempts == (["ctypes"] if branch == "missing_ctypes" else [])
assert adoption_errors == ([errno.ENOTSOCK] if branch == "regular" else [])
assert [identity(fd) for fd in range(3)] == standard_before
try:
    original_fcntl(selected, fcntl.F_GETFD)
except OSError as exc:
    assert exc.errno == errno.EBADF
else:
    raise AssertionError("selected descriptor still open")
if extra is not None:
    assert identity(extra) == extra_before
marker = json.dumps([os.getpid(), os.getppid(), seen]).encode("ascii") + b"\n"
assert len(marker) <= 512 and os.write(1, marker) == len(marker)
assert sys.stdin.buffer.read(1) == b"x"
"""


def _assert_direct_child(
    selected: socket.socket | None,
    selected_fd: int,
    *,
    branch: _Branch,
    extra_fd: int | None = None,
    peer: socket.socket | None = None,
) -> None:
    """核对真正直系 exec 子进程已关闭所选 FD，而子进程尚未退出。

    Args:
        selected: 若父进程持有 socket 型副本，在 spawn 后立即关闭。
        selected_fd: 子进程参数带的合成原描述符编号。
        branch: 固定诊断模式。
        extra_fd: 可选且由 fixture 持有的独立额外 FD。
        peer: 若存在，父进程从真实 peer 读到 EOF 且零 frame。
    Returns:
        无。
    Raises:
        AssertionError: 原生子报告、关闭归责或回收不成立。
        OSError: 合成 direct child 无法建立。
    """
    if selected_fd >= 0:
        identity = os.fstat(selected_fd)
        inherited = (selected_fd,)
        named_fd = selected_fd
    else:
        identity = None
        inherited = ()
        named_fd = 100_003  # 此受限子进程从未继承该号码。
    if extra_fd is not None:
        inherited += (extra_fd,)
    source = _CHILD_SOURCE % (str(_LEAF), branch, named_fd, extra_fd)
    process = subprocess.Popen(
        (sys.executable, "-I", "-S", "-B", "-c", source, f"--inherited-bootstrap-fd={named_fd}"),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        close_fds=True, pass_fds=inherited, env={"LANG": "C", "LC_ALL": "C"},
    )
    try:
        if selected is not None:
            selected.close()
        assert process.stdin is not None and process.stdout is not None and process.stderr is not None
        ready, _, _ = select.select((process.stdout,), (), (), _TIMEOUT)
        assert ready
        marker = os.read(process.stdout.fileno(), _MARKER_CAP)
        if not marker and process.poll() is not None:
            _, failure = process.communicate(timeout=_TIMEOUT)
            raise AssertionError(failure.decode("utf-8"))
        assert marker.endswith(b"\n") and marker.count(b"\n") == 1
        expected = (
            [identity.st_dev, identity.st_ino]
            if branch in ("accept", "accept_without_ctypes") and identity is not None else None
        )
        assert json.loads(marker) == [process.pid, os.getpid(), expected]
        assert process.poll() is None
        if peer is not None:
            assert not os.get_inheritable(peer.fileno())
            peer.settimeout(_TIMEOUT)
            assert peer.recv(1) == b""
        out, err = process.communicate(b"x", timeout=_TIMEOUT)
        assert (process.returncode, out, err) == (0, b"", b"")
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=_TIMEOUT)


class CutoverChildDescriptorTests(unittest.TestCase):
    """直接 exec 及恶意输入的独立机械回归。"""

    def test_exact_argv(self) -> None:
        """拒绝不同形状、额外参数、符号、前导零、Unicode 和越界。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 非规范 argv 被接受。
        """
        leaf = runpy.run_path(str(_LEAF))
        parse = cast(Callable[[Sequence[str]], int], leaf["_parse_bootstrap_argv"])
        error = cast(type[RuntimeError], leaf["_CutoverInheritedFdError"])
        assert parse(("--inherited-bootstrap-fd=3",)) == 3
        for argv in (
            (), ("--inherited-bootstrap-fd", "3"), ("--inherited-bootstrap-fd=3", "--inherited-bootstrap-fd=3"),
            ("--other=3",), ("--inherited-bootstrap-fd=",), ("--inherited-bootstrap-fd=+3",),
            ("--inherited-bootstrap-fd=-3",), ("--inherited-bootstrap-fd=03",), ("--inherited-bootstrap-fd=٣",),
            ("--inherited-bootstrap-fd=2",), ("--inherited-bootstrap-fd=2147483648",), ("--inherited-bootstrap-fd=33333333333",),
        ):
            with self.assertRaisesRegex(error, f"^{_PLATFORM_INVALID}$"):
                parse(argv)

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX native fd inventory")
    def test_unowned_and_nonsocket_targets(self) -> None:
        """透传 closed 号码及真实 regular FD，验证活子进程内回收。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: closed FD 或非 socket 错误归责。
        """
        _assert_direct_child(None, -1, branch="reject")
        with _LEAF.open("rb") as regular:
            _assert_direct_child(None, regular.fileno(), branch="regular")

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX native fd inventory")
    def test_wrong_type_and_before_inventory_fails(self) -> None:
        """检查程序具有真实 stream、wrong pre bit 与枚举故障的关闭路径。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 路径退出时选中 fd 仍存活。
        """
        for branch in ("reject", "wrong_pre", "enumeration"):
            peer, selected = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            with peer, selected:
                _assert_direct_child(selected, selected.fileno(), branch=branch, peer=peer)

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX native fd inventory")
    def test_extra_fd_keeps_own_identity(self) -> None:
        """仍活子关闭所选端而不关闭或更改额外真实继承文件。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 额外文件被 verifier 改动。
        """
        peer, selected = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with peer, selected, open(os.devnull, "rb") as extra:
            _assert_direct_child(selected, selected.fileno(), branch="reject", peer=peer, extra_fd=extra.fileno())

    @unittest.skipUnless(sys.platform == "darwin", "requires native libproc")
    def test_darwin_native_full_inventory(self) -> None:
        """实际 Darwin 支持唯一描述符枚举及五项缓冲饱和拒绝。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: native libproc 证据不完整。
        """
        peer, selected = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with peer, selected:
            _assert_direct_child(selected, selected.fileno(), branch="inventory", peer=peer)
        peer, selected = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with peer, selected:
            _assert_direct_child(selected, selected.fileno(), branch="missing_ctypes", peer=peer)
        leaf = runpy.run_path(str(_LEAF))
        list_fds = cast(Callable[[], set[int]], leaf["_darwin_live_fds"])
        error = cast(type[RuntimeError], leaf["_CutoverInheritedFdError"])
        descriptors = [os.open(os.devnull, os.O_RDONLY) for _ in range(5)]
        try:
            with self.assertRaisesRegex(error, f"^{_PLATFORM_INVALID}$"):
                list_fds()
        finally:
            for fd in descriptors:
                os.close(fd)

    @unittest.skipUnless(sys.platform == "linux", "requires Linux socket types")
    def test_linux_native_wrong_family_and_abstract_name(self) -> None:
        """核对非 AF_UNIX family 和 Linux abstract socket 都拒绝。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 非私有 anonymous route 被接纳。
        """
        with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as inet:
            _assert_direct_child(inet, inet.fileno(), branch="reject")
        with closing(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)) as abstract:
            abstract.bind(b"\x00")
            assert abstract.getsockname()
            _assert_direct_child(abstract, abstract.fileno(), branch="reject")

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX fd pointer checks")
    def test_linux_inventory_rejects_inexact_scan_before_marking_live(self) -> None:
        """用真实 F_GETFD 检查临时目录形状和早拒，目录值为合成输入。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 重复、拼写、消失集合或非 EBADF 退出不精确。
        """
        import fcntl

        leaf = runpy.run_path(str(_LEAF))
        list_fds = cast(Callable[[], set[int]], leaf["_linux_live_fds"])
        error = cast(type[RuntimeError], leaf["_CutoverInheritedFdError"])
        missing_number = "100003"
        with open(os.devnull, "rb") as live:
            live_number = str(live.fileno())
            with patch.object(os, "scandir", return_value=nullcontext(iter(
                (SimpleNamespace(name=live_number), SimpleNamespace(name=missing_number)),
            ))):
                assert list_fds() == {live.fileno()}
            for names in (
                (live_number, live_number), ("0" + live_number,), ("٣",), ("33333333333",),
                ("0", "1", "2", "3", "4", "5"), (missing_number, "100004"), (live_number,),
            ):
                with patch.object(
                    os, "scandir", return_value=nullcontext(iter(SimpleNamespace(name=name) for name in names)),
                ):
                    with self.assertRaisesRegex(error, f"^{_PLATFORM_INVALID}$"):
                        list_fds()
            with (
                patch.object(os, "scandir", return_value=nullcontext(iter((SimpleNamespace(name=live_number),)))),
                patch.object(fcntl, "fcntl", side_effect=OSError(errno.EIO, "synthetic scan failure")),
                self.assertRaises(OSError) as captured,
            ):
                list_fds()
            assert captured.exception.errno == errno.EIO

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX native sockets")
    def test_controlled_adoption_transfers_fd_and_closes_after_body(self) -> None:
        """在受控 inventory 下核实正常 socket adopt 和非传输异常归责。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: 采用时交换 FD、吞掉用户异常或未精确关闭。
        """
        leaf = runpy.run_path(str(_LEAF))
        verify = leaf["_read_inherited_bootstrap_fd_v1"]
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with parent, child:
            fd = child.detach()
            os.set_inheritable(fd, True)
            with (
                patch.object(sys, "platform", "linux"),
                patch.dict(verify.__wrapped__.__globals__, {"_linux_live_fds": lambda: {fd}}),
                patch.object(socket, "SOCK_SEQPACKET", socket.SOCK_STREAM),
                self.assertRaisesRegex(InterruptedError, "^synthetic body$"),
            ):
                with verify((f"--inherited-bootstrap-fd={fd}",)) as (actual, record):
                    assert actual.fileno() == record.fd == fd and not os.get_inheritable(fd)
                    raise InterruptedError("synthetic body")
            with self.assertRaises(OSError) as captured:
                os.fstat(fd)
            assert captured.exception.errno == errno.EBADF

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires POSIX native sockets")
    def test_controlled_pre_flag_wrong_inventory_and_wrapper_failure_close_raw(self) -> None:
        """受控分支共用真实 open/close 以补齐本地覆盖率。

        Args:
            无。
        Returns:
            无。
        Raises:
            AssertionError: raw owner 在采用前的任何拒绝遗漏关闭。
        """
        leaf = runpy.run_path(str(_LEAF))
        error = cast(type[RuntimeError], leaf["_CutoverInheritedFdError"])
        verify = leaf["_read_inherited_bootstrap_fd_v1"]
        for failure in ("pre_flag", "inventory", "not_socket"):
            fd = os.open(os.devnull, os.O_RDONLY)
            os.set_inheritable(fd, failure != "pre_flag")
            live = set() if failure == "inventory" else {fd}
            with (
                patch.object(sys, "platform", "linux"),
                patch.dict(verify.__wrapped__.__globals__, {"_linux_live_fds": lambda: live}),
                self.assertRaisesRegex(error, f"^{_PLATFORM_INVALID}$"),
            ):
                with verify((f"--inherited-bootstrap-fd={fd}",)):
                    raise AssertionError("unexpected owning socket")
            with self.assertRaises(OSError) as captured:
                os.fstat(fd)
            assert captured.exception.errno == errno.EBADF


def _literal_cutover_frames() -> tuple[bytes, bytes]:
    """给出不调用生产 codec 的首帧黄金字节。

    Args:
        无。
    Returns:
        54B challenge 和 115B first，含完整数值字段及固定头。
    Raises:
        无。
    """
    execution = bytes(range(1, 17))
    nonce = bytes(range(17, 49))
    challenge = b"DYFC\x01\x01" + execution + nonce
    first = (
        b"DYFC\x01\x02" + execution + nonce + bytes.fromhex("7fffffff") + b"\xbc" * 32
        + bytes.fromhex("000000030000000000000000ffffffffffffffff0001000502")
    )
    return challenge, first


def test_closed_cutover_frame_golden_and_hostile_bytes() -> None:
    """验证两帧逐字节、全部严格键宽和原整数闭区间。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一原始字节或恶意变体行为漂移。
    """
    challenge, first = _literal_cutover_frames()
    challenge_value = frames.HostStoreCutoverChallengeV1(bytes(range(1, 17)), bytes(range(17, 49)))
    first_value = frames.HostStoreCutoverFirstFrameV1(
        challenge_value.cutover_execution_id, challenge_value.nonce, (1 << 31) - 1, b"\xbc" * 32,
        3, 0, (1 << 64) - 1, 1, 5, 2,
    )
    assert frames.HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1 == len(challenge) == 54
    assert frames.HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1 == len(first) == 115
    assert frames.encode_host_store_cutover_challenge_v1(challenge_value) == challenge
    assert frames.decode_host_store_cutover_challenge_v1(challenge) == challenge_value
    assert frames.encode_host_store_cutover_first_frame_v1(first_value) == first
    assert frames.decode_host_store_cutover_first_frame_v1(first) == first_value

    for invalid in (challenge[:-1], challenge + b"\0", b"X" + challenge[1:], challenge[:4] + b"\x02" + challenge[5:],
                    challenge[:5] + b"\x02" + challenge[6:],
                    challenge[:6] + bytes(16) + challenge[22:], challenge[:22] + bytes(32)):
        with pytest.raises(frames.HostStoreCutoverFirstFrameError, match=_PLATFORM_INVALID):
            frames.decode_host_store_cutover_challenge_v1(invalid)
    for offset, replacement in (
        (0, b"\0"), (4, b"\x02"), (5, b"\x01"), (6, bytes(16)), (22, bytes(32)),
        (54, bytes(4)), (54, bytes.fromhex("80000000")), (58, bytes(32)), (90, bytes(4)),
        (90, bytes.fromhex("80000000")), (102, bytes(8)), (110, b"\0\x02"), (112, b"\0\x01"), (114, b"\x03"),
    ):
        with pytest.raises(frames.HostStoreCutoverFirstFrameError, match=_PLATFORM_INVALID):
            frames.decode_host_store_cutover_first_frame_v1(first[:offset] + replacement + first[offset + len(replacement):])
    for invalid in (first[:-1], first + b"\0", cast(bytes, bytearray(first))):
        with pytest.raises(frames.HostStoreCutoverFirstFrameError, match=_PLATFORM_INVALID):
            frames.decode_host_store_cutover_first_frame_v1(invalid)
    for invalid in (
        replace(first_value, pid=True), replace(first_value, fd_device=-1), replace(first_value, fd_device=1 << 64),
        replace(first_value, client_file_sha256=b"x"), replace(first_value, sockaddr_family=socket.AF_UNIX),
        replace(first_value, cloexec_flags=True), cast(frames.HostStoreCutoverFirstFrameV1, challenge_value),
    ):
        with pytest.raises(frames.HostStoreCutoverFirstFrameError, match=_PLATFORM_INVALID):
            frames.encode_host_store_cutover_first_frame_v1(invalid)


@pytest.mark.parametrize(
    ("closing_mask", "final_payload", "accepted"),
    ((select.POLLIN, b"", False), (select.POLLIN | select.POLLHUP, b"", True),
     (select.POLLIN | select.POLLHUP, b"x", False), (select.POLLHUP, b"", True)),
)
def test_child_requires_actual_hup_and_preserves_one_actual_scope(
    closing_mask: int, final_payload: bytes, accepted: bool,
) -> None:
    """确认子正常入口在没有 HUP 时不把空记录当父关闭。

    Args:
        closing_mask: 本次 poll 的终止状态。
        final_payload: 带 HUP 后原 recvmsg 见到的记录。
        accepted: 应按确切物理终态接受或拒绝。
    Returns:
        无。
    Raises:
        AssertionError: 正常通道或拒绝未达到确切终点。
    """
    leaf = runpy.run_path(str(_LEAF))
    run = leaf["_run_cutover_first_frame_child_v1"]
    rejected = leaf["_CutoverInheritedFdError"]
    endpoint = Mock(spec=socket.socket)
    sent: list[bytes] = []
    challenge, _ = _literal_cutover_frames()
    fd_proof = SimpleNamespace(fd=7, st_dev=11, st_ino=13, sockaddr_family=1, socket_type=5,
                               inherited_cloexec=False, restored_cloexec=True)
    owner: list[str] = []
    child_file_digest = b"\x65" * 32

    @contextmanager
    def inherited(argv: Sequence[str]) -> Iterator[tuple[socket.socket, SimpleNamespace]]:
        """用显式顺序见证保留唯一原 guard 的生命周期。

        Args:
            argv: 原本只解析 FD 的入口参数。
        Yields:
            用于该用例的定位凭据和实际注入 socket 接口。
        Raises:
            AssertionError: 生命周期事件或入参有变化。
        """
        assert list(argv) == ["--inherited-bootstrap-fd=7"]
        owner.append("guarded")
        try:
            yield cast(socket.socket, endpoint), fd_proof
        finally:
            owner.append("closed")

    def send(wire: bytes, flags: int) -> int:
        """记录唯一 FIRST 和发送方式。

        Args:
            wire: 应验证过的完整首帧。
            flags: 生产发送调用的非阻塞标记。
        Returns:
            本次原样记录的消息大小。
        Raises:
            AssertionError: 首帧失序或发送方式改变。
        """
        assert owner == ["guarded"] and flags == socket.MSG_DONTWAIT
        sent.append(wire)
        return len(wire)

    endpoint.send.side_effect = send
    observe = Mock(side_effect=[select.POLLIN, select.POLLOUT, closing_mask])
    receive = Mock(side_effect=[challenge, final_payload])
    with patch.dict(run.__globals__, {
        "_read_inherited_bootstrap_fd_v1": inherited,
        "_child_leaf_sha256": Mock(return_value=child_file_digest),
        "_child_poll": observe, "_receive_child_packet": receive,
    }), patch.object(sys, "platform", "linux"):
        if accepted:
            run(["--inherited-bootstrap-fd=7"])
        else:
            with pytest.raises(rejected, match=_PLATFORM_INVALID):
                run(["--inherited-bootstrap-fd=7"])
    assert owner == ["guarded", "closed"] and len(sent) == 1
    assert len({call.args[2] for call in observe.call_args_list + receive.call_args_list}) == 1
    assert receive.call_count == (2 if closing_mask & select.POLLHUP else 1)
    assert frames.decode_host_store_cutover_first_frame_v1(sent[0]) == frames.HostStoreCutoverFirstFrameV1(
        bytes(range(1, 17)), bytes(range(17, 49)), os.getpid(), child_file_digest, 7, 11, 13, 1, 5, 2,
    )


def test_child_fd_guard_failure_never_imports_neutral_codec() -> None:
    """证明原 FD 检查先执行，失败路径无业务依赖加载。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 先导入了 frame 合同或错误未映射。
    """
    leaf = runpy.run_path(str(_LEAF))
    run = leaf["_run_cutover_first_frame_child_v1"]
    rejected = leaf["_CutoverInheritedFdError"]
    with patch("builtins.__import__", side_effect=AssertionError("unexpected import")), pytest.raises(
        rejected, match=_PLATFORM_INVALID,
    ):
        run(["--inherited-bootstrap-fd=unusable"])


def test_child_physical_digest_and_exact_file_alias_rejection(tmp_path: Path) -> None:
    """以合成实际普通文件检验 raw bytes 和别名失败。

    Args:
        tmp_path: pytest 专属目录。
    Returns:
        无。
    Raises:
        AssertionError: 脚本字节、别名、空文件或生命周期不符。
    """
    leaf = runpy.run_path(str(_LEAF))
    measure = leaf["_child_leaf_sha256"]
    rejected = leaf["_CutoverInheritedFdError"]
    content = b"abc\n"
    primary = tmp_path.resolve() / "synthetic.py"
    primary.write_bytes(content)
    alternative = primary.with_name("symlink.py")
    alternative.symlink_to(primary)
    deadline = monotonic_ns() + 2_000_000_000
    with patch.dict(measure.__globals__, {"__file__": str(primary)}):
        assert measure(deadline) == sha256(content).digest()
        with pytest.raises(rejected, match=_PLATFORM_INVALID):
            measure(monotonic_ns())
        primary.write_bytes(b"")
        with pytest.raises(rejected, match=_PLATFORM_INVALID):
            measure(deadline)
    with patch.dict(measure.__globals__, {"__file__": str(alternative)}), pytest.raises(rejected, match=_PLATFORM_INVALID):
        measure(deadline)


def test_child_discharges_every_delivered_right_before_invalid_body() -> None:
    """真实工作区管道用于验证错误控制项的多 FD 归责和零泄漏。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 受交 FD 未关闭或者使用了错误原生 flags。
    """
    leaf = runpy.run_path(str(_LEAF))
    receive = leaf["_receive_child_packet"]
    rejected = leaf["_CutoverInheritedFdError"]
    one, keep_one = os.pipe()
    two, keep_two = os.pipe()
    endpoint = Mock(spec=socket.socket)
    abi = 0x40000000
    ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, pack("=ii", one, two) + b"x")]
    endpoint.recvmsg.return_value = (b"too long", ancillary, socket.MSG_TRUNC | socket.MSG_CTRUNC | abi, None)
    try:
        with patch.object(socket, "MSG_CMSG_CLOEXEC", abi, create=True), pytest.raises(rejected, match=_PLATFORM_INVALID):
            receive(endpoint, 54, monotonic_ns() + 2_000_000_000)
        endpoint.recvmsg.assert_called_once_with(54, socket.CMSG_SPACE(4), socket.MSG_DONTWAIT | abi)
        for descriptor in (one, two):
            with pytest.raises(OSError, match="Bad file descriptor"):
                os.fstat(descriptor)
        assert os.fstat(keep_one) and os.fstat(keep_two)
    finally:
        for descriptor in (one, two, keep_one, keep_two):
            try:
                os.close(descriptor)
            except OSError as exc:
                assert exc.errno == errno.EBADF


def test_child_poll_never_accepts_readiness_at_absolute_deadline() -> None:
    """轮询向上取整也不会接受正好到期的实际就绪结果。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 标记、毫秒上界或最终期限核对未执行。
    """
    leaf = runpy.run_path(str(_LEAF))
    wait = leaf["_child_poll"]
    rejected = leaf["_CutoverInheritedFdError"]
    endpoint = Mock(spec=socket.socket)
    endpoint.fileno.return_value = 7
    poller = Mock()
    poller.poll.side_effect = [[], [(7, select.POLLIN)]]
    clock = Mock(side_effect=(0, 28_000_001, 29_500_001, 30_000_001))
    with patch.dict(wait.__globals__, {"monotonic_ns": clock}), patch.object(select, "poll", return_value=poller):
        with pytest.raises(rejected, match=_PLATFORM_INVALID):
            wait(endpoint, select.POLLIN, 30_000_001)
    poller.register.assert_called_once_with(7, select.POLLIN)
    assert [call.args for call in poller.poll.call_args_list] == [(25,), (1,)]
