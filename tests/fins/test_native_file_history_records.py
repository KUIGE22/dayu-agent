"""原生文件历史policy/record持久owner的create-once与安全边界测试。"""

from __future__ import annotations

import asyncio
import io
import inspect
import os
import stat
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, IO
from uuid import UUID, uuid4

import pytest

if TYPE_CHECKING:
    from _typeshed import ReadableBuffer, TraceFunction


from dayu.fins.domain.file_history import (
    NativeFileVersionRecordV1,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryPolicy,
    NativeFileVersionReference,
    NativeReadLimits,
    native_policy_sha256,
    native_record_sha256,
)
from dayu.fins.storage import native_history_records
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from tests.conftest import requires_symlink

_NOW = datetime(2026, 10, 21, 4, 0, tzinfo=timezone.utc)
_BODY_HASH = "a" * 64


def make_policy(*, repository_id: UUID | None = None, policy_id: UUID | None = None) -> NativeHistoryPolicy:
    """建立测试使用的完整部署策略。

    Args:
        repository_id: 可选仓储 UUID。
        policy_id: 可选策略 UUID。

    Returns:
        一个具备有限读取与metadata上限的策略。

    Raises:
        NativeHistoryError: 策略字段不符合领域约束时抛出。
    """

    return NativeHistoryPolicy(
        repository_id=repository_id or uuid4(),
        store_id=uuid4(),
        policy_id=policy_id or uuid4(),
        endpoint_url="https://s3.example.invalid",
        region="us-east-1",
        bucket="history-test-bucket",
        retention_seconds=86_400,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=8,
        max_metadata_files=64,
        max_metadata_bytes=1_000_000,
        read_limits=NativeReadLimits(
            max_object_bytes=100_000,
            max_native_read_reservation_bytes=1_000_000,
            max_backend_attempts=32,
            max_read_chunk_bytes=4096,
        ),
    )


def make_record(
    policy: NativeHistoryPolicy,
    *,
    file_version_id: UUID | None = None,
    raw_sha256: str = _BODY_HASH,
) -> NativeFileVersionRecordV1:
    """建立与policy和固定S3 key规则绑定的record。

    Args:
        policy: 记录所属策略。
        file_version_id: 可选记录身份，用于冲突测试。
        raw_sha256: 原始内容摘要。

    Returns:
        符合native record领域校验的记录。

    Raises:
        NativeHistoryError: 记录字段不符合领域约束时抛出。
    """

    version_id = file_version_id or uuid4()
    operation_id = uuid4().hex
    return NativeFileVersionRecordV1(
        repository_id=policy.repository_id,
        store_id=policy.store_id,
        policy_id=policy.policy_id,
        policy_sha256=native_policy_sha256(policy),
        file_version_id=version_id,
        operation_id=operation_id,
        final_key="ABC/filings/doc_1/report.pdf",
        staging_key=f".dayu-staging/native/{operation_id}/{version_id}/{raw_sha256}",
        staging_version_id="staging-version-1",
        final_version_id="final-version-1",
        raw_sha256=raw_sha256,
        byte_length=3,
        content_type="application/pdf",
        recorded_at=_NOW,
        retain_until=_NOW.replace(year=2027),
    )


def make_store(tmp_path: Path, policy: NativeHistoryPolicy, *, create: bool = True) -> NativeHistoryRecordStore:
    """构造测试专属workspace中的record owner。

    Args:
        tmp_path: pytest隔离临时目录。
        policy: owner策略。
        create: 是否创建固定history目录。

    Returns:
        已绑定固定workspace与repository的owner。

    Raises:
        NativeHistoryError: 目录身份或权限验证失败时抛出。
        OSError: 目录访问失败时抛出。
    """

    return NativeHistoryRecordStore(tmp_path, policy, create_directories=create)


def test_policy_and_record_are_create_once_and_readable(tmp_path: Path) -> None:
    """写入后按固定身份读回，重复相同字节幂等且引用可复核。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    shared_dayu = tmp_path / ".dayu"
    shared_dayu.mkdir(mode=0o755)
    shared_dayu.chmod(0o755)
    (shared_dayu / "fins_writer.lock").touch(mode=0o600)
    policy = make_policy()
    store = make_store(tmp_path, policy)
    policy_hash = store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)

    assert policy_hash == native_policy_sha256(policy)
    assert store.publish_policy_once(policy) == policy_hash
    assert store.publish_record_once(record) == reference
    assert store.read_policy(policy.policy_id) == policy
    assert store.read_record(reference) == record
    assert stat.S_IMODE(shared_dayu.stat().st_mode) == 0o755


def test_first_policy_and_record_bindings_cannot_be_replaced(tmp_path: Path) -> None:
    """同一policy/version身份若对应不同canonical bytes必须稳定冲突。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    changed_policy = replace(policy, read_timeout_seconds=3.0)
    with pytest.raises(NativeHistoryError) as policy_error:
        store.publish_policy_once(changed_policy)
    assert policy_error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert store.read_policy(policy.policy_id) == policy

    record = make_record(policy)
    store.publish_record_once(record)
    changed_record = make_record(
        policy,
        file_version_id=record.file_version_id,
        raw_sha256="b" * 64,
    )
    with pytest.raises(NativeHistoryConflict) as record_error:
        store.publish_record_once(changed_record)
    assert record_error.value.code is NativeHistoryErrorCode.CONFLICT
    assert store.read_record(store.publish_record_once(record)) == record


def test_forged_same_identity_policy_cannot_win_first_publication(tmp_path: Path) -> None:
    """owner空目录中，同UUID但不同完整策略必须先拒绝，不能首发落盘。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    forged = replace(policy, max_metadata_bytes=policy.max_metadata_bytes + 1)

    with pytest.raises(NativeHistoryError) as error:
        store.publish_policy_once(forged)

    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    policy_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    assert list(policy_dir.iterdir()) == []
    assert store.publish_policy_once(policy) == native_policy_sha256(policy)


def test_wrong_owner_binding_is_rejected_before_publication(tmp_path: Path) -> None:
    """记录的store/policy/hash绑定不符时不得创建record文件。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    invalid = replace(record, store_id=uuid4())

    with pytest.raises(NativeHistoryError) as error:
        store.publish_record_once(invalid)

    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    records_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "records"
    assert list(records_dir.iterdir()) == []


def test_record_cannot_publish_before_its_policy_is_durable(tmp_path: Path) -> None:
    """不存在canonical policy时不产生无法解析的记录引用。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    with pytest.raises(NativeHistoryError) as error:
        store.publish_record_once(make_record(policy))

    assert error.value.code is NativeHistoryErrorCode.NOT_FOUND
    records_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "records"
    assert list(records_dir.iterdir()) == []


def test_record_publish_requires_full_durable_policy_to_match_owner(tmp_path: Path) -> None:
    """两个相同UUID但不同完整caps的owner不得混用policy或发行record。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy_one = make_policy()
    policy_two = replace(
        policy_one,
        max_metadata_bytes=policy_one.max_metadata_bytes + 1,
    )
    first_owner = make_store(tmp_path, policy_one)
    second_owner = make_store(tmp_path, policy_two)
    first_owner.publish_policy_once(policy_one)
    candidate = make_record(policy_two)

    with pytest.raises(NativeHistoryError) as error:
        second_owner.publish_record_once(candidate)

    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert first_owner.read_policy(policy_one.policy_id) == policy_one
    records_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy_one.repository_id) / "records"
    assert list(records_dir.iterdir()) == []


def test_read_only_owner_never_creates_and_rejects_publish(tmp_path: Path) -> None:
    """no-create owner不mkdir，缺失读取报NOT_FOUND且发布报MIGRATION_REQUIRED。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy, create=False)
    assert list(tmp_path.iterdir()) == []

    with pytest.raises(NativeHistoryError) as missing_error:
        store.read_policy(policy.policy_id)
    assert missing_error.value.code is NativeHistoryErrorCode.NOT_FOUND
    with pytest.raises(NativeHistoryError) as publish_error:
        store.publish_policy_once(policy)
    assert publish_error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert list(tmp_path.iterdir()) == []


def test_historical_policy_rotation_keeps_endpoint_binding(tmp_path: Path) -> None:
    """允许读取同store endpoint下旧policy，但拒绝改变部署binding。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    current = make_policy()
    store = make_store(tmp_path, current)
    store.publish_policy_once(current)
    previous = replace(current, policy_id=uuid4(), read_timeout_seconds=4.0)
    old_store = NativeHistoryRecordStore(tmp_path, previous, create_directories=True)
    old_store.publish_policy_once(previous)

    assert store.read_policy(previous.policy_id) == previous
    invalid = replace(previous, bucket="different-bucket")
    other = NativeHistoryRecordStore(tmp_path, invalid, create_directories=True)
    with pytest.raises(NativeHistoryError) as error:
        other.read_policy(current.policy_id)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


@requires_symlink
def test_symlink_and_non_regular_record_are_rejected(tmp_path: Path) -> None:
    """最终文件symlink或目录不能作为record字节来源。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    record_path = (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "records"
        / f"{record.file_version_id}.json"
    )
    record_path.unlink()
    replacement = tmp_path / "replacement.json"
    replacement.write_bytes(b"not a record")
    record_path.symlink_to(replacement)

    with pytest.raises(NativeHistoryError) as symlink_error:
        store.read_record(reference)
    assert symlink_error.value.code is NativeHistoryErrorCode.INVALID_RECORD

    record_path.unlink()
    record_path.mkdir(mode=0o700)
    with pytest.raises(NativeHistoryError) as error:
        store.read_record(reference)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


@requires_symlink
def test_shared_dayu_symlink_is_rejected(tmp_path: Path) -> None:
    """共享.dayu目录若被替换为symlink，owner构造必须拒绝跟随。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    (tmp_path / ".dayu").symlink_to(target, target_is_directory=True)
    policy = make_policy()

    with pytest.raises(NativeHistoryError) as error:
        make_store(tmp_path, policy)

    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


def test_record_owner_uid_is_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """当前用户以外owner创建的历史文件不能被信任读取。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    original_fstat = native_history_records.os.fstat

    def wrong_file_owner(descriptor: int) -> os.stat_result:
        """模拟文件stat的UID为其他用户，验证读取拒绝该对象。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            返回模拟非当前UID的文件stat结果。

        Raises:
            无。
        """
        actual = original_fstat(descriptor)
        return os.stat_result(
            (
                actual.st_mode,
                actual.st_ino,
                actual.st_dev,
                actual.st_nlink,
                os.getuid() + 1,
                actual.st_gid,
                actual.st_size,
                actual.st_atime,
                actual.st_mtime,
                actual.st_ctime,
            )
        )

    monkeypatch.setattr(native_history_records.os, "fstat", wrong_file_owner)

    with pytest.raises(NativeHistoryError) as error:
        store.read_record(reference)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


def test_shared_dayu_directory_uid_is_checked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """共享.dayu虽不要求0700，仍必须由当前UID拥有。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    shared_dayu = tmp_path / ".dayu"
    shared_dayu.mkdir(mode=0o755)
    shared_dayu.chmod(0o755)
    policy = make_policy()
    original_lstat = native_history_records.Path.lstat

    def wrong_dayu_owner(path: Path) -> os.stat_result:
        """仅替换共享.dayu目录stat的UID，用于验证父目录身份检查。

        Args:
            path: 本次故障注入或身份检查对应的固定路径。

        Returns:
            返回共享.dayu目录的模拟stat结果。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        actual = original_lstat(path)
        if path == shared_dayu:
            return os.stat_result(
                (
                    actual.st_mode,
                    actual.st_ino,
                    actual.st_dev,
                    actual.st_nlink,
                    os.getuid() + 1,
                    actual.st_gid,
                    actual.st_size,
                    actual.st_atime,
                    actual.st_mtime,
                    actual.st_ctime,
                )
            )
        return actual

    monkeypatch.setattr(native_history_records.Path, "lstat", wrong_dayu_owner)
    with pytest.raises(NativeHistoryError) as error:
        make_store(tmp_path, policy)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


def test_read_consumes_eof_and_closes_descriptor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """成功读取必须观察EOF并成功关闭底层文件描述符。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    original_read = native_history_records.os.read
    original_close = native_history_records.os.close
    eof_seen = False
    read_fd: int | None = None
    closed: list[int] = []

    def observe_read(descriptor: int, size: int) -> bytes:
        """记录读取描述符与EOF事件后转调真实os.read。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。
            size: 本次底层读取请求的字节数。

        Returns:
            返回真实文件描述符的读取字节。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        nonlocal eof_seen, read_fd
        read_fd = descriptor
        chunk = original_read(descriptor, size)
        eof_seen = eof_seen or not chunk
        return chunk

    def observe_close(descriptor: int) -> None:
        """先真实关闭描述符，再记录成功关闭的fd。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            无。

        Raises:
            无。
        """
        original_close(descriptor)
        closed.append(descriptor)

    monkeypatch.setattr(native_history_records.os, "read", observe_read)
    monkeypatch.setattr(native_history_records.os, "close", observe_close)

    assert store.read_record(reference) == record
    assert eof_seen
    assert read_fd is not None and read_fd in closed


def test_read_close_failure_is_not_reported_as_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """文件成功读完但close失败时不能返回记录。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    original_close = native_history_records.os.close
    descriptor_to_fail: int | None = None

    def fail_history_close(descriptor: int) -> None:
        """首次关闭时真实释放fd并注入close错误，后续关闭照常执行。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        nonlocal descriptor_to_fail
        if descriptor_to_fail is None:
            descriptor_to_fail = descriptor
            original_close(descriptor)
            raise OSError("injected close failure")
        original_close(descriptor)

    monkeypatch.setattr(native_history_records.os, "close", fail_history_close)

    with pytest.raises(OSError, match="injected close failure"):
        store.read_record(reference)


def test_temp_fsync_failure_keeps_candidate_and_never_links_final(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """临时文件fsync失败时保留候选文件且final仍不存在。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    original_fsync = native_history_records.os.fsync
    calls = 0

    def fail_temp_fsync(descriptor: int) -> None:
        """首个文件fsync调用失败，其余调用委托真实fsync。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("injected temp fsync failure")
        original_fsync(descriptor)

    monkeypatch.setattr(native_history_records.os, "fsync", fail_temp_fsync)
    with pytest.raises(OSError, match="injected temp fsync failure"):
        store.publish_policy_once(policy)
    policy_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    assert not (policy_dir / f"{policy.policy_id}.json").exists()
    assert len(list(policy_dir.glob(".*.tmp"))) == 1


def test_second_directory_fsync_failure_keeps_final_after_temp_unlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """临时名删除后第二次目录fsync失败仍保留final且不报成功。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    calls = 0

    def fail_second_directory_sync(directory: Path) -> None:
        """仅让第二次目录同步失败，以验证清理后仍不报成功。

        Args:
            directory: 本次目录同步操作的目标目录。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        nonlocal calls
        del directory
        calls += 1
        if calls == 2:
            raise OSError("injected cleanup fsync failure")

    monkeypatch.setattr(store, "_fsync_directory", fail_second_directory_sync)
    with pytest.raises(OSError, match="injected cleanup fsync failure"):
        store.publish_policy_once(policy)
    policy_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    assert (policy_dir / f"{policy.policy_id}.json").is_file()
    assert list(policy_dir.glob(".*.tmp")) == []


def test_cancellation_object_survives_link_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """create-once路径不吞掉KeyboardInterrupt等原始控制流对象。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    interruption = KeyboardInterrupt()

    def cancel_link(source: Path, target: Path, *, follow_symlinks: bool = True) -> None:
        """在硬链接边界抛出同一个KeyboardInterrupt以验证控制流身份。

        Args:
            source: 硬链接操作的临时文件路径。
            target: 硬链接操作的固定最终路径。
            follow_symlinks: 硬链接调用要求的符号链接跟随选项。

        Returns:
            无。

        Raises:
            KeyboardInterrupt: 抛出预先创建的控制流对象。
        """
        del source, target, follow_symlinks
        raise interruption

    monkeypatch.setattr(native_history_records.os, "link", cancel_link)
    with pytest.raises(KeyboardInterrupt) as error:
        store.publish_policy_once(policy)
    assert error.value is interruption


def test_oversized_history_file_is_rejected(tmp_path: Path) -> None:
    """超过固定65,536-byte上限的持久对象不得被完整加载。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    record_path = (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "records"
        / f"{record.file_version_id}.json"
    )
    record_path.write_bytes(b"x" * 65_537)
    record_path.chmod(0o600)

    with pytest.raises(NativeHistoryError) as error:
        store.read_record(reference)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


def test_link_failure_preserves_temp_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """link失败不清理完整临时证据，也不创建最终绑定。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)

    def fail_link(source: Path, target: Path, *, follow_symlinks: bool = True) -> None:
        """在硬链接边界注入OSError并保留临时证据。

        Args:
            source: 硬链接操作的临时文件路径。
            target: 硬链接操作的固定最终路径。
            follow_symlinks: 硬链接调用要求的符号链接跟随选项。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        del source, target, follow_symlinks
        raise OSError("injected link failure")

    monkeypatch.setattr(native_history_records.os, "link", fail_link)
    with pytest.raises(OSError, match="injected link failure"):
        store.publish_policy_once(policy)
    policy_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    assert not (policy_dir / f"{policy.policy_id}.json").exists()
    leftovers = list(policy_dir.glob(".*.tmp"))
    assert len(leftovers) == 1
    assert leftovers[0].stat().st_mode & stat.S_IMODE(0o777) == 0o600


def test_directory_fsync_failure_after_link_keeps_final_and_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """link后目录fsync失败不得返回成功或删去可重查文件。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    calls = 0

    def fail_first_directory_sync(directory: Path) -> None:
        """首个final目录同步失败，模拟link后持久化故障。

        Args:
            directory: 本次目录同步操作的目标目录。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        nonlocal calls
        del directory
        calls += 1
        if calls == 1:
            raise OSError("injected directory fsync failure")

    monkeypatch.setattr(store, "_fsync_directory", fail_first_directory_sync)
    with pytest.raises(OSError, match="injected directory fsync failure"):
        store.publish_policy_once(policy)
    policy_dir = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    assert (policy_dir / f"{policy.policy_id}.json").is_file()
    assert len(list(policy_dir.glob(".*.tmp"))) == 1


def test_concurrent_same_identity_is_first_writer_wins(tmp_path: Path) -> None:
    """并发不同内容争用同一UUID时最多一个版本绑定成功。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    file_version_id = uuid4()
    records = (
        make_record(policy, file_version_id=file_version_id, raw_sha256="c" * 64),
        make_record(policy, file_version_id=file_version_id, raw_sha256="d" * 64),
    )
    barrier = threading.Barrier(2)

    def publish(record: NativeFileVersionRecordV1) -> str:
        """并发发布单个候选记录并把发布或冲突转换为结果标签。

        Args:
            record: 用于检查首次绑定、持久化或并发发布的版本记录。

        Returns:
            返回该record发布成功或与另一个writer冲突的结果标签。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        barrier.wait()
        try:
            store.publish_record_once(record)
            return "published"
        except NativeHistoryConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(publish, records))
    assert sorted(outcomes) == ["conflict", "published"]
    winner = next(record for record, outcome in zip(records, outcomes, strict=True) if outcome == "published")
    reference = store.publish_record_once(winner)
    assert store.read_record(reference) == winner


def test_read_rejects_wrong_repository_reference(tmp_path: Path) -> None:
    """另一个repository签发的reference不能定位本owner的记录。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """

    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    reference = store.publish_record_once(record)
    foreign_reference = replace(reference, repository_id=uuid4())

    with pytest.raises(NativeHistoryError) as error:
        store.read_record(foreign_reference)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


class _InjectedStream(io.BytesIO):
    """可独立注入写入及关闭异常的内存流。"""

    def __init__(self, primary: BaseException, cleanup: BaseException) -> None:
        """保存测试异常对象。

        Args:
            primary: 主操作注入的异常对象，供identity和优先级断言使用。
            cleanup: 资源关闭注入的异常对象，供identity和优先级断言使用。

        Returns:
            无。

        Raises:
            无。
        """
        super().__init__()
        self.primary = primary
        self.cleanup = cleanup
        self.close_attempted = False

    def write(self, data: ReadableBuffer) -> int:
        """抛出指定主异常。

        Args:
            data: 交给被注入写操作的缓冲区。

        Returns:
            不正常返回；抛出保存的主异常对象。

        Raises:
            BaseException: 抛出构造时保存的主操作异常对象。
        """
        del data
        raise self.primary

    def close(self) -> None:
        """记录清理并抛出指定关闭异常。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 抛出构造时保存的资源清理异常对象。
        """
        self.close_attempted = True
        raise self.cleanup


class _ObservedStream:
    """记录关闭调用并代理真实临时文件流。"""

    def __init__(self, stream: IO[bytes]) -> None:
        """保留真实临时文件流供trace窗口测试。

        Args:
            stream: 由真实临时文件流包装而成的被观察对象。

        Returns:
            无。

        Raises:
            无。
        """
        self._stream = stream
        self.close_count = 0

    def write(self, data: ReadableBuffer) -> int:
        """将字节缓冲区写入真实临时文件。

        Args:
            data: 交给被注入写操作的缓冲区。

        Returns:
            返回底层文件流成功写入的字节数。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        return self._stream.write(data)

    def flush(self) -> None:
        """刷新真实临时文件流。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        self._stream.flush()

    def fileno(self) -> int:
        """返回真实临时文件描述符。

        Args:
            无。

        Returns:
            返回值符合标注类型int，用于本测试的文件系统注入或观察。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        return self._stream.fileno()

    def close(self) -> None:
        """记录关闭并关闭真实临时文件流。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        self.close_count += 1
        self._stream.close()


def _control_error(kind: str) -> BaseException:
    """建立指定类别的控制流异常。

    Args:
        kind: 控制流异常类别标识。

    Returns:
        返回指定种类的KeyboardInterrupt、SystemExit或CancelledError实例。

    Raises:
        无。
    """
    if kind == "keyboard":
        return KeyboardInterrupt()
    if kind == "system":
        return SystemExit()
    return asyncio.CancelledError()


@pytest.mark.parametrize("resource", ["temp", "fdopen", "read", "directory"])
@pytest.mark.parametrize(
    ("primary_kind", "cleanup_kind", "expected"),
    [
        ("ordinary", "keyboard", "cleanup"),
        ("ordinary", "system", "cleanup"),
        ("ordinary", "cancelled", "cleanup"),
        ("keyboard", "ordinary", "primary"),
        ("system", "ordinary", "primary"),
        ("cancelled", "ordinary", "primary"),
        ("ordinary", "ordinary", "primary"),
        *[
            (left, right, "primary")
            for left in ("keyboard", "system", "cancelled")
            for right in ("keyboard", "system", "cancelled")
        ],
    ],
)
def test_cleanup_error_priority_and_resource_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resource: str,
    primary_kind: str,
    cleanup_kind: str,
    expected: str,
) -> None:
    """检验四类资源清理矩阵、关闭尝试及异常对象优先级。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。
        resource: 当前测试的资源所有者分支名称。
        primary_kind: 主操作异常类别。
        cleanup_kind: 资源清理异常类别。
        expected: 根据主错与清理错优先级应传播的异常来源。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    primary = OSError("primary") if primary_kind == "ordinary" else _control_error(primary_kind)
    cleanup = OSError("cleanup") if cleanup_kind == "ordinary" else _control_error(cleanup_kind)
    closed: list[int] = []
    original_close = native_history_records.os.close

    if resource == "temp":
        stream = _InjectedStream(primary, cleanup)
        action = lambda: NativeHistoryRecordStore._write_and_close_temp(stream, b"payload")
        close_attempted = lambda: stream.close_attempted
    elif resource == "fdopen":

        def fail_fdopen(descriptor: int, mode: str, *, closefd: bool = True) -> io.BytesIO:
            """让fd包装失败，以测试调用方仍负责关闭刚创建的描述符。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。
                mode: 临时流打开模式。
                closefd: fdopen是否负责关闭底层描述符。

            Returns:
                无正常返回；始终抛出注入的主异常。

            Raises:
                BaseException: 抛出预先创建的主异常对象。
            """
            del descriptor, mode, closefd
            raise primary

        def close_then_fail(descriptor: int) -> None:
            """关闭实际fd后抛出矩阵指定的清理异常对象。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。

            Returns:
                无。

            Raises:
                BaseException: 关闭实际fd后抛出清理异常对象。
            """
            original_close(descriptor)
            closed.append(descriptor)
            raise cleanup

        monkeypatch.setattr(native_history_records.os, "fdopen", fail_fdopen)
        monkeypatch.setattr(native_history_records.os, "close", close_then_fail)
        action = lambda: NativeHistoryRecordStore._open_private_temp(tmp_path, "x")
        close_attempted = lambda: bool(closed)
    elif resource == "read":
        policy = make_policy()
        store = make_store(tmp_path, policy)
        path = tmp_path / "input.json"
        path.write_bytes(b"x")
        path.chmod(0o600)
        original_fstat = native_history_records.os.fstat

        def fail_fstat(descriptor: int) -> os.stat_result:
            """在实际read fd身份验证处抛出矩阵指定的主异常。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。

            Returns:
                无正常返回；始终抛出注入的主异常。

            Raises:
                BaseException: 抛出预先创建的主异常对象。
            """
            del descriptor
            raise primary

        def close_read_then_fail(descriptor: int) -> None:
            """关闭实际read fd后抛出矩阵指定的清理异常对象。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。

            Returns:
                无。

            Raises:
                BaseException: 关闭实际fd后抛出清理异常对象。
            """
            original_close(descriptor)
            closed.append(descriptor)
            raise cleanup

        monkeypatch.setattr(native_history_records.os, "fstat", fail_fstat)
        monkeypatch.setattr(native_history_records.os, "close", close_read_then_fail)
        action = lambda: store._read_bounded_file(path)
        close_attempted = lambda: bool(closed)
    else:

        def fail_fsync(descriptor: int) -> None:
            """在实际目录描述符fsync处抛出矩阵指定的主异常。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。

            Returns:
                无正常返回；始终抛出注入的主异常。

            Raises:
                BaseException: 抛出预先创建的主异常对象。
            """
            del descriptor
            raise primary

        def close_directory_then_fail(descriptor: int) -> None:
            """关闭实际目录fd后抛出矩阵指定的清理异常对象。

            Args:
                descriptor: 被测试文件操作实际打开的文件描述符。

            Returns:
                无。

            Raises:
                BaseException: 关闭实际fd后抛出清理异常对象。
            """
            original_close(descriptor)
            closed.append(descriptor)
            raise cleanup

        monkeypatch.setattr(native_history_records.os, "fsync", fail_fsync)
        monkeypatch.setattr(native_history_records.os, "close", close_directory_then_fail)
        action = lambda: NativeHistoryRecordStore._fsync_directory(tmp_path)
        close_attempted = lambda: bool(closed)

    with pytest.raises(BaseException) as error:
        action()
    assert close_attempted()
    assert error.value is (cleanup if expected == "cleanup" else primary)


def test_fdopen_failure_closes_descriptor_even_when_close_raises_control_flow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fdopen失败后关闭新生fd，普通主错遇中断清理错时保留中断对象。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    primary = OSError("fdopen")
    cleanup = KeyboardInterrupt()
    original_close = native_history_records.os.close
    closed: list[int] = []

    def fail_fdopen(descriptor: int, mode: str, *, closefd: bool = True) -> io.BytesIO:
        """让fd包装失败，以测试调用方仍负责关闭刚创建的描述符。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。
            mode: 临时流打开模式。
            closefd: fdopen是否负责关闭底层描述符。

        Returns:
            无正常返回；始终抛出注入的主异常。

        Raises:
            BaseException: 抛出预先创建的主异常对象。
        """
        del descriptor, mode, closefd
        raise primary

    def close_then_interrupt(descriptor: int) -> None:
        """先关闭真实描述符，再抛出预先创建的KeyboardInterrupt。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            无。

        Raises:
            KeyboardInterrupt: 关闭实际fd后抛出预先创建的中断对象。
        """
        original_close(descriptor)
        closed.append(descriptor)
        raise cleanup

    monkeypatch.setattr(native_history_records.os, "fdopen", fail_fdopen)
    monkeypatch.setattr(native_history_records.os, "close", close_then_interrupt)
    with pytest.raises(KeyboardInterrupt) as error:
        NativeHistoryRecordStore._open_private_temp(tmp_path, "x")
    assert error.value is cleanup
    assert len(closed) == 1


def test_control_flow_after_stream_birth_before_write_is_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """赋值stream后的首条可执行语句前发生控制流，外层finally仍关闭且不link。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    store = make_store(tmp_path, policy)
    original_fdopen = native_history_records.os.fdopen
    observed: list[_ObservedStream] = []
    interruption = KeyboardInterrupt()
    source, first_line = inspect.getsourcelines(NativeHistoryRecordStore._publish_once)
    assignment_index = next(
        index
        for index, source_line in enumerate(source)
        if "temp_path, stream = self._open_private_temp(target.parent, target.name)" in source_line
    )
    target_line = first_line + next(
        index
        for index, source_line in enumerate(source[assignment_index + 1 :], start=assignment_index + 1)
        if source_line.strip() and not source_line.lstrip().startswith("#")
    )

    def wrap_fdopen(descriptor: int, mode: str, *, closefd: bool = True) -> _ObservedStream:
        """用关闭计数代理包装真实fdopen流供trace窗口测试。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。
            mode: 临时流打开模式。
            closefd: fdopen是否负责关闭底层描述符。

        Returns:
            返回代理真实临时流并记录关闭调用的包装对象。

        Raises:
            OSError: 底层文件系统操作失败时原样抛出。
        """
        stream = original_fdopen(descriptor, mode, closefd=closefd)
        wrapped = _ObservedStream(stream)
        observed.append(wrapped)
        return wrapped

    def raise_before_write(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在目标helper调用行触发时抛出原KeyboardInterrupt对象。

        Args:
            frame: 当前trace观察到的Python调用帧。
            event: Python trace回调收到的事件名称。
            arg: 目标call/line事件的None参数；其他事件参数不读取。

        Returns:
            返回标准typeshed trace回调类型，使后续事件继续交给本测试观察。

        Raises:
            KeyboardInterrupt: trace命中写入调用前的指定行时抛出原中断对象。
        """
        del arg
        if (
            event == "line"
            and frame.f_code is NativeHistoryRecordStore._publish_once.__code__
            and frame.f_lineno == target_line
        ):
            raise interruption
        return raise_before_write

    monkeypatch.setattr(native_history_records.os, "fdopen", wrap_fdopen)
    try:
        sys.settrace(raise_before_write)
        with pytest.raises(KeyboardInterrupt) as error:
            store.publish_policy_once(policy)
    finally:
        sys.settrace(None)

    assert error.value is interruption
    assert len(observed) == 1
    assert observed[0].close_count == 1
    policy_path = (
        tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies" / f"{policy.policy_id}.json"
    )
    assert not policy_path.exists()


def test_cold_directory_chain_syncs_each_parent_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """首次目录链创建后按每个新目录项的父目录顺序同步。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    calls: list[Path] = []
    monkeypatch.setattr(
        NativeHistoryRecordStore,
        "_fsync_directory",
        staticmethod(lambda path: calls.append(path)),
    )
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True)
    assert (
        calls
        == [
            tmp_path,
            tmp_path / ".dayu",
            tmp_path / ".dayu" / "fins_history",
            tmp_path / ".dayu" / "fins_history" / "v1",
            tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id),
        ]
        * 3
    )
    assert stat.S_IMODE((tmp_path / ".dayu").stat().st_mode) == 0o755


@pytest.mark.parametrize("failure_index", range(5))
def test_cold_directory_parent_sync_failure_aborts_construction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_index: int,
) -> None:
    """目录链任一祖先项未能同步时构造失败。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。
        failure_index: 要失败的父目录同步序号。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    calls = 0

    def fail_parent_sync(path: Path) -> None:
        """在指定父目录同步序号抛错，验证目录创建失败关闭。

        Args:
            path: 本次故障注入或身份检查对应的固定路径。

        Returns:
            无。

        Raises:
            OSError: 命中指定同步序号时抛出。
        """
        nonlocal calls
        del path
        if calls == failure_index:
            calls += 1
            raise OSError("parent sync")
        calls += 1

    monkeypatch.setattr(NativeHistoryRecordStore, "_fsync_directory", staticmethod(fail_parent_sync))
    with pytest.raises(OSError, match="parent sync"):
        NativeHistoryRecordStore(tmp_path, policy, create_directories=True)


def test_concurrent_directory_creation_still_syncs_parent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mkdir并发FileExists窗口也对已存在目录项同步父目录。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    original_mkdir = Path.mkdir
    target = tmp_path / ".dayu" / "fins_history"
    calls: list[Path] = []
    raced = False

    def race_mkdir(path: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        """先由模拟竞争方创建目录，再抛FileExistsError模拟并发窗口。

        Args:
            path: 本次故障注入或身份检查对应的固定路径。
            mode: 临时流打开模式。
            parents: mkdir是否递归创建父目录的选项。
            exist_ok: mkdir是否允许目标已存在的选项。

        Returns:
            无。

        Raises:
            FileExistsError: 模拟另一方先创建目标目录的竞态。
        """
        nonlocal raced
        if path == target and not raced:
            raced = True
            original_mkdir(path, mode=mode, parents=parents, exist_ok=exist_ok)
            raise FileExistsError(path)
        original_mkdir(path, mode=mode, parents=parents, exist_ok=exist_ok)

    monkeypatch.setattr(Path, "mkdir", race_mkdir)
    monkeypatch.setattr(
        NativeHistoryRecordStore,
        "_fsync_directory",
        staticmethod(lambda path: calls.append(path)),
    )
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True)
    assert raced
    assert tmp_path / ".dayu" in calls


def test_cold_directory_parent_close_failure_aborts_construction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """首次父目录sync的close失败时构造失败且实际fd关闭尝试发生。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。
        monkeypatch: pytest注入器，用于替换本测试所需的文件系统边界行为。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    original_close = native_history_records.os.close
    closed: list[int] = []

    def close_parent_then_fail(descriptor: int) -> None:
        """关闭首个父目录fd后注入close错误，验证构造不能成功。

        Args:
            descriptor: 被测试文件操作实际打开的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 关闭目录描述符后注入close失败。
        """
        original_close(descriptor)
        closed.append(descriptor)
        if len(closed) == 1:
            raise OSError("parent close")

    monkeypatch.setattr(native_history_records.os, "close", close_parent_then_fail)
    with pytest.raises(OSError, match="parent close"):
        NativeHistoryRecordStore(tmp_path, policy, create_directories=True)
    assert closed


@pytest.mark.skipif(os.name != "posix", reason="FIFO测试仅适用于POSIX")
def test_fifo_record_read_and_repeat_publish_fail_fast_in_child(tmp_path: Path) -> None:
    """隔离子进程验证FIFO读取与EEXIST重试快速拒绝且不泄漏fd。

    Args:
        tmp_path: pytest提供的隔离workspace根目录。

    Returns:
        无；函数通过pytest断言验证行为。

    Raises:
        AssertionError: 任一行为断言不成立时由pytest报告失败。
    """
    policy = make_policy()
    store = make_store(tmp_path, policy)
    store.publish_policy_once(policy)
    record = make_record(policy)
    record_path = (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "records"
        / f"{record.file_version_id}.json"
    )
    os.mkfifo(record_path, 0o600)
    reference = NativeFileVersionReference(
        repository_id=record.repository_id,
        file_version_id=record.file_version_id,
        record_sha256=native_record_sha256(record),
    )
    policy_path = (
        tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies" / f"{policy.policy_id}.json"
    )
    child = f"""from pathlib import Path
import os
import sys
from dayu.fins.domain.file_history import NativeHistoryError, decode_native_policy, NativeFileVersionReference
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from tests.fins.test_native_file_history_records import make_record
p = decode_native_policy(Path({str(policy_path)!r}).read_bytes())
s = NativeHistoryRecordStore(Path(sys.argv[1]), p, create_directories=True)
r = make_record(p, file_version_id=__import__("uuid").UUID({str(record.file_version_id)!r}))
ref = NativeFileVersionReference(repository_id=r.repository_id, file_version_id=r.file_version_id, record_sha256={native_record_sha256(record)!r})
fd_count_before = len(os.listdir("/dev/fd"))
for action in (lambda: s.read_record(ref), lambda: s.publish_record_once(r)):
    try:
        action()
        print("SUCCESS")
    except NativeHistoryError as error:
        print(error.code.value)
print("FD_DELTA", len(os.listdir("/dev/fd")) - fd_count_before)
"""
    result = subprocess.run(
        [sys.executable, "-c", child, str(tmp_path)],
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    )
    assert result.stdout.splitlines() == [
        NativeHistoryErrorCode.INVALID_RECORD.value,
        NativeHistoryErrorCode.INVALID_RECORD.value,
        "FD_DELTA 0",
    ]
