"""迁移信任锚的文件边界。提交顺序和锚内容由控制面调用方核对。"""

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import stat
from uuid import uuid4

from dayu.investment.storage.db import PlatformMigrationAdmissionError

_REQUIRED = "MIGRATION_AUTHORITY_ANCHOR_REQUIRED"
_PUBLICATION_UNCONFIRMED = "MIGRATION_AUTHORITY_ANCHOR_PUBLICATION_UNCONFIRMED"
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_PARENT_MODE = 0o700
_FILE_MODE = 0o600
_MAX_BYTES = 65_536


def _inode(info: os.stat_result) -> tuple[int, int]:
    """提取用于比较文件身份的两个字段。

    Args:
        info: 文件或目录的属性快照。

    Returns:
        设备号和 inode 号。

    Raises:
        无。
    """
    return info.st_dev, info.st_ino


def _open_parent(path: Path) -> int:
    """从根目录逐段以 no-follow 打开，返回直属目录描述符。"""
    descriptor = os.open("/", _DIRECTORY_FLAGS)
    try:
        for part in path.parts[1:-1]:
            previous = descriptor
            descriptor = os.open(part, _DIRECTORY_FLAGS, dir_fd=previous)
            os.close(previous)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _check_parent(info: os.stat_result, owner: int) -> None:
    """检查直属目录的类型、权限和所有者。

    Args:
        info: 从目录描述符读取的属性。
        owner: 所需的有效系统 UID。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 目录属性不符合信任锚合同。
    """
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != _PARENT_MODE or info.st_uid != owner:
        raise PlatformMigrationAdmissionError(_REQUIRED)


def _check_file(info: os.stat_result, owner: int) -> None:
    """检查信任锚文件的类型、权限、所有者和链接数。

    Args:
        info: 文件属性快照。
        owner: 所需的有效系统 UID。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 文件属性不符合信任锚合同。
    """
    if (
        not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != _FILE_MODE
        or info.st_uid != owner or info.st_nlink != 1
    ):
        raise PlatformMigrationAdmissionError(_REQUIRED)


def _write_all(descriptor: int, payload: bytes) -> None:
    """向已打开的独占文件写入全部字节。

    Args:
        descriptor: 调用方持有的可写文件描述符。
        payload: 待发布的完整字节。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 写入未继续推进。
        OSError: 底层写入失败。
    """
    pending = memoryview(payload)
    while pending:
        written = os.write(descriptor, pending)
        if written <= 0:
            raise PlatformMigrationAdmissionError(_REQUIRED)
        pending = pending[written:]


class AuthorityAnchorFile:
    """只在上下文内可用的文件引用，绑定直属目录身份与有效 UID。"""

    def __init__(self, path: Path, descriptor: int, owner: int) -> None:
        """绑定配置路径、直属目录描述符和有效 UID。

        Args:
            path: 已核验的锚配置路径。
            descriptor: 直属目录描述符，由当前实例负责关闭。
            owner: 当前操作的有效系统 UID。

        Returns:
            无。

        Raises:
            无。
        """
        self._path = path
        self._descriptor: int | None = descriptor
        self._owner = owner

    def _parent(self) -> int:
        """验证 FD 仍对应配置路径和可信直属目录。"""
        descriptor = self._descriptor
        if descriptor is None or os.geteuid() != self._owner:
            raise PlatformMigrationAdmissionError(_REQUIRED)
        original = os.fstat(descriptor)
        _check_parent(original, self._owner)
        current_descriptor = _open_parent(self._path)
        try:
            current = os.fstat(current_descriptor)
            _check_parent(current, self._owner)
            if _inode(current) != _inode(original):
                raise PlatformMigrationAdmissionError(_REQUIRED)
        finally:
            os.close(current_descriptor)
        return descriptor

    def _close(self) -> None:
        """关闭并清除当前实例持有的目录描述符。

        Args:
            无。

        Returns:
            无。

        Raises:
            OSError: 底层关闭失败。
        """
        descriptor = self._descriptor
        self._descriptor = None
        if descriptor is not None:
            os.close(descriptor)

    def ensure_absent(self) -> None:
        """确认最终文件名空缺，保留任何已存在对象。"""
        try:
            parent = self._parent()
            try:
                os.stat(self._path.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return
        except OSError:
            raise PlatformMigrationAdmissionError(_REQUIRED) from None
        raise PlatformMigrationAdmissionError(_REQUIRED)

    def publish(self, payload: bytes) -> None:
        """以独占名字发布完整字节并同步文件与目录，保留已存在对象。"""
        if type(payload) is not bytes or not 0 < len(payload) <= _MAX_BYTES:
            raise PlatformMigrationAdmissionError(_REQUIRED)
        linked = False
        try:
            parent = self._parent()
            temporary = f".migration-authority-{uuid4().hex}.tmp"
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, _FILE_MODE, dir_fd=parent,
            )
            created: os.stat_result | None = None
            try:
                created = os.fstat(descriptor)
                os.fchmod(descriptor, _FILE_MODE)
                _check_file(os.fstat(descriptor), self._owner)
                _write_all(descriptor, payload)
                os.fsync(descriptor)
                if self._parent() != parent:
                    raise PlatformMigrationAdmissionError(_REQUIRED)
                source = os.stat(temporary, dir_fd=parent, follow_symlinks=False)
                _check_file(source, self._owner)
                if _inode(source) != _inode(created):
                    raise PlatformMigrationAdmissionError(_REQUIRED)
                os.link(temporary, self._path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                linked = True
            finally:
                try:
                    if created is not None:
                        try:
                            source = os.stat(temporary, dir_fd=parent, follow_symlinks=False)
                        except FileNotFoundError:
                            pass
                        else:
                            if _inode(source) == _inode(created):
                                os.unlink(temporary, dir_fd=parent)
                finally:
                    os.close(descriptor)
            os.fsync(parent)
            if created is None or self._read(expected_inode=_inode(created)) != payload:
                raise PlatformMigrationAdmissionError(_REQUIRED)
        except (OSError, PlatformMigrationAdmissionError):
            # 目标名已出现时，保留其身份并明确区分发布未获确认。
            diagnostic = _PUBLICATION_UNCONFIRMED if linked else _REQUIRED
            raise PlatformMigrationAdmissionError(diagnostic) from None

    def read(self) -> bytes:
        """同步并读取同一 inode 的有界字节，要求文件属性稳定。"""
        return self._read(expected_inode=None)

    def _read(self, *, expected_inode: tuple[int, int] | None) -> bytes:
        """以绑定目录读取并同步同一文件，随后再次核对属性。

        Args:
            expected_inode: 发布时必须匹配的设备号和 inode 号。独立读取传入空值。

        Returns:
            已核对且长度受限的完整文件字节。

        Raises:
            PlatformMigrationAdmissionError: 文件属性漂移、内容超限或文件操作失败。
        """
        try:
            parent = self._parent()
            descriptor = os.open(
                self._path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent,
            )
            try:
                opened = os.fstat(descriptor)
                _check_file(opened, self._owner)
                if (expected_inode is not None and _inode(opened) != expected_inode) or not (
                    0 < opened.st_size <= _MAX_BYTES
                ):
                    raise PlatformMigrationAdmissionError(_REQUIRED)
                contents = bytearray()
                while len(contents) <= _MAX_BYTES:
                    chunk = os.read(descriptor, _MAX_BYTES + 1 - len(contents))
                    if not chunk:
                        break
                    contents.extend(chunk)
                # 先同步同一 inode 及其目录，再核对最终名字与字节身份。
                # 若先前发布同步失败，读取也必须在同步成功后才返回。
                os.fsync(descriptor)
                os.fsync(parent)
                self._parent()
                finished = os.fstat(descriptor)
                named = os.stat(self._path.name, dir_fd=parent, follow_symlinks=False)
                _check_file(finished, self._owner)
                _check_file(named, self._owner)
                if (
                    _inode(opened) != _inode(named) or len(contents) != opened.st_size
                    or (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
                    != (finished.st_size, finished.st_mtime_ns, finished.st_ctime_ns)
                    or (named.st_size, named.st_mtime_ns, named.st_ctime_ns)
                    != (finished.st_size, finished.st_mtime_ns, finished.st_ctime_ns)
                ):
                    raise PlatformMigrationAdmissionError(_REQUIRED)
                return bytes(contents)
            finally:
                os.close(descriptor)
        except OSError:
            raise PlatformMigrationAdmissionError(_REQUIRED) from None


@contextmanager
def open_authority_anchor(path: Path) -> Iterator[AuthorityAnchorFile]:
    """打开受信直属目录并持有至退出上下文，拒绝非绝对路径及软链。"""
    if not path.is_absolute() or path.anchor != "/" or not path.name or ".." in path.parts or "\x00" in str(path):
        raise PlatformMigrationAdmissionError(_REQUIRED)
    try:
        descriptor = _open_parent(path)
        try:
            owner = os.geteuid()
            _check_parent(os.fstat(descriptor), owner)
        except BaseException:
            os.close(descriptor)
            raise
    except (OSError, ValueError):
        raise PlatformMigrationAdmissionError(_REQUIRED) from None

    anchor = AuthorityAnchorFile(path, descriptor, owner)
    try:
        yield anchor
    except BaseException:
        try:
            anchor._close()
        except OSError:
            pass
        raise
    else:
        try:
            anchor._close()
        except OSError:
            raise PlatformMigrationAdmissionError(_REQUIRED) from None
