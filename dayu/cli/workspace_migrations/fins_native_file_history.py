"""在 init 停机排他窗口补齐文件历史格式的显式空字段。"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import uuid
from pathlib import Path

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import NativeFileLocationKind
from dayu.fins.domain.file_metadata import PROCESSED_META_FILENAME, upgrade_file_metadata
from dayu.fins.storage.workspace_migration_fence import acquire_workspace_exclusive_fence

_MARKER = {"schema": "dayu.fins.native-history-format", "version": 1}
_RECOVERY_ROOTS = ("repo_batches", "repo_backups", "remote_ops")


def _directory(path: Path) -> bool:
    """验证 owned 目录或确认缺席。

    Args:
        path: 未 resolve 的 owned 路径。
    Returns:
        目录是否存在。
    Raises:
        ValueError: 路径为链接或不是目录。
        OSError: lstat 失败。
    """
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("unsafe_fins_migration_directory")
    return True


def _enumerated_directory(path: Path) -> bool:
    """按真实类型选取枚举层目录，普通文件不属于后代 metadata namespace。

    Args:
        path: ticker 或 document 枚举层直系条目。
    Returns:
        是否为真实目录；普通文件返回假且不读取内容。
    Raises:
        ValueError: 条目为链接或其他不支持的类型。
        OSError: lstat 失败。
    """
    info = path.lstat()
    if stat.S_ISREG(info.st_mode):
        return False
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("unsafe_fins_migration_directory")
    return True


def _file(path: Path, identities: set[tuple[int, int]]) -> bool:
    """验证 owned metadata 文件并拒绝 inode 别名。

    Args:
        path: 精确 metadata 路径。
        identities: 已验证文件身份集合。
    Returns:
        文件是否存在。
    Raises:
        ValueError: 文件类型、硬链接或身份碰撞不合法。
        OSError: lstat 失败。
    """
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    identity = (info.st_dev, info.st_ino)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or identity in identities:
        raise ValueError("unsafe_fins_migration_file")
    identities.add(identity)
    return True


def _collect_documents(
    root: Path, kind: NativeFileLocationKind, identities: set[tuple[int, int]]
) -> list[tuple[Path, NativeFileLocationKind]]:
    """枚举一个 owned 家族的精确 metadata。

    Args:
        root: 家族目录。
        kind: metadata 角色。
        identities: 全局已验证 inode。
    Returns:
        稳定顺序的目标文件。
    Raises:
        ValueError: owned 路径不合法。
        OSError: 枚举失败。
    """
    if not _directory(root):
        return []
    result: list[tuple[Path, NativeFileLocationKind]] = []
    for document in sorted(root.iterdir()):
        if root.name == "filings" and document.name == ".rejections":
            _directory(document)
            continue
        if not _enumerated_directory(document):
            continue
        filename = PROCESSED_META_FILENAME if kind == NativeFileLocationKind.PROCESSED else "meta.json"
        path = document / filename
        if _file(path, identities):
            result.append((path, kind))
    return result


def _select_error(primary: BaseException | None, cleanup: BaseException) -> BaseException:
    """保持原控制流身份并选择清理错误。

    Args:
        primary: 首个业务或控制流错误。
        cleanup: 后续清理错误。
    Returns:
        应传播的原异常对象。
    Raises:
        无。
    """
    control = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)
    if primary is None or (isinstance(cleanup, control) and not isinstance(primary, control)):
        return cleanup
    return primary


def _sync_directory(path: Path) -> None:
    """完整刷新父目录并保留控制流错误。

    Args:
        path: 已存在目录。
    Returns:
        无。
    Raises:
        BaseException: 打开、刷新、关闭或取消失败。
    """
    fd = os.open(path, os.O_RDONLY)
    primary: BaseException | None = None
    try:
        os.fsync(fd)
    except BaseException as error:
        primary = error
    finally:
        try:
            os.close(fd)
        except BaseException as cleanup:
            primary = _select_error(primary, cleanup)
    if primary is not None:
        raise primary


def _atomic_write(path: Path, raw: bytes, mode: int) -> None:
    """以 owned 临时文件原子替换并保留模式。

    Args:
        path: 目标文件。
        raw: 新内容。
        mode: 目标权限。
    Returns:
        无。
    Raises:
        BaseException: 写入、关闭或取消的原异常。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.native-history-{uuid.uuid4().hex}.tmp")
    primary: BaseException | None = None
    try:
        stream = temporary.open("xb")
        try:
            os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException as error:
            primary = error
        finally:
            try:
                stream.close()
            except BaseException as cleanup:
                primary = _select_error(primary, cleanup)
        if primary is not None:
            raise primary
        temporary.replace(path)
        _sync_directory(path.parent)
    except BaseException as error:
        primary = error
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except BaseException as cleanup:
            primary = _select_error(primary, cleanup)
    if primary is not None:
        raise primary


def _marker_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """拒绝 marker 重复键。

    Args:
        pairs: JSON 键值对。
    Returns:
        唯一键字典。
    Raises:
        ValueError: marker 重复字段。
    """
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("invalid_fins_history_marker")
        result[key] = value
    return result


def migrate_fins_native_file_history(base_dir: Path) -> int:
    """在排他 fence 下升级三类文件 metadata 的空历史字段。

    Args:
        base_dir: 已存在工作区根目录。
    Returns:
        实际变化的业务 metadata 文件数，不含 marker。
    Raises:
        OSError: 锁、读取或持久化失败。
        ValueError: namespace、marker 或 recovery 状态不合法。
        NativeHistoryError: metadata 损坏。
    """
    with acquire_workspace_exclusive_fence(base_dir):
        _directory(base_dir)
        dayu = base_dir / ".dayu"
        _directory(dayu)
        for name in _RECOVERY_ROOTS:
            root = dayu / name
            if _directory(root) and next(root.iterdir(), None) is not None:
                raise ValueError("fins_migration_pending_recovery")
        history = dayu / "fins_history"
        _directory(history)
        identities: set[tuple[int, int]] = set()
        marker = history / "format.json"
        marker_exists = _file(marker, identities)
        portfolio = base_dir / "portfolio"
        targets: list[tuple[Path, NativeFileLocationKind]] = []
        if _directory(portfolio):
            for ticker in sorted(portfolio.iterdir()):
                if not _enumerated_directory(ticker):
                    continue
                for family in ("filings", "materials", "processed"):
                    kind = NativeFileLocationKind.PROCESSED if family == "processed" else NativeFileLocationKind.SOURCE
                    targets.extend(_collect_documents(ticker / family, kind, identities))
                targets.extend(
                    _collect_documents(ticker / "filings" / ".rejections", NativeFileLocationKind.REJECTED, identities)
                )
        if marker_exists:
            try:
                payload = json.loads(marker.read_bytes(), object_pairs_hook=_marker_pairs)
            except (ValueError, UnicodeError) as exc:
                raise ValueError("invalid_fins_history_marker") from exc
            if not isinstance(payload, dict) or payload != _MARKER or type(payload.get("version")) is not int:
                raise ValueError("invalid_fins_history_marker")
        rewritten = 0
        for path, kind in sorted(targets):
            raw, changed = upgrade_file_metadata(path.read_bytes(), location_kind=kind)
            if changed:
                _atomic_write(path, raw, stat.S_IMODE(path.stat().st_mode))
                rewritten += 1
        if not marker_exists:
            _atomic_write(marker, json.dumps(_MARKER, sort_keys=True).encode("utf-8"), 0o600)
        return rewritten
