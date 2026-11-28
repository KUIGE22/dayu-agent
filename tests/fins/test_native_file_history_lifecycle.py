"""工作区 schema fence 的真实文件锁、租约与生命周期测试。"""

from __future__ import annotations

import os
import asyncio
import hashlib
import linecache
import json
import signal
import io
import select
import subprocess
import sys
import textwrap
import uuid
import threading
from pathlib import Path
from types import FrameType, TracebackType
from typing import BinaryIO, IO, Literal, Optional, TextIO

import pytest

import dayu.fins.storage._fs_storage_infra as infra_module
import dayu.file_lock as file_lock_module
import dayu.fins.storage.workspace_migration_fence as fence_module
from dayu.fins.storage._fs_storage_core import FsStorageCore
from dayu.fins.domain.document_models import BatchToken, FileObjectMeta
from dayu.fins.domain.document_models import SourceHandle
from dayu.fins.storage._fs_repository_factory import build_fs_repository_set
from dayu.fins.storage._fs_source_document_core import _has_filing_xbrl_instance_s3_key
from dayu.fins.storage.store_source import StoreFileSource
from dayu.fins.storage.workspace_migration_fence import (
    WorkspaceFenceError,
    acquire_workspace_exclusive_fence,
    acquire_workspace_shared_fence,
    ensure_workspace_fence_supported,
)

_PROCESS_TIMEOUT_SECONDS = 8.0


def test_s3_source_helpers_preserve_key_and_source_contract(tmp_path: Path) -> None:
    """验证 S3 来源 helper 的 XBRL 分类与 StoreFileSource 构造路径。

    Args:
        tmp_path: 隔离的本地工作区。

    Returns:
        无。

    Raises:
        AssertionError: S3 key 分类或 Source 构造行为不符合约定时抛出。
        ValueError: 非法 URI 未被拒绝时抛出。
    """

    assert _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_ins.xml")
    assert _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_htm.xml")
    assert _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report.xml")
    assert not _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_pre.xml")
    assert not _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_cal.xml")
    assert not _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_def.xml")
    assert not _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report_lab.xml")
    assert not _has_filing_xbrl_instance_s3_key("AAPL/filings/1/report.htm")

    core = build_fs_repository_set(
        workspace_root=tmp_path,
        file_store=_StagedStore(),
    ).core
    handle = SourceHandle(ticker="AAPL", document_id="fil_1", source_kind="filing")
    file_meta = FileObjectMeta(uri="s3://unit-test/AAPL/filings/fil_1/report.htm", etag="", size=0)

    assert isinstance(core.get_source(handle, file_meta), StoreFileSource)
    with pytest.raises(ValueError, match="file_meta.uri"):
        core.get_source(handle, FileObjectMeta(uri=" ", etag="", size=0))


class _FakeFcntl:
    """供平台 primitive 测试使用的 typed fcntl 替身。"""

    LOCK_EX = 1
    LOCK_SH = 2
    LOCK_NB = 4
    LOCK_UN = 8

    def __init__(self) -> None:
        """初始化 POSIX 锁操作记录。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.operations: list[tuple[int, int]] = []

    def flock(self, fd: int, operation: int) -> None:
        """记录一次 POSIX 锁操作。

        Args:
            fd: 文件描述符。
            operation: flock 标志。

        Returns:
            无。

        Raises:
            无。
        """

        self.operations.append((fd, operation))


class _FakeMsvcrt:
    """供 Windows shared primitive 测试使用的 typed byte-lock 替身。"""

    LK_NBLCK = 1
    LK_UNLCK = 2

    def __init__(self) -> None:
        """初始化 Windows 锁操作记录。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.operations: list[tuple[int, int, int]] = []

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        """记录一次 Windows byte-range 锁操作。

        Args:
            fd: 文件描述符。
            mode: 锁定或解锁模式。
            nbytes: 锁定字节数。

        Returns:
            无。

        Raises:
            无。
        """

        self.operations.append((fd, mode, nbytes))


class _CloseFailingRawFile(io.FileIO):
    """真实关闭底层 fd 后报告测试用 close 错误的 raw stream。"""

    def __init__(self, fd: int, mode: str, closed_fds: list[int]) -> None:
        """初始化由测试 owner 跟踪的 FileIO。

        Args:
            fd: 已出生的文件描述符。
            mode: 文件模式。
            closed_fds: 记录实际关闭 fd 的列表。

        Returns:
            无。

        Raises:
            OSError: FileIO 初始化失败时抛出。
        """

        self._closed_fds = closed_fds
        super().__init__(fd, mode)

    def close(self) -> None:
        """实际关闭 fd 后抛出固定测试错误。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 实际关闭完成后报告固定测试故障。
        """

        fd = self.fileno()
        super().close()
        self._closed_fds.append(fd)
        raise OSError("injected raw stream close failure")


class _StagedStore:
    """隔离的空 S3 staged backend，测试不发起网络调用。"""

    def put_object(
        self,
        key: str,
        data: BinaryIO,
        *,
        content_type: Optional[str] = None,
        metadata: Optional[dict[str, str]] = None,
    ) -> FileObjectMeta:
        """测试路径不需要写入对象。

        Args:
            key: 对象键。
            data: 输入流。
            content_type: 内容类型。
            metadata: 对象元数据。

        Returns:
            空测试对象元数据。

        Raises:
            无。
        """

        del data, content_type, metadata
        return FileObjectMeta(uri=self.object_uri(key), etag="", size=0)

    def get_object(self, key: str) -> BinaryIO:
        """拒绝测试范围外的对象读取。

        Args:
            key: 对象键。

        Returns:
            无；该测试 fake 不返回流。

        Raises:
            FileNotFoundError: 测试 fake 不包含对象时抛出。
        """

        raise FileNotFoundError(key)

    def stat_object(self, key: str) -> FileObjectMeta:
        """拒绝测试范围外的对象查询。

        Args:
            key: 对象键。

        Returns:
            无；该测试 fake 不包含对象。

        Raises:
            FileNotFoundError: 测试 fake 不包含对象时抛出。
        """

        raise FileNotFoundError(key)

    def delete_object(self, key: str) -> None:
        """实现 FileStore 删除接口。

        Args:
            key: 对象键。

        Returns:
            无。

        Raises:
            无。
        """

        del key

    def get_presigned_url(self, key: str, expires_in: int) -> str:
        """返回固定测试 URL。

        Args:
            key: 对象键。
            expires_in: URL 有效秒数。

        Returns:
            固定隔离测试 URL。

        Raises:
            无。
        """

        del expires_in
        return self.object_uri(key)

    def list_objects(self, prefix: str) -> list[FileObjectMeta]:
        """返回空测试对象列表。

        Args:
            prefix: 对象前缀。

        Returns:
            空列表。

        Raises:
            无。
        """

        del prefix
        return []

    def stage_publish(self, *, operation_id: str, data: BinaryIO) -> FileObjectMeta:
        """返回隔离 staging 元数据。

        Args:
            operation_id: 当前 batch id。
            data: 输入字节流。

        Returns:
            测试 staging 元数据。

        Raises:
            无。
        """

        del data
        key = f".dayu-staging/{operation_id}/empty"
        return FileObjectMeta(uri=self.object_uri(key), etag="", size=0)

    def publish_staged(
        self,
        *,
        staging_key: str,
        final_key: str,
        content_type: Optional[str],
        metadata: dict[str, str],
    ) -> None:
        """实现 staged publish 接口而不访问网络。

        Args:
            staging_key: staging 键。
            final_key: final 键。
            content_type: 可选内容类型。
            metadata: 对象元数据。

        Returns:
            无。

        Raises:
            无。
        """

        del staging_key, final_key, content_type, metadata

    def object_uri(self, key: str) -> str:
        """构造测试 URI。

        Args:
            key: 对象键。

        Returns:
            固定测试 URI。

        Raises:
            无。
        """

        return f"s3://unit-test/{key}"

    def key_from_uri(self, uri: str) -> str:
        """从测试 URI 取回键。

        Args:
            uri: 测试 URI。

        Returns:
            URI 中的对象键。

        Raises:
            ValueError: URI 不属于测试 fake 时抛出。
        """

        prefix = "s3://unit-test/"
        if not uri.startswith(prefix):
            raise ValueError("invalid test uri")
        return uri[len(prefix) :]

    def delete_object_idempotent(self, key: str) -> None:
        """实现 staged store 幂等删除。

        Args:
            key: 对象键。

        Returns:
            无。

        Raises:
            无。
        """

        del key


def _exclusive_probe_script() -> str:
    """返回独立子进程尝试获取 workspace EX 的脚本。

    Args:
        无。

    Returns:
        只使用工作区路径参数的 Python 脚本。

    Raises:
        无。
    """

    return textwrap.dedent("""
        import sys
        from pathlib import Path
        from dayu.fins.storage.workspace_migration_fence import (
            WorkspaceFenceError,
            acquire_workspace_exclusive_fence,
        )
        try:
            with acquire_workspace_exclusive_fence(Path(sys.argv[1])):
                print("ACQUIRED", flush=True)
        except WorkspaceFenceError as exc:
            print(str(exc), flush=True)
        """)


def _exclusive_holder_script() -> str:
    """返回持有真实 EX 直到 stdin 通知的独立进程脚本。

    Args:
        无。

    Returns:
        只接受工作区路径参数的 Python 脚本。

    Raises:
        无。
    """

    return textwrap.dedent("""
        import sys
        from pathlib import Path
        from dayu.fins.storage.workspace_migration_fence import acquire_workspace_exclusive_fence
        handle = acquire_workspace_exclusive_fence(Path(sys.argv[1]))
        print("HOLDER_READY", flush=True)
        sys.stdin.readline()
        handle.release()
        """)


def _shared_holder_script() -> str:
    """返回持有真实 SH 直到 stdin 通知的独立进程脚本。

    Args:
        无。

    Returns:
        只接受工作区路径参数的 Python 脚本。

    Raises:
        无。
    """

    return textwrap.dedent("""
        import sys
        from pathlib import Path
        from dayu.fins.storage.workspace_migration_fence import acquire_workspace_shared_fence
        handle = acquire_workspace_shared_fence(Path(sys.argv[1]))
        print("SHARED_READY", flush=True)
        sys.stdin.readline()
        handle.release()
        """)


def _interrupted_acquirer_script() -> str:
    """返回被实际 SIGINT 中断且验证 waiter 唤醒的脚本。

    Args:
        无。

    Returns:
        只接受工作区路径参数的 Python 脚本。

    Raises:
        无。
    """

    return textwrap.dedent("""
        import os
        import signal
        import sys
        import threading
        from pathlib import Path
        from typing import Literal, TextIO
        import dayu.fins.storage.workspace_migration_fence as fence

        root = Path(sys.argv[1])
        Mode = Literal["shared", "exclusive"]
        acquire_started = threading.Event()
        waiter_started = threading.Event()
        original_acquire = fence._acquire_os_lock
        def mark_acquire(stream: TextIO, mode: Mode) -> None:
            # 通知协调线程后执行真实 POSIX 文件锁。
            print("OS_ACQUIRE_STARTED", flush=True)
            acquire_started.set()
            original_acquire(stream, mode)
        fence._acquire_os_lock = mark_acquire

        def signal_after_waiter() -> None:
            # 等待本地 waiter 进入条件等待后中断主线程。
            acquire_started.wait()
            state = fence._WORKSPACE_STATES[os.fspath(root.resolve(strict=False))]
            original_wait = state.condition.wait

            def mark_wait(timeout: float | None = None) -> bool:
                # 标记 waiter 已进入 condition wait。
                waiter_started.set()
                return original_wait(timeout)

            state.condition.wait = mark_wait
            waiter = threading.Thread(target=wait_for_lock)
            waiter.start()
            waiter_started.wait()

            exclusive_done = threading.Event()

            def try_local_exclusive() -> None:
                # 首 SH 仍在外部 flock 时，本进程 EX 应立即失败。
                try:
                    exclusive_handle = fence.acquire_workspace_exclusive_fence(root)
                except fence.WorkspaceFenceError as exc:
                    print(f"LOCAL_EX_BUSY:{exc}", flush=True)
                else:
                    exclusive_handle.release()
                    print("LOCAL_EX_ACQUIRED", flush=True)
                finally:
                    exclusive_done.set()

            exclusive = threading.Thread(target=try_local_exclusive)
            exclusive.start()
            if not exclusive_done.wait(1):
                print("LOCAL_EX_NOT_BOUNDED", flush=True)
            exclusive.join(1)
            os.kill(os.getpid(), signal.SIGINT)
            waiter.join(5)
            exclusive.join(5)

        def wait_for_lock() -> None:
            # 在acquirer终止后取得并释放共享句柄。
            with fence.acquire_workspace_shared_fence(root):
                print("WAITER_ACQUIRED", flush=True)

        trigger = threading.Thread(target=signal_after_waiter)
        trigger.start()
        try:
            fence.acquire_workspace_shared_fence(root)
        except KeyboardInterrupt:
            print("ACQUIRE_INTERRUPTED", flush=True)
        trigger.join(5)
        """)


def _run_exclusive_probe(workspace_root: Path) -> str:
    """在真实独立进程尝试获取非阻塞 EX。

    Args:
        workspace_root: 已存在的工作区路径。

    Returns:
        子进程单行结果。

    Raises:
        AssertionError: 子进程未按时退出或返回码异常时抛出。
    """

    process = subprocess.run(
        [sys.executable, "-c", _exclusive_probe_script(), str(workspace_root)],
        check=False,
        capture_output=True,
        text=True,
        timeout=_PROCESS_TIMEOUT_SECONDS,
    )
    assert process.returncode == 0, process.stderr
    return process.stdout.strip()


def _readline_with_timeout(stream: IO[str], timeout: float = _PROCESS_TIMEOUT_SECONDS) -> str:
    """以有界等待读取子进程单行状态。

    Args:
        stream: 子进程文本 stdout。
        timeout: 最长等待秒数。

    Returns:
        去掉换行符的状态行。

    Raises:
        AssertionError: 子进程在时限内没有输出时抛出。
    """

    ready, _, _ = select.select([stream], [], [], timeout)
    assert ready, "child process output timed out"
    return stream.readline().strip()


def test_shared_handles_share_one_fd_and_reject_upgrade(tmp_path: Path) -> None:
    """同一进程 SH 复用唯一 fd，且不能升级为 EX。

    Args:
        tmp_path: pytest 提供的独立工作区。

    Returns:
        无。

    Raises:
        AssertionError: fd 复用或升级拒绝行为不符时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    second = acquire_workspace_shared_fence(tmp_path)
    assert first._state.stream is second._state.stream
    assert first._state.shared_count == 2
    with pytest.raises(WorkspaceFenceError, match="busy"):
        acquire_workspace_exclusive_fence(tmp_path)
    first.release()
    assert second._state.shared_count == 1
    second.release()
    with acquire_workspace_exclusive_fence(tmp_path):
        with pytest.raises(WorkspaceFenceError, match="busy"):
            acquire_workspace_shared_fence(tmp_path)


def test_real_subprocess_exclusion_and_retry(tmp_path: Path) -> None:
    """真实跨进程 SH 阻止 EX，释放后 EX 可再次取得。

    Args:
        tmp_path: pytest 提供的独立工作区。

    Returns:
        无。

    Raises:
        AssertionError: 子进程竞争结果或后续重试行为不符时抛出。
    """

    with acquire_workspace_shared_fence(tmp_path):
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


def test_shared_flocks_coexist_across_processes_and_isolate_roots(tmp_path: Path) -> None:
    """不同工作区互不阻塞且 POSIX 不同进程的普通 SH 可并存。

    Args:
        tmp_path: pytest 提供的临时父目录。

    Returns:
        无。

    Raises:
        AssertionError: 子进程共享或异工作区隔离行为不符时抛出。
    """

    first_root = tmp_path / "first"
    first_root.mkdir()
    second_root = tmp_path / "second"
    second_root.mkdir()
    holder: subprocess.Popen[str] | None = None
    try:
        with acquire_workspace_shared_fence(first_root):
            with acquire_workspace_exclusive_fence(second_root):
                pass
            holder = subprocess.Popen(
                [sys.executable, "-c", _shared_holder_script(), str(first_root)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            assert holder.stdout is not None
            assert _readline_with_timeout(holder.stdout) == "SHARED_READY"
            assert _run_exclusive_probe(first_root) == "workspace_schema_fence_busy"
            assert holder.stdin is not None
            holder.stdin.write("release\n")
            holder.stdin.flush()
            assert holder.wait(timeout=_PROCESS_TIMEOUT_SECONDS) == 0
            holder = None
    finally:
        if holder is not None and holder.poll() is None:
            holder.terminate()
            holder.wait(timeout=_PROCESS_TIMEOUT_SECONDS)


def test_blocked_shared_acquire_control_flow_cleans_and_notifies_waiter(tmp_path: Path) -> None:
    """真实 flock 等待遭单次 SIGINT 后关闭 owner 并唤醒同进程 waiter。

    Args:
        tmp_path: pytest 提供的独立工作区。

    Returns:
        无。

    Raises:
        AssertionError: holder/acquirer 子进程未按时到达预期状态时抛出。
    """

    holder = subprocess.Popen(
        [sys.executable, "-c", _exclusive_holder_script(), str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    acquirer: subprocess.Popen[str] | None = None
    try:
        assert holder.stdout is not None
        assert _readline_with_timeout(holder.stdout) == "HOLDER_READY"
        acquirer = subprocess.Popen(
            [sys.executable, "-c", _interrupted_acquirer_script(), str(tmp_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert acquirer.stdout is not None
        assert _readline_with_timeout(acquirer.stdout) == "OS_ACQUIRE_STARTED"
        assert _readline_with_timeout(acquirer.stdout) == ("LOCAL_EX_BUSY:workspace_schema_fence_busy")
        assert _readline_with_timeout(acquirer.stdout) == "ACQUIRE_INTERRUPTED"
        assert holder.stdin is not None
        holder.stdin.write("release\n")
        holder.stdin.flush()
        assert _readline_with_timeout(acquirer.stdout) == "OS_ACQUIRE_STARTED"
        assert _readline_with_timeout(acquirer.stdout) == "WAITER_ACQUIRED"
        assert acquirer.wait(timeout=_PROCESS_TIMEOUT_SECONDS) == 0
        assert holder.wait(timeout=_PROCESS_TIMEOUT_SECONDS) == 0
    finally:
        if holder.poll() is None:
            holder.terminate()
            holder.wait(timeout=_PROCESS_TIMEOUT_SECONDS)
        if acquirer is not None and acquirer.poll() is None:
            acquirer.terminate()
            acquirer.wait(timeout=_PROCESS_TIMEOUT_SECONDS)


def test_workspace_fence_secure_file_rejections(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """拒绝软链接、非 regular file、错误 mode 与其他 owner。

    Args:
        tmp_path: pytest 提供的独立工作区。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 不安全锁文件未被稳定拒绝时抛出。
    """

    symlink_root = tmp_path / "symlink"
    symlink_root.mkdir()
    target = tmp_path / "outside.lock"
    target.touch(mode=0o600)
    (symlink_root / ".dayu-fins-schema.lock").symlink_to(target)
    with pytest.raises(WorkspaceFenceError, match="unsafe_lock"):
        acquire_workspace_shared_fence(symlink_root)

    mode_root = tmp_path / "mode"
    mode_root.mkdir()
    mode_path = mode_root / ".dayu-fins-schema.lock"
    mode_path.touch(mode=0o644)
    mode_path.chmod(0o644)
    with pytest.raises(WorkspaceFenceError, match="unsafe_lock"):
        acquire_workspace_shared_fence(mode_root)

    directory_root = tmp_path / "directory"
    directory_root.mkdir()
    (directory_root / ".dayu-fins-schema.lock").mkdir()
    with pytest.raises(WorkspaceFenceError, match="unsafe_lock"):
        acquire_workspace_shared_fence(directory_root)

    owner_root = tmp_path / "owner"
    owner_root.mkdir()
    owner_path = owner_root / ".dayu-fins-schema.lock"
    owner_path.touch(mode=0o600)
    real_getuid = os.getuid
    monkeypatch.setattr(fence_module.os, "getuid", lambda: real_getuid() + 1)
    with pytest.raises(WorkspaceFenceError, match="unsafe_lock"):
        acquire_workspace_shared_fence(owner_root)


def test_missing_root_fails_without_creating_business_tree(tmp_path: Path) -> None:
    """fence 不会创建调用者尚未创建的工作区。

    Args:
        tmp_path: pytest 提供的临时父目录。

    Returns:
        无。

    Raises:
        AssertionError: root 或业务文件被意外创建时抛出。
    """

    missing = tmp_path / "missing"
    with pytest.raises(WorkspaceFenceError, match="unsafe_lock"):
        acquire_workspace_shared_fence(missing)
    assert not missing.exists()


def test_unsupported_platform_rejects_before_bootstrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fins unsupported 平台在 bootstrap 副作用前失败，纯读构造仍可用。

    Args:
        tmp_path: pytest 提供的临时父目录。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 平台错误顺序或纯读构造行为不符时抛出。
    """

    monkeypatch.setattr(fence_module, "_SUPPORTED_POSIX", False)
    with pytest.raises(WorkspaceFenceError, match="unsupported"):
        FsStorageCore(tmp_path / "writer")
    assert not (tmp_path / "writer").exists()
    read_only = FsStorageCore(tmp_path / "reader", create_directories=False)
    assert not read_only.workspace_root.exists()
    with pytest.raises(WorkspaceFenceError, match="unsupported"):
        ensure_workspace_fence_supported()


def test_constructor_bootstrap_holds_fence_and_creates_secure_lock(tmp_path: Path) -> None:
    """正常 bootstrap 创建 0600 稳定锁文件并完成目录初始化。

    Args:
        tmp_path: pytest 提供的独立工作区。

    Returns:
        无。

    Raises:
        AssertionError: 锁文件或业务目录状态不符时抛出。
    """

    core = FsStorageCore(tmp_path)
    assert core.portfolio_root.is_dir()
    assert core.batch_root.is_dir()
    lock_path = tmp_path / ".dayu-fins-schema.lock"
    assert lock_path.is_file()
    assert lock_path.stat().st_mode & 0o777 == 0o600


def test_windows_shared_primitive_uses_typed_exclusive_backend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows shared primitive 明确复用既有 EX byte-range 行为。

    Args:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: fake backend 收到的调用与保守 EX 契约不符时抛出。
    """

    fake = _FakeMsvcrt()
    monkeypatch.setattr(file_lock_module, "_FCNTL", None)
    monkeypatch.setattr(file_lock_module, "_MSVCRT", fake)
    lock_file = tmp_path / "primitive.lock"
    with lock_file.open("w+", encoding="utf-8") as stream:
        file_lock_module.acquire_shared_text_file_lock(
            stream,
            blocking=False,
            region_bytes=1,
            lock_name="test lock",
        )
    assert len(fake.operations) == 1
    assert fake.operations[0][1:] == (fake.LK_NBLCK, 1)


def test_posix_shared_primitive_passes_lock_sh_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POSIX primitive 对 typed backend 使用 LOCK_SH。

    Args:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: backend 未收到 LOCK_SH 时抛出。
    """

    fake = _FakeFcntl()
    monkeypatch.setattr(file_lock_module, "_FCNTL", fake)
    lock_file = tmp_path / "primitive.lock"
    with lock_file.open("w+", encoding="utf-8") as stream:
        file_lock_module.acquire_shared_text_file_lock(
            stream,
            blocking=False,
            region_bytes=1,
            lock_name="test lock",
        )
        assert fake.operations == [(stream.fileno(), fake.LOCK_SH | fake.LOCK_NB)]


def test_constructor_create_directories_false_has_no_filesystem_effect(tmp_path: Path) -> None:
    """create_directories=False 的 core 装配不建 workspace 或 fence。

    Args:
        tmp_path: pytest 提供的临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 纯读装配创建文件时抛出。
    """

    root = tmp_path / "absent"
    FsStorageCore(root, create_directories=False)
    assert not root.exists()


def test_fstat_and_fdopen_failures_close_the_raw_descriptor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fstat 与 fdopen 失败都会关闭已经出生的 raw fd。

    Args:
        tmp_path: pytest 提供的独立工作区。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: raw descriptor 未被关闭时抛出。
    """

    opened_fds: list[int] = []
    real_open = fence_module._open_lock_file
    real_fstat = os.fstat

    def track_open(root: Path) -> int:
        """记录真实安全 opener 返回的 fd。

        Args:
            root: 工作区路径。

        Returns:
            真实安全 opener 返回的 fd。

        Raises:
            OSError: 锁文件打开失败时抛出。
        """

        fd = real_open(root)
        opened_fds.append(fd)
        return fd

    def fail_fstat(fd: int) -> os.stat_result:
        """对新 fd 注入普通 fstat 故障。

        Args:
            fd: 被查询的文件描述符。

        Returns:
            非目标描述符的真实 fstat 结果。

        Raises:
            OSError: 目标 fd 的查询被注入失败时抛出。
        """

        if opened_fds and fd == opened_fds[-1]:
            raise OSError("injected fstat failure")
        return real_fstat(fd)

    def fail_fdopen(raw_file: io.FileIO) -> io.TextIOWrapper:
        """对新 raw stream 注入文本包装故障。

        Args:
            raw_file: 已出生的 raw 文件 owner。

            Returns:
                无；此测试始终抛出包装错误。

        Raises:
            OSError: 文本包装被注入失败时抛出。
        """

        raise OSError("injected fdopen failure")

    monkeypatch.setattr(fence_module, "_open_lock_file", track_open)
    monkeypatch.setattr(fence_module.os, "fstat", fail_fstat)
    fstat_root = tmp_path / "fstat"
    fstat_root.mkdir()
    with pytest.raises(OSError, match="injected fstat failure"):
        acquire_workspace_shared_fence(fstat_root)
    with pytest.raises(OSError):
        real_fstat(opened_fds[-1])

    monkeypatch.setattr(fence_module.os, "fstat", real_fstat)
    monkeypatch.setattr(fence_module, "_wrap_text_file", fail_fdopen)
    fdopen_root = tmp_path / "fdopen"
    fdopen_root.mkdir()
    with pytest.raises(OSError, match="injected fdopen failure"):
        acquire_workspace_shared_fence(fdopen_root)
    with pytest.raises(OSError):
        real_fstat(opened_fds[-1])


def test_raw_fd_close_failure_poison_retains_original_interrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """raw fd cleanup error毒化owner但保留原控制流实例。

    Args:
        tmp_path: pytest 提供的独立工作区。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 原异常身份、cleanup尝试或poison状态不符时抛出。
    """

    opened_fds: list[int] = []
    real_open = fence_module._open_lock_file
    real_fstat = os.fstat
    real_close = os.close
    interrupt = KeyboardInterrupt("fixed control-flow instance")
    close_error = OSError("fixed close error")
    close_attempts: list[int] = []

    def track_open(root: Path) -> int:
        """记录真实安全 opener 返回的 fd。

        Args:
            root: 工作区路径。

        Returns:
            真实安全 opener 返回的 fd。

        Raises:
            OSError: 锁文件打开失败时抛出。
        """

        fd = real_open(root)
        opened_fds.append(fd)
        return fd

    def interrupt_fstat(fd: int) -> os.stat_result:
        """在新 fd 的 fstat 路径抛出固定中断。

        Args:
            fd: 文件描述符。

        Returns:
            非目标 fd 的真实 fstat 结果。

        Raises:
            KeyboardInterrupt: 目标 fd 查询时抛出固定实例。
        """

        if opened_fds and fd == opened_fds[-1]:
            raise interrupt
        return real_fstat(fd)

    def close_then_fail(fd: int) -> None:
        """真实关闭 raw fd 后报告 cleanup 错误。

        Args:
            fd: 待关闭的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 目标 fd 已实际关闭后报告固定错误。
        """

        real_close(fd)
        if opened_fds and fd == opened_fds[-1]:
            close_attempts.append(fd)
            raise close_error

    root = tmp_path / "poison"
    root.mkdir()
    monkeypatch.setattr(fence_module, "_open_lock_file", track_open)
    monkeypatch.setattr(fence_module.os, "fstat", interrupt_fstat)
    monkeypatch.setattr(fence_module.os, "close", close_then_fail)
    with pytest.raises(KeyboardInterrupt) as caught:
        acquire_workspace_shared_fence(root)
    assert caught.value is interrupt
    assert close_attempts == opened_fds
    with pytest.raises(WorkspaceFenceError, match="poisoned"):
        acquire_workspace_shared_fence(root)


def test_raw_stream_close_failure_poison_retains_original_interrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fdopen之后的raw stream close故障保留控制流并毒化workspace。

    Args:
        tmp_path: pytest 提供的独立工作区。
        monkeypatch: pytest monkeypatch fixture。

    Returns:
        无。

    Raises:
        AssertionError: 原异常身份、实际close或poison行为不符时抛出。
    """

    root = tmp_path / "raw-close-poison"
    root.mkdir()
    interrupt = KeyboardInterrupt("fixed raw stream interrupt")
    close_fds: list[int] = []

    def fail_wrap(raw_file: io.FileIO) -> io.TextIOWrapper:
        """在raw stream已出生后注入固定控制流异常。

        Args:
            raw_file: 当前 owner 的 raw stream。

        Returns:
            无；此测试始终抛出固定中断。

        Raises:
            KeyboardInterrupt: 文本包装阶段抛出固定控制流实例。
        """

        del raw_file
        raise interrupt

    def open_close_failing_raw_file(fd: int, mode: str) -> io.FileIO:
        """创建供测试观测 close 故障的真实 raw file owner。

        Args:
            fd: 新出生的文件描述符。
            mode: raw file 打开模式。

        Returns:
            实际接管该 fd 的 close-failing raw file。

        Raises:
            OSError: raw file 初始化失败时抛出。
        """

        return _CloseFailingRawFile(fd, mode, close_fds)

    monkeypatch.setattr(fence_module, "_open_raw_file", open_close_failing_raw_file)
    monkeypatch.setattr(fence_module, "_wrap_text_file", fail_wrap)
    with pytest.raises(KeyboardInterrupt) as caught:
        acquire_workspace_shared_fence(root)
    assert caught.value is interrupt
    assert len(close_fds) == 1
    with pytest.raises(OSError):
        os.fstat(close_fds[0])
    with pytest.raises(WorkspaceFenceError, match="poisoned"):
        acquire_workspace_shared_fence(root)


def test_same_workspace_concurrent_shared_waiter_gets_reference(tmp_path: Path) -> None:
    """同进程并发共享 acquisition 正确增加和释放引用。

    Args:
        tmp_path: pytest 提供的独立工作区。

    Returns:
        无。

    Raises:
        AssertionError: worker acquisition 或释放状态不符时抛出。
    """

    ready = threading.Event()
    release = threading.Event()
    failures: list[BaseException] = []

    def worker() -> None:
        """在线程中获取共享句柄并等待释放信号。

        Args:
            无。

        Returns:
            无。

        Raises:
            无；异常实例记录在父线程可见列表中。
        """

        try:
            with acquire_workspace_shared_fence(tmp_path):
                ready.set()
                if not release.wait(_PROCESS_TIMEOUT_SECONDS):
                    raise AssertionError("worker release signal timed out")
        except BaseException as exc:
            failures.append(exc)

    with acquire_workspace_shared_fence(tmp_path) as owner:
        thread = threading.Thread(target=worker)
        thread.start()
        assert ready.wait(_PROCESS_TIMEOUT_SECONDS)
        assert owner._state.shared_count == 2
        release.set()
        thread.join(_PROCESS_TIMEOUT_SECONDS)
        assert not thread.is_alive()
        assert owner._state.shared_count == 1
    assert failures == []


def test_local_s3_and_standalone_batch_hold_fence_through_ticker_release(tmp_path: Path) -> None:
    """local、S3 staged 与直接 core writer 均持 SH 到 batch 终结。

    Args:
        tmp_path: pytest 提供的临时父目录。

    Returns:
        无。

    Raises:
        AssertionError: 竞争或终结后的 EX 结果不符时抛出。
    """

    for mode in ("local", "s3", "standalone"):
        workspace_root = tmp_path / mode
        if mode == "local":
            core = build_fs_repository_set(workspace_root=workspace_root).core
        elif mode == "s3":
            core = FsStorageCore(workspace_root, file_store=_StagedStore())
        else:
            core = FsStorageCore(workspace_root)
        token = core.begin_batch("FENCE")
        assert _run_exclusive_probe(workspace_root) == "workspace_schema_fence_busy"
        core.rollback_batch(token)
        assert _run_exclusive_probe(workspace_root) == "ACQUIRED"


class _SingleLineControl:
    """只在指定生产行注入一次控制流，不改变真实 fd 与 flock。"""

    def __init__(self, names: tuple[str, ...], fragments: tuple[str, ...], error: BaseException) -> None:
        """记录单次故障的位置与实例。

        Args:
            names: 允许命中的生产函数名。
            fragments: 新旧候选捕获或交付行的片段。
            error: 必须按身份传播的控制流实例。

        Returns:
            无。

        Raises:
            无。
        """

        self.previous_trace = sys.gettrace()
        self.names = names
        self.fragments = fragments
        self.error = error
        self.hits = 0

    def __call__(self, frame: FrameType, event: str, arg: None) -> _SingleLineControl:
        """在目标行停用 trace 后抛出一次控制流。

        Args:
            frame: Python 执行栈帧。
            event: trace 事件名称。
            arg: 本测试不读取的 trace 数据。

        Returns:
            当前单次 trace 实例。

        Raises:
            BaseException: 首次命中目标生产行时抛出指定实例。
        """

        del arg
        if event == "line" and frame.f_code.co_name in self.names:
            line = linecache.getline(frame.f_code.co_filename, frame.f_lineno)
            if any(fragment in line for fragment in self.fragments):
                self.hits += 1
                raise self.error
        return self


class _CloseControlStream(io.TextIOWrapper):
    """关闭真实文本流后报告单个指定故障。"""

    def __init__(self, raw: io.FileIO, error: BaseException) -> None:
        """接管真实 raw owner 并记录清理故障。

        Args:
            raw: 实际文件流。
            error: close 完成后抛出的故障。

        Returns:
            无。

        Raises:
            OSError: 包装真实文件失败时抛出。
        """

        self.error = error
        super().__init__(raw, encoding="utf-8")

    def close(self) -> None:
        """结束实际 fd 生命周期后报告预设故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 首次关闭完成后抛出预设实例。
        """

        if not self.closed:
            super().close()
            raise self.error


def _make_core(root: Path, mode: str) -> FsStorageCore:
    """按三种既有接线构造隔离仓储。

    Args:
        root: 测试工作区。
        mode: local、s3 或 standalone。

    Returns:
        已完成构造的真实 core。

    Raises:
        OSError: 构造本地测试仓储失败时抛出。
    """

    if mode == "local":
        return build_fs_repository_set(workspace_root=root).core
    if mode == "s3":
        return FsStorageCore(root, file_store=_StagedStore())
    return FsStorageCore(root)


def _metadata_tree(root: Path) -> dict[str, str]:
    """记录整个测试业务树的目录及文件摘要。

    Args:
        root: 测试工作区。

    Returns:
        排除唯一 schema 锁文件后的全树摘要。

    Raises:
        OSError: 测试文件不可读取时抛出。
    """

    return {
        str(path.relative_to(root)): "directory" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.name != ".dayu-fins-schema.lock"
    }


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_capture_control_acquire_closes_real_fd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """普通 fstat 错误捕获时的单次控制流仍关闭 fd 并允许 waiter 完成。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 注入一次普通 fstat 错误。
        control_type: 本轮控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 异常身份、fd 关闭或 waiter 终态不符时抛出。
    """

    real_fstat = os.fstat
    original_open = fence_module._open_lock_file
    opened: list[int] = []
    fail_next = True
    waiting = threading.Event()
    finished = threading.Event()
    worker_errors: list[BaseException] = []

    def waiter() -> None:
        """在首 acquirer 仍 acquiring 时等待并验证真正的 notify。

        Args:
            无。

        Returns:
            无。

        Raises:
            无；错误记录后由主线程断言。
        """

        try:
            with acquire_workspace_shared_fence(tmp_path):
                pass
        except BaseException as error:
            worker_errors.append(error)
        finally:
            finished.set()

    worker = threading.Thread(target=waiter, daemon=True)

    def tracked_open(root: Path) -> int:
        """记录本次出生的真实描述符。

        Args:
            root: 测试工作区。

        Returns:
            真实描述符。

        Raises:
            OSError: 真实打开失败时抛出。
        """

        fd = original_open(root)
        opened.append(fd)
        return fd

    def fail_once(fd: int) -> os.stat_result:
        """在 waiter 已实际等待时对首次目标查询报告普通错误。

        Args:
            fd: 查询描述符。

        Returns:
            其余查询的真实 stat。

        Raises:
            OSError: 首个目标查询被注入失败时抛出。
            AssertionError: waiter 未及时进入条件等待时抛出。
        """

        nonlocal fail_next
        if opened and fd == opened[-1] and fail_next:
            fail_next = False
            state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
            original_wait = state.condition.wait

            def observe_wait(timeout: float | None = None) -> bool:
                """记录等待者将进入的真实 Condition wait。

                Args:
                    timeout: 条件等待时限。

                Returns:
                    真实条件等待结果。

                Raises:
                    RuntimeError: 条件锁状态不正确时抛出。
                """

                waiting.set()
                return original_wait(timeout)

            monkeypatch.setattr(state.condition, "wait", observe_wait)
            worker.start()
            assert waiting.wait(_PROCESS_TIMEOUT_SECONDS)
            raise OSError("fixed fstat failure")
        return real_fstat(fd)

    monkeypatch.setattr(fence_module, "_open_lock_file", tracked_open)
    monkeypatch.setattr(fence_module.os, "fstat", fail_once)
    error = control_type("fixed capture interruption")
    trace = _SingleLineControl(("_acquire_workspace_fence",), ("primary =",), error)
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            acquire_workspace_shared_fence(tmp_path)
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
    try:
        worker.join(_PROCESS_TIMEOUT_SECONDS / 2)
        assert waiting.is_set() and finished.is_set() and not worker.is_alive()
        assert not worker_errors
        with pytest.raises(OSError):
            real_fstat(opened[0])
        assert not state.acquiring
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        if state.raw_fd is not None:
            os.close(state.raw_fd)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_success_delivery_control_reverts_real_grant(tmp_path: Path, control_type: type[BaseException]) -> None:
    """首次持锁发布至实际 return 的单次控制流撤销未交付引用。

    Args:
        tmp_path: 独立工作区。
        control_type: 本轮控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 未交付 SH 遗留或异常身份改变时抛出。
    """

    error = control_type("fixed return interruption")
    trace = _SingleLineControl(
        ("_acquire_workspace_fence",), ("return handle", "selected = _prefer_cleanup_exception"), error
    )
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            acquire_workspace_shared_fence(tmp_path)
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
    try:
        assert state.shared_count == 0
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        if state.stream is not None and not state.stream.closed:
            state.stream.close()


def test_shared_handle_constructor_failure_does_not_reserve_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """已有 SH 的新 handle 构造失败不消耗现有 owner 的引用。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 注入 handle 构造失败。

    Returns:
        无。

    Raises:
        AssertionError: 幽灵引用或真实 fd 泄漏时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    state = first._state

    def fail_handle(
        self: fence_module.WorkspaceFenceHandle,
        owner: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """在引用授予之前注入初始化失败。

        Args:
            self: 尚未完成初始化的句柄。
            owner: 已持锁 owner。
            generation: 生命周期代号。
            mode: 请求模式。

        Returns:
            无。

        Raises:
            OSError: 固定初始化故障。
        """

        del self, owner, generation, mode
        raise OSError("fixed handle construction failure")

    monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_handle)
    try:
        with pytest.raises(OSError, match="construction"):
            acquire_workspace_shared_fence(tmp_path)
        assert state.shared_count == 1
    finally:
        first.release()
        if state.stream is not None and not state.stream.closed:
            state.stream.close()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_capture_control_release_closes_and_poison_notifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """unlock 普通错误捕获时的单次控制流仍 close 并清除 releasing。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 注入普通 unlock 故障。
        control_type: 本轮控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 实际关闭、poison 或控制流身份不符时抛出。
    """

    handle = acquire_workspace_shared_fence(tmp_path)
    state = handle._state
    stream = state.stream
    assert stream is not None

    def fail_unlock(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """报告普通 unlock 错误，保留真实锁供 close 终结。

        Args:
            stream: 真实持锁流。
            mode: 持锁模式。

        Returns:
            无。

        Raises:
            OSError: 固定 unlock 故障。
        """

        del stream, mode
        raise OSError("fixed unlock failure")

    monkeypatch.setattr(fence_module, "_release_os_lock", fail_unlock)
    error = control_type("fixed unlock capture interruption")
    trace = _SingleLineControl(
        ("release", "_cleanup_workspace_owner"), ("primary = exc", "errors.append(error)"), error
    )
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            handle.release()
    finally:
        sys.settrace(trace.previous_trace)
    try:
        assert trace.hits == 1 and caught.value is error
        assert stream.closed
        assert state.poisoned and not state.releasing
        with pytest.raises(WorkspaceFenceError, match="poisoned"):
            handle.release()
        with pytest.raises(WorkspaceFenceError, match="poisoned"):
            acquire_workspace_shared_fence(tmp_path)
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        if not stream.closed:
            stream.close()


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_all_acquire_cleanup_errors_preserve_later_first_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """普通 primary 与 unlock 之后的 close 控制流必须提升并保持身份。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 注入构造、unlock 与真实 close 后故障。
        control_type: 本轮控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 后续控制流被吞或未知 owner 未保留时抛出。
    """

    control = control_type("fixed close control")
    streams: list[_CloseControlStream] = []

    def wrap(raw: io.FileIO) -> TextIO:
        """构造真实 close 后报告控制流的 owner。

        Args:
            raw: 已安全打开的真实 raw owner。

        Returns:
            接管唯一 fd 的测试文本流。

        Raises:
            OSError: 文本包装失败时抛出。
        """

        stream = _CloseControlStream(raw, control)
        streams.append(stream)
        return stream

    def fail_handle(
        self: fence_module.WorkspaceFenceHandle,
        state: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """在真实 flock 后制造普通 primary。

        Args:
            self: 未交付句柄。
            state: 实际 owner。
            generation: 生命周期代号。
            mode: 持锁模式。

        Returns:
            无。

        Raises:
            OSError: 固定构造故障。
        """

        del self, state, generation, mode
        raise OSError("fixed primary")

    def fail_unlock(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """在 close 之前制造普通 cleanup。

        Args:
            stream: 实际锁流。
            mode: 持锁模式。

        Returns:
            无。

        Raises:
            OSError: 固定 unlock 故障。
        """

        del stream, mode
        raise OSError("fixed ordinary cleanup")

    monkeypatch.setattr(fence_module, "_wrap_text_file", wrap)
    monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_handle)
    monkeypatch.setattr(fence_module, "_release_os_lock", fail_unlock)
    with pytest.raises(control_type) as caught:
        acquire_workspace_shared_fence(tmp_path)
    assert caught.value is control
    assert streams[0].closed
    state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
    assert state.poisoned and state.stream is streams[0]
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("terminal", ["commit", "rollback"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_batch_capture_control_still_releases_ticker_then_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    terminal: str,
    control_type: type[BaseException],
) -> None:
    """终结普通错误捕获时的单次控制流不跳过 ticker 与 schema 清理。

    Args:
        tmp_path: 独立测试父目录。
        monkeypatch: 注入普通业务失败并观察 ticker 释放。
        mode: 三种仓储接线之一。
        terminal: commit 或 rollback。
        control_type: 本轮单次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 身份、真实锁序或 owner 终态不符时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    token = core.begin_batch("FENCE")
    original_release = core._release_ticker_lock
    ticker_probes: list[str] = []

    def fail_business(batch: BatchToken) -> None:
        """在 terminal 业务段报告普通错误。

        Args:
            batch: 真实活动 token。

        Returns:
            无。

        Raises:
            OSError: 固定业务失败。
        """

        assert batch is token
        raise OSError("fixed terminal business failure")

    def observe_ticker(ticker: str, *, stream: TextIO | None = None) -> None:
        """在实际 ticker 释放内部证明 schema 尚未释放。

        Args:
            ticker: 真实 ticker。
            stream: 显式 ticker stream。

        Returns:
            无。

        Raises:
            AssertionError: 第三进程提前获得 EX 或业务树被竞争者改变时抛出。
        """

        before = _metadata_tree(root)
        ticker_probes.append(_run_exclusive_probe(root))
        assert _metadata_tree(root) == before
        assert ticker_probes[-1] == "workspace_schema_fence_busy"
        original_release(ticker, stream=stream)

    monkeypatch.setattr(
        core, "_commit_batch_under_fence" if terminal == "commit" else "_rollback_batch_under_fence", fail_business
    )
    monkeypatch.setattr(core, "_release_ticker_lock", observe_ticker)
    error = control_type("fixed terminal capture control")
    trace = _SingleLineControl(
        ("commit_batch", "rollback_batch", "_finish_batch_under_exception"),
        ("primary = exc", "primary = sys.exception()", "primary = original"),
        error,
    )
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            if terminal == "commit":
                core.commit_batch(token)
            else:
                core.rollback_batch(token)
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    assert ticker_probes == ["workspace_schema_fence_busy"]
    assert not core._active_batch_fence_handles and not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("error_type", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_begin_uuid_failure_releases_actual_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, error_type: type[BaseException]
) -> None:
    """UUID 普通失败或控制流在任何 schema 资源出生前结束。

    Args:
        tmp_path: 独立测试父目录。
        monkeypatch: 注入 UUID 故障。
        mode: 仓储接线。
        error_type: 本轮普通错误或控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 原实例改变或 UUID 失败后实际锁仍保留时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    error = error_type("fixed uuid failure")

    def fail_uuid() -> uuid.UUID:
        """在任何 token 注册之前抛出固定 UUID 错误。

        Args:
            无。

        Returns:
            无；始终抛出。

        Raises:
            BaseException: 固定测试实例。
        """

        raise error

    monkeypatch.setattr(infra_module.uuid, "uuid4", fail_uuid)
    with pytest.raises(error_type) as caught:
        core.begin_batch("FENCE")
    assert caught.value is error
    assert not core._active_batch_fence_handles and not core._active_batches
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
def test_failed_release_batch_slot_rejects_second_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """实际 batch helper 保留未知 owner，第二次清理固定拒绝且不再调用 OS。

    Args:
        tmp_path: 独立测试父目录。
        monkeypatch: 注入 schema 解锁失败。
        mode: 三种仓储接线之一。

    Returns:
        无。

    Raises:
        AssertionError: slot 被删、重复 OS 清理或未知 owner 被复用时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    calls = 0

    def fail_unlock(stream: TextIO, lock_mode: Literal["shared", "exclusive"]) -> None:
        """对本次 schema owner 报告唯一 unlock 故障。

        Args:
            stream: 实际 schema stream。
            lock_mode: schema 模式。

        Returns:
            无。

        Raises:
            OSError: 固定解锁错误。
        """

        nonlocal calls
        del stream, lock_mode
        calls += 1
        raise OSError("fixed schema release failure")

    monkeypatch.setattr(fence_module, "_release_os_lock", fail_unlock)
    with pytest.raises(OSError, match="schema release"):
        core.rollback_batch(token)
    assert core._active_batch_fence_handles[token.token_id] is handle
    with pytest.raises(WorkspaceFenceError, match="poisoned"):
        core._release_batch_workspace_fence(token.token_id, None)
    assert core._active_batch_fence_handles[token.token_id] is handle
    assert calls == 1
    with pytest.raises(WorkspaceFenceError, match="poisoned"):
        core.begin_batch("NEXT")
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_auto_batch_log_failure_preserves_first_control_and_cleans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, control_type: type[BaseException]
) -> None:
    """自动事务原控制流与日志失败并存时仍回滚且保留首个控制流。

    Args:
        tmp_path: 独立测试父目录。
        monkeypatch: 注入日志失败。
        mode: 三种仓储接线之一。
        control_type: 原业务控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 回滚漏执行、资源遗留或原控制流被替换时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    control = control_type("fixed operation control")

    def fail_operation() -> None:
        """报告业务原控制流。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 本轮固定业务控制流。
        """

        raise control

    def fail_log(message: str, *, module: str) -> None:
        """在异常日志阶段报告普通故障。

        Args:
            message: 原固定测试日志。
            module: 日志模块。

        Returns:
            无。

        Raises:
            OSError: 固定日志错误。
        """

        del message, module
        raise OSError("fixed log failure")

    monkeypatch.setattr(infra_module.Log, "warn", fail_log)
    with pytest.raises(control_type) as caught:
        core._execute_with_auto_batch(
            "FENCE", fail_operation, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
        )
    assert caught.value is control
    assert not core._active_batch_fence_handles and not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("fault", ["local", "ticker"])
def test_cleanup_stage_failure_does_not_skip_remaining_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, fault: str
) -> None:
    """本地目录或 ticker 清理失败仍保证后续 schema 释放。

    Args:
        tmp_path: 隔离父目录。
        monkeypatch: 注入已实际执行后的清理错误。
        mode: 仓储接线。
        fault: local 或 ticker 清理阶段。

    Returns:
        无。

    Raises:
        AssertionError: 后续资源遗留或 schema 提前释放时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    token = core.begin_batch("FENCE")
    original_rmtree = infra_module.shutil.rmtree
    original_release = core._release_ticker_lock
    error = OSError("fixed cleanup stage failure")
    observed: list[str] = []

    def fail_local(path: Path, *, ignore_errors: bool = False) -> None:
        """实际清理本 token staging 后报告普通失败。

        Args:
            path: 当前待清理目录。
            ignore_errors: 既有清理选项。

        Returns:
            无。

        Raises:
            OSError: 目标 staging 已清理后注入的失败。
        """

        original_rmtree(path, ignore_errors=ignore_errors)
        if path == token.staging_root_dir:
            raise error

    def observed_ticker(ticker: str, *, stream: TextIO | None = None) -> None:
        """在真实 ticker 清理边界检验仍持有 schema。

        Args:
            ticker: ticker 标识。
            stream: 可选显式 stream。

        Returns:
            无。

        Raises:
            OSError: 选定 ticker 阶段时报告注入错误。
        """

        observed.append(_run_exclusive_probe(root))
        original_release(ticker, stream=stream)
        if fault == "ticker":
            raise error

    if fault == "local":
        monkeypatch.setattr(infra_module.shutil, "rmtree", fail_local)
    monkeypatch.setattr(core, "_release_ticker_lock", observed_ticker)
    with pytest.raises(OSError) as caught:
        core.rollback_batch(token)
    assert caught.value is error
    assert observed == ["workspace_schema_fence_busy"]
    assert not core._active_batch_fence_handles and not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("held_mutex", ["registry", "condition", "handle"])
def test_fork_child_fails_before_inherited_mutex_and_preserves_parent_lock(tmp_path: Path, held_mutex: str) -> None:
    """真实 fork 子进程在继承 mutex 前拒绝，第三 exec 始终观察父 SH。

    Args:
        tmp_path: 隔离工作区。
        held_mutex: fork 时由其他线程持有的 registry、condition 或 handle 锁。

    Returns:
        无。

    Raises:
        AssertionError: fork 准入、退出有界性或父 SH 隔离失效时抛出。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    ready = threading.Event()
    release = threading.Event()
    selected_lock = (
        fence_module._REGISTRY_LOCK
        if held_mutex == "registry"
        else handle._state.condition if held_mutex == "condition" else handle._release_guard
    )

    def hold_mutex() -> None:
        """在 fork 窗口持有一个真实 Python owner mutex。

        Args:
            无。

        Returns:
            无。

        Raises:
            AssertionError: 测试协调超时。
        """

        with selected_lock:
            ready.set()
            if not release.wait(_PROCESS_TIMEOUT_SECONDS):
                raise AssertionError("owned fork mutex release timed out")

    def forbidden_operation() -> None:
        """标记继承 core 的 active-token 分支不得执行。

        Args:
            无。

        Returns:
            无。

        Raises:
            AssertionError: PID 检查未拒绝时抛出。
        """

        raise AssertionError("fork child reached operation")

    worker = threading.Thread(target=hold_mutex, daemon=True)
    worker.start()
    assert ready.wait(_PROCESS_TIMEOUT_SECONDS)
    read_fd, write_fd = os.pipe()
    child_pid: int | None = None
    reaped = False
    try:
        child_pid = os.fork()
        if child_pid == 0:
            os.close(read_fd)
            results: list[str] = []
            try:
                for action in (
                    "supported",
                    "shared",
                    "exclusive",
                    "enter",
                    "release",
                    "begin",
                    "commit",
                    "rollback",
                    "auto",
                ):
                    try:
                        if action == "supported":
                            ensure_workspace_fence_supported()
                        elif action == "shared":
                            acquire_workspace_shared_fence(tmp_path)
                        elif action == "exclusive":
                            acquire_workspace_exclusive_fence(tmp_path)
                        elif action == "enter":
                            handle.__enter__()
                        elif action == "release":
                            handle.release()
                        elif action == "begin":
                            core.begin_batch("CHILD")
                        elif action == "commit":
                            core.commit_batch(token)
                        elif action == "rollback":
                            core.rollback_batch(token)
                        else:
                            core._execute_with_auto_batch(
                                "FENCE", forbidden_operation, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
                            )
                    except WorkspaceFenceError as error:
                        results.append(f"{action}:{error}")
                    else:
                        results.append(f"{action}:unexpected success")
                # 纯无副作用装配仍允许，不能清理继承的父 fd。
                FsStorageCore(tmp_path / "child-reader", create_directories=False)
                os.write(write_fd, json.dumps(results).encode())
            except BaseException as error:
                os.write(write_fd, type(error).__name__.encode())
            finally:
                os._exit(0)
        os.close(write_fd)
        readable, _, _ = select.select([read_fd], [], [], _PROCESS_TIMEOUT_SECONDS / 2)
        assert readable, "fork child blocked on inherited mutex"
        payload = os.read(read_fd, 65536).decode()
        _, status = os.waitpid(child_pid, 0)
        reaped = True
        assert status == 0
        results = json.loads(payload)
        assert results == [
            f"{action}:workspace_schema_fence_forked"
            for action in (
                "supported",
                "shared",
                "exclusive",
                "enter",
                "release",
                "begin",
                "commit",
                "rollback",
                "auto",
            )
        ]
        before = _metadata_tree(tmp_path)
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        assert _metadata_tree(tmp_path) == before
    finally:
        if child_pid is not None and child_pid > 0 and not reaped:
            os.kill(child_pid, signal.SIGKILL)
            os.waitpid(child_pid, 0)
        os.close(read_fd)
        release.set()
        worker.join(_PROCESS_TIMEOUT_SECONDS)
        core.rollback_batch(token)
    assert not worker.is_alive()
    assert not (tmp_path / "child-reader").exists()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
def test_first_manifest_rmw_read_is_fenced_and_ex_probe_preserves_entire_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """在真实 manifest 首次 RMW 读取中检查 SH 与全业务树不变。

    Args:
        tmp_path: 隔离父目录。
        monkeypatch: 观察真实 Path.read_text。
        mode: 三种仓储接线之一。

    Returns:
        无。

    Raises:
        AssertionError: 首次读取未持 SH 或 EX 竞争改变业务树时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    core.upsert_filing_manifest("FENCE", [])
    original_read = Path.read_text
    observations: list[str] = []

    def observe_read(path: Path, encoding: str | None = None, errors: str | None = None) -> str:
        """在 manifest 字节读取前检查真实独立进程锁竞争。

        Args:
            path: 当前实际读取路径。
            encoding: 文本解码方式。
            errors: 文本解码错误策略。

        Returns:
            原始文件文本。

        Raises:
            AssertionError: RMW 读取未被 schema fence 覆盖时抛出。
            OSError: 真实读取失败时抛出。
        """

        if path.name == "filing_manifest.json":
            before = _metadata_tree(root)
            observations.append(_run_exclusive_probe(root))
            assert observations[-1] == "workspace_schema_fence_busy"
            assert _metadata_tree(root) == before
        return original_read(path, encoding=encoding, errors=errors)

    monkeypatch.setattr(Path, "read_text", observe_read)
    core.upsert_filing_manifest("FENCE", [])
    assert observations and set(observations) == {"workspace_schema_fence_busy"}
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("first_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("later_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_first_control_identity_wins_entire_cleanup_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_type: type[BaseException], later_type: type[BaseException]
) -> None:
    """真实 acquire 失败的首个控制流优先于 unlock 与 close 的后续控制流。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 注入 handle、unlock 和 close 失败。
        first_type: 首个控制流类型。
        later_type: 后续控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 首个控制流身份改变、固定 note 缺失或真实 fd 遗留时抛出。
    """

    first = first_type("first fixed control")
    later = later_type("later fixed control")
    streams: list[_CloseControlStream] = []

    def wrap(raw: io.FileIO) -> TextIO:
        """接管实际 fd 并在 close 后报告后续控制流。

        Args:
            raw: 真实 raw owner。

        Returns:
            强持有真实 fd 的文本流。

        Raises:
            OSError: 包装失败时抛出。
        """

        stream = _CloseControlStream(raw, later)
        streams.append(stream)
        return stream

    def fail_construct(
        self: fence_module.WorkspaceFenceHandle,
        state: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """在真实 flock 后报告第一个控制流。

        Args:
            self: 未完成句柄。
            state: 强 owner。
            generation: 生命周期代号。
            mode: 持锁模式。

        Returns:
            无。

        Raises:
            BaseException: 第一个固定控制流。
        """

        del self, state, generation, mode
        raise first

    def fail_unlock(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """模拟更早的 cleanup 控制流，close 仍必须执行。

        Args:
            stream: 实际持锁流。
            mode: 持锁模式。

        Returns:
            无。

        Raises:
            BaseException: 后续固定控制流。
        """

        del stream, mode
        raise later

    monkeypatch.setattr(fence_module, "_wrap_text_file", wrap)
    monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_construct)
    monkeypatch.setattr(fence_module, "_release_os_lock", fail_unlock)
    with pytest.raises(first_type) as caught:
        acquire_workspace_shared_fence(tmp_path)
    assert caught.value is first
    assert first.__notes__ and all(note == "工作区 schema fence 清理阶段发生异常。" for note in first.__notes__)
    assert streams[0].closed
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


def test_return_rollback_preserves_concurrently_delivered_shared_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """交付中断后已有其他合法 SH 时只撤销自己的 grant。

    Args:
        tmp_path: 独立工作区。
        monkeypatch: 在失败清理前协调一个真实并发 SH owner。

    Returns:
        无。

    Raises:
        AssertionError: 回退关闭了其他合法 owner 的 stream 或留下幽灵引用时抛出。
    """

    acquired = threading.Event()
    release = threading.Event()
    worker_errors: list[BaseException] = []
    original_cleanup = fence_module._cleanup_failed_acquisition

    def concurrent_owner() -> None:
        """在首次 grant 已发布后取得并独立释放一个合法引用。

        Args:
            无。

        Returns:
            无。

        Raises:
            无；错误交给主线程断言。
        """

        try:
            with acquire_workspace_shared_fence(tmp_path):
                acquired.set()
                assert release.wait(_PROCESS_TIMEOUT_SECONDS)
        except BaseException as error:
            worker_errors.append(error)

    worker = threading.Thread(target=concurrent_owner, daemon=True)

    def cleanup_after_joined(
        state: fence_module._WorkspaceState, handle: fence_module.WorkspaceFenceHandle | None, generation: int
    ) -> None:
        """在未交付 owner 清理前让其他线程完成真实 SH grant。

        Args:
            state: 首个 owner 状态。
            handle: 本次未交付句柄。
            generation: 本次原 owner 代号。

        Returns:
            无。

        Raises:
            AssertionError: 合法并发 owner 未及时取得引用时抛出。
        """

        worker.start()
        assert acquired.wait(_PROCESS_TIMEOUT_SECONDS)
        original_cleanup(state, handle, generation)

    monkeypatch.setattr(fence_module, "_cleanup_failed_acquisition", cleanup_after_joined)
    error = asyncio.CancelledError("fixed return race")
    trace = _SingleLineControl(("_acquire_workspace_fence",), ("return handle",), error)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(asyncio.CancelledError) as caught:
                acquire_workspace_shared_fence(tmp_path)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is error
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        assert state.shared_count == 1 and not state.poisoned
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    finally:
        release.set()
        worker.join(_PROCESS_TIMEOUT_SECONDS)
    assert not worker_errors and not worker.is_alive()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_begin_error_capture_control_cleans_registered_owners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, control_type: type[BaseException]
) -> None:
    """begin journal 普通失败的捕获点受单次控制流打断时仍清理全部 owner。

    Args:
        tmp_path: 隔离父目录。
        monkeypatch: 注入 begin journal 失败。
        mode: 仓储接线。
        control_type: 捕获阶段单次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 控制流身份或注册 owner 终态不符时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)

    def fail_journal(token: BatchToken, phase: str) -> None:
        """在 schema 与 ticker 已取得后报告普通失败。

        Args:
            token: 已登记 fence 的 token。
            phase: 初始 journal 阶段。

        Returns:
            无。

        Raises:
            OSError: 固定 journal 故障。
        """

        del token, phase
        raise OSError("fixed begin journal failure")

    monkeypatch.setattr(core, "_write_batch_journal", fail_journal)
    error = control_type("fixed begin capture control")
    trace = _SingleLineControl(
        ("begin_batch",), ("selected_error = primary", "primary = sys.exception()", "primary = begin_error"), error
    )
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            core.begin_batch("FENCE")
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    assert not core._active_batches and not core._active_batch_fence_handles and not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_auto_error_capture_control_still_rolls_back(
    tmp_path: Path, mode: str, control_type: type[BaseException]
) -> None:
    """auto 普通业务错误首个处理点被控制流中断时仍 rollback。

    Args:
        tmp_path: 隔离父目录。
        mode: 仓储接线。
        control_type: 单次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 原控制流身份或 batch owner 清理不符时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)

    def fail_operation() -> None:
        """报告触发 auto 异常处理的普通业务错误。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 固定业务错误。
        """

        raise OSError("fixed auto business error")

    error = control_type("fixed auto capture control")
    trace = _SingleLineControl(
        ("_execute_with_auto_batch",),
        ("operation_error = sys.exception()", "operation_error = original", "Log.warn("),
        error,
    )
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            core._execute_with_auto_batch(
                "FENCE", fail_operation, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
            )
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    assert not core._active_batches and not core._active_batch_fence_handles and not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("site", ["acquire", "physical-acquire", "release", "commit", "rollback"])
def test_cleanup_helper_first_statement_retains_caller_responsibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException], site: str
) -> None:
    """helper 首执行点单次中断时 caller 接管明确未开始的清理。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入普通失败并跟踪真实资源清理。
        control_type: 单次控制流类型。
        site: acquiring、物理 acquiring、release 或两种 terminal。

    Returns:
        无。

    Raises:
        AssertionError: 资源未收敛、重复 OS 操作或控制流身份不符时抛出。
    """

    error = control_type("fixed helper entry control")
    real_fstat = os.fstat
    original_open = fence_module._open_lock_file
    original_unlock = fence_module._release_os_lock
    opened: list[int] = []
    unlocks: list[int] = []
    core = FsStorageCore(tmp_path) if site in {"commit", "rollback"} else None
    token = core.begin_batch("FENCE") if core is not None else None
    handle = acquire_workspace_shared_fence(tmp_path) if site == "release" else None

    def tracked_open(root: Path) -> int:
        """记录真实出生 fd。

        Args:
            root: 测试工作区。

        Returns:
            实际 fd。

        Raises:
            OSError: 真实打开失败。
        """

        fd = original_open(root)
        opened.append(fd)
        return fd

    def fail_fstat(fd: int) -> os.stat_result:
        """在 raw owner 已出生后报告普通失败。

        Args:
            fd: 待查询 fd。

        Returns:
            非目标查询的真实结果。

        Raises:
            OSError: 固定 fstat 故障。
        """

        if fd in opened:
            raise OSError("fixed helper entry fstat failure")
        return real_fstat(fd)

    def fail_construct(
        self: fence_module.WorkspaceFenceHandle,
        state: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """已真实取得 OS 锁后制造普通构造失败。

        Args:
            self: 未交付句柄。
            state: 实际 owner。
            generation: owner 代号。
            mode: 锁模式。

        Returns:
            无。

        Raises:
            OSError: 固定构造失败。
        """

        del self, state, generation, mode
        raise OSError("fixed helper entry construct failure")

    def counted_unlock(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """证明接管没有重试实际 OS 解锁。

        Args:
            stream: 实际持锁文本流。
            mode: 锁模式。

        Returns:
            无。

        Raises:
            OSError: 实际解锁失败。
        """

        unlocks.append(stream.fileno())
        original_unlock(stream, mode)

    monkeypatch.setattr(fence_module, "_release_os_lock", counted_unlock)
    if site == "acquire":
        monkeypatch.setattr(fence_module, "_open_lock_file", tracked_open)
        monkeypatch.setattr(fence_module.os, "fstat", fail_fstat)
        names, fragments = ("_cleanup_failed_acquisition",), ("with state.condition:",)
    elif site == "physical-acquire":
        monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_construct)
        names, fragments = ("_cleanup_workspace_owner",), ("errors: list",)
    elif site == "release":
        names, fragments = ("_cleanup_workspace_owner",), ("errors: list",)
    else:
        names, fragments = ("_finish_batch_under_exception",), ("primary: BaseException", "cleanup: BaseException")
    trace = _SingleLineControl(names, fragments, error)
    try:
        sys.settrace(trace)
        with pytest.raises(control_type) as caught:
            if site in {"acquire", "physical-acquire"}:
                acquire_workspace_shared_fence(tmp_path)
            elif handle is not None:
                handle.release()
            else:
                assert core is not None and token is not None
                if site == "commit":
                    core.commit_batch(token)
                else:
                    core.rollback_batch(token)
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is error
    state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
    assert not state.acquiring and not state.releasing
    if site == "acquire":
        with pytest.raises(OSError):
            real_fstat(opened[0])
        assert not unlocks
    else:
        assert len(unlocks) == 1
    if site == "release":
        assert state.poisoned
        with pytest.raises(WorkspaceFenceError, match="poisoned"):
            assert handle is not None
            handle.release()
        assert len(unlocks) == 1
    if core is not None:
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_shared_grant_actual_condition_exit_control_keeps_legitimate_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """真实 Condition 已解锁后交付中断只撤销未交付 SH 引用。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实 Condition 退出后报告一次控制流。
        control_type: 单次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 合法 owner 受损、幽灵引用遗留或 OS 锁提前释放时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    state = first._state
    stream = state.stream
    error = control_type("fixed condition exit control")
    original_exit = threading.Condition.__exit__
    exits: list[bool] = []
    armed = True

    def real_exit_then_control(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """先真实释放 RLock，再在指定成功退出边界中断。

        Args:
            condition: 实际条件变量。
            exc_type: 当前作用域异常类型。
            exc_value: 当前作用域异常。
            traceback: 当前异常回溯。

        Returns:
            无。

        Raises:
            BaseException: 目标首次成功退出后抛出固定控制流。
        """

        nonlocal armed
        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and armed and exc_type is None:
            armed = False
            exits.append(True)
            raise error

    monkeypatch.setattr(threading.Condition, "__exit__", real_exit_then_control)
    try:
        with pytest.raises(control_type) as caught:
            acquire_workspace_shared_fence(tmp_path)
        assert caught.value is error and exits == [True]
        assert state.shared_count == 1 and state.stream is stream and stream is not None and not stream.closed
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    finally:
        first.release()
        if state.stream is not None and not state.stream.closed:
            state.stream.close()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_auto_error_merge_control_cannot_skip_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, control_type: type[BaseException]
) -> None:
    """普通业务与日志错误合并处的单次控制流仍保证 rollback。

    Args:
        tmp_path: 隔离父目录。
        monkeypatch: 注入日志普通失败和一次 merge 控制流。
        mode: 仓储接线。
        control_type: 单次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 控制流身份或 batch 资源终态不符时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    error = control_type("fixed auto merge control")
    original_merge = infra_module._preserve_primary_error
    armed = True

    def fail_operation() -> None:
        """触发普通业务失败。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 固定业务错误。
        """

        raise OSError("fixed auto ordinary error")

    def fail_log(message: str, *, module: str) -> None:
        """触发普通异常日志失败。

        Args:
            message: 日志消息。
            module: 日志模块。

        Returns:
            无。

        Raises:
            OSError: 固定日志错误。
        """

        del message, module
        raise OSError("fixed ordinary logger error")

    def fail_first_merge(primary: BaseException, cleanup: BaseException) -> BaseException:
        """仅在首个 merge 接管处注入控制流。

        Args:
            primary: 原始业务错误。
            cleanup: 日志错误。

        Returns:
            后续合并的真实结果。

        Raises:
            BaseException: 首次合并抛出固定控制流。
        """

        nonlocal armed
        if armed:
            armed = False
            raise error
        return original_merge(primary, cleanup)

    monkeypatch.setattr(infra_module.Log, "warn", fail_log)
    monkeypatch.setattr(infra_module, "_preserve_primary_error", fail_first_merge)
    with pytest.raises(control_type) as caught:
        core._execute_with_auto_batch(
            "FENCE", fail_operation, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
        )
    assert caught.value is error and not armed
    assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
    assert _run_exclusive_probe(root) == "ACQUIRED"


@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("terminal", ["commit", "rollback"])
@pytest.mark.parametrize("fault", ["unlock", "close"])
def test_successful_terminal_ignores_ambient_exception_and_raises_cleanup_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, terminal: str, fault: str
) -> None:
    """外层正在处理 ValueError 时，本次成功 terminal 仍抛真实 cleanup 错误。

    Args:
        tmp_path: 隔离父目录。
        monkeypatch: 注入真实 unlock 或 close 后的普通错误。
        mode: 仓储接线。
        terminal: commit 或 rollback。
        fault: unlock 或 close 故障位置。

    Returns:
        无。

    Raises:
        AssertionError: 本次错误被外层异常吞掉、身份改变或 owner slot 丢失时抛出。
    """

    root = tmp_path / mode
    core = _make_core(root, mode)
    cleanup_error = OSError("fixed own terminal cleanup error")
    ambient = ValueError("fixed unrelated ambient error")
    original_unlock = fence_module._release_os_lock

    def wrap(raw: io.FileIO) -> TextIO:
        """实际关闭 owner 后报告普通 close 错误。

        Args:
            raw: 实际 raw owner。

        Returns:
            接管 fd 的测试文本流。

        Raises:
            OSError: 文本流构造失败。
        """

        return _CloseControlStream(raw, cleanup_error)

    if fault == "close":
        monkeypatch.setattr(fence_module, "_wrap_text_file", wrap)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    stream = handle._state.stream
    assert stream is not None

    def real_unlock_then_error(stream: TextIO, lock_mode: Literal["shared", "exclusive"]) -> None:
        """先真实解锁，再报告本次不可确认的普通故障。

        Args:
            stream: 实际持锁流。
            lock_mode: 原锁模式。

        Returns:
            无。

        Raises:
            OSError: 真实解锁完成后的固定错误。
        """

        original_unlock(stream, lock_mode)
        raise cleanup_error

    if fault == "unlock":
        monkeypatch.setattr(fence_module, "_release_os_lock", real_unlock_then_error)
    try:
        raise ambient
    except ValueError:
        with pytest.raises(OSError) as caught:
            if terminal == "commit":
                core.commit_batch(token)
            else:
                core.rollback_batch(token)
    assert caught.value is cleanup_error
    assert "__notes__" not in ambient.__dict__
    assert stream.closed and handle._state.poisoned
    assert core._active_batch_fence_handles[token.token_id] is handle
    assert not core._ticker_lock_streams
    assert _run_exclusive_probe(root) == "ACQUIRED"


def test_concurrent_uuid_failures_are_pure_before_any_schema_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """两 ticker 并发 UUID 失败不出生 SH，不可能共享空 owner key。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 协调旧反例的真实 SH 释放次序与普通故障。

    Returns:
        无。

    Raises:
        AssertionError: UUID 失败仍创建资源、线程未结束或遗留 owner 时抛出。
    """

    core = FsStorageCore(tmp_path)
    rendezvous = threading.Barrier(2)
    first_reference_released = threading.Event()
    second_finished = threading.Event()
    original_release = fence_module.WorkspaceFenceHandle.release
    original_unlock = fence_module._release_os_lock
    release_calls: list[str] = []
    errors: list[BaseException] = []

    def fail_uuid() -> uuid.UUID:
        """两个线程同时在纯 UUID 阶段报告普通错误。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 固定 UUID 失败。
            threading.BrokenBarrierError: 测试协调超时。
        """

        rendezvous.wait(_PROCESS_TIMEOUT_SECONDS)
        raise OSError("fixed concurrent uuid error")

    def real_unlock_then_error(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """只供旧候选的最后 SH owner 制造真实解锁后失败。

        Args:
            stream: 实际 owner 流。
            mode: 原锁模式。

        Returns:
            无。

        Raises:
            OSError: 真实解锁后的固定故障。
        """

        original_unlock(stream, mode)
        raise OSError("fixed old concurrent release failure")

    def coordinated_release(handle: fence_module.WorkspaceFenceHandle) -> None:
        """复现 A 成功减引用、B poison、A 随后 pop 的旧次序。

        Args:
            handle: 本线程未交付的真实 SH。

        Returns:
            无。

        Raises:
            AssertionError: 协调超时。
            OSError: B 最后 owner 的已注入释放失败。
        """

        name = threading.current_thread().name
        release_calls.append(name)
        if name == "uuid-A":
            original_release(handle)
            first_reference_released.set()
            assert second_finished.wait(_PROCESS_TIMEOUT_SECONDS)
        else:
            assert first_reference_released.wait(_PROCESS_TIMEOUT_SECONDS)
            original_release(handle)

    def begin(ticker: str) -> None:
        """调用真实 begin 并记录预期的 UUID 错误。

        Args:
            ticker: 本线程独立 ticker。

        Returns:
            无。

        Raises:
            无；错误由主线程断言。
        """

        try:
            core.begin_batch(ticker)
        except BaseException as error:
            errors.append(error)
        finally:
            if threading.current_thread().name == "uuid-B":
                second_finished.set()

    monkeypatch.setattr(infra_module.uuid, "uuid4", fail_uuid)
    monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "release", coordinated_release)
    monkeypatch.setattr(fence_module, "_release_os_lock", real_unlock_then_error)
    first = threading.Thread(target=begin, args=("FIRST",), name="uuid-A", daemon=True)
    second = threading.Thread(target=begin, args=("SECOND",), name="uuid-B", daemon=True)
    first.start()
    second.start()
    first.join(_PROCESS_TIMEOUT_SECONDS)
    second.join(_PROCESS_TIMEOUT_SECONDS)
    assert not first.is_alive() and not second.is_alive()
    assert len(errors) == 2 and all(isinstance(error, OSError) for error in errors)
    assert not release_calls
    assert not core._active_batch_fence_handles and not core._active_batches and not core._ticker_lock_streams
    assert not fence_module._WORKSPACE_STATES[str(tmp_path.resolve())].poisoned
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_nonlast_shared_release_confirmation_control_rolls_back_reference(
    tmp_path: Path, control_type: type[BaseException]
) -> None:
    """非末 SH 撤销确认中断后重试只减少本句柄的一次引用。

    Args:
        tmp_path: 隔离工作区。
        control_type: 确认点的单次控制流。

    Returns:
        无。

    Raises:
        AssertionError: 重试关闭其他合法 owner 或产生幽灵引用时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    second = acquire_workspace_shared_fence(tmp_path)
    state = first._state
    error = control_type("fixed logical revoke confirmation control")
    trace = _SingleLineControl(("release",), ("self._released = True",), error)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(control_type) as caught:
                second.release()
        finally:
            sys.settrace(trace.previous_trace)
        assert trace.hits == 1 and caught.value is error
        second.release()
        assert state.shared_count == 1 and not first._released
        assert state.stream is not None and not state.stream.closed
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    finally:
        if state.mode is not None:
            first.release()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("site", ["acquire", "commit", "rollback"])
def test_original_control_precedes_helper_entry_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    """原业务控制流优先于接管 helper 首入口的后续控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入原业务控制流。
        site: 获取或两种 terminal。

    Returns:
        无。

    Raises:
        AssertionError: 首控制流身份改变或真实资源未结束时抛出。
    """

    original = GeneratorExit("fixed original business control")
    later = asyncio.CancelledError("fixed later helper control")
    core = FsStorageCore(tmp_path) if site != "acquire" else None
    token = core.begin_batch("FENCE") if core is not None else None

    def fail_construct(
        self: fence_module.WorkspaceFenceHandle,
        state: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """在真实 flock 后报告原控制流。

        Args:
            self: 未交付句柄。
            state: 实际 owner。
            generation: owner 代号。
            mode: 原锁模式。

        Returns:
            无。

        Raises:
            GeneratorExit: 原固定控制流。
        """

        del self, state, generation, mode
        raise original

    def fail_body(batch: BatchToken) -> None:
        """在 terminal 业务段报告原控制流。

        Args:
            batch: 实际 token。

        Returns:
            无。

        Raises:
            GeneratorExit: 原固定控制流。
        """

        del batch
        raise original

    if core is None:
        monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_construct)
        trace = _SingleLineControl(("_cleanup_failed_acquisition",), ("with state.condition:",), later)
    else:
        monkeypatch.setattr(
            core, "_commit_batch_under_fence" if site == "commit" else "_rollback_batch_under_fence", fail_body
        )
        trace = _SingleLineControl(
            ("_finish_batch_under_exception",), ("primary: BaseException", "cleanup: BaseException"), later
        )
    try:
        sys.settrace(trace)
        with pytest.raises(GeneratorExit) as caught:
            if core is None:
                acquire_workspace_shared_fence(tmp_path)
            else:
                assert token is not None
                if site == "commit":
                    core.commit_batch(token)
                else:
                    core.rollback_batch(token)
    finally:
        sys.settrace(trace.previous_trace)
    assert trace.hits == 1 and caught.value is original
    if core is not None:
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


def test_concurrent_grant_revoke_confirmation_control_keeps_delivered_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """并发合法 SH 已交付后，未交付 grant 的撤销确认中断仍只撤销自身。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在失败清理前协调合法并发 owner。

    Returns:
        无。

    Raises:
        AssertionError: pending 接管误关其他合法 SH 或留下幽灵引用时抛出。
    """

    acquired = threading.Event()
    release = threading.Event()
    worker_errors: list[BaseException] = []
    control = asyncio.CancelledError("fixed logical grant revoke control")
    original_cleanup = fence_module._cleanup_failed_acquisition
    logical_traces: list[_SingleLineControl] = []
    joined_once = False

    def concurrent_owner() -> None:
        """取得合法 SH 并持有到主线程完成锁隔离断言。

        Args:
            无。

        Returns:
            无。

        Raises:
            无；错误由主线程断言。
        """

        try:
            with acquire_workspace_shared_fence(tmp_path):
                acquired.set()
                assert release.wait(_PROCESS_TIMEOUT_SECONDS)
        except BaseException as error:
            worker_errors.append(error)

    worker = threading.Thread(target=concurrent_owner, daemon=True)

    def cleanup_after_joined(
        state: fence_module._WorkspaceState, handle: fence_module.WorkspaceFenceHandle | None, generation: int
    ) -> None:
        """仅第一次接管前启动合法 owner，并注入一次引用确认控制流。

        Args:
            state: 实际 workspace owner。
            handle: 未交付的 grant 句柄。
            generation: 本次原 owner 代号。

        Returns:
            无。

        Raises:
            BaseException: 原逻辑确认控制流。
            AssertionError: 测试协调超时。
        """

        nonlocal joined_once
        if not joined_once:
            joined_once = True
            worker.start()
            assert acquired.wait(_PROCESS_TIMEOUT_SECONDS)
            trace = _SingleLineControl(("_cleanup_failed_acquisition",), ("handle._released = True",), control)
            logical_traces.append(trace)
            sys.settrace(trace)
        original_cleanup(state, handle, generation)

    monkeypatch.setattr(fence_module, "_cleanup_failed_acquisition", cleanup_after_joined)
    delivery_trace = _SingleLineControl(
        ("_acquire_workspace_fence",), ("return handle",), OSError("fixed ordinary delivery failure")
    )
    try:
        try:
            sys.settrace(delivery_trace)
            with pytest.raises(asyncio.CancelledError) as caught:
                acquire_workspace_shared_fence(tmp_path)
        finally:
            sys.settrace(delivery_trace.previous_trace)
        assert caught.value is control
        assert delivery_trace.hits == 1 and len(logical_traces) == 1 and logical_traces[0].hits == 1
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        assert state.shared_count == 1 and not state.poisoned
        assert state.stream is not None and not state.stream.closed
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    finally:
        release.set()
        worker.join(_PROCESS_TIMEOUT_SECONDS)
    assert not worker_errors and not worker.is_alive()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_existing_shared_grant_confirmation_control_restores_reference(
    tmp_path: Path, control_type: type[BaseException]
) -> None:
    """已有 SH 新 grant 的计数与 owner 确认中断共同回退。

    Args:
        tmp_path: 隔离工作区。
        control_type: 确认点的单次控制流。

    Returns:
        无。

    Raises:
        AssertionError: 未交付引用遗留或原合法 owner 被关闭时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    state = first._state
    error = control_type("fixed fastpath grant confirmation control")
    trace = _SingleLineControl(("_acquire_workspace_fence",), ("reserved_handle = handle",), error)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(control_type) as caught:
                acquire_workspace_shared_fence(tmp_path)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is error and trace.hits == 1
        assert state.shared_count == 1 and state.stream is not None and not state.stream.closed
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
    finally:
        first.release()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


class _AfterPrimaryCaptureControl(_SingleLineControl):
    """在原错误捕获后、清理调用开始前注入一次控制流。"""

    def __init__(self, terminal: str, error: BaseException) -> None:
        """建立同一语义边界的新旧候选故障定位。

        Args:
            terminal: commit_batch 或 rollback_batch。
            error: 清理接管前的指定控制流。

        Returns:
            无。

        Raises:
            无。
        """

        super().__init__((terminal,), (), error)
        self.captures = 0

    def __call__(self, frame: FrameType, event: str, arg: None) -> _AfterPrimaryCaptureControl:
        """命中旧第二次捕获或新显式清理交接后抛出。

        Args:
            frame: 生产调用栈。
            event: trace 事件。
            arg: 本测试不读取的事件参数。

        Returns:
            当前单次 trace。

        Raises:
            BaseException: 命中后抛出预设控制流。
        """

        del arg
        if event == "line" and frame.f_code.co_name in self.names:
            line = linecache.getline(frame.f_code.co_filename, frame.f_lineno)
            if "primary = sys.exception()" in line:
                self.captures += 1
            if self.captures == 2 or "self._finish_batch_under_exception(" in line:
                self.hits += 1
                raise self.error
        return self


def _close_owned_test_fence(state: fence_module._WorkspaceState) -> None:
    """只在断言结束后回收本测试实际持有的描述符。

    Args:
        state: 本测试独立工作区的状态。

    Returns:
        无。

    Raises:
        OSError: 测试自身关闭真实资源失败时抛出。
    """

    if state.stream is not None and not state.stream.closed:
        state.stream.close()
    elif state.raw_file is not None and not state.raw_file.closed:
        state.raw_file.close()
    elif state.raw_fd is not None:
        os.close(state.raw_fd)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix3_acquire_entry_capture_owns_real_fd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """真实 fd 出生后，清理入口捕获中断仍完成关闭和通知。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 对 fd 校验注入普通错误。
        control_type: 单次入口控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 真实 fd 或 acquiring 遗留时抛出。
    """

    original_fstat = os.fstat
    opened: list[int] = []
    control = control_type("fixed cleanup entry control")

    def fail_fstat(fd: int) -> os.stat_result:
        """记录真实 fd 后报告普通失败。

        Args:
            fd: 已出生的锁描述符。

        Returns:
            无正常返回。

        Raises:
            OSError: 固定校验失败。
        """

        opened.append(fd)
        raise OSError("fixed real fd validation failure")

    monkeypatch.setattr(fence_module.os, "fstat", fail_fstat)
    trace = _SingleLineControl(
        ("_acquire_workspace_fence",), ("entry_error = sys.exception()", "primary = acquisition_error"), control
    )
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(control_type) as caught:
                acquire_workspace_shared_fence(tmp_path)
        finally:
            sys.settrace(trace.previous_trace)
        assert trace.hits == 1 and caught.value is control and len(opened) == 1
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        assert not state.acquiring and not state.releasing
        with pytest.raises(OSError):
            original_fstat(opened[0])
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(fence_module._WORKSPACE_STATES[str(tmp_path.resolve())])


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix3_last_release_real_condition_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """真实 mutex 已释放后的控制流仍终结最后 owner，且不重试 OS。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 包装真实 Condition 退出。
        control_type: 单次退出控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 实际流未关闭或释放状态卡住时抛出。
    """

    handle = acquire_workspace_shared_fence(tmp_path)
    state = handle._state
    stream = state.stream
    assert stream is not None
    original_exit = threading.Condition.__exit__
    control = control_type("fixed real condition exit control")
    hits: list[bool] = []

    def exit_then_control(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """先完成真实退出，再对目标最后释放报告一次控制流。

        Args:
            condition: 真实条件锁。
            exc_type: 作用域错误类型。
            exc_value: 作用域错误实例。
            traceback: 作用域回溯。

        Returns:
            无。

        Raises:
            BaseException: 目标退出后的单次控制流。
        """

        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and state.releasing and not hits:
            hits.append(True)
            raise control

    monkeypatch.setattr(threading.Condition, "__exit__", exit_then_control)
    try:
        with pytest.raises(control_type) as caught:
            handle.release()
        assert caught.value is control and hits == [True]
        assert stream.closed and state.poisoned and not state.releasing and not state.acquiring
        with pytest.raises(WorkspaceFenceError, match="poisoned"):
            handle.release()
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(state)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix3_existing_shared_failed_delivery_revoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """已有 SH 的失败交付与逻辑撤销中断不遗留未交付引用。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 对已完成真实退出的 grant 交付注入普通错误。
        control_type: 撤销确认处的单次控制流。

    Returns:
        无。

    Raises:
        AssertionError: 原合法 SH 被关闭或出现幽灵计数时抛出。
    """

    first = acquire_workspace_shared_fence(tmp_path)
    state = first._state
    original_exit = threading.Condition.__exit__
    control = control_type("fixed undelivered grant revoke control")
    trace = _SingleLineControl(
        ("release", "_cleanup_failed_acquisition"), ("self._released = True", "handle._released = True"), control
    )
    failed = False

    def exit_then_failure(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """完成真实交付退出后安装撤销故障并报告普通错误。

        Args:
            condition: 真实条件锁。
            exc_type: 作用域错误类型。
            exc_value: 作用域错误实例。
            traceback: 作用域回溯。

        Returns:
            无。

        Raises:
            OSError: 第二个 grant 的一次交付失败。
        """

        nonlocal failed
        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and state.shared_count == 2 and not failed:
            failed = True
            sys.settrace(trace)
            raise OSError("fixed completed condition exit failure")

    monkeypatch.setattr(threading.Condition, "__exit__", exit_then_failure)
    try:
        try:
            with pytest.raises(control_type) as caught:
                acquire_workspace_shared_fence(tmp_path)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is control and trace.hits == 1 and failed
        assert state.shared_count == 1 and not first._released
        assert state.stream is not None and not state.stream.closed
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        first.release()
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(state)


@pytest.mark.parametrize("terminal", ["commit", "rollback"])
@pytest.mark.parametrize("mode", ["local", "s3", "standalone"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix3_local_cleanup_entry_precedes_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terminal: str, mode: str, control_type: type[BaseException]
) -> None:
    """local helper 首行中断后 caller 仍先清理 token/ticker，再结束 schema。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 观察实际 ticker 释放顺序。
        terminal: commit 或 rollback。
        mode: local、S3 或 standalone。
        control_type: helper 入口的单次控制流。

    Returns:
        无。

    Raises:
        AssertionError: local 或 ticker 遗留、schema 提前释放时抛出。
    """

    core = _make_core(tmp_path, mode)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    original_release = core._release_ticker_lock
    probes: list[str] = []
    control = control_type("fixed local cleanup first line control")

    def observe_release(ticker: str, *, stream: TextIO | None = None) -> None:
        """ticker 释放时实际探测第三进程 EX。

        Args:
            ticker: 本次 ticker。
            stream: 可选显式流。

        Returns:
            无。

        Raises:
            OSError: 真实 ticker 释放失败。
        """

        probes.append(_run_exclusive_probe(tmp_path))
        original_release(ticker, stream=stream)

    monkeypatch.setattr(core, "_release_ticker_lock", observe_release)
    trace = _SingleLineControl(("_finish_batch_local_resources",), ("errors: list",), control)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(control_type) as caught:
                if terminal == "commit":
                    core.commit_batch(token)
                else:
                    core.rollback_batch(token)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is control and trace.hits == 1
        assert probes == ["workspace_schema_fence_busy"]
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
        assert not token.staging_root_dir.exists()
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        for stream in core._ticker_lock_streams.values():
            stream.close()
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize("terminal", ["commit", "rollback"])
def test_fix3_terminal_has_no_progress_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terminal: str
) -> None:
    """资源出生后的 terminal 不再调用可能失败的 progress constructor。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 使新进度构造报告普通错误。
        terminal: commit 或 rollback。

    Returns:
        无。

    Raises:
        AssertionError: 终结重新分配进度或实际资源遗留时抛出。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    calls: list[bool] = []

    def fail_progress() -> infra_module._BatchCleanupProgress:
        """记录不允许发生的 terminal 分配并报告故障。

        Args:
            无。

        Returns:
            无正常返回。

        Raises:
            OSError: 固定分配错误。
        """

        calls.append(True)
        raise OSError("fixed progress constructor failure")

    monkeypatch.setattr(infra_module, "_BatchCleanupProgress", fail_progress)
    try:
        if terminal == "commit":
            core.commit_batch(token)
        else:
            core.rollback_batch(token)
        assert not calls
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        for stream in core._ticker_lock_streams.values():
            stream.close()
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize("terminal", ["commit", "rollback"])
@pytest.mark.parametrize("boundary", ["capture", "cleanup"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix3_terminal_first_control_survives_capture_and_cleanup_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    terminal: str,
    boundary: str,
    original_type: type[BaseException],
) -> None:
    """原控制流优先于捕获或清理交接处的第二个控制流，所有资源仍终结。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入明确的原业务控制流。
        terminal: commit 或 rollback。
        boundary: 首捕获或后续清理交接。
        original_type: 应保持实例身份的原控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 首控制流身份改变或真实 owner 遗留时抛出。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    original = original_type("fixed first business control")
    later = asyncio.CancelledError("fixed later cleanup control")

    def fail_business(batch: BatchToken) -> None:
        """保留实际 batch 资源并报告原业务控制流。

        Args:
            batch: 本次活动 token。

        Returns:
            无正常返回。

        Raises:
            BaseException: 固定原控制流实例。
        """

        assert batch is token
        raise original

    monkeypatch.setattr(
        core, "_commit_batch_under_fence" if terminal == "commit" else "_rollback_batch_under_fence", fail_business
    )
    trace = (
        _SingleLineControl((terminal + "_batch",), ("primary = sys.exception()", "primary = original"), later)
        if boundary == "capture"
        else _AfterPrimaryCaptureControl(terminal + "_batch", later)
    )
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                if terminal == "commit":
                    core.commit_batch(token)
                else:
                    core.rollback_batch(token)
        finally:
            sys.settrace(trace.previous_trace)
        assert trace.hits == 1 and caught.value is original
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        for stream in core._ticker_lock_streams.values():
            stream.close()
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize("site", ["release", "failed-acquire"])
def test_fix4_completed_cleanup_cannot_touch_next_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    """旧清理已实际完成后，新 generation 的合法 SH 不被旧 caller 再次清理。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实清理完成后安排两线程交错。
        site: 正常 release 或普通获取失败清理。

    Returns:
        无。

    Raises:
        AssertionError: 旧调用触碰新流、第三进程提前取得 EX 或线程未有界结束。
    """

    initial = acquire_workspace_shared_fence(tmp_path) if site == "release" else None
    original_cleanup = fence_module._cleanup_workspace_owner
    original_construct = fence_module.WorkspaceFenceHandle.__init__
    cleaned = threading.Event()
    resume = threading.Event()
    errors: list[BaseException] = []
    primary = OSError("fixed old acquire construction failure")
    paused = False

    def pause_after_real_cleanup(
        state: fence_module._WorkspaceState, generation: int, *, poison_on_success: bool = False
    ) -> BaseException | None:
        """真实清理返回后暂停旧线程，允许新 owner 正常获取。

        Args:
            state: 真实工作区状态。
            generation: 本次清理绑定的原代号。
            poison_on_success: caller 对本次清理的保守标记。

        Returns:
            原清理结果。

        Raises:
            AssertionError: 测试交错等待超时。
        """

        nonlocal paused
        result = original_cleanup(state, generation, poison_on_success=poison_on_success)
        if threading.current_thread() is worker and not paused:
            paused = True
            cleaned.set()
            assert resume.wait(_PROCESS_TIMEOUT_SECONDS)
        return result

    def fail_only_old_construct(
        handle: fence_module.WorkspaceFenceHandle,
        state: fence_module._WorkspaceState,
        generation: int,
        mode: Literal["shared", "exclusive"],
    ) -> None:
        """仅对旧获取线程报告普通构造失败，新 generation 正常构造。

        Args:
            handle: 正在构造的句柄。
            state: 真实状态。
            generation: 构造代号。
            mode: 构造锁模式。

        Returns:
            无。

        Raises:
            OSError: 旧获取线程的固定错误。
        """

        if threading.current_thread() is worker:
            raise primary
        original_construct(handle, state, generation, mode)

    def finish_old_owner() -> None:
        """正常释放旧句柄或执行普通失败获取，并记录确切结果。

        Args:
            无。

        Returns:
            无。

        Raises:
            无；线程错误交由主线程断言。
        """

        try:
            if initial is None:
                acquire_workspace_shared_fence(tmp_path)
            else:
                initial.release()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=finish_old_owner, daemon=True)
    monkeypatch.setattr(fence_module, "_cleanup_workspace_owner", pause_after_real_cleanup)
    if site == "failed-acquire":
        monkeypatch.setattr(fence_module.WorkspaceFenceHandle, "__init__", fail_only_old_construct)
    second: fence_module.WorkspaceFenceHandle | None = None
    worker.start()
    try:
        assert cleaned.wait(_PROCESS_TIMEOUT_SECONDS)
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        old_generation = state.generation
        second = acquire_workspace_shared_fence(tmp_path)
        new_stream = state.stream
        assert new_stream is not None and state.generation > old_generation
        resume.set()
        worker.join(_PROCESS_TIMEOUT_SECONDS)
        assert not worker.is_alive()
        assert errors == ([] if site == "release" else [primary])
        assert not second._released and not new_stream.closed and not state.poisoned
        assert state.stream is new_stream and state.shared_count == 1
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        second.release()
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        resume.set()
        worker.join(_PROCESS_TIMEOUT_SECONDS)
        _close_owned_test_fence(fence_module._WORKSPACE_STATES[str(tmp_path.resolve())])


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix4_cleanup_claim_real_condition_exit_is_owned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """原子 claim 后真实 Condition 退出中断，仍关闭原流且禁止重试。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实 mutex 释放后注入一次控制流。
        control_type: 本次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: claim 交接遗留真实 owner 或错误身份改变。
    """

    handle = acquire_workspace_shared_fence(tmp_path)
    state = handle._state
    stream = state.stream
    assert stream is not None
    original_exit = threading.Condition.__exit__
    control = control_type("fixed cleanup claim exit control")
    hits: list[bool] = []

    def exit_after_claim(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """在已完成实际退出且 running 首次可见时报告控制流。

        Args:
            condition: 实际 Condition。
            exc_type: 作用域错误类型。
            exc_value: 作用域错误实例。
            traceback: 作用域回溯。

        Returns:
            无。

        Raises:
            BaseException: claim 之后的固定控制流。
        """

        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and state.cleanup_phase == "running" and not hits:
            hits.append(True)
            raise control

    monkeypatch.setattr(threading.Condition, "__exit__", exit_after_claim)
    try:
        with pytest.raises(control_type) as caught:
            handle.release()
        assert caught.value is control and hits == [True]
        assert stream.closed and state.poisoned and not state.acquiring and not state.releasing
        with pytest.raises(WorkspaceFenceError, match="poisoned"):
            handle.release()
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(state)


@pytest.mark.parametrize("site", ["unlock", "ticker"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix4_cleanup_first_control_survives_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, original_type: type[BaseException]
) -> None:
    """实际 cleanup 原控制流的首捕获被再中断时保留首实例并完成后继清理。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入解锁或 ticker cleanup 的原控制流。
        site: workspace unlock 或 batch ticker。
        original_type: 首个控制流的类型。

    Returns:
        无。

    Raises:
        AssertionError: 首实例被替换、流未关闭或 batch owner 遗留。
    """

    original = original_type("fixed cleanup first control")
    later = asyncio.CancelledError("fixed cleanup capture later control")
    core = FsStorageCore(tmp_path) if site == "ticker" else None
    token = core.begin_batch("FENCE") if core is not None else None
    handle = (
        core._active_batch_fence_handles[token.token_id]
        if core is not None and token is not None
        else acquire_workspace_shared_fence(tmp_path)
    )
    stream = handle._state.stream
    assert stream is not None
    original_unlock = fence_module._release_os_lock
    probes: list[str] = []

    def unlock_then_control(lock_stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """执行真实解锁后报告首个控制流。

        Args:
            lock_stream: 实际 schema 锁流。
            mode: 实际锁模式。

        Returns:
            无正常返回。

        Raises:
            BaseException: 固定原控制流。
        """

        original_unlock(lock_stream, mode)
        raise original

    if core is not None:
        original_release = core._release_ticker_lock

        def ticker_then_control(ticker: str, *, stream: TextIO | None = None) -> None:
            """在真实 ticker 释放时证明 schema 仍忙，再报告原控制流。

            Args:
                ticker: 本次 ticker。
                stream: 可选显式流。

            Returns:
                无正常返回。

            Raises:
                BaseException: 固定原控制流。
            """

            probes.append(_run_exclusive_probe(tmp_path))
            original_release(ticker, stream=stream)
            raise original

        monkeypatch.setattr(core, "_release_ticker_lock", ticker_then_control)
    else:
        monkeypatch.setattr(fence_module, "_release_os_lock", unlock_then_control)
    trace = _SingleLineControl(
        ("_cleanup_workspace_owner" if site == "unlock" else "_finish_batch_local_resources",),
        ("errors.append(error)",),
        later,
    )
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                if core is None:
                    handle.release()
                else:
                    assert token is not None
                    core.rollback_batch(token)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original and trace.hits == 1 and stream.closed
        assert not handle._state.acquiring and not handle._state.releasing
        if core is None:
            assert handle._state.poisoned
            with pytest.raises(WorkspaceFenceError, match="poisoned"):
                handle.release()
        else:
            assert probes == ["workspace_schema_fence_busy"]
            assert not core._active_batches and not core._ticker_lock_streams
            assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize("site", ["auto", "begin"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix4_first_business_control_survives_error_processing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, original_type: type[BaseException]
) -> None:
    """业务原控制流经日志、清理捕获和合并再中断后仍保留，并结束进度 slot。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入普通日志或 ticker 错误及一次处理控制流。
        site: auto 或 begin 失败路径。
        original_type: 应保留的原控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 首实例被替换或实际资源、进度 slot 遗留。
    """

    core = FsStorageCore(tmp_path)
    original = original_type("fixed first business control")
    later = asyncio.CancelledError("fixed error processing later control")
    original_merge = infra_module._preserve_primary_error
    original_release = core._release_ticker_lock
    merge_hits: list[bool] = []
    trace = _SingleLineControl(("begin_batch",), ("errors.append(error)",), later)

    def business_control() -> None:
        """报告明确的原业务控制流。

        Args:
            无。

        Returns:
            无正常返回。

        Raises:
            BaseException: 固定原控制流。
        """

        raise original

    def log_error(*args: str, **kwargs: str) -> None:
        """日志失败提供一次普通处理错误。

        Args:
            args: 日志位置参数。
            kwargs: 日志命名参数。

        Returns:
            无正常返回。

        Raises:
            OSError: 固定日志错误。
        """

        del args, kwargs
        raise OSError("fixed logging failure")

    def merge_control(primary: BaseException, cleanup: BaseException) -> BaseException:
        """只在第一次合并时报告后来控制流，其后使用真实规则。

        Args:
            primary: 显式已有错误。
            cleanup: 当前处理错误。

        Returns:
            非首调用的真实合并结果。

        Raises:
            CancelledError: 一次合并中断。
        """

        if not merge_hits:
            merge_hits.append(True)
            raise later
        return original_merge(primary, cleanup)

    def fail_journal(token: BatchToken, phase: str) -> None:
        """在 begin 已有真实资源后报告原控制流。

        Args:
            token: 本次活动 token。
            phase: journal 阶段。

        Returns:
            无正常返回。

        Raises:
            BaseException: 原业务控制流。
        """

        del token, phase
        raise original

    def ticker_error(ticker: str, *, stream: TextIO | None = None) -> None:
        """真实 ticker 释放后报告普通清理错误。

        Args:
            ticker: 本次 ticker。
            stream: 可选显式流。

        Returns:
            无正常返回。

        Raises:
            OSError: 固定清理错误。
        """

        original_release(ticker, stream=stream)
        raise OSError("fixed real ticker cleanup error")

    if site == "auto":
        monkeypatch.setattr(infra_module.Log, "warn", log_error)
        monkeypatch.setattr(infra_module, "_preserve_primary_error", merge_control)
    else:
        monkeypatch.setattr(core, "_write_batch_journal", fail_journal)
        monkeypatch.setattr(core, "_release_ticker_lock", ticker_error)
    try:
        try:
            if site == "begin":
                sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                if site == "auto":
                    core._execute_with_auto_batch(
                        "FENCE", business_control, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
                    )
                else:
                    core.begin_batch("FENCE")
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original
        assert merge_hits == [True] if site == "auto" else trace.hits == 1
        assert not core._active_batches and not core._ticker_lock_streams
        assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        for stream in core._ticker_lock_streams.values():
            stream.close()
        _close_owned_test_fence(fence_module._WORKSPACE_STATES[str(tmp_path.resolve())])


@pytest.mark.parametrize("site", ["temporary-context", "public-writer"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix4_failed_context_admission_releases_temporary_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, control_type: type[BaseException]
) -> None:
    """临时 fence 在 with 准入的真实退出后失败，仍关闭本次资源且不触碰业务树。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 对实际 __enter__ 的 Condition 退出注入一次控制流。
        site: 直接临时 with 或 local 仓储公共 writer。
        control_type: 准入失败的控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 未准入引用遗留、业务写提前发生或原控制流被替换。
    """

    core = FsStorageCore(tmp_path)
    state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
    original_exit = threading.Condition.__exit__
    control = control_type("fixed context admission exit control")
    streams: list[TextIO] = []
    before = _metadata_tree(tmp_path)

    def exit_before_admission(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """真实 mutex 已释放且 with 尚未准入时报告一次控制流。

        Args:
            condition: 实际 Condition。
            exc_type: 作用域错误类型。
            exc_value: 作用域错误实例。
            traceback: 作用域回溯。

        Returns:
            无。

        Raises:
            BaseException: 目标准入退出后的固定控制流。
        """

        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and sys._getframe(1).f_code.co_name == "__enter__" and not streams:
            assert state.stream is not None
            streams.append(state.stream)
            raise control

    monkeypatch.setattr(threading.Condition, "__exit__", exit_before_admission)
    try:
        with pytest.raises(control_type) as caught:
            if site == "temporary-context":
                with acquire_workspace_shared_fence(tmp_path):
                    pytest.fail("unadmitted context executed body")
            else:
                core.upsert_filing_manifest("FENCE", [])
        assert caught.value is control and len(streams) == 1 and streams[0].closed
        assert state.shared_count == 0 and not state.acquiring and not state.releasing
        assert _metadata_tree(tmp_path) == before
        assert not core._active_batches and not core._ticker_lock_streams and not core._active_batch_fence_handles
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(state)


@pytest.mark.parametrize("site", ["temporary-context", "public-writer"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix5_failed_admission_confirms_logical_revoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, control_type: type[BaseException]
) -> None:
    """准入普通失败后的撤销被中断并回退时，仍撤销未交付引用而保留合法 SH。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 注入真实 Condition 退出后的普通错误。
        site: 临时 with 或 local 公共 writer。
        control_type: 逻辑撤销确认点的一次控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 幽灵引用残留、合法 SH 失效或业务树被修改。
    """

    core = FsStorageCore(tmp_path)
    first = acquire_workspace_shared_fence(tmp_path)
    state = first._state
    stream = state.stream
    assert stream is not None
    original_exit = threading.Condition.__exit__
    admission_hits: list[bool] = []
    control = control_type("fixed failed admission revoke control")
    before = _metadata_tree(tmp_path)
    trace = _SingleLineControl(
        ("release", "_cleanup_failed_acquisition"), ("state.shared_count = previous_count - 1",), control
    )

    def exit_before_admission(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """在实际 mutex 释放后的临时准入边界报告普通失败。

        Args:
            condition: 本次 Condition。
            exc_type: 错误类型。
            exc_value: 错误实例。
            traceback: 错误回溯。

        Returns:
            非目标退出时返回无。

        Raises:
            OSError: 首次目标准入失败。
        """

        original_exit(condition, exc_type, exc_value, traceback)
        if condition is state.condition and sys._getframe(1).f_code.co_name == "__enter__" and not admission_hits:
            admission_hits.append(True)
            raise OSError("fixed ordinary admission failure")

    monkeypatch.setattr(threading.Condition, "__exit__", exit_before_admission)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(control_type) as caught:
                if site == "temporary-context":
                    with acquire_workspace_shared_fence(tmp_path):
                        pytest.fail("unadmitted context executed body")
                else:
                    core.upsert_filing_manifest("FENCE", [])
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is control and admission_hits == [True] and trace.hits == 1
        assert state.shared_count == 1 and not first._released and not stream.closed
        assert not state.poisoned and not state.acquiring and not state.releasing
        assert _metadata_tree(tmp_path) == before
        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        first.release()
        assert stream.closed and state.shared_count == 0
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(state)


@pytest.mark.parametrize("ordinary_position", ["prefix", "postfix"])
@pytest.mark.parametrize("fault_site", ["fold", "classification"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix5_complete_fence_errors_precede_diagnostic_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ordinary_position: str,
    fault_site: str,
    original_type: type[BaseException],
) -> None:
    """已捕获的完整 OS 清理序列先于一次分类或 fold 故障，保留首控制流实例。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实解锁与关闭后注入已知错误。
        ordinary_position: 普通错误在原控制流之前或之后。
        fault_site: 首次分类或 fold 处理边界。
        original_type: 最早控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 完整序列中的原控制流被后续诊断中断替换，或真实 fd 未关闭。
    """

    original = original_type("fixed ordered cleanup original")
    ordinary = OSError("fixed ordered cleanup ordinary")
    later = asyncio.CancelledError("fixed ordered cleanup later fold")
    events: list[str] = []
    original_unlock = fence_module._release_os_lock

    def wrap_close(raw: io.FileIO) -> TextIO:
        """包装真实文件，在关闭后报告序列的第二个错误。

        Args:
            raw: 本次真实 raw owner。

        Returns:
            持有实际 fd 的文本流。

        Raises:
            OSError: 文本包装失败。
        """

        return _CloseControlStream(raw, original if ordinary_position == "prefix" else ordinary)

    def unlock_error(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """完成实际 unlock 后报告序列的第一个错误。

        Args:
            stream: 实际 schema 流。
            mode: 实际锁模式。

        Returns:
            无正常返回。

        Raises:
            BaseException: 首个清理错误。
        """

        original_unlock(stream, mode)
        events.append("unlock")
        raise ordinary if ordinary_position == "prefix" else original

    monkeypatch.setattr(fence_module, "_wrap_text_file", wrap_close)
    handle = acquire_workspace_shared_fence(tmp_path)
    stream = handle._state.stream
    assert stream is not None
    monkeypatch.setattr(fence_module, "_release_os_lock", unlock_error)
    fragment = (
        "selected = _prefer_cleanup_exception(selected, error"
        if fault_site == "fold"
        else "if _is_control_flow(error):"
    )
    trace = _SingleLineControl(("_cleanup_workspace_owner",), (fragment,), later)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                handle.release()
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original and trace.hits == 1
        assert events == ["unlock"] and stream.closed and handle._state.poisoned
        assert not handle._state.acquiring and not handle._state.releasing
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize(
    "site", ["begin", "commit", "rollback", "remote-rollback", "begin-business", "commit-business", "rollback-business"]
)
@pytest.mark.parametrize("fault_site", ["fold", "classification"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix5_complete_batch_errors_precede_diagnostic_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    fault_site: str,
    original_type: type[BaseException],
) -> None:
    """begin、local terminal 与远端 rollback 的完整已捕获序列保留较早控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实资源清理后注入普通前缀和首控制流。
        site: 本次清理入口。
        fault_site: 分类或 fold 的一次中断点。
        original_type: 已发生的首控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 原实例被替换、ticker/schema 顺序不成立或 owner 遗留。
    """

    core = _make_core(tmp_path, "s3" if site == "remote-rollback" else "local")
    phase = site.removesuffix("-business")
    business_first = site.endswith("-business")
    token = core.begin_batch("FENCE") if phase != "begin" else None
    original = original_type("fixed batch complete sequence original")
    cleanup_control = asyncio.CancelledError("fixed later cleanup control") if business_first else original
    later = asyncio.CancelledError("fixed batch complete sequence later fold")
    original_rmtree = infra_module.shutil.rmtree
    original_ticker_release = core._release_ticker_lock
    original_remote_rollback = core._rollback_s3_remote
    events: list[str] = []

    def journal_error(batch: BatchToken, phase: str) -> None:
        """在资源已出生后报告普通 journal 错误。

        Args:
            batch: 本次 token。
            phase: journal 阶段。

        Returns:
            无正常返回。

        Raises:
            BaseException: 普通前缀错误或明确更早的业务控制流。
        """

        del batch, phase
        events.append("journal")
        raise original if business_first else OSError("fixed journal ordinary prefix")

    def rmtree_error(path: Path, *, ignore_errors: bool = False) -> None:
        """完成真实 staging 删除后报告普通前缀。

        Args:
            path: 本次 staging 路径。
            ignore_errors: 原调用的删除策略。

        Returns:
            无正常返回。

        Raises:
            OSError: 删除已发生后的普通错误。
        """

        original_rmtree(path, ignore_errors=ignore_errors)
        events.append("rmtree")
        raise OSError("fixed staging ordinary prefix")

    def ticker_control(ticker: str, *, stream: TextIO | None = None) -> None:
        """证明 schema 尚忙并真实释放 ticker 后报告原控制流。

        Args:
            ticker: 本次 ticker。
            stream: 可选显式流。

        Returns:
            无正常返回。

        Raises:
            BaseException: 本次原控制流。
        """

        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        original_ticker_release(ticker, stream=stream)
        events.append("ticker")
        raise cleanup_control

    def remote_control(batch: BatchToken) -> None:
        """执行内存测试 store 的实际回滚后报告原控制流。

        Args:
            batch: 本次活动 token。

        Returns:
            无正常返回。

        Raises:
            BaseException: 本次原控制流。
        """

        original_remote_rollback(batch)
        events.append("remote")
        raise original

    def business_error(batch: BatchToken) -> None:
        """在 terminal 业务阶段先报告原控制流，随后仍进入真实资源清理。

        Args:
            batch: 本次已出生的 token。

        Returns:
            无正常返回。

        Raises:
            BaseException: 明确早于 cleanup 的原控制流。
        """

        del batch
        events.append("business")
        raise original

    if business_first and phase in {"commit", "rollback"}:
        monkeypatch.setattr(core, f"_{phase}_batch_under_fence", business_error)
    if phase in {"begin", "remote-rollback"}:
        monkeypatch.setattr(core, "_write_batch_journal", journal_error)
    if site == "remote-rollback":
        monkeypatch.setattr(core, "_rollback_s3_remote", remote_control)
    else:
        monkeypatch.setattr(infra_module.shutil, "rmtree", rmtree_error)
        monkeypatch.setattr(core, "_release_ticker_lock", ticker_control)
    function_name = (
        "begin_batch"
        if phase == "begin"
        else "_rollback_batch_under_fence" if site == "remote-rollback" else "_finish_batch_local_resources"
    )
    fragment = (
        "primary = error if primary is None else _preserve_primary_error(primary, error)"
        if phase == "begin"
        else "selected = error if selected is None else _preserve_primary_error(selected, error)"
    )
    if fault_site == "classification":
        fragment = (
            "if primary is None or not _is_control_flow_error(primary):"
            if phase == "begin" and business_first
            else "if _is_control_flow_error(error):"
        )
    trace = _SingleLineControl((function_name,), (fragment,), later)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                if phase == "begin":
                    core.begin_batch("FENCE")
                elif phase == "commit":
                    assert token is not None
                    core.commit_batch(token)
                else:
                    assert token is not None
                    core.rollback_batch(token)
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original and trace.hits == 1
        assert events == (
            ["journal", "remote"]
            if site == "remote-rollback"
            else (
                ["journal", "rmtree", "ticker"]
                if phase == "begin"
                else ["business", "rmtree", "ticker"] if business_first else ["rmtree", "ticker"]
            )
        )
        assert not core._active_batches and not core._ticker_lock_streams
        assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        assert state.stream is None and not state.poisoned
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        for stream in core._ticker_lock_streams.values():
            stream.close()
        _close_owned_test_fence(fence_module._WORKSPACE_STATES[str(tmp_path.resolve())])


@pytest.mark.parametrize("site", ["acquire", "enter", "exit", "terminal", "auto"])
@pytest.mark.parametrize("original_position", ["primary", "cleanup"])
@pytest.mark.parametrize("fault_site", ["classification", "handoff"])
@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix6_known_pair_survives_classification_and_handoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    original_position: str,
    fault_site: str,
    original_type: type[BaseException],
) -> None:
    """真实清理后的已知 pair 在首次分类或最终调用交接中断时保留首控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在真实资源操作之后注入原错误与一次诊断中断。
        site: acquire、临时准入、上下文退出、terminal 或 auto 的最终 pair。
        original_position: 首控制流属于业务 primary 或后继 cleanup。
        fault_site: 真实分类函数调用或 caller 的实际最终 handoff 行。
        original_type: 必须按实例保留的首控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 注入未命中、首控制流丢失或真实资源未关闭。
    """

    original = original_type("fixed known pair original control")
    primary = original if original_position == "primary" else OSError("fixed pair ordinary business")
    cleanup = OSError("fixed pair ordinary cleanup") if original_position == "primary" else original
    later = asyncio.CancelledError("fixed pair later diagnostic control")
    core = FsStorageCore(tmp_path) if site in {"terminal", "auto"} else None
    token = core.begin_batch("FENCE") if core is not None and site == "terminal" else None
    streams: list[TextIO] = []
    hits: list[str] = []
    admission_hits: list[bool] = []
    original_acquire = fence_module._acquire_os_lock
    original_exit = threading.Condition.__exit__
    original_classify = infra_module._is_control_flow_error if core is not None else fence_module._is_control_flow

    def classify(error: BaseException) -> bool:
        """只在完整目标 pair 已交给真实 selector 后中断一次分类。

        Args:
            error: 实际待分类的异常实例。

        Returns:
            非目标分类的真实结果。

        Raises:
            CancelledError: 目标 pair 的首次实际分类中断。
        """

        caller = sys._getframe(1)
        known_pair = caller.f_locals.get("primary") is primary and caller.f_locals.get("cleanup") is cleanup
        old_exit_pair = (
            caller.f_code.co_name == "__exit__"
            and caller.f_locals.get("exc_value") is primary
            and caller.f_locals.get("cleanup_error") is cleanup
        )
        if not hits and (known_pair or old_exit_pair):
            hits.append("classification")
            raise later
        return original_classify(error)

    def wrap_close(raw: io.FileIO) -> TextIO:
        """实际关闭 schema fd 后报告 cleanup 输入。

        Args:
            raw: 已出生的真实 fd owner。

        Returns:
            保留真实关闭行为的文本流。

        Raises:
            OSError: 文本流构造失败。
        """

        stream = _CloseControlStream(raw, cleanup)
        streams.append(stream)
        return stream

    def acquire_then_fail(stream: TextIO, mode: Literal["shared", "exclusive"]) -> None:
        """真实 OS 获取完成后报告获取路径的业务输入。

        Args:
            stream: 实际 schema 流。
            mode: 实际锁模式。

        Returns:
            无正常返回。

        Raises:
            BaseException: 显式 primary 输入。
        """

        original_acquire(stream, mode)
        raise primary

    def exit_before_admission(
        condition: threading.Condition,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """真实准入 mutex 已释放后报告 primary 输入。

        Args:
            condition: 实际 Condition。
            exc_type: 退出错误类型。
            exc_value: 退出错误实例。
            traceback: 退出回溯。

        Returns:
            非准入退出返回无。

        Raises:
            BaseException: 准入失败的 primary。
        """

        original_exit(condition, exc_type, exc_value, traceback)
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        if condition is state.condition and sys._getframe(1).f_code.co_name == "__enter__" and not admission_hits:
            admission_hits.append(True)
            raise primary

    def business_error(batch: BatchToken) -> None:
        """保留已出生资源，报告 terminal 的业务输入。

        Args:
            batch: 本次实际 token。

        Returns:
            无正常返回。

        Raises:
            BaseException: 显式 primary。
        """

        del batch
        raise primary

    def operation_error() -> None:
        """报告 auto 的业务输入。

        Args:
            无。

        Returns:
            无正常返回。

        Raises:
            BaseException: 显式 primary。
        """

        raise primary

    if core is None:
        monkeypatch.setattr(fence_module, "_wrap_text_file", wrap_close)
        if site == "acquire":
            monkeypatch.setattr(fence_module, "_acquire_os_lock", acquire_then_fail)
        elif site == "enter":
            monkeypatch.setattr(threading.Condition, "__exit__", exit_before_admission)
    else:
        original_ticker_release = core._release_ticker_lock

        def ticker_error(ticker: str, *, stream: TextIO | None = None) -> None:
            """证明 schema 尚忙并真实释放 ticker 后报告 cleanup 输入。

            Args:
                ticker: 实际 ticker。
                stream: 可选显式锁流。

            Returns:
                无正常返回。

            Raises:
                BaseException: 显式 cleanup。
            """

            assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
            original_ticker_release(ticker, stream=stream)
            raise cleanup

        monkeypatch.setattr(core, "_release_ticker_lock", ticker_error)
        if site == "terminal":
            monkeypatch.setattr(core, "_rollback_batch_under_fence", business_error)
    function_name, fragments = {
        "acquire": ("_acquire_workspace_fence", ("primary = _prefer_cleanup_exception(",)),
        "enter": ("__enter__", ("selected = _prefer_cleanup_exception(admission_error",)),
        "exit": ("__exit__", ("selected = _prefer_cleanup_exception(exc_value", "if _is_control_flow(cleanup_error)")),
        "terminal": ("_finish_batch_under_exception", ("_preserve_primary_error(primary, cleanup)",)),
        "auto": ("_execute_with_auto_batch", ("operation_error = _preserve_primary_error(",)),
    }[site]
    trace = _SingleLineControl((function_name,), fragments, later)
    if fault_site == "classification":
        if core is None:
            monkeypatch.setattr(fence_module, "_is_control_flow", classify)
        else:
            monkeypatch.setattr(infra_module, "_is_control_flow_error", classify)
    try:
        try:
            if fault_site == "handoff":
                sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                if site == "acquire":
                    acquire_workspace_shared_fence(tmp_path)
                elif site == "enter":
                    with acquire_workspace_shared_fence(tmp_path):
                        pytest.fail("unadmitted context executed")
                elif site == "exit":
                    with acquire_workspace_shared_fence(tmp_path):
                        raise primary
                elif site == "terminal":
                    assert core is not None and token is not None
                    core.rollback_batch(token)
                else:
                    assert core is not None
                    core._execute_with_auto_batch(
                        "FENCE", operation_error, admission=infra_module.BatchAdmission.AUTO_ATOMIC_ALLOWED
                    )
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original
        assert hits == ["classification"] if fault_site == "classification" else trace.hits == 1
        state = fence_module._WORKSPACE_STATES[str(tmp_path.resolve())]
        assert not state.acquiring and not state.releasing
        if core is None:
            assert len(streams) == 1 and streams[0].closed and state.poisoned
        else:
            assert not core._active_batches and not core._ticker_lock_streams
            assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
            assert state.stream is None and not state.poisoned
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(fence_module._WORKSPACE_STATES[str(tmp_path.resolve())])


@pytest.mark.parametrize("original_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_fix6_release_final_pair_handoff_retains_completed_cleanup_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, original_type: type[BaseException]
) -> None:
    """release 已完成 owner 清理后，最终 pair 调用前中断仍保留已有控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 让真实 close 后报告原控制流。
        original_type: 已知首控制流类型。

    Returns:
        无。

    Raises:
        AssertionError: 首实例丢失、清理重试或实际 fd 未关闭。
    """

    original = original_type("fixed release pair original")
    later = asyncio.CancelledError("fixed release pair handoff later")

    def wrap_close(raw: io.FileIO) -> TextIO:
        """构造真实关闭后报告首控制流的锁流。

        Args:
            raw: 已出生 fd 的唯一 owner。

        Returns:
            实际文本流。

        Raises:
            OSError: 包装失败。
        """

        return _CloseControlStream(raw, original)

    monkeypatch.setattr(fence_module, "_wrap_text_file", wrap_close)
    handle = acquire_workspace_shared_fence(tmp_path)
    stream = handle._state.stream
    assert stream is not None
    trace = _SingleLineControl(("release",), ("error = _prefer_cleanup_exception(error, cleanup,",), later)
    try:
        try:
            sys.settrace(trace)
            with pytest.raises(original_type) as caught:
                handle.release()
        finally:
            sys.settrace(trace.previous_trace)
        assert caught.value is original and trace.hits == 1
        assert stream.closed and handle._state.poisoned
        assert handle._state.cleanup_phase == "finished"
        assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
    finally:
        _close_owned_test_fence(handle._state)


@pytest.mark.parametrize("action", ["commit", "rollback"])
@pytest.mark.parametrize("business_fails", [False, True])
def test_closeout_terminal_pending_takeover_keeps_known_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str, business_fails: bool
) -> None:
    """公共 terminal 在 helper 未开始时接管真实资源，并保留最终 pair 的原控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 对实际 helper 与最终 selector 的入口注入一次故障。
        action: commit 或 rollback 公共入口。
        business_fails: 原控制流发生于业务阶段或之后的 ticker cleanup。

    Returns:
        无。

    Raises:
        AssertionError: 未开始的 helper 未接管、OS 清理重做或原实例丢失。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    schema_stream = handle._state.stream
    assert schema_stream is not None
    original = GeneratorExit("fixed terminal first control")
    entry_error = OSError("fixed helper not entered")
    later = asyncio.CancelledError("fixed terminal pair handoff control")
    original_finish = core._finish_batch_under_exception
    original_release = core._release_ticker_lock
    original_merge = infra_module._preserve_primary_error
    entries: list[str] = []
    releases: list[str] = []
    merges: list[bool] = []

    def pending_entry(
        batch: BatchToken, primary: BaseException | None, progress: infra_module._BatchCleanupProgress
    ) -> None:
        """首次在真实 helper 开始前失败，其后执行原 helper。

        Args:
            batch: 实际 token。
            primary: caller 显式已有异常。
            progress: 资源出生前登记的实际进度。

        Returns:
            原 helper 完成时返回无。

        Raises:
            OSError: 首次入口失败。
            BaseException: 原 helper 的真实异常。
        """

        entries.append(progress.phase)
        if len(entries) == 1:
            raise entry_error
        original_finish(batch, primary, progress)

    def business_error(batch: BatchToken) -> None:
        """已持有真实资源的业务阶段报告原控制流。

        Args:
            batch: 实际 token。

        Returns:
            无正常返回。

        Raises:
            GeneratorExit: 固定原控制流。
        """

        del batch
        raise original

    def ticker_error(ticker: str, *, stream: TextIO | None = None) -> None:
        """验证 schema 仍排斥 EX，真实释放 ticker 后报告 cleanup。

        Args:
            ticker: 实际 ticker。
            stream: 可选显式流。

        Returns:
            无正常返回。

        Raises:
            BaseException: 普通 cleanup 或首次控制流。
        """

        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        original_release(ticker, stream=stream)
        releases.append(ticker)
        raise OSError("fixed ordinary ticker report") if business_fails else original

    def interrupt_pair(primary: BaseException, cleanup: BaseException) -> BaseException:
        """只中断公共 terminal 实际交给 selector 的最终 pair。

        Args:
            primary: 实际已有异常。
            cleanup: 实际后继清理异常。

        Returns:
            非首次目标交接的真实选择结果。

        Raises:
            CancelledError: 一次调用入口中断。
        """

        if sys._getframe(1).f_code.co_name == f"{action}_batch" and not merges:
            merges.append(True)
            raise later
        return original_merge(primary, cleanup)

    monkeypatch.setattr(core, "_finish_batch_under_exception", pending_entry)
    monkeypatch.setattr(core, "_release_ticker_lock", ticker_error)
    monkeypatch.setattr(infra_module, "_preserve_primary_error", interrupt_pair)
    if business_fails:
        monkeypatch.setattr(core, f"_{action}_batch_under_fence", business_error)
    with pytest.raises(GeneratorExit) as caught:
        if action == "commit":
            core.commit_batch(token)
        else:
            core.rollback_batch(token)
    assert caught.value is original and entries == ["pending", "pending"] and merges == [True]
    assert releases == ["FENCE"] and schema_stream.closed
    assert not token.staging_root_dir.exists()
    assert not core._active_batches and not core._ticker_lock_streams
    assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("site", ["local", "schema"])
def test_closeout_pending_local_or_schema_entry_releases_real_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    """local 或 schema helper 尚未开始时中断，caller 接管后真实释放全部资源。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在目标 helper 的首次入口中断。
        site: local 或 schema helper。

    Returns:
        无。

    Raises:
        AssertionError: 接管未执行、真实资源遗留或控制流实例被替换。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    handle = core._active_batch_fence_handles[token.token_id]
    stream = handle._state.stream
    assert stream is not None
    original = GeneratorExit("fixed pending cleanup entry control")
    calls: list[bool] = []
    original_local = core._finish_batch_local_resources
    original_schema = core._release_batch_workspace_fence

    def local_entry(batch: BatchToken) -> BaseException | None:
        """首次 local 入口失败，其后由真实 helper 清理。

        Args:
            batch: 本次 token。

        Returns:
            真实 local 清理结果。

        Raises:
            GeneratorExit: 首次入口的固定控制流。
        """

        calls.append(True)
        if len(calls) == 1:
            assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
            raise original
        return original_local(batch)

    def schema_entry(token_id: str, primary: BaseException | None) -> None:
        """首次 schema 入口失败，其后执行真实释放。

        Args:
            token_id: 实际 token 标识。
            primary: caller 显式原异常。

        Returns:
            实际释放完成时返回无。

        Raises:
            GeneratorExit: 首次入口的固定控制流。
        """

        calls.append(True)
        if len(calls) == 1:
            assert not core._ticker_lock_streams and not core._active_batches
            assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
            raise original
        original_schema(token_id, primary)

    if site == "local":
        monkeypatch.setattr(core, "_finish_batch_local_resources", local_entry)
    else:
        monkeypatch.setattr(core, "_release_batch_workspace_fence", schema_entry)
    with pytest.raises(GeneratorExit) as caught:
        core.rollback_batch(token)
    assert caught.value is original and calls == [True, True] and stream.closed
    assert not core._active_batches and not core._ticker_lock_streams
    assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
    assert not token.staging_root_dir.exists()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("site", ["begin", "local"])
def test_closeout_complete_cleanup_sequence_survives_real_fold_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    """真实 staging 普通错误和后继 ticker 控制流均已捕获时，fold 入口中断保留后者。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 保留实际删除与释放，在报告和 fold 入口制造故障。
        site: begin 失败清理或正常 rollback 的 local 清理。

    Returns:
        无。

    Raises:
        AssertionError: 先发生控制流丢失或真实资源未清理。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE") if site == "local" else None
    original = GeneratorExit("fixed captured ticker control")
    later = asyncio.CancelledError("fixed later fold entry control")
    original_remove = infra_module.shutil.rmtree
    original_release = core._release_ticker_lock
    original_merge = infra_module._preserve_primary_error
    events: list[str] = []
    merges: list[bool] = []

    def journal_error(batch: BatchToken, phase: str) -> None:
        """资源已出生后报告 begin 普通业务错误。

        Args:
            batch: 本次 token。
            phase: 实际 journal 阶段。

        Returns:
            无正常返回。

        Raises:
            OSError: 固定普通业务错误。
        """

        del batch, phase
        raise OSError("fixed begin ordinary failure")

    def remove_error(path: Path, *, ignore_errors: bool = False) -> None:
        """实际删除 staging 后报告普通清理前缀。

        Args:
            path: 实际 staging 路径。
            ignore_errors: 原调用的删除策略。

        Returns:
            无正常返回。

        Raises:
            OSError: 删除完成后的普通报告错误。
        """

        original_remove(path, ignore_errors=ignore_errors)
        events.append("removed")
        raise OSError("fixed staging ordinary failure")

    def ticker_error(ticker: str, *, stream: TextIO | None = None) -> None:
        """证明 schema 仍持有并实际释放 ticker 后报告首控制流。

        Args:
            ticker: 实际 ticker。
            stream: 可选显式流。

        Returns:
            无正常返回。

        Raises:
            GeneratorExit: 固定首控制流。
        """

        assert _run_exclusive_probe(tmp_path) == "workspace_schema_fence_busy"
        original_release(ticker, stream=stream)
        events.append("ticker")
        raise original

    def interrupt_fold(primary: BaseException, cleanup: BaseException) -> BaseException:
        """完整序列已捕获后的第一次实际 fold 调用中断。

        Args:
            primary: 当前显式首选错误。
            cleanup: 当前已捕获错误。

        Returns:
            非首次目标准入的真实选择结果。

        Raises:
            CancelledError: 一次纯诊断中断。
        """

        name = "begin_batch" if site == "begin" else "_finish_batch_local_resources"
        if sys._getframe(1).f_code.co_name == name and not merges:
            assert events == ["removed", "ticker"]
            merges.append(True)
            raise later
        return original_merge(primary, cleanup)

    if site == "begin":
        monkeypatch.setattr(core, "_write_batch_journal", journal_error)
    monkeypatch.setattr(infra_module.shutil, "rmtree", remove_error)
    monkeypatch.setattr(core, "_release_ticker_lock", ticker_error)
    monkeypatch.setattr(infra_module, "_preserve_primary_error", interrupt_fold)
    with pytest.raises(GeneratorExit) as caught:
        if site == "begin":
            core.begin_batch("FENCE")
        else:
            assert token is not None
            core.rollback_batch(token)
    assert caught.value is original and merges == [True] and events == ["removed", "ticker"]
    assert not core._active_batches and not core._ticker_lock_streams
    assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
    assert fence_module._WORKSPACE_STATES[str(tmp_path.resolve())].stream is None
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"


@pytest.mark.parametrize("original_position", ["primary", "cleanup"])
def test_closeout_terminal_final_pair_entry_preserves_both_known_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, original_position: str
) -> None:
    """真实 terminal 清理后的最终 selector 入口中断，仍保留完整两输入中的首控制流。

    Args:
        tmp_path: 隔离工作区。
        monkeypatch: 在实际业务、ticker 报告和最终 selector 入口注入故障。
        original_position: 首控制流位于业务输入或 cleanup 输入。

    Returns:
        无。

    Raises:
        AssertionError: known pair 丢失首实例或真实资源未收敛。
    """

    core = FsStorageCore(tmp_path)
    token = core.begin_batch("FENCE")
    original = GeneratorExit("fixed terminal known pair original")
    primary_error = original if original_position == "primary" else OSError("fixed ordinary primary")
    cleanup_error = OSError("fixed ordinary cleanup") if original_position == "primary" else original
    later = asyncio.CancelledError("fixed final selector entry control")
    original_release = core._release_ticker_lock
    original_merge = infra_module._preserve_primary_error
    hits: list[bool] = []

    def business_error(batch: BatchToken) -> None:
        """持有实际 token 时报告业务输入。

        Args:
            batch: 实际 token。

        Returns:
            无正常返回。

        Raises:
            BaseException: 显式业务输入。
        """

        del batch
        raise primary_error

    def ticker_error(ticker: str, *, stream: TextIO | None = None) -> None:
        """完成真实 ticker 释放后报告 cleanup 输入。

        Args:
            ticker: 实际 ticker。
            stream: 可选显式流。

        Returns:
            无正常返回。

        Raises:
            BaseException: 显式 cleanup 输入。
        """

        original_release(ticker, stream=stream)
        raise cleanup_error

    def interrupt_final_pair(primary: BaseException, cleanup: BaseException) -> BaseException:
        """只在真实 terminal 最终 pair helper 的入口中断一次。

        Args:
            primary: 调用方实际持有的业务输入。
            cleanup: 调用方实际持有的 cleanup 输入。

        Returns:
            后继调用的真实选择结果。

        Raises:
            CancelledError: 首次最终 pair 交接中断。
        """

        if sys._getframe(1).f_code.co_name == "_finish_batch_under_exception" and not hits:
            assert primary is primary_error and cleanup is cleanup_error
            hits.append(True)
            raise later
        return original_merge(primary, cleanup)

    monkeypatch.setattr(core, "_rollback_batch_under_fence", business_error)
    monkeypatch.setattr(core, "_release_ticker_lock", ticker_error)
    monkeypatch.setattr(infra_module, "_preserve_primary_error", interrupt_final_pair)
    with pytest.raises(GeneratorExit) as caught:
        core.rollback_batch(token)
    assert caught.value is original and hits == [True]
    assert not core._active_batches and not core._ticker_lock_streams
    assert not core._active_batch_fence_handles and not core._active_batch_cleanup_progress
    assert not token.staging_root_dir.exists()
    assert _run_exclusive_probe(tmp_path) == "ACQUIRED"
