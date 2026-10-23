"""N8 私有布局、额度及实际清理故障测试。"""

from __future__ import annotations

import hashlib
import dis
import inspect
import sys
from threading import Event, Thread
from types import FrameType
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from _typeshed import TraceFunction
import io
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from dayu.fins.domain.file_history import NativeHistoryError, NativeHistoryErrorCode
from dayu.fins.storage import _native_history_private_storage as private
from dayu.fins.storage.writer_lease import acquire_writer_lease


def _scan(
    operation_root: Path, *, target_ids: frozenset[UUID], max_files: int, max_bytes: int
) -> private._PrivateStorageSnapshot:
    """普通测试显式强持扫描 owner。参数为固定根、目标及限额；返回快照；实际错误传播。"""
    owner = private._PrivateCleanupOwner()
    snapshot = private._scan_private_storage(
        operation_root, target_ids=target_ids, max_files=max_files, max_bytes=max_bytes, owner=owner
    )
    assert owner.clean and not owner.blocked
    return snapshot


def _cleanup(snapshot: private._PrivateStorageSnapshot) -> None:
    """普通测试显式强持清理 owner。参数为快照；无返回；实际错误传播。"""
    owner = private._PrivateCleanupOwner()
    private._cleanup_private_storage(snapshot, owner=owner)
    assert owner.clean and not owner.blocked


@pytest.fixture
def operation(tmp_path: Path) -> Path:
    """建立私有根。参数为临时目录；返回根；OS 异常传播。"""
    root = tmp_path / uuid4().hex
    root.mkdir(mode=0o700)
    return root


@pytest.mark.parametrize("suffix", [None, "", ".pdf", "中" * 21 + "x", "a" * 64])
def test_valid_suffix(suffix: str | None) -> None:
    """检查合法后缀。参数为后缀；无返回；断言失败抛异常。"""
    assert private._validate_suffix(suffix) == (suffix or "")


@pytest.mark.parametrize("suffix", ["a" * 65, "中" * 22, ".", "..", "/x", "\\x", "\x00", "\x1f", "\x7f", "\ud800"])
def test_invalid_suffix(suffix: str) -> None:
    """检查非法后缀。参数为后缀；无返回；断言失败抛异常。"""
    with pytest.raises(ValueError):
        private._validate_suffix(suffix)


@pytest.mark.parametrize("limit", [0, -1, 1 << 63, True])
def test_invalid_limits(limit: int) -> None:
    """检查有限上限。参数为上限；无返回；断言失败抛异常。"""
    with pytest.raises(ValueError):
        private._LocalOutputLedger(limit, 10, 10)


def test_zero_length_stream_refund(operation: Path) -> None:
    """零长收一个槽一字节，关闭后退款。参数为根；无返回；断言失败抛异常。"""
    ledger = private._LocalOutputLedger(1, 1, 1)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    reservation = owner.reserve(0)
    assert ledger.active_slots == 1 and ledger.reserved_bytes == 1
    with pytest.raises(NativeHistoryError):
        owner.reserve(0)
    stream = owner.open_bytes(reservation, b"")
    assert list(operation.iterdir()) == []
    with pytest.raises(NativeHistoryError):
        reservation.cancel_unborn()
    stream.close()
    stream.close()
    assert ledger.active_slots == 0 and ledger.reserved_bytes == 0
    owner.reserve(0).cancel_unborn()
    owner.close()
    assert owner.clean
    with pytest.raises(NativeHistoryError):
        owner.reserve(0)


@pytest.mark.parametrize("length", [-1, True, 4, 1 << 63])
def test_invalid_length(length: int, operation: Path) -> None:
    """非法长度在资源前拒。参数为长度和根；无返回；断言失败抛异常。"""
    ledger = private._LocalOutputLedger(2, 4, 3)
    with pytest.raises(NativeHistoryError) as caught:
        ledger.reserve(length)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    assert ledger.active_slots == 0 and list(operation.iterdir()) == []


def test_forged_reservation(operation: Path) -> None:
    """预留身份及实际长度必须一致。参数为根；无返回；断言失败抛异常。"""
    ledger = private._LocalOutputLedger(3, 10, 3)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    fake = private._OutputReservation(ledger, 1)
    with pytest.raises(NativeHistoryError):
        owner.open_bytes(fake, b"x")
    reservation = owner.reserve(1)
    with pytest.raises(NativeHistoryError):
        owner.open_bytes(reservation, b"xx")
    reservation.cancel_unborn()
    with pytest.raises(NativeHistoryError):
        reservation.cancel_unborn()
    owner.close()


def test_materialized_lifecycle(operation: Path) -> None:
    """独立输出留至 exit，caller unlink 不退款。参数为根；无返回；断言失败抛异常。"""
    ledger = private._LocalOutputLedger(2, 8, 3)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    paths = [owner.materialize(owner.reserve(3), b"abc", ".txt") for _ in range(2)]
    assert paths[0] != paths[1]
    assert all(p.read_bytes() == b"abc" and p.stat().st_mode & 0o777 == 0o600 for p in paths)
    assert owner.directory.stat().st_mode & 0o777 == 0o700 and ledger.reserved_bytes == 8
    with pytest.raises(NativeHistoryError):
        owner.reserve(0)
    paths[0].unlink()
    assert ledger.active_slots == 2
    owner.close()
    assert owner.clean and ledger.reserved_bytes == 0 and not owner.directory.exists()
    assert (operation / "sessions").is_dir()


def test_unknown_output_preserved(operation: Path) -> None:
    """未知文件阻根清理且被保留。参数为根；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(2, 10, 4))
    path = owner.materialize(owner.reserve(1), b"a")
    unknown = owner.directory / "unknown"
    unknown.write_bytes(b"keep")
    with pytest.raises(OSError):
        owner.close()
    assert not owner.clean and unknown.read_bytes() == b"keep" and not path.exists()


def test_replaced_output_preserved(operation: Path) -> None:
    """同名新 inode 不属于 owner。参数为根；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 4, 3))
    path = owner.materialize(owner.reserve(3), b"abc")
    replacement = path.with_name("replacement")
    replacement.write_bytes(b"xyz")
    replacement.chmod(0o600)
    replacement.replace(path)
    with pytest.raises(NativeHistoryError):
        owner.close()
    assert path.read_bytes() == b"xyz" and owner.ledger.active_slots == 1


def test_stream_closed_but_failure_keeps_quota(operation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """closed 真但终结失败不退款。参数为根与补丁器；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 4, 3))
    stream = owner.open_bytes(owner.reserve(3), b"abc")
    original = owner.ledger._release
    marker = RuntimeError("close boundary")
    monkeypatch.setattr(owner.ledger, "_release", lambda reservation: (_ for _ in ()).throw(marker))
    with pytest.raises(RuntimeError) as caught:
        stream.close()
    assert caught.value is marker and stream.closed
    monkeypatch.setattr(owner.ledger, "_release", original)
    with pytest.raises(RuntimeError) as repeated:
        owner.close()
    assert repeated.value is marker
    assert owner.ledger.active_slots == 1


def test_unlink_dirsync_unknown_keeps_quota(operation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """unlink 后 dirfsync 未知不退款。参数为根和补丁器；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 4, 3))
    path = owner.materialize(owner.reserve(3), b"abc")
    original = os.fsync
    marker = KeyboardInterrupt()
    inode = owner.directory.stat().st_ino

    def fail_sync(fd: int) -> None:
        """在实际输出目录fsync后注入控制错误。参数为fd；无返回；该目录抛原marker。"""
        original(fd)
        if os.fstat(fd).st_ino == inode:
            raise marker

    monkeypatch.setattr(private.os, "fsync", fail_sync)
    with pytest.raises(KeyboardInterrupt) as caught:
        owner.close()
    assert caught.value is marker and owner.ledger.active_slots == 1 and not path.exists()
    monkeypatch.setattr(private.os, "fsync", original)
    with pytest.raises(NativeHistoryError):
        owner.close()
    assert owner.ledger.active_slots == 1


def test_ingest_cap_hash_cleanup(operation: Path) -> None:
    """完整捕获后仅显式 close 删除。参数为根；无返回；断言失败抛异常。"""
    owner = private._IngestOwner(operation, uuid4(), 3)
    with pytest.raises(NativeHistoryError):
        _ = owner.byte_length
    with pytest.raises(NativeHistoryError):
        _ = owner.raw_sha256
    source = io.BytesIO(b"abc")
    assert owner.capture(source).read_bytes() == b"abc" and not source.closed
    assert owner.byte_length == 3 and owner.raw_sha256 == hashlib.sha256(b"abc").hexdigest()
    with pytest.raises(NativeHistoryError):
        owner.capture(io.BytesIO())
    owner.close()
    owner.close()
    assert owner.clean and not owner.path.exists() and owner.path.parent.exists()


def test_ingest_oversize_retains_partial(operation: Path) -> None:
    """M+1 probe 超界后保留副本。参数为根；无返回；断言失败抛异常。"""
    owner = private._IngestOwner(operation, uuid4(), 3)
    with pytest.raises(NativeHistoryError) as caught:
        owner.capture(io.BytesIO(b"abcd"))
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and owner.path.exists()
    owner.close()
    assert owner.clean


def test_scanner_layout_cleanup(operation: Path) -> None:
    """只清两私有根，不动正式 body。参数为根；无返回；断言失败抛异常。"""
    target = uuid4()
    ingest = private._IngestOwner(operation, target, 3)
    ingest.capture(io.BytesIO(b"abc"))
    session = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 3, 2))
    session.materialize(session.reserve(2), b"xy", ".pdf")
    durable = operation / f"{target}.body"
    durable.write_bytes(b"body")
    snapshot = _scan(operation, target_ids=frozenset({target}), max_files=10, max_bytes=5)
    _cleanup(snapshot)
    assert list(operation.iterdir()) == [durable]
    _cleanup(_scan(operation, target_ids=frozenset(), max_files=1, max_bytes=1))


@pytest.mark.parametrize("kind", ["unknown", "symlink", "hardlink", "mode", "directory", "unregistered", "uppercase"])
def test_scanner_rejects_unknown(operation: Path, kind: str) -> None:
    """非法节点全量保留。参数为根与反例；无返回；断言失败抛异常。"""
    target = uuid4()
    root = operation / "ingest"
    root.mkdir(mode=0o700)
    name = f"{target}.tmp"
    path = root / name
    targets: frozenset[UUID] = frozenset({target})
    if kind == "directory":
        path.mkdir(mode=0o700)
    elif kind == "symlink":
        path.symlink_to(operation / "outside")
    else:
        path.write_bytes(b"keep")
        path.chmod(0o600)
        if kind == "unknown":
            path = path.rename(root / "unknown")
        elif kind == "hardlink":
            os.link(path, operation / "hardlink")
        elif kind == "mode":
            path.chmod(0o644)
        elif kind == "unregistered":
            targets = frozenset()
        elif kind == "uppercase":
            path = path.rename(root / name.upper())
    with pytest.raises(NativeHistoryError):
        _scan(operation, target_ids=targets, max_files=20, max_bytes=100)
    assert path.is_symlink() or path.exists()


def test_scanner_bounds_and_new_unknown(operation: Path) -> None:
    """有限扫描与预检后变化均拒删。参数为根；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 4, 3))
    path = owner.materialize(owner.reserve(3), b"abc")
    for files, size in [(1, 10), (10, 2)]:
        with pytest.raises(NativeHistoryError) as caught:
            _scan(operation, target_ids=frozenset(), max_files=files, max_bytes=size)
        assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    snapshot = _scan(operation, target_ids=frozenset(), max_files=10, max_bytes=10)
    unknown = owner.directory / "unknown"
    unknown.write_bytes(b"keep")
    with pytest.raises(NativeHistoryError):
        _cleanup(snapshot)
    assert path.read_bytes() == b"abc" and unknown.exists()


def test_scanner_wrong_uid_and_fifo(operation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """错 UID 与非 regular 保留。参数为根与补丁器；无返回；断言失败抛异常。"""
    root = operation / "ingest"
    root.mkdir(mode=0o700)
    target = uuid4()
    path = root / f"{target}.tmp"
    os.mkfifo(path, mode=0o600)
    with pytest.raises(NativeHistoryError):
        _scan(operation, target_ids=frozenset({target}), max_files=10, max_bytes=10)
    path.unlink()
    uid = os.getuid()
    monkeypatch.setattr(private.os, "getuid", lambda: uid + 1)
    with pytest.raises(NativeHistoryError):
        _scan(operation, target_ids=frozenset(), max_files=10, max_bytes=10)
    assert root.exists()


def test_actual_file_close_failure_retains_fd_owner(operation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """实际 fd close 失败强持证据不退款。参数为根与补丁器；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 4, 3))
    original_close = os.close
    marker = RuntimeError("fd close")

    def close_fault(fd: int) -> None:
        """仅对输出 fd 注入错误。参数为 fd；无返回；输出 fd 抛原 marker。"""
        if owner._files and owner._files[0].descriptor == fd:
            raise marker
        original_close(fd)

    monkeypatch.setattr(private.os, "close", close_fault)
    with pytest.raises(RuntimeError) as caught:
        owner.materialize(owner.reserve(3), b"abc")
    assert caught.value is marker and owner.ledger.active_slots == 1
    descriptor = owner._files[0].descriptor
    assert descriptor is not None
    monkeypatch.setattr(private.os, "close", original_close)
    with pytest.raises(RuntimeError) as repeated:
        owner.close()
    assert repeated.value is marker
    assert owner._files[0].descriptor == descriptor and owner._files[0].path.read_bytes() == b"abc"
    original_close(descriptor)


def test_ingest_close_failure_retains_owner(operation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ingest fd 关闭失败不注销 owner。参数为根与补丁器；无返回；断言失败抛异常。"""
    owner = private._IngestOwner(operation, uuid4(), 3)
    original_close = os.close
    marker = GeneratorExit()

    def close_fault(fd: int) -> None:
        """仅对 ingest fd 注入控制错误。参数为 fd；无返回；该 fd 抛原 marker。"""
        if owner._descriptor == fd:
            raise marker
        original_close(fd)

    monkeypatch.setattr(private.os, "close", close_fault)
    with pytest.raises(GeneratorExit) as caught:
        owner.capture(io.BytesIO(b"abc"))
    assert caught.value is marker
    monkeypatch.setattr(private.os, "close", original_close)
    with pytest.raises(GeneratorExit) as repeated:
        owner.close()
    assert repeated.value is marker
    descriptor = owner._descriptor
    assert descriptor is not None and owner.path.read_bytes() == b"abc" and not owner.clean
    original_close(descriptor)


class _FDAudit:
    """记录真实 fd 每次出生代次，避免 fd 数字复用掩盖重复 close。"""

    def __init__(self, parent_leaf: str, error: BaseException, *, second_error: BaseException | None = None) -> None:
        """配置真实 close fault。参数为目录叶名、主错与可选第二错；无返回；不出生 fd。"""
        self.real_open = os.open
        self.real_close = os.close
        self.parent_leaf = parent_leaf
        self.error = error
        self.second_error = second_error
        self.generations: dict[int, int] = {}
        self.labels: dict[int, str] = {}
        self.close_attempts: dict[int, int] = {}
        self.live: dict[int, int] = {}
        self.next_generation = 1
        self.faulted = False
        self.armed = True
        self.second_faulted = False

    def open(self, path: Path | str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """调用真实 open 后记录出生。参数同 OS API；返回真实 fd；OS 错误传播。"""
        fd = self.real_open(path, flags, mode, dir_fd=dir_fd)
        generation = self.next_generation
        self.next_generation += 1
        self.generations[fd] = generation
        self.labels[generation] = str(path)
        self.close_attempts[generation] = 0
        self.live[fd] = generation
        return fd

    def close(self, fd: int) -> None:
        """精确注入真实 close 后普通错及可选关闭前控制错。参数为 fd；无返回；原 marker 传播。"""
        generation = self.generations[fd]
        self.close_attempts[generation] += 1
        label = self.labels[generation]
        if self.armed and not self.faulted and label == self.parent_leaf:
            self.faulted = True
            self.real_close(fd)
            self.live.pop(fd, None)
            raise self.error
        if self.faulted and self.second_error is not None and not self.second_faulted and label != self.parent_leaf:
            self.second_faulted = True
            raise self.second_error
        self.real_close(fd)
        self.live.pop(fd, None)

    def cleanup_probe_fds(self) -> None:
        """仅在记录断言后由测试清理故障刻意留下的 fd。无参数和返回；真实 close 错误传播。"""
        for fd in list(self.live):
            self.real_close(fd)
            self.live.pop(fd)


@pytest.mark.parametrize("paired_control", [False, True])
def test_root_m1_cleanup_close_unknown_has_one_attempt_and_all_children_owned(
    operation: Path,
    monkeypatch: pytest.MonkeyPatch,
    paired_control: bool,
) -> None:
    """Root M1 成对回归：真实 parent close 后抛错，不再二关，所有 child 独立尝试。参数为根、补丁器和双错选项；无返回；断言失败抛异常。"""
    outputs = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 8, 7))
    leaf = outputs.materialize(outputs.reserve(4), b"data", ".tmp")
    snapshot = _scan(operation, target_ids=frozenset(), max_files=20, max_bytes=20)
    owner = private._PrivateCleanupOwner()
    ordinary = OSError("Root real close then error")
    control = GeneratorExit() if paired_control else None
    audit = _FDAudit("sessions", ordinary, second_error=control)
    monkeypatch.setattr(private.os, "open", audit.open)
    monkeypatch.setattr(private.os, "close", audit.close)
    expected = control if control is not None else ordinary
    try:
        with pytest.raises(type(expected)) as caught:
            private._cleanup_private_storage(snapshot, owner=owner)
        assert caught.value is expected and audit.faulted
        assert all(count == 1 for count in audit.close_attempts.values())
        assert not owner.clean and owner.blocked and owner.resources
        assert leaf.read_bytes() == b"data"
        before = dict(audit.close_attempts)
        with pytest.raises(type(expected)) as repeated:
            owner.finish()
        assert repeated.value is expected and audit.close_attempts == before
        if paired_control:
            assert audit.second_faulted and len(audit.live) == 1
            assert any(
                isinstance(slot, private._PrivateFD) and slot.descriptor in audit.live for slot in owner.resources
            )
        else:
            assert audit.live == {}
    finally:
        monkeypatch.setattr(private.os, "open", audit.real_open)
        monkeypatch.setattr(private.os, "close", audit.real_close)
        audit.cleanup_probe_fds()


@pytest.mark.parametrize("boundary", ["open_directory", "sync_directory", "scan"])
def test_root_m1_all_directory_boundaries_preserve_control_and_close_once(
    operation: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    """目录打开、同步、扫描的真实 close 错误均强持原 control，且不重复 OS close。参数为根/补丁器/边界；无返回；断言失败抛异常。"""
    marker = KeyboardInterrupt()
    audit = _FDAudit(operation.name, marker)
    owner = private._PrivateCleanupOwner()
    monkeypatch.setattr(private.os, "open", audit.open)
    monkeypatch.setattr(private.os, "close", audit.close)
    try:
        with pytest.raises(KeyboardInterrupt) as caught:
            if boundary == "open_directory":
                private._open_directory(operation, owner)
                owner.finish()
            elif boundary == "sync_directory":
                private._sync_directory(operation, owner)
            else:
                private._scan_private_storage(
                    operation, target_ids=frozenset(), max_files=10, max_bytes=10, owner=owner
                )
        assert caught.value is marker and audit.faulted and owner.blocked and not owner.clean
        assert all(count == 1 for count in audit.close_attempts.values()) and audit.live == {}
        before = dict(audit.close_attempts)
        with pytest.raises(KeyboardInterrupt) as repeated:
            owner.finish()
        assert repeated.value is marker and before == audit.close_attempts
    finally:
        monkeypatch.setattr(private.os, "open", audit.real_open)
        monkeypatch.setattr(private.os, "close", audit.real_close)
        audit.cleanup_probe_fds()


@pytest.mark.parametrize("kind", ["ingest", "session"])
@pytest.mark.parametrize("swap_level", ["operation", "ancestor"])
def test_root_m2_directory_birth_never_follows_swapped_ancestor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    swap_level: str,
) -> None:
    """Root M2 成对回归：valid entry 后 mkdir 窗口祖先换 symlink，victim 零 mutation。参数为根/补丁器/资源及层次；无返回；断言失败抛异常。"""
    branch = tmp_path / "branch"
    branch.mkdir(mode=0o700)
    root = branch / "operation"
    root.mkdir(mode=0o700)
    victim = tmp_path / "victim"
    victim.mkdir(mode=0o700)
    if swap_level == "ancestor":
        (victim / "operation").mkdir(mode=0o700)
    moving = root if swap_level == "operation" else branch
    saved = tmp_path / "held-original"
    real_mkdir = os.mkdir
    triggered = False
    target_name = "ingest" if kind == "ingest" else "sessions"

    def swap_mkdir(path: Path | str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        """在真实 dir_fd mkdir 前换祖先。参数同 OS；无返回；真实 OS 错误传播。"""
        nonlocal triggered
        if str(path) == target_name and not triggered:
            triggered = True
            moving.rename(saved)
            moving.symlink_to(victim, target_is_directory=True)
            assert dir_fd is not None
        real_mkdir(path, mode, dir_fd=dir_fd)

    monkeypatch.setattr(private.os, "mkdir", swap_mkdir)
    if kind == "ingest":
        owner = private._IngestOwner(root, uuid4(), 8)
        with pytest.raises(NativeHistoryError) as caught:
            owner.capture(io.BytesIO(b"data"))
        assert owner._identity is None
        with pytest.raises(NativeHistoryError) as repeated:
            owner.close()
        assert repeated.value is caught.value and not owner.clean
        resources = owner._fds
    else:
        output = private._SessionOutputOwner(root, uuid4(), private._LocalOutputLedger(1, 8, 7))
        with pytest.raises(NativeHistoryError) as caught:
            output.materialize(output.reserve(4), b"data")
        with pytest.raises(NativeHistoryError) as repeated:
            output.close()
        assert repeated.value is caught.value and not output.clean and output.ledger.active_slots == 1
        resources = output._fds
    assert triggered and resources.blocked and not resources.clean
    assert any(birth.created and not birth.confirmed for birth in resources.directory_births)
    victim_operation = victim if swap_level == "operation" else victim / "operation"
    assert list(victim_operation.iterdir()) == []
    actual_original = saved if swap_level == "operation" else saved / "operation"
    assert (actual_original / target_name).is_dir()


@pytest.mark.parametrize("kind", ["ingest", "session"])
def test_root_m2_created_directory_next_open_failure_stays_owned(
    operation: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    """mkdir 真成功下一 open 失败仍保留 birth 槽，不能因尚无文件 identity 自报 clean。参数为根/补丁器/种类；无返回；断言失败抛异常。"""
    real_open = os.open
    marker = OSError("after mkdir before next open")
    leaf = "ingest" if kind == "ingest" else "sessions"

    def fail_child(path: Path | str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """仅拒刚建目录的实际打开。参数同 OS；返回 fd；目标原 marker 传播。"""
        if str(path) == leaf and dir_fd is not None:
            raise marker
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(private.os, "open", fail_child)
    if kind == "ingest":
        ingest = private._IngestOwner(operation, uuid4(), 8)
        with pytest.raises(OSError) as caught:
            ingest.capture(io.BytesIO(b"data"))
        with pytest.raises(OSError) as repeated:
            ingest.close()
        assert caught.value is repeated.value is marker and not ingest.clean
        resources = ingest._fds
    else:
        session = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 8, 7))
        with pytest.raises(OSError) as caught:
            session.materialize(session.reserve(4), b"data")
        with pytest.raises(OSError) as repeated:
            session.close()
        assert caught.value is repeated.value is marker and not session.clean
        resources = session._fds
    assert (operation / leaf).is_dir() and resources.blocked and not resources.clean
    assert any(birth.name == leaf and birth.created and not birth.confirmed for birth in resources.directory_births)


def test_root_m3_real_opcode_close_refund_and_guarded_reserve_conserve_capacity(operation: Path) -> None:
    """Root M3 原 opcode 窗口回归：caller close 与实际 N1guard 内新分配交错仍守恒。参数为根；无返回；断言失败抛异常。"""
    lease = acquire_writer_lease(operation)
    ledger = private._LocalOutputLedger(4, 4, 4)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    with lease.native_operation():
        first = owner.open_bytes(owner.reserve(1), b"a")
    store_offset = next(
        i.offset
        for i in dis.get_instructions(private._LocalOutputLedger._release)
        if i.opname == "STORE_ATTR" and i.argval == "_reserved_bytes"
    )
    paused, resume, allocation_entered, allocation_done = Event(), Event(), Event(), Event()
    failures: list[BaseException] = []
    allocated: list[private._OwnedBytesIO] = []

    def trace(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """仅暂停原计数 STORE_ATTR opcode，不修改状态。参数为 trace 三元组；返回自身；超时抛错。"""
        if frame.f_code is private._LocalOutputLedger._release.__code__:
            frame.f_trace_opcodes = True
            if event == "opcode" and frame.f_lasti == store_offset and not paused.is_set():
                paused.set()
                if not resume.wait(5):
                    raise RuntimeError("bounded ledger close rendezvous")
        return trace

    def close_first() -> None:
        """模拟 caller 在另一线程提前关闭。无参数和返回；原错误记录到 failures。"""
        sys.settrace(trace)
        try:
            first.close()
        except BaseException as error:
            failures.append(error)
        finally:
            sys.settrace(None)

    def allocate_second() -> None:
        """全部新分配遵循真实 lease guard。无参数和返回；原错误记录到 failures。"""
        try:
            with lease.native_operation():
                allocation_entered.set()
                allocated.append(owner.open_bytes(owner.reserve(1), b"b"))
        except BaseException as error:
            failures.append(error)
        finally:
            allocation_done.set()

    closing = Thread(target=close_first)
    allocating = Thread(target=allocate_second)
    try:
        closing.start()
        assert paused.wait(5)
        allocating.start()
        assert allocation_entered.wait(5)
        # close 已持 ledger 的短锁；竞争者不能在旧 STORE_ATTR 前完成收费。
        assert not allocation_done.is_set()
        resume.set()
        closing.join(5)
        allocating.join(5)
        assert not closing.is_alive() and not allocating.is_alive() and not failures
        assert first.closed and len(allocated) == 1
        assert ledger.reserved_bytes == sum(r.length + 1 for r in ledger._reservations) == 2
        assert ledger.active_slots == 1
        with lease.native_operation():
            with pytest.raises(NativeHistoryError) as caught:
                owner.open_bytes(owner.reserve(3), b"ccc")
        assert caught.value.code is NativeHistoryErrorCode.CAPACITY
        assert ledger.reserved_bytes == 2 and ledger.active_slots == 1
        owner.close()
        assert ledger.reserved_bytes == 0 and ledger.active_slots == 0 and owner.clean
    finally:
        resume.set()
        closing.join(5)
        if allocating.ident is not None:
            allocating.join(5)
        owner.close()
        lease.release()


def test_root_m3_buffer_close_does_not_hold_ledger_lock_during_io(operation: Path) -> None:
    """在真实 BytesIO.close 调用前暂停，另一guard线程仍能收费；关闭后额度守恒。参数为根；无返回；断言失败抛异常。"""
    lease = acquire_writer_lease(operation)
    ledger = private._LocalOutputLedger(4, 4, 4)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    with lease.native_operation():
        first = owner.open_bytes(owner.reserve(1), b"a")
    lines, start = inspect.getsourcelines(private._OwnedBytesIO.close)
    target_line = start + next(index for index, line in enumerate(lines) if "super().close()" in line)
    paused, resume = Event(), Event()
    failures: list[BaseException] = []

    def trace(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """只选择实际 close 行暂停。参数为 trace 三元组；返回自身；超时抛 RuntimeError。"""
        if frame.f_code is private._OwnedBytesIO.close.__code__ and event == "line" and frame.f_lineno == target_line:
            paused.set()
            if not resume.wait(5):
                raise RuntimeError("bounded actual close rendezvous")
        return trace

    def caller_close() -> None:
        """在真实 caller 线程关闭。无参数和返回；原错误记录。"""
        sys.settrace(trace)
        try:
            first.close()
        except BaseException as error:
            failures.append(error)
        finally:
            sys.settrace(None)

    closing = Thread(target=caller_close)
    try:
        closing.start()
        assert paused.wait(5)
        # I/O 尚未开始时 ledger 不持锁，当前真实 guard 可以完成第二项出生。
        with lease.native_operation():
            second = owner.open_bytes(owner.reserve(1), b"b")
        assert ledger.reserved_bytes == 4 and ledger.active_slots == 2
        resume.set()
        closing.join(5)
        assert not closing.is_alive() and not failures and first.closed and not second.closed
        assert ledger.reserved_bytes == 2 and ledger.active_slots == 1
        owner.close()
        assert ledger.reserved_bytes == 0 and owner.clean
    finally:
        resume.set()
        closing.join(5)
        owner.close()
        lease.release()


def test_root_m3_duplicate_concurrent_stream_close_refunds_once(
    operation: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """多 caller 并发 close 仅一个实际终结与退款。参数为根和补丁器；无返回；断言失败抛异常。"""
    ledger = private._LocalOutputLedger(4, 8, 4)
    owner = private._SessionOutputOwner(operation, uuid4(), ledger)
    stream = owner.open_bytes(owner.reserve(3), b"abc")
    original = ledger._release
    count = 0
    errors: list[BaseException] = []
    start = Event()

    def release(reservation: private._OutputReservation) -> None:
        """观测实际退款调用，不替换账本 kernel。参数为原 reservation；无返回；真实错误传播。"""
        nonlocal count
        count += 1
        original(reservation)

    def caller() -> None:
        """有界等待后并发 close。无参数和返回；原错误记录。"""
        try:
            assert start.wait(5)
            stream.close()
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(ledger, "_release", release)
    threads = [Thread(target=caller) for _ in range(8)]
    for thread in threads:
        thread.start()
    start.set()
    for thread in threads:
        thread.join(5)
    assert all(not thread.is_alive() for thread in threads) and not errors
    assert count == 1 and stream.closed and ledger.reserved_bytes == 0 and ledger.active_slots == 0
    owner.close()
    assert owner.clean and count == 1


class _IteratorCloseFault:
    """包装真实 scandir 资源，仅在实际 close 后抛注入异常。"""

    def __init__(self, actual: private._ClosableDirectoryIterator, error: BaseException) -> None:
        """保存真实 iterator。参数为 iterator 与错误；无返回；不执行 I/O。"""
        self.actual = actual
        self.error = error
        self.close_calls = 0

    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        """迭代实际目录。无参数；返回真实迭代器；OS 读取错误传播。"""
        return iter(self.actual)

    def close(self) -> None:
        """真实 close 正常执行后报告失败。无参数和返回；原 marker 传播。"""
        self.close_calls += 1
        self.actual.close()
        raise self.error


@pytest.mark.parametrize("control", [False, True])
def test_root_m1_scandir_internal_resource_stays_owned_on_close_error(
    operation: Path,
    monkeypatch: pytest.MonkeyPatch,
    control: bool,
) -> None:
    """scandir 自身内部FD关闭未知也要强持iterator，所有外层FD照常逐一close。参数为根/补丁器/控制选项；无返回；断言失败抛异常。"""
    (operation / "sessions").mkdir(mode=0o700)
    original = os.scandir
    marker = SystemExit() if control else OSError("scandir after close")
    wrappers: list[_IteratorCloseFault] = []

    def scan(fd: int) -> _IteratorCloseFault:
        """只在实际扫描出生后包装 close fault。参数为 fd；返回真实资源包装；OS 错误传播。"""
        wrapped = _IteratorCloseFault(original(fd), marker)
        wrappers.append(wrapped)
        return wrapped

    owner = private._PrivateCleanupOwner()
    monkeypatch.setattr(private.os, "scandir", scan)
    with pytest.raises(type(marker)) as caught:
        private._scan_private_storage(operation, target_ids=frozenset(), max_files=10, max_bytes=10, owner=owner)
    assert caught.value is marker and len(wrappers) == 1 and wrappers[0].close_calls == 1
    assert owner.blocked and not owner.clean
    assert any(
        isinstance(resource, private._PrivateDirectoryScan) and resource.iterator is wrappers[0]
        for resource in owner.resources
    )
    assert not any(isinstance(resource, private._PrivateFD) for resource in owner.resources)
    with pytest.raises(type(marker)) as repeated:
        owner.finish()
    assert repeated.value is marker and wrappers[0].close_calls == 1


@pytest.mark.parametrize("kind", ["ingest", "session"])
def test_root_m2_cleanup_unlink_uses_original_fd_when_root_changes_at_syscall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    """unlink 窗口 root 换 symlink，实际仅删原锚下已知文件，victim 对应文件不动。参数为根/补丁器/种类；无返回；断言失败抛异常。"""
    root = tmp_path / "operation"
    root.mkdir(mode=0o700)
    victim = tmp_path / "victim"
    victim.mkdir(mode=0o700)
    saved = tmp_path / "original"
    if kind == "ingest":
        actual_owner: private._IngestOwner | private._SessionOutputOwner = private._IngestOwner(root, uuid4(), 8)
        path = actual_owner.capture(io.BytesIO(b"data"))
    else:
        actual_owner = private._SessionOutputOwner(root, uuid4(), private._LocalOutputLedger(1, 8, 7))
        path = actual_owner.materialize(actual_owner.reserve(4), b"data")
    relative = path.relative_to(root)
    other = victim / relative
    other.parent.mkdir(mode=0o700, parents=True)
    other.write_bytes(b"outside-preserved")
    other.chmod(0o600)
    original = os.unlink
    injected = False

    def swap_unlink(name: Path | str, *, dir_fd: int | None = None) -> None:
        """在真实 unlink 前替换 root。参数为 leaf 与 fd；无返回；OS 错误传播。"""
        nonlocal injected
        if str(name) == path.name and not injected:
            injected = True
            root.rename(saved)
            root.symlink_to(victim, target_is_directory=True)
            assert dir_fd is not None
        original(name, dir_fd=dir_fd)

    monkeypatch.setattr(private.os, "unlink", swap_unlink)
    with pytest.raises(NativeHistoryError):
        actual_owner.close()
    assert injected and other.read_bytes() == b"outside-preserved"
    assert not (saved / relative).exists()
    assert not actual_owner.clean and actual_owner._fds.blocked
    if isinstance(actual_owner, private._SessionOutputOwner):
        assert actual_owner.ledger.active_slots == 1


def test_private_cleanup_owner_cannot_cross_root(operation: Path, tmp_path: Path) -> None:
    """同 owner 不跨 operation 根，干净空扫描亦有明确根绑定。参数为两个目录；无返回；断言失败抛异常。"""
    owner = private._PrivateCleanupOwner()
    snapshot = private._scan_private_storage(operation, target_ids=frozenset(), max_files=10, max_bytes=10, owner=owner)
    assert owner.clean and not owner.blocked
    other = tmp_path / "other-operation"
    other.mkdir(mode=0o700)
    with pytest.raises(NativeHistoryError):
        private._scan_private_storage(other, target_ids=frozenset(), max_files=10, max_bytes=10, owner=owner)
    private._cleanup_private_storage(snapshot, owner=owner)
    assert owner.clean


@pytest.mark.parametrize("kind", ["fd", "iterator"])
def test_root_m1_control_after_actual_close_before_confirmation_retains_identity(operation: Path, kind: str) -> None:
    """真实 close 返回下一确认行的 control 仍保留原对象，且所有其他出生逐一关闭。参数为根及资源种类；无返回；断言失败抛异常。"""
    owner = private._PrivateCleanupOwner()
    directory = private._open_directory(operation, owner)
    if kind == "fd":
        resource: private._PrivateFD | private._PrivateDirectoryScan = directory.slots[-1]
        selected = private._PrivateFD.close
    else:
        resource = owner.scan(directory.fd)
        selected = private._PrivateDirectoryScan.close
    lines, start = inspect.getsourcelines(selected)
    confirmation = start + next(index for index, line in enumerate(lines) if "self.closed = True" in line)
    marker = GeneratorExit()
    injected = False

    def trace(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """在真实返回后的确认行注入一次 control，不修改资源或账本。参数为 trace 三元组；返回自身；原 marker 传播。"""
        nonlocal injected
        if frame.f_code is selected.__code__ and event == "line" and frame.f_lineno == confirmation and not injected:
            injected = True
            raise marker
        return trace

    sys.settrace(trace)
    try:
        with pytest.raises(GeneratorExit) as caught:
            owner.finish()
    finally:
        sys.settrace(None)
    assert caught.value is marker and injected
    assert resource.close_attempted and not resource.closed and resource.close_error is marker
    assert owner.resources == [resource] and owner.blocked and not owner.clean
    with pytest.raises(GeneratorExit) as repeated:
        owner.finish()
    assert repeated.value is marker


@pytest.mark.parametrize("paired_control", [False, True])
def test_root_m1_cleanup_navigation_parent_close_attempts_every_born_child(
    operation: Path, monkeypatch: pytest.MonkeyPatch, paired_control: bool
) -> None:
    """精确进入真实 cleanup navigation 后注入 parent close 故障，每个已出生 child 均独立终结。参数为根/补丁器/双错选项；无返回；断言失败抛异常。"""
    outputs = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 8, 7))
    leaf = outputs.materialize(outputs.reserve(4), b"data", ".tmp")
    snapshot = _scan(operation, target_ids=frozenset(), max_files=20, max_bytes=20)
    owner = private._PrivateCleanupOwner()
    ordinary = OSError("Root navigation real parent close then error")
    control = GeneratorExit() if paired_control else None
    audit = _FDAudit("sessions", ordinary, second_error=control)
    audit.armed = False
    real_scan = private._scan_private_storage

    def observed_scan(
        operation_root: Path,
        *,
        target_ids: frozenset[UUID],
        max_files: int,
        max_bytes: int,
        owner: private._PrivateCleanupOwner,
    ) -> private._PrivateStorageSnapshot:
        """完整执行真实重扫，返回后才启用 navigation close 故障。参数同 scanner；返回真实快照；实际错误传播。"""
        result = real_scan(operation_root, target_ids=target_ids, max_files=max_files, max_bytes=max_bytes, owner=owner)
        audit.armed = True
        return result

    monkeypatch.setattr(private, "_scan_private_storage", observed_scan)
    monkeypatch.setattr(private.os, "open", audit.open)
    monkeypatch.setattr(private.os, "close", audit.close)
    expected = control if control is not None else ordinary
    try:
        with pytest.raises(type(expected)) as caught:
            private._cleanup_private_storage(snapshot, owner=owner)
        assert caught.value is expected and audit.faulted
        assert all(count == 1 for count in audit.close_attempts.values())
        child_generations = [generation for generation, label in audit.labels.items() if label == leaf.parent.name]
        assert len(child_generations) >= 2 and all(audit.close_attempts[g] == 1 for g in child_generations)
        # 真实文件已在故障前由授权 cleanup unlink；未关闭身份仍由同实际 owner 保留。
        assert not leaf.exists() and not owner.clean and owner.blocked
        assert len(audit.live) == (1 if paired_control else 0)
        assert all(
            any(slot.descriptor == fd for slot in owner.resources if isinstance(slot, private._PrivateFD))
            for fd in audit.live
        )
        before = dict(audit.close_attempts)
        with pytest.raises(type(expected)) as repeated:
            owner.finish()
        assert repeated.value is expected and before == audit.close_attempts
    finally:
        monkeypatch.setattr(private.os, "open", audit.real_open)
        monkeypatch.setattr(private.os, "close", audit.real_close)
        audit.cleanup_probe_fds()


@pytest.mark.parametrize("boundary", ["constructor_return", "caller_return"])
def test_stream_true_buffer_birth_is_owned_before_any_return_control(operation: Path, boundary: str) -> None:
    """真实 buffer 初始化成功后到 caller 返回间的 control 不丢失实际 stream，关闭只退一次。参数为根及实际边界；无返回；断言失败抛异常。"""
    owner = private._SessionOutputOwner(operation, uuid4(), private._LocalOutputLedger(1, 8, 7))
    reservation = owner.reserve(4)
    selected = (
        private._OwnedBytesIO.__init__ if boundary == "constructor_return" else private._SessionOutputOwner.open_bytes
    )
    return_offset = next(i.offset for i in dis.get_instructions(selected) if i.opname == "RETURN_VALUE")
    marker = GeneratorExit()
    injected = False

    def trace(frame: FrameType, event: str, arg: None) -> TraceFunction | None:
        """仅在真实 buffer 已出生的返回 opcode 注入 control，不替换初始化。参数为 trace 三元组；返回自身；原 marker 传播。"""
        nonlocal injected
        if frame.f_code is selected.__code__:
            frame.f_trace_opcodes = True
            if event == "opcode" and frame.f_lasti == return_offset and not injected:
                injected = True
                raise marker
        return trace

    sys.settrace(trace)
    try:
        with pytest.raises(GeneratorExit) as caught:
            owner.open_bytes(reservation, b"data")
    finally:
        sys.settrace(None)
    assert injected and caught.value is marker and len(owner._streams) == 1
    actual = owner._streams[0]
    assert actual.getvalue() == b"data" and reservation._born and not actual.closed
    assert owner.ledger.reserved_bytes == 5 and owner.ledger.active_slots == 1
    owner.close()
    assert actual.closed and owner.clean and owner.ledger.reserved_bytes == 0 and owner.ledger.active_slots == 0
    actual.close()
    owner.close()
    assert owner.clean and owner.ledger.reserved_bytes == 0
