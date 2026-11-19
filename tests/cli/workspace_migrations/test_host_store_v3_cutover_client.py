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
from collections.abc import Callable, Sequence
from contextlib import closing, nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, TypeAlias, cast
from unittest.mock import patch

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
