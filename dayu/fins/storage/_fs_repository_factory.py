"""文件系统窄仓储共享 core 构造辅助。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ._fs_storage_core import FsStorageCore
from .file_store import FileStore
from .native_history_journal import NativeHistoryJournalStore
from .writer_lease import WriterLease
from .s3_file_store import S3FileStore
from dayu.fins.domain.file_history import NativeHistoryPolicy


@dataclass(frozen=True)
class _FsRepositorySet:
    """共享文件系统仓储 core 集合。

    该对象仅用于具体实现装配阶段，避免多个窄仓储各自创建独立的
    私有文件系统存储 core，从而破坏同一工作区内的 batch/cache 共享语义。
    """

    core: FsStorageCore


def build_fs_repository_set(
    *,
    workspace_root: Path,
    file_store: Optional[FileStore] = None,
    repository_set: Optional[_FsRepositorySet] = None,
    create_directories: bool = True,
    native_history_policy: NativeHistoryPolicy | None = None,
    native_writer_lease: WriterLease | None = None,
) -> _FsRepositorySet:
    """构建共享文件系统仓储 core 集合。

    Args:
        workspace_root: 工作区根目录。
        file_store: 可选文件存储实现。
        repository_set: 可选已存在的共享集合；传入时直接复用。
        create_directories: 是否在初始化时创建仓储根目录。
        native_history_policy: 显式当前策略。
        native_writer_lease: 实际 writer lease。

    Returns:
        共享文件系统仓储 core 集合。

    Raises:
        ValueError: ``file_store`` 与 ``repository_set`` 同时传入时抛出。
        OSError: 仓储初始化失败时抛出。
    """

    if repository_set is not None:
        if file_store is not None or native_history_policy is not None or native_writer_lease is not None:
            raise ValueError("file_store 与 repository_set 互斥，只能传一个")
        return repository_set
    core = FsStorageCore(
        workspace_root=workspace_root,
        file_store=file_store,
        create_directories=create_directories,
        native_history_policy=native_history_policy,
        native_writer_lease=native_writer_lease,
    )
    if native_history_policy is not None and native_writer_lease is not None:
        assert isinstance(file_store, S3FileStore)
        client, _ = file_store._require_native_history()
        native_writer_lease._bind_native_core(
            workspace_root, core=core, policy=native_history_policy, store=file_store, client=client
        )
    if create_directories and native_history_policy is not None:
        core._native_operation_ids = core._scan_native_operation_ids()
        if core._native_operation_ids:
            classification = NativeHistoryJournalStore(workspace_root, native_history_policy, create_directories=False)
            for operation_id in sorted(core._native_operation_ids):
                classification.read_operation(operation_id)
    if create_directories and native_history_policy is None:
        core.ensure_batch_recovery()
    return _FsRepositorySet(
        core=core,
    )
