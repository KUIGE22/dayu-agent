"""用合成目录与独立 POSIX 进程验证宿主代际围栏。"""

from __future__ import annotations

import os
import select
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from dayu.host import host_store_schema_fence as fence
from dayu.host import host_store_v3_quiescence as quiescence
from dayu.host.host_store_schema_fence import (
    HostStoreSchemaFenceError,
    HostStoreSchemaFenceMode,
    _bootstrap_host_store_schema_generation_fence,
    acquire_host_store_schema_generation_fence,
)
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceScopeV1,
    HostStorePrivateCreationUmaskAuthorityV1,
    establish_host_store_private_creation_umask_authority_v1,
    resolve_host_store_maintenance_scope,
)
from dayu.workspace_paths import build_host_store_default_path

_INVALID = "HOST_STORE_SCHEMA_GENERATION_FENCE_INVALID"
_BUSY = "HOST_STORE_SCHEMA_GENERATION_FENCE_BUSY"
_LOCK = ".host_store_schema_generation.lock"
_SHARED = HostStoreSchemaFenceMode.SHARED
_EXCLUSIVE = HostStoreSchemaFenceMode.EXCLUSIVE
_WAIT_SECONDS = 12
_NS_PER_SECOND = 1_000_000_000


@pytest.fixture(scope="module", autouse=True)
def _startup_authority() -> Iterator[None]:
    """作用域内使用原工厂建立测试进程的启动权限。

    Args:
        无。
    Yields:
        可调用私有 bootstrap 的测试模块。
    Raises:
        HostStoreMaintenancePersistenceError: 测试宿主已建立不同的权限或多线程。
    """
    authority = establish_host_store_private_creation_umask_authority_v1()
    try:
        yield
    finally:
        os.umask(authority.old_umask_audit)
        quiescence._HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 = None


def _authority() -> HostStorePrivateCreationUmaskAuthorityV1:
    """读取本次测试实际从原工厂取得的唯一创建权限。

    Args:
        无。
    Returns:
        当前原厂权限。
    Raises:
        AssertionError: 未运行测试启动工厂。
    """
    authority = quiescence._HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1
    assert authority is not None
    return authority


@pytest.fixture
def workspace() -> Iterator[Path]:
    """创建父链满足原维护准入的合成工作区。

    Args:
        无。
    Yields:
        独占的合成根，不包含现有数据库。
    Raises:
        OSError: 无法创建合成目录。
    """
    with TemporaryDirectory(prefix=".dayu-generation-fence-test-", dir=Path.home().resolve()) as directory:
        root = Path(directory)
        build_host_store_default_path(root).parent.mkdir(parents=True, mode=0o700)
        yield root
    assert not fence._OWNED_FDS


def _scope(workspace: Path) -> HostStoreMaintenanceScopeV1:
    """通过现有 F0 resolver 读取实际 SQLite 槽位。

    Args:
        workspace: 本测试拥有的合成根。
    Returns:
        原生产路径逻辑生成的统一 scope。
    Raises:
        HostStoreMaintenancePersistenceError: 合成目录未通过真实边界。
    """
    return resolve_host_store_maintenance_scope(
        str(build_host_store_default_path(workspace)), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
    )


def _deadline(seconds: float = 4) -> int:
    """构造本进程单调时钟域的测试 deadline。

    Args:
        seconds: 往后保留的时长。
    Returns:
        绝对 monotonic_ns 截止点。
    Raises:
        无。
    """
    return time.monotonic_ns() + int(seconds * _NS_PER_SECOND)


def _publish(workspace: Path) -> Path:
    """调用真实独占 bootstrap 创建或读回固定锁。

    Args:
        workspace: 本测试拥有的根。
    Returns:
        同一个发布锁的路径。
    Raises:
        HostStoreSchemaFenceError: 合成锁无法建立。
    """
    with _bootstrap_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), deadline_monotonic_ns=_deadline(),
        private_creation_umask_authority=_authority(),
    ) as held:
        held.recheck()
    return build_host_store_default_path(workspace).parent / _LOCK


def _conflict(workspace: Path, mode: HostStoreSchemaFenceMode) -> str:
    """让独立解释器调用实际围栏，返回稳定结果。

    Args:
        workspace: 与本测试共用的合成根。
        mode: 独立进程要求的锁模式。
    Returns:
        held 或固定错误码。
    Raises:
        subprocess.SubprocessError: 子进程失败或超期。
    """
    result = subprocess.run(
        _argv(workspace, "acquire", mode.value), capture_output=True, text=True, check=True, timeout=_WAIT_SECONDS,
    )
    assert result.stderr == ""
    return result.stdout.strip()


def _argv(workspace: Path, action: str, *args: str) -> tuple[str, ...]:
    """构造固定、仅消费合成路径的子进程命令。

    Args:
        workspace: 本测试的根。
        action: 本文件固定探针动作。
        args: 有限额外参数。
    Returns:
        命令及参数，不经过 shell。
    Raises:
        无。
    """
    return (
        sys.executable, "-B", "-c", "import runpy,sys; runpy.run_path(sys.argv.pop(1), run_name='__main__')",
        str(Path(__file__).absolute()), str(workspace), action, *args,
    )


def test_only_bootstrap_publishes_exact_file(workspace: Path) -> None:
    """验证两种普通获取只消费、恢复空锁以及同范围 DB 观察。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: 锁创建、身份或最终释放不符合合同。
    """
    path = build_host_store_default_path(workspace)
    lock = path.parent / _LOCK
    scope = _scope(workspace)
    for mode in (_SHARED, _EXCLUSIVE):
        with pytest.raises(HostStoreSchemaFenceError, match=_INVALID), acquire_host_store_schema_generation_fence(
            str(workspace), scope=scope, mode=mode, deadline_monotonic_ns=_deadline(),
        ):
            pytest.fail("普通模式创建了锁")
        assert not lock.exists()
    assert _publish(workspace) == lock
    before = lock.stat()
    assert stat.S_ISREG(before.st_mode) and stat.S_IMODE(before.st_mode) == 0o600
    assert (before.st_uid, before.st_gid, before.st_size, before.st_nlink) == (os.geteuid(), os.getegid(), 0, 1)
    assert _publish(workspace).stat() == before
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        path.write_bytes(b"synthetic replacement, not SQLite")
        path.chmod(0o600)
        held.recheck()
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
        held.recheck()
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID), acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_SHARED, deadline_monotonic_ns=_deadline(),
    ):
        pytest.fail("过期的数据库初始观察通过")
    assert _conflict(workspace, _SHARED) == "held"


@pytest.mark.parametrize("variant", ("alias", "foreign_parent", "wrong_owner", "wrong_hash", "expired", "invalid_clock"))
def test_original_scope_and_deadline_are_bound(workspace: Path, variant: str) -> None:
    """拒绝非规范路径、改造 scope 或无法使用的获取截止点。

    Args:
        workspace: 合成 Host 根。
        variant: 实际输入漂移种类。
    Returns:
        无。
    Raises:
        AssertionError: 在输入闭合前创建了锁。
    """
    root = str(workspace)
    scope = _scope(workspace)
    deadline = _deadline()
    expected = _INVALID
    if variant == "alias":
        root += "/."
    elif variant == "foreign_parent":
        scope = replace(scope, parent_st_ino=scope.parent_st_ino + 1)
    elif variant == "wrong_owner":
        scope = replace(scope, expected_gid=scope.expected_gid + 1)
    elif variant == "wrong_hash":
        scope = replace(scope, parent_identity_sha256="0" * 64)
    elif variant == "expired":
        deadline = _deadline(-1)
        expected = _BUSY
    else:
        deadline = 0
    with pytest.raises(HostStoreSchemaFenceError, match=expected), _bootstrap_host_store_schema_generation_fence(
        root, scope=scope, deadline_monotonic_ns=deadline, private_creation_umask_authority=_authority(),
    ):
        pytest.fail("错误输入取得了新锁")
    assert not (build_host_store_default_path(workspace).parent / _LOCK).exists()


@pytest.mark.parametrize("variant", ("symlink", "hardlink", "mode", "content", "directory", "fifo"))
def test_existing_lock_is_refused_without_repair(workspace: Path, variant: str) -> None:
    """原生构造异常 inode 或元数据，并核验拒绝不做修复。

    Args:
        workspace: 合成 Host 根。
        variant: 锁文件异常种类。
    Returns:
        无。
    Raises:
        AssertionError: 异常被作为永久锁接受或修改。
    """
    lock = build_host_store_default_path(workspace).parent / _LOCK
    other = lock.parent / "synthetic-other"
    if variant == "symlink":
        other.touch(mode=0o600)
        lock.symlink_to(other)
    elif variant == "hardlink":
        other.touch(mode=0o600)
        os.link(other, lock)
    elif variant == "directory":
        lock.mkdir(mode=0o700)
    elif variant == "fifo":
        os.mkfifo(lock, mode=0o600)
    else:
        lock.write_bytes(b"changed" if variant == "content" else b"")
        lock.chmod(0o644 if variant == "mode" else 0o600)
    before = lock.lstat()
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
        _publish(workspace)
    after = lock.lstat()
    assert (before.st_mode, before.st_ino, before.st_nlink, before.st_size) == (
        after.st_mode, after.st_ino, after.st_nlink, after.st_size,
    )


@pytest.mark.parametrize("entry", ("lock", "parent", "ancestor", "database"))
def test_lexically_distinct_filesystem_entries_do_not_alias(workspace: Path, entry: str) -> None:
    """即使文件系统忽略大小写，围栏只承认精确物理拼写。

    Args:
        workspace: 合成 Host 根。
        entry: 重命名为不同大小写的实际目录项。
    Returns:
        无。
    Raises:
        AssertionError: 原 canonical 名称接受了不同拼写。
    """
    path = build_host_store_default_path(workspace)
    if entry == "database":
        path.touch(mode=0o600)
    lock = _publish(workspace)
    scope = _scope(workspace)
    target = {"lock": lock, "parent": lock.parent, "ancestor": lock.parent.parent, "database": path}[entry]
    alternate = target.with_name(target.name.upper())
    target.rename(alternate)
    assert alternate.name in os.listdir(alternate.parent)
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID), acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ):
        pytest.fail("不同拼写通过")


@pytest.mark.parametrize("entry", ("lock", "parent", "ancestor"))
def test_held_path_replacement_fails_and_still_releases(workspace: Path, entry: str) -> None:
    """替换锁项、数据库父目录或其祖先后，原句柄停止授权。

    Args:
        workspace: 合成工作区。
        entry: 本测试删除和重建的正式路径组件。
    Returns:
        无。
    Raises:
        AssertionError: 旧句柄接受新 inode 或清理遗漏。
    """
    lock = _publish(workspace)
    original = {"lock": lock, "parent": lock.parent, "ancestor": lock.parent.parent}[entry]
    moved = original.with_name(original.name + ".old")
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID), acquire_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        original.rename(moved)
        if entry == "lock":
            original.touch(mode=0o600)
        else:
            original.mkdir(mode=0o700)
        with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
            held.recheck()
    assert not fence._OWNED_FDS
    if entry == "lock":
        assert original.stat().st_ino != moved.stat().st_ino
        original.unlink()
    else:
        original.rmdir()
    moved.rename(original)
    assert _conflict(workspace, _EXCLUSIVE) == "held"


def test_ordinary_acquire_refuses_deadline_crossed_in_final_check(
    workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """普通模式即使已得原生锁，最终核验跨越截止点也须释放。

    Args:
        workspace: 合成 Host 根。
        monkeypatch: 用例独占的单调时钟注入。
    Returns:
        无。
    Raises:
        AssertionError: 截止之后返回了可用句柄或未释放锁。
    """
    _publish(workspace)
    scope = _scope(workspace)
    now_ns = time.monotonic_ns()
    deadline = now_ns + _NS_PER_SECOND
    verify = fence.HostStoreSchemaGenerationFence.recheck

    def _clock() -> int:
        """读当前合成单调时钟。

        Args:
            无。
        Returns:
            当前时间。
        Raises:
            无。
        """
        return now_ns

    def _cross_deadline(held: fence.HostStoreSchemaGenerationFence) -> None:
        """在真实最终核验之后推进时钟到获取截止点。

        Args:
            held: 已通过真实 flock 获取的原句柄。
        Returns:
            无。
        Raises:
            HostStoreSchemaFenceError: 实际路径或锁绑定失效。
        """
        nonlocal now_ns
        verify(held)
        now_ns = deadline

    with monkeypatch.context() as scoped:
        scoped.setattr(fence.time, "monotonic_ns", _clock)
        scoped.setattr(fence.HostStoreSchemaGenerationFence, "recheck", _cross_deadline)
        with pytest.raises(HostStoreSchemaFenceError, match=_BUSY), acquire_host_store_schema_generation_fence(
            str(workspace), scope=scope, mode=_SHARED, deadline_monotonic_ns=deadline,
        ):
            pytest.fail("截止点之后返回了普通围栏")
        assert now_ns == deadline
    assert not fence._OWNED_FDS
    assert _conflict(workspace, _EXCLUSIVE) == "held"


@pytest.mark.parametrize("entry", ("parent", "ancestor"))
def test_held_check_revalidates_path_after_lock_inspection(
    workspace: Path, entry: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在持有检查的锁项读取中移动完整目录，核对末尾反向路径验证。

    Args:
        workspace: 合成 Host 根。
        entry: 移动数据库直接父目录或其祖先。
        monkeypatch: 仅在单次真实锁项检查中注入重命名。
    Returns:
        无。
    Raises:
        AssertionError: 没有执行重命名，或旧目录 FD 仍被视为可达。
    """
    lock = _publish(workspace)
    original = lock.parent if entry == "parent" else lock.parent.parent
    moved = original.with_name(original.name + ".late")
    verify = fence._Lock.verify

    def _move_during_lock_check(
        binding: fence._Lock, parent_fd: int, scope: HostStoreMaintenanceScopeV1,
    ) -> None:
        """移动旧父链后仍用保持打开的 FD 完成实际锁项检查。

        Args:
            binding: 原生已锁定的空锁。
            parent_fd: 原路径已移动但仍打开的父目录。
            scope: 合成工作区的维护范围。
        Returns:
            无。
        Raises:
            OSError: 原生目录移动或锁项读取失败。
        """
        original.rename(moved)
        verify(binding, parent_fd, scope)

    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        try:
            with monkeypatch.context() as scoped:
                scoped.setattr(fence._Lock, "verify", _move_during_lock_check)
                with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
                    held.recheck()
            assert moved.is_dir()
        finally:
            if moved.exists():
                moved.rename(original)
    assert _conflict(workspace, _EXCLUSIVE) == "held"


def test_independent_process_contention_and_reacquire(workspace: Path) -> None:
    """验证共享/独占矩阵和失败上下文之后重新获取。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: 实际内核锁竞争结果错误。
    """
    _publish(workspace)
    scope = _scope(workspace)
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_SHARED, deadline_monotonic_ns=_deadline(),
    ):
        assert _conflict(workspace, _SHARED) == "held"
        assert _conflict(workspace, _EXCLUSIVE) == _BUSY
    with pytest.raises(RuntimeError, match="synthetic context exit"), acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ):
        assert _conflict(workspace, _SHARED) == _BUSY
        assert _conflict(workspace, _EXCLUSIVE) == _BUSY
        raise RuntimeError("synthetic context exit")
    assert _conflict(workspace, _EXCLUSIVE) == "held"


def _bootstrap_process(workspace: Path) -> str:
    """在独立进程真实争抢初始锁并读回选中的 inode。

    Args:
        workspace: 独占合成工作区。
    Returns:
        子进程观察到的 inode 十进制。
    Raises:
        subprocess.SubprocessError: bootstrap 探针失败。
    """
    outcome = subprocess.run(
        _argv(workspace, "bootstrap"), capture_output=True, text=True, check=True, timeout=_WAIT_SECONDS,
    )
    assert outcome.stderr == ""
    return outcome.stdout.strip()


def test_concurrent_bootstrap_uses_one_durable_inode(workspace: Path) -> None:
    """首次并发创建两边只使用同一最终 inode，重复读取无遗留。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: 并发选择的持锁文件不一致。
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = tuple(pool.submit(_bootstrap_process, workspace) for _ in range(2))
        observed = tuple(item.result() for item in pending)
    lock = build_host_store_default_path(workspace).parent / _LOCK
    assert observed == (str(lock.stat().st_ino),) * 2
    assert tuple(lock.parent.iterdir()) == (lock,)


def test_create_requires_the_exact_startup_authority(workspace: Path) -> None:
    """同字段副本不能替代原启动工厂的唯一授权。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: 用复制的创建权创建了锁项。
    """
    with pytest.raises(HostStoreSchemaFenceError, match=_INVALID), _bootstrap_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), deadline_monotonic_ns=_deadline(),
        private_creation_umask_authority=replace(_authority()),
    ):
        pytest.fail("复制授予通过")
    assert not (build_host_store_default_path(workspace).parent / _LOCK).exists()


def test_stale_and_cross_thread_handles_cannot_recheck(workspace: Path) -> None:
    """仅同一持有上下文和执行线程可复核锁。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: 持有期或执行线程边界失效。
    """
    _publish(workspace)
    scope = _scope(workspace)
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        stale_copy = copy(held)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
                pool.submit(held.recheck).result()
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=scope, mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ):
        with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
            stale_copy.recheck()


def _raise_sync(_fd: int) -> None:
    """注入锁或目录 fsync 失败。

    Args:
        _fd: 当前测试预期被同步的描述符。
    Returns:
        无。
    Raises:
        OSError: 模拟原生同步失败。
    """
    raise OSError("synthetic fsync")


def test_sync_failure_releases_registered_fds(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """启动同步失败后回收本次锁和目录描述符，已发布 inode 可恢复。

    Args:
        workspace: 合成工作区。
        monkeypatch: 本异常用例的局部 patch。
    Returns:
        无。
    Raises:
        AssertionError: 同步失败被当作成功或遗留锁。
    """
    with monkeypatch.context() as scoped:
        scoped.setattr(fence.os, "fsync", _raise_sync)
        with pytest.raises(HostStoreSchemaFenceError, match=_INVALID):
            _publish(workspace)
    assert not fence._OWNED_FDS
    pathname = build_host_store_default_path(workspace).parent / _LOCK
    assert _publish(workspace).stat().st_ino == pathname.stat().st_ino


def _receive(process: subprocess.Popen[bytes]) -> bytes:
    """有界接收一条进程控制消息。

    Args:
        process: 本测试取得的子进程。
    Returns:
        一条实际发出的字节行。
    Raises:
        AssertionError: 子进程未在限时内发出状态。
    """
    assert process.stdout is not None
    ready, _, _ = select.select([process.stdout], [], [], _WAIT_SECONDS)
    assert ready
    return process.stdout.readline().strip()


def test_fork_child_cannot_unlock_or_retain_owner_flock(workspace: Path) -> None:
    """保持旧 child 存活，在父进程真实 SIGKILL 前后从第三进程比较围栏。

    Args:
        workspace: 合成根。
    Returns:
        无。
    Raises:
        AssertionError: stale child 解锁、持锁或错误关闭复用 FD。
    """
    _publish(workspace)
    process = subprocess.Popen(
        _argv(workspace, "fork-owner"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert process.stdin is not None
    try:
        assert _receive(process) == b"fork-ready"
        assert _conflict(workspace, _EXCLUSIVE) == _BUSY
        process.kill()
        assert process.wait(timeout=_WAIT_SECONDS) < 0
        assert _conflict(workspace, _EXCLUSIVE) == "held"
        process.stdin.close()
        assert _receive(process) == b"fork-exit"
        assert process.stderr is not None
        assert process.stderr.read() == b""
    finally:
        if not process.stdin.closed:
            process.stdin.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=_WAIT_SECONDS)
        assert process.stdout is not None
        assert process.stderr is not None
        process.stdout.close()
        process.stderr.close()


def test_fence_descriptors_are_close_on_exec(workspace: Path) -> None:
    """让无额外继承过滤的 exec 子进程确认围栏 inode 不可见。

    Args:
        workspace: 合成 Host 根。
    Returns:
        无。
    Raises:
        AssertionError: exec 后子进程仍拥有围栏 FD。
    """
    _publish(workspace)
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        fd = held._lock.fd
        info = os.fstat(fd)
        result = subprocess.run(
            _argv(workspace, "exec-fd", str(fd), str(info.st_dev), str(info.st_ino)),
            close_fds=False, capture_output=True, check=True, timeout=_WAIT_SECONDS,
        )
        assert result.stdout == b"detached\n" and result.stderr == b""


def _exercise_fork(workspace: Path) -> None:
    """让真实 fork 子进程检验 stale handle 后等待外部协调。

    Args:
        workspace: 父进程的合成根。
    Returns:
        无。
    Raises:
        AssertionError: child 错误保留了借用、解锁或关闭权限。
    """
    with acquire_host_store_schema_generation_fence(
        str(workspace), scope=_scope(workspace), mode=_EXCLUSIVE, deadline_monotonic_ns=_deadline(),
    ) as held:
        former_fd = held._lock.fd
        child = os.fork()
        if child:
            os.waitpid(child, 0)
            return
        assert not fence._OWNED_FDS
        try:
            with _bootstrap_host_store_schema_generation_fence(
                str(workspace), scope=_scope(workspace), deadline_monotonic_ns=_deadline(),
                private_creation_umask_authority=_authority(),
            ):
                raise AssertionError("fork accepted the parent's creation authority")
        except HostStoreSchemaFenceError as error:
            assert str(error) == _INVALID
        try:
            held.recheck()
        except HostStoreSchemaFenceError as error:
            assert str(error) == _INVALID
        else:
            raise AssertionError("fork accepted stale fence")
        replacement = os.open(os.devnull, os.O_RDONLY)
        if replacement != former_fd:
            os.dup2(replacement, former_fd, inheritable=False)
            os.close(replacement)
        reused = os.fstat(former_fd)
    assert os.fstat(former_fd) == reused and not fence._OWNED_FDS
    os.close(former_fd)
    print("fork-ready", flush=True)
    sys.stdin.buffer.read(1)
    print("fork-exit", flush=True)
    os._exit(0)


def _run_driver() -> None:
    """运行 pytest 调用的有限进程角色，业务路径始终合成。

    Args:
        无。命令行由当前测试固定生成。
    Returns:
        无。
    Raises:
        AssertionError: 未识别角色或 exec 后仍看见原锁 inode。
    """
    establish_host_store_private_creation_umask_authority_v1()
    workspace, action = Path(sys.argv[1]), sys.argv[2]
    if action == "bootstrap":
        with _bootstrap_host_store_schema_generation_fence(
            str(workspace), scope=_scope(workspace), deadline_monotonic_ns=_deadline(),
            private_creation_umask_authority=_authority(),
        ) as held:
            held.recheck()
            time.sleep(0.06)
            print(os.fstat(held._lock.fd).st_ino)
    elif action == "fork-owner":
        _exercise_fork(workspace)
    elif action == "acquire":
        try:
            with acquire_host_store_schema_generation_fence(
                str(workspace), scope=_scope(workspace), mode=HostStoreSchemaFenceMode(sys.argv[3]),
                deadline_monotonic_ns=_deadline(0.2),
            ) as held:
                held.recheck()
                print("held")
        except HostStoreSchemaFenceError as error:
            print(str(error))
    elif action == "exec-fd":
        fd, device, inode = (int(value) for value in sys.argv[3:])
        try:
            info = os.fstat(fd)
        except OSError:
            pass
        else:
            assert (info.st_dev, info.st_ino) != (device, inode)
        print("detached")
    else:
        raise AssertionError("unknown fence test action")


if __name__ == "__main__":
    _run_driver()
