"""同 core 原生历史装配与固定 writer bundle 的私有类型。"""

from __future__ import annotations

import asyncio
import hashlib
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from uuid import uuid4
from typing import TYPE_CHECKING, Protocol
from contextlib import contextmanager
from collections.abc import Iterator
from uuid import UUID

from dayu.fins.domain.file_history import (
    CopiedNativeObject,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryOperationV1,
    NativeHistoryPolicy,
    NativePublishIntent,
    NativeTargetState,
    StagedNativeObject,
    NativeMetadataManifestEntry,
)
from .native_history_journal import NativeHistoryJournalStore
from .native_history_records import NativeHistoryRecordStore
from .s3_native_versions import _validate_publication_policies
from .s3_file_store import S3FileStore
from .writer_lease import WriterLease

if TYPE_CHECKING:
    from ._fs_storage_infra import _FsStorageInfra


_FS_CHUNK_BYTES = 65536


class _NativeRecoveryAdmission(Enum):
    """稳定 set 交付与真正可写阶段分开记录。"""

    REQUIRED = "REQUIRED"
    INITIALIZING_WRITERS = "INITIALIZING_WRITERS"
    RUNNING = "RUNNING"
    PENDING = "PENDING"
    READY = "READY"
    BLOCKED = "BLOCKED"


class _NativePreDispatchRetentionRejected(Exception):
    """将纯截止拒绝与已写 dispatch 后的未知失败区分。"""

    def __init__(self, error: NativeHistoryError) -> None:
        """保留原 typed 异常实例。参数为原拒绝；无返回；无额外异常。"""
        self.error = error
        super().__init__(str(error))


@dataclass(frozen=True, slots=True)
class _NativeWriterBundle:
    """首次 non-dry scheduler 出生并固定的 writer 执行身份。"""

    core: _FsStorageInfra
    lease: WriterLease
    policy: NativeHistoryPolicy
    store: S3FileStore
    records: NativeHistoryRecordStore
    journal: NativeHistoryJournalStore


@dataclass(slots=True)
class _NativeWriterBootstrap:
    """True constructor 前已由 core 强持的初始化根。"""

    core: _FsStorageInfra
    lease: WriterLease
    policy: NativeHistoryPolicy
    store: S3FileStore
    phase: str = "ANCHOR"
    records_slot: NativeHistoryRecordStore | None = None
    journal_slot: NativeHistoryJournalStore | None = None
    candidate_bundle: _NativeWriterBundle | None = None


@dataclass(slots=True)
class _NativePublicationOwner:
    """原策略准备、dispatch 与真实单次结果的短期 owner。"""

    bundle: _NativeWriterBundle
    expected: NativeHistoryOperationV1 | None = None
    original_policy: NativeHistoryPolicy | None = None
    target: NativePublishIntent | None = None
    result: StagedNativeObject | CopiedNativeObject | None = None

    def prepare(self, expected: NativeHistoryOperationV1, target_id: UUID) -> None:
        """从实际 journal/S1 取得 P1，全部纯准入先于 dispatch marker。

        Args:
            expected: 完整真实 operation。
            target_id: 单一目标。
        Returns:
            无。
        Raises:
            NativeHistoryError: 身份、期限、当前容量或旧槽不合法。
        """
        self.bundle.core._require_native_journal_owner(self.bundle.journal)
        if self.expected is not None:
            raise NativeHistoryConflict()
        fresh, original, _ = self.bundle.journal._read_budget_context(expected)
        target = next((v for v in fresh.targets if v.target_id == target_id), None)
        if target is None or target.target_state not in {NativeTargetState.PREPARED, NativeTargetState.STAGED}:
            raise NativeHistoryConflict()
        _validate_publication_policies(original, self.bundle.policy, target)
        if datetime.now(UTC) >= target.retain_until.astimezone(UTC):
            raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)
        if len(fresh.targets) + len(fresh.delete_targets) > min(
            original.max_operation_targets, self.bundle.policy.max_operation_targets
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
        self.expected, self.original_policy, self.target = fresh, original, target
        self.result = None


@dataclass(slots=True)
class _NativeFsDescriptor:
    """实际FD出生后即登记的单次关闭进度。"""

    descriptor: int | None = None
    attempted: bool = False
    closed: bool = False


class _NativeFsIterator(Protocol):
    """实际scandir资源的窄接口。"""

    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        """返回实际目录项。无参数；返回iterator；读取错误传播。"""
        ...

    def close(self) -> None:
        """关闭实际资源。无参数和返回；未知传播。"""
        ...


@dataclass(slots=True)
class _NativeFsScan:
    """scandir出生前即进入强槽。"""

    iterator: _NativeFsIterator | None = None
    attempted: bool = False
    closed: bool = False


class _NativeFsOwner:
    """core强持的固定workspace文件系统操作owner，所有相对IO锚定实际FD。"""

    def __init__(self, workspace: Path) -> None:
        """只绑定workspace不出生FD。参数为实际workspace；无返回；无异常。"""
        self.workspace = workspace
        self._slots: list[_NativeFsDescriptor] = []
        self._directories: dict[Path, tuple[int, tuple[int, int, int, int]]] = {}
        self._scans: list[_NativeFsScan] = []
        self._ancestors: list[tuple[int, int | None, str, tuple[int, int, int, int]]] = []
        self._temporary_paths: list[Path] = []
        self._directory_births: list[Path] = []
        self.blocked = False

    @property
    def clean(self) -> bool:
        """实际所有FD均关闭后为真。无参数；返回状态；无异常。"""
        return (
            not self.blocked
            and all(slot.closed for slot in self._slots)
            and all(slot.closed or slot.iterator is None for slot in self._scans)
        )

    def _open(self, path: Path | str, flags: int, mode: int = 0o600, *, dir_fd: int | None = None) -> int:
        """open前登记资源槽。参数为固定路径/标志/权限/parentFD；返回实际FD；未知保留birth槽。"""
        slot = _NativeFsDescriptor()
        self._slots.append(slot)
        try:
            slot.descriptor = os.open(path, flags, mode, dir_fd=dir_fd)
            return slot.descriptor
        except BaseException:
            self.blocked = True
            raise

    def close(self, descriptor: int) -> None:
        """关闭实际FD至多一次。参数为FD；无返回；未知永久保留slot。"""
        slot = next((slot for slot in self._slots if slot.descriptor == descriptor and not slot.closed), None)
        if slot is None or slot.attempted:
            raise NativeHistoryConflict()
        slot.attempted = True
        try:
            os.close(descriptor)
            slot.closed = True
        except BaseException:
            self.blocked = True
            raise

    @contextmanager
    def scan(self, descriptor: int) -> Iterator[_NativeFsIterator]:
        """scandir出生前强持，未知close不重试。参数为固定FD；返回iterator；主control优先。"""
        slot = _NativeFsScan()
        self._scans.append(slot)
        primary: BaseException | None = None
        try:
            slot.iterator = os.scandir(descriptor)
            yield slot.iterator
        except BaseException as error:
            primary = error
        try:
            self._close_scan(slot)
        except BaseException as cleanup:
            if primary is None or (
                not isinstance(primary, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
                and isinstance(cleanup, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
            ):
                primary = cleanup
        if primary is not None:
            raise primary

    def _close_scan(self, slot: _NativeFsScan) -> None:
        """关闭本次真实scan至多一次。参数为原槽；无返回；未知保留。"""
        if slot.iterator is None or slot.closed or slot.attempted:
            return
        slot.attempted = True
        try:
            slot.iterator.close()
            slot.closed = True
        except BaseException:
            self.blocked = True
            raise

    def finish(self) -> None:
        """逐个尝试全部未关闭FD并保留首control。无参数和返回；关闭失败不重试。"""
        primary: BaseException | None = None
        for scan in reversed(self._scans):
            try:
                self._close_scan(scan)
            except BaseException as error:
                if primary is None or (
                    not isinstance(primary, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
                    and isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
                ):
                    primary = error
        for slot in reversed(self._slots):
            if slot.attempted or slot.descriptor is None:
                continue
            try:
                self.close(slot.descriptor)
            except BaseException as error:
                if primary is None or (
                    not isinstance(primary, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
                    and isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))
                ):
                    primary = error
        if primary is not None:
            raise primary
        if not self.clean:
            raise NativeHistoryConflict()

    def directory(self, path: Path, *, create: bool = False, mode: int = 0o755) -> int:
        """从固定workspace逐级nofollow锚定目录。参数为路径/是否创建/权限；返回FD；漂移拒绝。"""
        if self.blocked:
            raise NativeHistoryConflict()
        try:
            parts = path.relative_to(self.workspace).parts
        except ValueError as error:
            raise NativeHistoryConflict() from error
        if any(part in {".", ".."} for part in parts):
            raise NativeHistoryConflict()
        if self.workspace not in self._directories:
            parent: int | None = None
            for component in ("/", *self.workspace.parts[1:]):
                descriptor = self._open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                identity = _native_anchor_identity(os.fstat(descriptor))
                self._ancestors.append((descriptor, parent, component, identity))
                parent = descriptor
                self.check()
            self._directories[self.workspace] = self._ancestors[-1][0], _native_directory_identity(
                os.fstat(self._ancestors[-1][0])
            )
        current_path = self.workspace
        current = self._directories[current_path][0]
        self.check()
        for part in parts:
            next_path = current_path / part
            if next_path not in self._directories:
                if create:
                    try:
                        self._directory_births.append(next_path)
                        os.mkdir(part, mode, dir_fd=current)
                        os.fsync(current)
                    except FileExistsError:
                        pass
                descriptor = self._open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
                self._directories[next_path] = descriptor, _native_directory_identity(os.fstat(descriptor))
            current_path = next_path
            current = self._directories[next_path][0]
            self.check()
        return current

    def check(self) -> None:
        """每次mutation前核整个已锚定名字链。无参数和返回；同名替换或链接拒绝。"""
        for descriptor, parent, name, identity in self._ancestors:
            if (
                _native_anchor_identity(os.fstat(descriptor)) != identity
                or _native_anchor_identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != identity
            ):
                raise NativeHistoryConflict()
        for path, (descriptor, identity) in self._directories.items():
            if _native_directory_identity(os.fstat(descriptor)) != identity:
                raise NativeHistoryConflict()
            if path == self.workspace:
                named = os.fstat(self._ancestors[-1][0])
            else:
                parent = self._directories.get(path.parent)
                if parent is None:
                    raise NativeHistoryConflict()
                named = os.stat(path.name, dir_fd=parent[0], follow_symlinks=False)
            if _native_directory_identity(named) != identity:
                raise NativeHistoryConflict()

    def read(self, path: Path, cap: int) -> bytes:
        """相对固定parent有界读regular文件。参数为路径/上限；返回bytes；未知强持FD。"""
        parent = self.directory(path.parent)
        self.check()
        descriptor = self._open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_size > cap:
            raise NativeHistoryConflict()
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(_FS_CHUNK_BYTES, cap - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            chunks.append(chunk)
        if _native_stat_identity(os.fstat(descriptor)) != _native_stat_identity(info) or _native_stat_identity(
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        ) != _native_stat_identity(info):
            raise NativeHistoryConflict()
        self.close(descriptor)
        self.check()
        return b"".join(chunks)

    def write(self, path: Path, raw: bytes, *, mode: int = 0o600) -> None:
        """固定parent下temp/fsync/replace写入。参数为路径/bytes/权限；无返回；任何未知保留。"""
        parent = self.directory(path.parent, create=True)
        self.check()
        temporary = f".{path.name}.{uuid4().hex}.tmp"
        self._temporary_paths.append(path.parent / temporary)
        descriptor = self._open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=parent)
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0:
                raise OSError("native metadata write incomplete")
            offset += written
        os.fsync(descriptor)
        self.close(descriptor)
        self.check()
        os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
        self._temporary_paths.remove(path.parent / temporary)
        os.fsync(parent)
        self.check()

    def sync(self, path: Path) -> None:
        """确认固定目录耐久。参数为路径；无返回；FD由本owner最终关闭。"""
        descriptor = self.directory(path)
        self.check()
        os.fsync(descriptor)
        self.check()

    def rename(self, source: Path, destination: Path) -> None:
        """在真实固定parent之间rename，不跟随被换祖先。参数为两固定路径；无返回；漂移拒绝。"""
        before = self.directory(source.parent)
        after = self.directory(destination.parent)
        self.check()
        source_stat = os.stat(source.name, dir_fd=before, follow_symlinks=False)
        if not stat.S_ISDIR(source_stat.st_mode):
            raise NativeHistoryConflict()
        try:
            os.stat(destination.name, dir_fd=after, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise NativeHistoryConflict()
        os.rename(source.name, destination.name, src_dir_fd=before, dst_dir_fd=after)
        os.fsync(before)
        os.fsync(after)
        if _native_directory_identity(
            os.stat(destination.name, dir_fd=after, follow_symlinks=False)
        ) != _native_directory_identity(source_stat):
            raise NativeHistoryConflict()
        renamed = {
            destination / path.relative_to(source): value
            for path, value in self._directories.items()
            if path == source or source in path.parents
        }
        self._directories = {
            path: value for path, value in self._directories.items() if path != source and source not in path.parents
        }
        self._directories.update(renamed)
        self.check()


def _native_anchor_identity(value: os.stat_result) -> tuple[int, int, int, int]:
    """公共祖先只核实际目录身份。参数为stat；返回身份；非目录拒绝。"""
    if not stat.S_ISDIR(value.st_mode):
        raise NativeHistoryConflict()
    return value.st_dev, value.st_ino, value.st_uid, value.st_mode


def _native_directory_identity(value: os.stat_result) -> tuple[int, int, int, int]:
    """核固定目录身份，不把自身子项变化当漂移。参数为stat；返回身份；非目录拒绝。"""
    if not stat.S_ISDIR(value.st_mode) or value.st_uid != os.getuid():
        raise NativeHistoryConflict()
    return value.st_dev, value.st_ino, value.st_uid, value.st_mode


def _native_stat_identity(value: os.stat_result) -> tuple[int, int, int, int, int, int, int, int]:
    """忽略读取引发atime而核文件不变身份。参数为stat；返回元组；无异常。"""
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_nlink,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _native_tree_manifest(
    root: Path, *, max_files: int, max_bytes: int, owner: _NativeFsOwner
) -> tuple[NativeMetadataManifestEntry, ...]:
    """固定FD锚下完整扫描全部文件。参数为固定根/节点与字节限额/owner；返回manifest；未知拒绝。"""
    pending = [(root, "")]
    entries: list[NativeMetadataManifestEntry] = []
    count = 0
    total = 0
    while pending:
        directory, relative = pending.pop()
        descriptor = owner.directory(directory)
        with owner.scan(descriptor) as scan:
            for child in scan:
                count += 1
                if count > max_files:
                    raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
                name = f"{relative}/{child.name}" if relative else child.name
                info = child.stat(follow_symlinks=False)
                path = directory / child.name
                if stat.S_ISDIR(info.st_mode):
                    pending.append((path, name))
                elif stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1:
                    if info.st_size > max_bytes - total:
                        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
                    raw = owner.read(path, min(info.st_size, max_bytes - total))
                    if len(raw) != info.st_size:
                        raise NativeHistoryConflict()
                    entries.append(NativeMetadataManifestEntry(name, len(raw), hashlib.sha256(raw).hexdigest()))
                    total += len(raw)
                else:
                    raise NativeHistoryConflict()
        owner.check()
    return tuple(sorted(entries, key=lambda entry: entry.relative_path.encode("utf-8")))


def _remove_native_tree(
    root: Path,
    expected: tuple[NativeMetadataManifestEntry, ...],
    *,
    max_nodes: int,
    max_bytes: int,
    owner: _NativeFsOwner,
    partial: bool = False,
) -> None:
    """预检全树后按实际parentFD删已知节点。参数含固定根/完整允许manifest/额度/owner/子集许可；无返回；未知拒绝。"""
    parent = owner.directory(root.parent)
    try:
        os.stat(root.name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    actual = _native_tree_manifest(root, max_files=max_nodes, max_bytes=max_bytes, owner=owner)
    allowed_files = {entry.relative_path: entry for entry in expected}
    if any(allowed_files.get(entry.relative_path) != entry for entry in actual) or (not partial and actual != expected):
        raise NativeHistoryConflict()
    allowed_dirs = {
        "",
        "filings",
        "materials",
        "processed",
        "metadata",
        "metadata/filings",
        "metadata/materials",
        "metadata/processed",
    }
    for entry in expected:
        parts = entry.relative_path.split("/")
        allowed_dirs.update("/".join(parts[:index]) for index in range(1, len(parts)))
    pending = [(root, "")]
    directories: list[Path] = []
    files: list[tuple[Path, tuple[int, int, int, int, int, int, int, int]]] = []
    while pending:
        directory, relative = pending.pop()
        descriptor = owner.directory(directory)
        directories.append(directory)
        with owner.scan(descriptor) as scan:
            for child in scan:
                path = directory / child.name
                name = f"{relative}/{child.name}" if relative else child.name
                info = child.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    if name not in allowed_dirs:
                        raise NativeHistoryConflict()
                    pending.append((path, name))
                else:
                    if name not in allowed_files or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise NativeHistoryConflict()
                    files.append((path, _native_stat_identity(info)))
                if len(files) + len(directories) + len(pending) > max_nodes:
                    raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    for path, identity in files:
        descriptor = owner.directory(path.parent)
        owner.check()
        if _native_stat_identity(os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)) != identity:
            raise NativeHistoryConflict()
        os.unlink(path.name, dir_fd=descriptor)
        os.fsync(descriptor)
    # 被删目录先从检查集合撤销，实际FD仍由owner强持直到正常close。
    for directory in reversed(directories):
        descriptor = owner.directory(directory.parent)
        owner.check()
        os.rmdir(directory.name, dir_fd=descriptor)
        owner._directories.pop(directory, None)
        os.fsync(descriptor)
