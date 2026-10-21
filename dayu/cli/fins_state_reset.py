"""在 schema 排他锁内清理可重建状态，原位保留 Fins 历史及 writer 锁。"""

from __future__ import annotations

import shutil
import stat
from enum import Enum
from pathlib import Path
from os import stat_result

from dayu.fins.storage.workspace_migration_fence import (
    acquire_workspace_exclusive_fence,
)

_STATE_ROOT = ".dayu"
_PRESERVED_NAMES = frozenset({"fins_history", "fins_writer.lock", "fins_writer.json"})
_RECOVERY_NAMES = ("repo_batches", "repo_backups", "remote_ops")
_ERROR_PREFIX = "fins_reset:"


class FinsStateResetErrorCode(str, Enum):
    """重置预检可安全公开的有限错误代码。"""

    UNSAFE_STATE_ROOT = "unsafe_state_root"
    RECOVERY_REQUIRED = "recovery_required"


class FinsStateResetError(RuntimeError):
    """不携带原始路径或文件内容的重置错误。"""

    def __init__(self, code: FinsStateResetErrorCode) -> None:
        """构造固定消息。

        Args:
            code: 严格枚举错误代码。
        Returns:
            无。
        Raises:
            TypeError: 传入的代码不是指定枚举。
        """
        if not isinstance(code, FinsStateResetErrorCode):
            raise TypeError("code must be FinsStateResetErrorCode")
        self._code = code
        super().__init__(_ERROR_PREFIX + code.value)

    @property
    def code(self) -> FinsStateResetErrorCode:
        """返回只读错误代码。

        Args:
            无。
        Returns:
            构造时指定的枚举。
        Raises:
            无。
        """
        return self._code


def _optional_lstat(path: Path) -> stat_result | None:
    """读取不跟随链接的身份元数据。

    Args:
        path: 待检查路径。
    Returns:
        元数据，缺席时为 None。
    Raises:
        OSError: 除路径缺席以外的读取错误原样传播。
    """
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _check_recovery_roots(state_root: Path) -> None:
    """在删除前确认全部恢复根均缺席或为空真实目录。

    Args:
        state_root: 已确认的真实状态目录。
    Returns:
        无。
    Raises:
        FinsStateResetError: 恢复根不安全或尚有恢复内容。
        OSError: 文件系统检查失败。
    """
    for name in _RECOVERY_NAMES:
        path = state_root / name
        metadata = _optional_lstat(path)
        if metadata is None:
            continue
        if not stat.S_ISDIR(metadata.st_mode) or next(path.iterdir(), None) is not None:
            raise FinsStateResetError(FinsStateResetErrorCode.RECOVERY_REQUIRED)


def _preflight_children(state_root: Path) -> tuple[tuple[Path, stat_result], ...]:
    """完整核对名称及 nofollow 物理身份，完成后才允许删除。

    Args:
        state_root: 已确认的真实状态目录。
    Returns:
        已预检的普通子项及其元数据。
    Raises:
        FinsStateResetError: 保留名称别名、链接或身份别名出现。
        OSError: 枚举或读取身份失败。
    """
    children = tuple(sorted(state_root.iterdir(), key=lambda path: path.name))
    for child in children:
        if child.name not in _PRESERVED_NAMES and child.name.casefold() in _PRESERVED_NAMES:
            raise FinsStateResetError(FinsStateResetErrorCode.UNSAFE_STATE_ROOT)
    identities: set[tuple[int, int]] = set()
    for name in sorted(_PRESERVED_NAMES):
        metadata = _optional_lstat(state_root / name)
        if metadata is not None:
            if stat.S_ISLNK(metadata.st_mode):
                raise FinsStateResetError(FinsStateResetErrorCode.UNSAFE_STATE_ROOT)
            identities.add((metadata.st_dev, metadata.st_ino))
    ordinary: list[tuple[Path, stat_result]] = []
    for child in children:
        if child.name in _PRESERVED_NAMES:
            continue
        metadata = child.lstat()
        if (metadata.st_dev, metadata.st_ino) in identities:
            raise FinsStateResetError(FinsStateResetErrorCode.UNSAFE_STATE_ROOT)
        ordinary.append((child, metadata))
    return tuple(ordinary)


def clear_resettable_dayu_state(*, workspace_root: Path) -> bool:
    """取得 schema EX 后预检并清理普通状态子项。

    Args:
        workspace_root: 已存在的工作区根目录。
    Returns:
        实际删除至少一个普通直接子项时返回 True。
    Raises:
        FinsStateResetError: 状态根、保留项或恢复根未通过安全预检。
        WorkspaceFenceError: schema 排他锁不可取得或平台不支持。
        OSError: 元数据读取或删除失败时原样传播。
    """
    canonical_root = workspace_root.resolve()
    with acquire_workspace_exclusive_fence(canonical_root):
        state_root = canonical_root / _STATE_ROOT
        metadata = _optional_lstat(state_root)
        if metadata is None:
            return False
        if not stat.S_ISDIR(metadata.st_mode):
            raise FinsStateResetError(FinsStateResetErrorCode.UNSAFE_STATE_ROOT)
        _check_recovery_roots(state_root)
        children = _preflight_children(state_root)
        for child, child_metadata in children:
            if stat.S_ISDIR(child_metadata.st_mode):
                shutil.rmtree(child)
            else:
                child.unlink()
        return bool(children)
