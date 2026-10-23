"""writer lease 单元测试（S14-CTRL-09 单 writer 拓扑）。"""

from __future__ import annotations

import asyncio
import errno
import os
import select
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from typing import TextIO
from uuid import UUID

import pytest

import dayu.file_lock as lease_file_locks
import dayu.fins.storage.writer_lease as lease_module
from dayu.fins.domain.file_history import NativeHistoryPolicy, NativeReadLimits
from dayu.fins.storage._fs_storage_core import FsStorageCore
from dayu.fins.storage.s3_file_store import S3FileStore
from dayu.fins.storage.writer_lease import WriterLease
from dayu.fins.storage.writer_lease import WriterLeaseError, acquire_writer_lease


def test_acquire_and_release(tmp_path: Path) -> None:
    """获取后可释放，释放后可重获。"""

    lease = acquire_writer_lease(tmp_path)
    assert lease.pid > 0
    assert lease.info_path.parent == tmp_path / ".dayu"
    lease.release()
    lease.release()  # 幂等
    lease2 = acquire_writer_lease(tmp_path)
    lease2.release()


def test_second_holder_rejected(tmp_path: Path) -> None:
    """第二持有者 fail-fast，拒绝第二 writer。"""

    first = acquire_writer_lease(tmp_path)
    try:
        with pytest.raises(WriterLeaseError):
            acquire_writer_lease(tmp_path)
    finally:
        first.release()


def test_release_allows_reacquire(tmp_path: Path) -> None:
    """release 后可重新获取。"""

    first = acquire_writer_lease(tmp_path)
    first.release()
    second = acquire_writer_lease(tmp_path)
    second.release()


def test_lock_file_created(tmp_path: Path) -> None:
    """锁文件与诊断 json 生成。"""

    acquire_writer_lease(tmp_path).release()
    assert (tmp_path / ".dayu" / "fins_writer.lock").exists()
    assert (tmp_path / ".dayu" / "fins_writer.json").exists()


def test_diagnostic_json_content(tmp_path: Path) -> None:
    """诊断 json 记录 pid/hostname。"""

    import json

    acquire_writer_lease(tmp_path).release()
    info = json.loads((tmp_path / ".dayu" / "fins_writer.json").read_text(encoding="utf-8"))
    assert isinstance(info["pid"], int)
    assert isinstance(info["hostname"], str)


def _release_in_thread(
    lease: WriterLease,
    started: threading.Event,
    finished: threading.Event,
    errors: list[BaseException],
) -> None:
    """在线程释放。参数：lease、事件与错误列表。返回：无。异常：收集到列表。"""

    started.set()
    try:
        lease.release()
    except BaseException as exc:
        errors.append(exc)
    finally:
        finished.set()


def _hold_inherited_mutexes(
    lease: WriterLease,
    held: threading.Event,
    finish: threading.Event,
) -> None:
    """持锁供真实 fork。参数：lease 和同步事件。返回：无。异常：无。"""

    owner = lease._creator_owner()
    with owner.state_lock, owner.release_lock, lease_module._registry_lock, lease_module._acquisition_lock:
        held.set()
        assert finish.wait(10)


def test_native_actual_acquisition_and_outer_frames(tmp_path: Path) -> None:
    """真实 frame 嵌套共享且退出后换身份。参数：临时目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    lease._require_native_acquisition(tmp_path / ".." / tmp_path.name)
    with pytest.raises(WriterLeaseError):
        lease._require_native_acquisition(tmp_path / "other")
    with pytest.raises(WriterLeaseError):
        lease._current_native_outer_frame()
    with lease.native_operation():
        first = lease._current_native_outer_frame()
        assert not first.exited
        assert first.creator_pid == os.getpid()
        with lease.native_operation():
            assert lease._current_native_outer_frame() is first
        assert not first.exited
    assert first.exited
    with lease.native_operation():
        second = lease._current_native_outer_frame()
        assert second is not first
        assert second.acquisition is first.acquisition
    assert second.exited
    lease.release()
    with pytest.raises(WriterLeaseError):
        lease._require_native_acquisition(tmp_path)
    with pytest.raises(WriterLeaseError), lease.native_operation():
        pytest.fail("已释放 lease 不得准入")


def test_native_forged_dataclass_and_public_pid_are_not_authority(tmp_path: Path) -> None:
    """公开字段不能登记获取。参数：临时目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    fake = WriterLease(lease.lock_stream, lease.info_path, lease.pid, lease.hostname)
    with pytest.raises(WriterLeaseError):
        fake._require_native_acquisition(tmp_path)
    with pytest.raises(WriterLeaseError):
        fake.release()
    with pytest.raises(WriterLeaseError), fake.native_operation():
        pytest.fail("合成 lease 不得准入")
    lease.pid = -1
    lease.hostname = "changed"
    lease._require_native_acquisition(tmp_path)
    lease.release()


def test_native_same_thread_release_preserves_guard(tmp_path: Path) -> None:
    """guard 内 release 拒绝且不冻结正常嵌套。参数：临时目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    with lease.native_operation():
        with pytest.raises(WriterLeaseError):
            lease.release()
        assert not lease._creator_owner().release_started
        with lease.native_operation():
            assert not lease.lock_stream.closed
    lease.release()


def test_native_waiting_release_allows_existing_nested_only(tmp_path: Path) -> None:
    """其它线程关停等待真实 guard 退出。参数：临时目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    started, finished = threading.Event(), threading.Event()
    errors: list[BaseException] = []
    with lease.native_operation():
        worker = threading.Thread(target=_release_in_thread, args=(lease, started, finished, errors))
        worker.start()
        assert started.wait(5)
        # state mutex 取得后 release_started 已由实际释放线程登记。
        waiting = False
        for _ in range(10000):
            with lease._creator_owner().state_lock:
                waiting = lease._creator_owner().release_started
            if waiting:
                break
            finished.wait(0.001)
        assert waiting
        assert not finished.is_set()
        with pytest.raises(WriterLeaseError):
            lease._require_native_acquisition(tmp_path)
        with lease.native_operation():
            assert not lease.lock_stream.closed
    worker.join(5)
    assert finished.is_set()
    assert not errors
    assert lease.lock_stream.closed


@pytest.mark.parametrize("control_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_native_body_control_identity_and_frame_exit(tmp_path: Path, control_type: type[BaseException]) -> None:
    """控制错误保持原对象且真实退出。参数：目录及错误类型。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    control = control_type()
    frame = None
    with pytest.raises(control_type) as caught:
        with lease.native_operation():
            frame = lease._current_native_outer_frame()
            raise control
    assert caught.value is control
    assert frame is not None and frame.exited
    lease.release()


def test_native_unlock_failure_retains_owner_and_blocks_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """unlock 未知即使 close 成功也保留阻断。参数：目录及替换器。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    original = lease_file_locks.release_text_file_lock
    monkeypatch.setattr(lease_file_locks, "release_text_file_lock", _fail_unlock)
    with pytest.raises(WriterLeaseError):
        lease.release()
    assert lease.lock_stream.closed
    assert lease_module._owners[tmp_path.resolve()].lease is lease
    assert lease._creator_owner().release_indeterminate
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    with pytest.raises(WriterLeaseError), lease.native_operation():
        pytest.fail("未知释放不得准入")
    monkeypatch.setattr(lease_file_locks, "release_text_file_lock", original)
    with pytest.raises(WriterLeaseError):
        lease.release()


def _fail_unlock(stream: TextIO, *, lock_name: str, region_bytes: int = 1) -> None:
    """注入解锁错误。参数：锁参数。返回：无。异常：固定 OSError。"""

    raise OSError(errno.EIO, "injected unlock")


def _fail_acquire(stream: TextIO, *, blocking: bool, lock_name: str, region_bytes: int = 1) -> None:
    """注入加锁错误。参数：锁参数。返回：无。异常：固定 OSError。"""

    raise OSError(errno.EIO, "injected acquire")


def test_native_failed_acquire_confirmed_cleanup_allows_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """获取错误确认清理后可重新获取。参数：目录及替换器。返回：无。异常：无。"""

    original = lease_file_locks.acquire_text_file_lock
    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", _fail_acquire)
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    assert tmp_path.resolve() not in lease_module._owners
    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", original)
    acquire_writer_lease(tmp_path).release()


def test_native_failed_acquire_cleanup_unknown_is_strong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """获取和清理双错保留 pending owner。参数：目录及替换器。返回：无。异常：无。"""

    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", _fail_acquire)
    monkeypatch.setattr(lease_file_locks, "release_text_file_lock", _fail_unlock)
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    owner = lease_module._owners[tmp_path.resolve()]
    assert owner.release_indeterminate
    assert owner.stream is not None and owner.stream.closed
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    assert lease_module._owners[tmp_path.resolve()] is owner


def test_native_fork_rejects_before_inherited_mutex_and_keeps_parent_lock(tmp_path: Path) -> None:
    """真实 fork 中继承 mutex 被其它线程持有也不死锁。参数：目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    held, finish = threading.Event(), threading.Event()
    worker = threading.Thread(target=_hold_inherited_mutexes, args=(lease, held, finish))
    worker.start()
    assert held.wait(5)
    reader, writer = os.pipe()
    child = os.fork()
    if child == 0:
        os.close(reader)
        result = b""
        lease.pid = os.getpid()
        try:
            for action in (lease.release, lambda: lease._require_native_acquisition(tmp_path)):
                try:
                    action()
                except WriterLeaseError:
                    result += b"R"
            try:
                with lease.native_operation():
                    result += b"BAD"
            except WriterLeaseError:
                result += b"R"
            try:
                acquire_writer_lease(tmp_path)
            except WriterLeaseError:
                result += b"R"
            os.write(writer, result)
        finally:
            os._exit(0)
    os.close(writer)
    try:
        ready, _, _ = select.select([reader], [], [], 5)
        assert ready, "child 必须在继承锁持有时直接拒绝"
        assert os.read(reader, 100) == b"RRRR"
    finally:
        finish.set()
        worker.join(5)
        os.close(reader)
        os.waitpid(child, 0)
    with lease.native_operation():
        assert not lease.lock_stream.closed
    lease.release()


def test_native_real_process_exit_allows_new_os_acquisition(tmp_path: Path) -> None:
    """真实持锁进程退出后才能重新获取。参数：目录。返回：无。异常：无。"""

    code = (
        "import sys,time;from pathlib import Path;"
        "from dayu.fins.storage.writer_lease import acquire_writer_lease;"
        "lease=acquire_writer_lease(Path(sys.argv[1]));"
        "print('LOCKED',flush=True);time.sleep(30)"
    )
    child = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "LOCKED"
        with pytest.raises(WriterLeaseError):
            acquire_writer_lease(tmp_path)
    finally:
        child.terminate()
        child.wait(timeout=5)
        if child.stdout is not None:
            child.stdout.close()
    lease = acquire_writer_lease(tmp_path)
    lease._require_native_acquisition(tmp_path)
    lease.release()


class _CloseFault:
    """可精确计数的关闭故障注入器。"""

    def __init__(self, error: BaseException) -> None:
        """保存控制对象。参数：原异常。返回：无。异常：无。"""

        self.error = error
        self.calls = 0

    def __call__(self) -> None:
        """执行失败关闭。参数：无。返回：无。异常：原对象。"""

        self.calls += 1
        raise self.error


@pytest.mark.parametrize("control_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_native_close_control_preserved_and_retry_skips_unlock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    control_type: type[BaseException],
) -> None:
    """close 控制错误强持且重试不重复 unlock。参数：目录与故障。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    original_close = lease.lock_stream.close
    fault = _CloseFault(control_type())
    monkeypatch.setattr(lease.lock_stream, "close", fault)
    with pytest.raises(control_type) as caught:
        lease.release()
    assert caught.value is fault.error
    owner = lease._creator_owner()
    assert owner.unlock_complete and not owner.stream_close_complete
    assert owner.release_indeterminate
    assert not lease.lock_stream.closed
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    # unlock 已正常返回；将其替换为必错，证明第二次仅执行未完成 close。
    monkeypatch.setattr(lease_file_locks, "release_text_file_lock", _fail_unlock)
    monkeypatch.setattr(lease.lock_stream, "close", original_close)
    lease.release()
    assert fault.calls == 1
    assert lease.lock_stream.closed
    assert tmp_path.resolve() not in lease_module._owners


def test_native_close_failure_after_physical_close_never_recloses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """close 抛错后已 closed 不能重关伪确认。参数：目录与替换器。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    original_close = lease.lock_stream.close

    def close_then_fail() -> None:
        """真实关闭后抛错。参数：无。返回：无。异常：注入 OSError。"""

        original_close()
        raise OSError(errno.EIO, "close returned unknown")

    monkeypatch.setattr(lease.lock_stream, "close", close_then_fail)
    with pytest.raises(WriterLeaseError):
        lease.release()
    assert lease.lock_stream.closed
    monkeypatch.setattr(lease.lock_stream, "close", original_close)
    with pytest.raises(WriterLeaseError):
        lease.release()
    assert not lease._creator_owner().stream_close_complete
    assert lease_module._owners[tmp_path.resolve()].lease is lease


@pytest.mark.parametrize("control_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_native_acquire_control_identity_and_confirmed_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    control_type: type[BaseException],
) -> None:
    """获取控制错误原样传播且清理实际 fd。参数：目录与故障。返回：无。异常：无。"""

    original = lease_file_locks.acquire_text_file_lock
    control = control_type()

    def lock_then_fail(stream: TextIO, *, blocking: bool, lock_name: str, region_bytes: int = 1) -> None:
        """真实获取后抛控制。参数：锁参数。返回：无。异常：原控制对象。"""

        original(stream, blocking=blocking, lock_name=lock_name, region_bytes=region_bytes)
        raise control

    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", lock_then_fail)
    with pytest.raises(control_type) as caught:
        acquire_writer_lease(tmp_path)
    assert caught.value is control
    assert tmp_path.resolve() not in lease_module._owners
    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", original)
    acquire_writer_lease(tmp_path).release()


def test_native_acquire_control_dominates_cleanup_ordinary_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """获取控制优先于清理普通错误且 pending 强持。参数：目录与替换器。返回：无。异常：无。"""

    control = KeyboardInterrupt()

    def fail_control(stream: TextIO, *, blocking: bool, lock_name: str, region_bytes: int = 1) -> None:
        """抛原控制。参数：锁参数。返回：无。异常：原控制对象。"""

        raise control

    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", fail_control)
    monkeypatch.setattr(lease_file_locks, "release_text_file_lock", _fail_unlock)
    with pytest.raises(KeyboardInterrupt) as caught:
        acquire_writer_lease(tmp_path)
    assert caught.value is control
    assert lease_module._owners[tmp_path.resolve()].release_indeterminate


def test_native_registry_pending_rejects_second_acquire_before_first_returns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """获取尚在出生窗也立即拒绝第二 owner。参数：目录与替换器。返回：无。异常：无。"""

    original = lease_file_locks.acquire_text_file_lock

    def lock_with_competitor(stream: TextIO, *, blocking: bool, lock_name: str, region_bytes: int = 1) -> None:
        """在真实获取前测试登记。参数：锁参数。返回：无。异常：底层错误。"""

        with pytest.raises(WriterLeaseError):
            acquire_writer_lease(tmp_path)
        original(stream, blocking=blocking, lock_name=lock_name, region_bytes=region_bytes)

    monkeypatch.setattr(lease_file_locks, "acquire_text_file_lock", lock_with_competitor)
    acquire_writer_lease(tmp_path).release()


def test_native_binding_keeps_one_actual_core_and_exact_resources(tmp_path: Path) -> None:
    """绑定只允许同 core 与原资源身份。参数：目录。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    policy = NativeHistoryPolicy(
        UUID("11111111-1111-4111-8111-111111111111"),
        UUID("22222222-2222-4222-8222-222222222222"),
        UUID("33333333-3333-4333-8333-333333333333"),
        "https://native-s3.example.test",
        "us-east-1",
        "native-history-test",
        3600,
        1.0,
        2.0,
        1,
        2,
        1024,
        NativeReadLimits(1024, 4096, 4, 3),
    )
    # 显式测试值构造 client，本测试不调任何 RPC。
    first_store = S3FileStore(
        endpoint_url=policy.endpoint_url,
        region=policy.region,
        bucket=policy.bucket,
        access_key="s4b-test-key",
        secret_key="s4b-test-secret",
    )
    second_store = S3FileStore(
        endpoint_url=policy.endpoint_url,
        region=policy.region,
        bucket=policy.bucket,
        access_key="s4b-test-key",
        secret_key="s4b-test-secret",
    )
    core = FsStorageCore(tmp_path, create_directories=False)
    second_core = FsStorageCore(tmp_path, create_directories=False)
    try:
        lease._bind_native_core(tmp_path, core=core, policy=policy, store=first_store, client=first_store._client)
        lease._bind_native_core(tmp_path, core=core, policy=policy, store=first_store, client=first_store._client)
        with pytest.raises(WriterLeaseError):
            lease._bind_native_core(
                tmp_path, core=second_core, policy=policy, store=first_store, client=first_store._client
            )
        with pytest.raises(WriterLeaseError):
            lease._bind_native_core(
                tmp_path, core=core, policy=replace(policy), store=first_store, client=first_store._client
            )
        with pytest.raises(WriterLeaseError):
            lease._bind_native_core(tmp_path, core=core, policy=policy, store=second_store, client=first_store._client)
        with pytest.raises(WriterLeaseError):
            lease._bind_native_core(tmp_path, core=core, policy=policy, store=first_store, client=second_store._client)
        binding = lease._creator_owner().core_binding
        assert binding is not None
        assert binding.core is core
    finally:
        first_store.close()
        second_store.close()
        lease.release()


def test_native_close_normal_return_without_closed_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """close 正常返回但未 closed 不能撤 owner。参数：目录与替换器。返回：无。异常：无。"""

    lease = acquire_writer_lease(tmp_path)
    original = lease.lock_stream.close
    monkeypatch.setattr(lease.lock_stream, "close", _no_close)
    with pytest.raises(WriterLeaseError):
        lease.release()
    assert not lease.lock_stream.closed
    assert lease._creator_owner().release_indeterminate
    monkeypatch.setattr(lease.lock_stream, "close", original)
    lease.release()


def _no_close() -> None:
    """注入未实际关闭。参数：无。返回：无。异常：无。"""

    return None


def test_native_open_failure_cleans_prebirth_registration(tmp_path: Path) -> None:
    """open 前失败没有遗留资源时可撤登记。参数：目录。返回：无。异常：无。"""

    (tmp_path / ".dayu").write_text("not directory", encoding="utf-8")
    with pytest.raises(WriterLeaseError):
        acquire_writer_lease(tmp_path)
    assert tmp_path.resolve() not in lease_module._owners
    (tmp_path / ".dayu").unlink()
    acquire_writer_lease(tmp_path).release()


def test_native_release_rejects_public_stream_substitution(tmp_path: Path) -> None:
    """替换公开 stream 不能改变真实 owner。参数：目录。返回：无。异常：无。"""

    first = acquire_writer_lease(tmp_path)
    second = acquire_writer_lease(tmp_path / "second")
    original = first.lock_stream
    try:
        first.lock_stream = second.lock_stream
        with pytest.raises(WriterLeaseError):
            first.release()
        assert not second.lock_stream.closed
        with pytest.raises(WriterLeaseError):
            first._require_native_acquisition(tmp_path)
    finally:
        first.lock_stream = original
        first.release()
        second.release()


@pytest.mark.parametrize("stage", ["mkdir", "open", "diagnostic", "constructor"])
@pytest.mark.parametrize("control_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_native_acquire_birth_windows_keep_control_and_confirm_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    control_type: type[BaseException],
) -> None:
    """每个获取出生窗控制错误归原 owner 清理。参数：目录及出生窗。返回：无。异常：无。"""

    control = control_type()
    original_mkdir = Path.mkdir
    original_open = Path.open
    original_write = Path.write_text
    original_lease = lease_module.WriterLease

    def fail_mkdir(path: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        """目录出生时中断。参数：路径及目录选项。返回：无。异常：原控制对象。"""

        raise control

    def fail_open(
        path: Path,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> TextIO:
        """流尚未交付时中断。参数：路径及打开选项。返回：无。异常：原控制对象。"""

        raise control

    def fail_write(
        path: Path,
        data: str,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> int:
        """实际诊断写完成后中断。参数：路径及文本选项。返回：无。异常：原控制对象。"""

        original_write(path, data, encoding=encoding, errors=errors, newline=newline)
        raise control

    def fail_constructor(lock_stream: TextIO, info_path: Path, pid: int, hostname: str) -> WriterLease:
        """lease 构造前中断。参数：实际 lease 资源。返回：无。异常：原控制对象。"""

        raise control

    if stage == "mkdir":
        monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    elif stage == "open":
        monkeypatch.setattr(Path, "open", fail_open)
    elif stage == "diagnostic":
        monkeypatch.setattr(Path, "write_text", fail_write)
    else:
        monkeypatch.setattr(lease_module, "WriterLease", fail_constructor)
    try:
        with pytest.raises(control_type) as caught:
            acquire_writer_lease(tmp_path)
        assert caught.value is control
        assert tmp_path.resolve() not in lease_module._owners
    finally:
        monkeypatch.setattr(Path, "mkdir", original_mkdir)
        monkeypatch.setattr(Path, "open", original_open)
        monkeypatch.setattr(Path, "write_text", original_write)
        monkeypatch.setattr(lease_module, "WriterLease", original_lease)
    acquire_writer_lease(tmp_path).release()
