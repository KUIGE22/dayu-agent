"""原生历史 operation 的私有临时资源、有界扫描及本地输出额度。

调用方持有实际 core guard，并负责单 ingest、单 session 的登记。本模块只管理
固定 operation 根内的资源；远端读取额度不参与本地资源的退款。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator, Protocol
from threading import RLock
from uuid import UUID, uuid4

from dayu.fins.domain.file_history import NativeHistoryError, NativeHistoryErrorCode

_MAX_I64 = (1 << 63) - 1
_DIRECTORY_MODE = 0o700
_FILE_MODE = 0o600
_SUFFIX_BYTES = 64
_UUID_TEXT_LENGTH = 36
_CHUNK_BYTES = 65536
_MAX_PATH_COMPONENTS = 64
_INGEST = "ingest"
_SESSIONS = "sessions"
_TEMP_SUFFIX = ".tmp"
_NOFOLLOW = os.O_NOFOLLOW
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | _NOFOLLOW
_CONTROL_ERRORS = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)


def _failure(code: NativeHistoryErrorCode = NativeHistoryErrorCode.CLEANUP_INCOMPLETE) -> NativeHistoryError:
    """构造固定安全错误。参数为错误码；返回异常；本函数不抛异常。"""
    return NativeHistoryError(code)


def _select_error(primary: BaseException | None, following: BaseException) -> BaseException:
    """保留首个错误及控制流身份。参数为已有及后续错误；返回应传播错误；不抛异常。"""
    if primary is None or isinstance(following, _CONTROL_ERRORS) and not isinstance(primary, _CONTROL_ERRORS):
        return following
    return primary


def _positive_limit(value: int) -> None:
    """验证有限正整数。参数为上限；无返回；非法值抛 ValueError。"""
    if type(value) is not int or value <= 0 or value > _MAX_I64:
        raise ValueError("资源上限必须为正的有界整数")


def _validate_suffix(suffix: str | None) -> str:
    """校验单叶后缀。参数为可空后缀；返回规范字符串；非法值抛 ValueError。"""
    value = "" if suffix is None else suffix
    if not isinstance(value, str):
        raise ValueError("无效临时文件后缀")
    try:
        valid = len(value.encode("utf-8")) <= _SUFFIX_BYTES
    except UnicodeError as error:
        raise ValueError("无效临时文件后缀") from error
    if not valid or value in (".", "..") or any(c in "/\\\x00" or ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("无效临时文件后缀")
    return value


def _canonical_uuid(text: str) -> UUID:
    """校验规范 UUID 文本。参数为文本；返回 UUID；非规范形式抛清理错误。"""
    try:
        value = UUID(text)
    except ValueError as error:
        raise _failure() from error
    if str(value) != text:
        raise _failure()
    return value


def _validate_stat(info: os.stat_result, directory: bool) -> None:
    """验证私有节点。参数为 stat 与目录类型；无返回；身份或权限不符抛清理错误。"""
    expected = _DIRECTORY_MODE if directory else _FILE_MODE
    kind_ok = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not kind_ok or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != expected:
        raise _failure()


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """提取删除所需身份。参数为 stat；返回设备、inode、类型等固定信息；不抛异常。"""
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink, info.st_size


class _PrivateFD:
    """一个实际 fd 的关闭状态；unknown 身份永不靠二次 close 修补。"""

    def __init__(self) -> None:
        """预先登记未出生槽。无参数和返回；不执行 I/O。"""
        self.descriptor: int | None = None
        self.close_attempted = False
        self.closed = False
        self.close_error: BaseException | None = None

    @property
    def fd(self) -> int:
        """取得实际活 fd。无参数；返回 fd；未出生或已关闭抛清理错误。"""
        if self.descriptor is None or self.closed or self.close_attempted:
            raise _failure()
        return self.descriptor

    def close(self) -> None:
        """每次出生仅尝试一次真实关闭。无参数和返回；未知时重抛原对象而不重试 OS close。"""
        if self.descriptor is None or self.closed:
            return
        if self.close_attempted:
            if self.close_error is not None:
                raise self.close_error
            raise _failure()
        try:
            self.close_attempted = True
            os.close(self.descriptor)
            self.closed = True
        except BaseException as error:
            self.close_error = error
            raise


class _ClosableDirectoryIterator(Protocol):
    """目录扫描的实际关闭协议，避免对未知类型或反射放宽边界。"""

    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        """返回目录条目迭代器。无参数；返回 typed iterator；OS 读取错误传播。"""
        ...

    def close(self) -> None:
        """关闭实际目录扫描。无参数和返回；关闭错误传播。"""
        ...


class _PrivateDirectoryScan:
    """scandir 的实际内部资源也先登记，关闭未知时由同 owner 强持。"""

    def __init__(self) -> None:
        """建立未出生槽。无参数和返回；不执行 I/O。"""
        self.iterator: _ClosableDirectoryIterator | None = None
        self.close_attempted = False
        self.closed = False
        self.close_error: BaseException | None = None

    def close(self) -> None:
        """对已出生 iterator 仅尝试一次 close。无参数和返回；错误原对象保留。"""
        if self.iterator is None or self.closed:
            return
        if self.close_attempted:
            if self.close_error is not None:
                raise self.close_error
            raise _failure()
        try:
            self.close_attempted = True
            self.iterator.close()
            self.closed = True
        except BaseException as error:
            self.close_error = error
            raise


class _PrivateFDOwner:
    """在 FD/iterator 出生前登记槽，逐资源关闭并强持所有未知结果。"""

    def __init__(self) -> None:
        """建立空 owner。无参数和返回；不执行 I/O。"""
        self.resources: list[_PrivateFD | _PrivateDirectoryScan] = []
        self.directory_births: list[_PrivateDirectoryBirth] = []
        self.namespace_error: BaseException | None = None

    @property
    def blocked(self) -> bool:
        """返回是否存在已尝试却未确认关闭的资源。无参数；返回 bool；不抛异常。"""
        return self.namespace_error is not None or any(
            slot.close_attempted and not slot.closed for slot in self.resources
        )

    @property
    def clean(self) -> bool:
        """返回全部出生资源均正常关闭。无参数；返回 bool；不抛异常。"""
        return self.namespace_error is None and all(
            slot.closed
            or (isinstance(slot, _PrivateFD) and slot.descriptor is None)
            or (isinstance(slot, _PrivateDirectoryScan) and slot.iterator is None)
            for slot in self.resources
        )

    def open(self, path: Path | str, flags: int, mode: int = _FILE_MODE, *, dir_fd: int | None = None) -> _PrivateFD:
        """先登记再打开。参数为固定路径、flags、mode 与可选父 fd；返回实际槽；OS 原异常传播。"""
        if self.blocked:
            self.finish()
        slot = _PrivateFD()
        self.resources.append(slot)
        slot.descriptor = os.open(path, flags, mode, dir_fd=dir_fd)
        return slot

    def scan(self, fd: int) -> _PrivateDirectoryScan:
        """先登记再创建目录迭代器。参数为活 fd；返回实际槽；OS 原异常传播。"""
        slot = _PrivateDirectoryScan()
        self.resources.append(slot)
        slot.iterator = os.scandir(fd)
        return slot

    def finish(self, primary: BaseException | None = None) -> None:
        """逐一尝试所有未关资源，不重试 unknown。参数为原主异常；无返回；控制优先且原对象传播。"""
        error = primary
        if self.namespace_error is not None:
            error = _select_error(error, self.namespace_error)
        for slot in reversed(self.resources):
            try:
                slot.close()
            except BaseException as caught:
                error = _select_error(error, caught)
        # 成功关闭的槽不无限积累；unknown 槽和原异常由 caller 已登记的 owner 强持。
        self.resources[:] = [
            slot
            for slot in self.resources
            if not slot.closed
            and not (isinstance(slot, _PrivateFD) and slot.descriptor is None)
            and not (isinstance(slot, _PrivateDirectoryScan) and slot.iterator is None)
        ]
        if error is not None:
            raise error


class _PrivateCleanupOwner(_PrivateFDOwner):
    """core 在首次扫描前强持的清理 owner；同一 owner 不能跨 operation 根。"""

    def __init__(self) -> None:
        """建立零 I/O 清理 owner。无参数和返回；不抛异常。"""
        super().__init__()
        self.operation_root: Path | None = None

    def bind(self, root: Path) -> None:
        """绑定唯一固定根。参数为受锁 operation 根；无返回；错绑或未知资源拒绝。"""
        if self.operation_root is not None and self.operation_root != root:
            raise _failure()
        self.operation_root = root
        if self.blocked:
            self.finish()


@dataclass
class _PrivateDirectoryBirth:
    """目录创建调用前登记的实际 parent FD 锚与叶名。"""

    parent: _AnchoredDirectory
    name: str
    created: bool | None = None
    confirmed: bool = False


class _AnchoredDirectory:
    """连续持有并核验从绝对根到目标的 nofollow FD 链。"""

    def __init__(self, owner: _PrivateFDOwner, slots: tuple[_PrivateFD, ...], names: tuple[str, ...]) -> None:
        """保存实际链。参数为 owner、各层槽与各叶名；无返回；不执行 I/O。"""
        self.owner = owner
        self.slots = slots
        self.names = names
        self.identities = tuple(_identity(os.fstat(slot.fd))[:4] for slot in slots)

    @property
    def fd(self) -> int:
        """返回已出生目标目录 fd。无参数；返回 fd；未知/已关拒绝。"""
        return self.slots[-1].fd

    def verify(self) -> None:
        """在 mutation 前核整个 parent/name→child 链。无参数和返回；漂移永久阻断 owner 并抛原异常。"""
        try:
            for index, name in enumerate(self.names):
                info = os.stat(name, dir_fd=self.slots[index].fd, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or _identity(info)[:4] != self.identities[index + 1]:
                    raise _failure()
            if _identity(os.fstat(self.fd))[:4] != self.identities[-1]:
                raise _failure()
        except BaseException as error:
            self.owner.namespace_error = _select_error(self.owner.namespace_error, error)
            raise

    def child(self, name: str) -> _AnchoredDirectory:
        """从固定父 fd nofollow 打开一层。参数为单叶名；返回新锚；身份/OS 错误传播。"""
        self.verify()
        slot = self.owner.open(name, _DIRECTORY_FLAGS, dir_fd=self.fd)
        _validate_stat(os.fstat(slot.fd), True)
        result = _AnchoredDirectory(self.owner, self.slots + (slot,), self.names + (name,))
        result.verify()
        return result

    def ensure_child(self, name: str, *, reuse: bool = True) -> _AnchoredDirectory:
        """在已锚定父 fd 下创建私有目录。参数为单叶名与是否允许既存；返回锚；创建未知永久阻断。"""
        self.verify()
        birth = _PrivateDirectoryBirth(self, name)
        self.owner.directory_births.append(birth)
        try:
            try:
                os.mkdir(name, mode=_DIRECTORY_MODE, dir_fd=self.fd)
                birth.created = True
            except FileExistsError:
                birth.created = False
                if not reuse:
                    raise
            child = self.child(name)
            os.fsync(self.fd)
            child.verify()
            birth.confirmed = True
            return child
        except BaseException as error:
            self.owner.namespace_error = _select_error(self.owner.namespace_error, error)
            raise


def _open_directory(path: Path, owner: _PrivateFDOwner) -> _AnchoredDirectory:
    """逐层 nofollow 打开绝对路径，全链 FD 在任何 mutation 前已有 owner。

    Args:
        path: 固定绝对私有目录，全部祖先必须为真实目录。
        owner: 调用方已强持的资源 owner。
    Returns:
        连续持有的目录锚。
    Raises:
        BaseException: 访问/身份错误；控制流和关闭错误保留原对象。
    """
    if not path.is_absolute() or len(path.parts) > _MAX_PATH_COMPONENTS:
        raise _failure()
    slots: list[_PrivateFD] = []
    names: list[str] = []
    try:
        slots.append(owner.open(path.anchor, _DIRECTORY_FLAGS))
        for name in path.parts[1:]:
            slots.append(owner.open(name, _DIRECTORY_FLAGS, dir_fd=slots[-1].fd))
            names.append(name)
        _validate_stat(os.fstat(slots[-1].fd), True)
        anchored = _AnchoredDirectory(owner, tuple(slots), tuple(names))
        anchored.verify()
        return anchored
    except BaseException as error:
        owner.finish(error)
        raise


def _sync_directory(path: Path, owner: _PrivateFDOwner) -> None:
    """对固定目录完成耐久和全链关闭。参数为路径及实际 owner；无返回；保留原 I/O/control 身份。"""
    primary: BaseException | None = None
    try:
        anchored = _open_directory(path, owner)
        anchored.verify()
        os.fsync(anchored.fd)
        anchored.verify()
    except BaseException as error:
        primary = error
    owner.finish(primary)


def _ensure_directory(path: Path, owner: _PrivateFDOwner) -> _AnchoredDirectory:
    """先锚定祖先再按 dir_fd 建目录。参数为路径及实际 owner；返回实际子锚；失败保持 birth 证据。"""
    parent = _open_directory(path.parent, owner)
    return parent.ensure_child(path.name)


@dataclass(frozen=True)
class _PrivateNode:
    """扫描得到的精确私有节点身份。"""

    relative: Path
    identity: tuple[int, int, int, int, int, int]
    directory: bool


@dataclass(frozen=True)
class _PrivateStorageSnapshot:
    """完整有界预检结果；不把 G3 absence 当作删除授权。"""

    operation_root: Path
    root_identity: tuple[int, int, int, int, int, int]
    nodes: tuple[_PrivateNode, ...]
    max_files: int
    max_bytes: int
    target_ids: frozenset[UUID]


def _scan_private_storage(
    operation_root: Path,
    *,
    target_ids: frozenset[UUID],
    max_files: int,
    max_bytes: int,
    owner: _PrivateCleanupOwner,
) -> _PrivateStorageSnapshot:
    """按固定 nofollow FD 根完整扫描 ingest/sessions，不猜未知内容的清理权限。

    Args:
        operation_root: 受锁 operation 绝对固定根。
        target_ids: 同 operation 已登记的 ingest 目标。
        max_files: 所有临时节点含目录的扫描上界。
        max_bytes: regular payload 总大小上界。
        owner: core 在调用前强持、供失败后保全全部 FD/iterator 的 owner。
    Returns:
        完整不可变快照；所有本次扫描资源正常关闭后才交付。
    Raises:
        BaseException: 名称、身份、容量、I/O 或控制错误；原对象按控制优先传播。
    """
    _positive_limit(max_files)
    _positive_limit(max_bytes)
    owner.bind(operation_root)
    primary: BaseException | None = None
    root_identity: tuple[int, int, int, int, int, int] | None = None
    try:
        root = _open_directory(operation_root, owner)
        root_identity = _identity(os.fstat(root.fd))
    except BaseException as error:
        primary = error
    owner.finish(primary)
    assert root_identity is not None
    nodes: list[_PrivateNode] = []
    total = 0
    queue: list[tuple[Path, tuple[int, int, int, int, int, int] | None]] = [
        (Path(_INGEST), None),
        (Path(_SESSIONS), None),
    ]
    while queue:
        relative, expected = queue.pop(0)
        primary = None
        try:
            directory = _open_directory(operation_root, owner)
            if _identity(os.fstat(directory.fd))[:4] != root_identity[:4]:
                raise _failure()
            absent = False
            for component in relative.parts:
                try:
                    info = os.stat(component, dir_fd=directory.fd, follow_symlinks=False)
                except FileNotFoundError:
                    if expected is None and len(relative.parts) == 1:
                        absent = True
                        break
                    raise _failure()
                _validate_stat(info, True)
                directory = directory.child(component)
            if not absent:
                info = os.fstat(directory.fd)
                if expected is not None and _identity(info)[:4] != expected[:4]:
                    raise _failure()
                if len(nodes) >= max_files:
                    raise _failure(NativeHistoryErrorCode.CAPACITY)
                nodes.append(_PrivateNode(relative, _identity(info), True))
                scan = owner.scan(directory.fd)
                assert scan.iterator is not None
                for entry in scan.iterator:
                    child = relative / entry.name
                    child_info = entry.stat(follow_symlinks=False)
                    if relative == Path(_SESSIONS):
                        _canonical_uuid(entry.name)
                        _validate_stat(child_info, True)
                        if len(nodes) + len(queue) >= max_files:
                            raise _failure(NativeHistoryErrorCode.CAPACITY)
                        queue.append((child, _identity(child_info)))
                        continue
                    if relative == Path(_INGEST):
                        if not entry.name.endswith(_TEMP_SUFFIX):
                            raise _failure()
                        target = _canonical_uuid(entry.name[: -len(_TEMP_SUFFIX)])
                        if target not in target_ids or any(
                            n.relative.parent == relative for n in nodes if not n.directory
                        ):
                            raise _failure()
                    else:
                        _canonical_uuid(entry.name[:_UUID_TEXT_LENGTH])
                        try:
                            _validate_suffix(entry.name[_UUID_TEXT_LENGTH:])
                        except ValueError as error:
                            raise _failure() from error
                    _validate_stat(child_info, False)
                    if len(nodes) + len(queue) >= max_files or child_info.st_size > max_bytes - total:
                        raise _failure(NativeHistoryErrorCode.CAPACITY)
                    total += child_info.st_size
                    nodes.append(_PrivateNode(child, _identity(child_info), False))
                directory.verify()
        except BaseException as error:
            primary = error
        owner.finish(primary)
    return _PrivateStorageSnapshot(operation_root, root_identity, tuple(nodes), max_files, max_bytes, target_ids)


def _cleanup_private_storage(snapshot: _PrivateStorageSnapshot, *, owner: _PrivateCleanupOwner) -> None:
    """完整预检后通过连续 FD 锚逐文件删除，不重试任何关闭未知的 fd。

    Args:
        snapshot: 同 operation 的完整扫描结果。
        owner: core 预先登记的同清理 owner；异常后由 core 继续强持。
    Returns:
        无；operation 根和正式 body/metadata 不删除。
    Raises:
        BaseException: 未知内容、漂移、unlink/rmdir/fsync/close 或控制错误原对象传播。
    """
    owner.bind(snapshot.operation_root)
    current = _scan_private_storage(
        snapshot.operation_root,
        target_ids=snapshot.target_ids,
        max_files=snapshot.max_files,
        max_bytes=snapshot.max_bytes,
        owner=owner,
    )
    if current.root_identity != snapshot.root_identity or set(current.nodes) != set(snapshot.nodes):
        raise _failure()
    primary: BaseException | None = None
    try:
        root = _open_directory(snapshot.operation_root, owner)
        if _identity(os.fstat(root.fd))[:4] != snapshot.root_identity[:4]:
            raise _failure()
        for node in sorted(snapshot.nodes, key=lambda n: (len(n.relative.parts), not n.directory), reverse=True):
            parent = root
            navigation: list[_AnchoredDirectory] = []
            relative_parent = Path()
            for component in node.relative.parts[:-1]:
                parent = parent.child(component)
                navigation.append(parent)
                relative_parent /= component
                expected = next(item for item in snapshot.nodes if item.relative == relative_parent)
                if _identity(os.fstat(parent.fd))[:4] != expected.identity[:4]:
                    raise _failure()
            parent.verify()
            info = os.stat(node.relative.name, dir_fd=parent.fd, follow_symlinks=False)
            if (_identity(info)[:4] if node.directory else _identity(info)) != (
                node.identity[:4] if node.directory else node.identity
            ):
                raise _failure()
            if node.directory:
                os.rmdir(node.relative.name, dir_fd=parent.fd)
            else:
                os.unlink(node.relative.name, dir_fd=parent.fd)
            parent.verify()
            os.fsync(parent.fd)
            parent.verify()
            # 每层 fd 已在同 owner 中；任何 close 错误仍会逐一处理其余出生槽。
            for anchored in reversed(navigation):
                anchored.slots[-1].close()
        root.verify()
    except BaseException as error:
        primary = error
    owner.finish(primary)


class _OutputReservation:
    """同 ledger 身份登记的一个输出预留，不接受外部完成证明。"""

    def __init__(self, ledger: _LocalOutputLedger, length: int) -> None:
        """登记未出生预留。参数为账本与长度；无返回；仅由账本调用，不执行 I/O。"""
        self._ledger = ledger
        self.length = length
        self._born = False
        self._released = False

    def cancel_unborn(self) -> None:
        """撤回尚无资源的预留。无参数和返回；出生后或重复撤回抛 CONFLICT。"""
        with self._ledger._lock:
            if self._born:
                raise _failure(NativeHistoryErrorCode.CONFLICT)
            self._ledger._release(self)


class _LocalOutputLedger:
    """由短 RLock 保护的 session outstanding 账本，退款不依赖 native guard。"""

    def __init__(self, max_slots: int, max_reserved_bytes: int, max_object_bytes: int) -> None:
        """设定较紧 P1/P2 有限上界。参数为三个上限；无返回；非法值抛 ValueError。"""
        for limit in (max_slots, max_reserved_bytes, max_object_bytes):
            _positive_limit(limit)
        self.max_slots = max_slots
        self.max_reserved_bytes = max_reserved_bytes
        self.max_object_bytes = max_object_bytes
        self._lock = RLock()
        self._reservations: set[_OutputReservation] = set()
        self._reserved_bytes = 0

    @property
    def active_slots(self) -> int:
        """原子读取占用槽数。无参数；返回整数；不执行 I/O。"""
        with self._lock:
            return len(self._reservations)

    @property
    def reserved_bytes(self) -> int:
        """原子读取占用字节。无参数；返回整数；不执行 I/O。"""
        with self._lock:
            return self._reserved_bytes

    def reserve(self, length: int) -> _OutputReservation:
        """在读取前原子收费。参数为可信长度；返回预留；超界抛 CAPACITY。"""
        with self._lock:
            if (
                type(length) is not int
                or length < 0
                or length >= _MAX_I64
                or length > self.max_object_bytes
                or len(self._reservations) >= self.max_slots
                or length + 1 > self.max_reserved_bytes - self._reserved_bytes
            ):
                raise _failure(NativeHistoryErrorCode.CAPACITY)
            reservation = _OutputReservation(self, length)
            self._reservations.add(reservation)
            self._reserved_bytes += length + 1
            return reservation

    def _check(self, reservation: _OutputReservation) -> None:
        """原子核原预留。参数为预留；无返回；错绑或已退抛 CONFLICT。"""
        with self._lock:
            if reservation._ledger is not self or reservation not in self._reservations or reservation._released:
                raise _failure(NativeHistoryErrorCode.CONFLICT)

    def _release(self, reservation: _OutputReservation) -> None:
        """真实资源关闭后短持锁退款一次。参数为原预留；无返回；错绑或重复抛 CONFLICT。"""
        with self._lock:
            self._check(reservation)
            self._reservations.remove(reservation)
            self._reserved_bytes -= reservation.length + 1
            reservation._released = True


class _OwnedBytesIO(io.BytesIO):
    """session 强持、close 序列化且失败不重试不退款的流。"""

    def __init__(
        self, content: bytes, reservation: _OutputReservation, owner: _SessionOutputOwner | None = None
    ) -> None:
        """先向实际 session 强登记再出生 buffer。参数为 bytes、预留和可选 owner；无返回；分配异常保全占用。"""
        self._close_lock = RLock()
        self._reservation = reservation
        self._close_attempted = False
        self._close_failed = False
        self._close_error: BaseException | None = None
        if owner is not None:
            with reservation._ledger._lock:
                reservation._ledger._check(reservation)
                if reservation._born:
                    raise _failure(NativeHistoryErrorCode.CONFLICT)
                owner._streams.append(self)
                reservation._born = True
        super().__init__(content)

    def close(self) -> None:
        """实际 close 正常返回后才短持 ledger 锁退款。无参数和返回；保留原关闭异常，不重试未知。"""
        with self._close_lock:
            if self._reservation._released:
                return
            if self._close_attempted:
                if self._close_error is not None:
                    raise self._close_error
                raise _failure()
            try:
                self._close_attempted = True
                super().close()
                if not self.closed:
                    raise _failure()
                self._reservation._ledger._release(self._reservation)
            except BaseException as error:
                self._close_failed = True
                self._close_error = error
                raise


@dataclass
class _OwnedFile:
    """一个输出文件的原身份、额度及未知 fd 诊断；真实 fd 另由同 _fds 强持。"""

    path: Path
    reservation: _OutputReservation
    identity: tuple[int, int, int, int, int, int] | None = None
    descriptor: int | None = None
    removed: bool = False
    failed: bool = False


def _write_private_file(owned: _OwnedFile, content: bytes, parent: _AnchoredDirectory, owner: _PrivateFDOwner) -> None:
    """在实际 FD 父锚下独占写入并关闭文件。参数为输出、bytes、父锚与 owner；无返回；原异常传播。"""
    parent.verify()
    slot = owner.open(owned.path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, dir_fd=parent.fd)
    owned.descriptor = slot.fd
    primary: BaseException | None = None
    try:
        _validate_stat(os.fstat(slot.fd), False)
        offset = 0
        while offset < len(content):
            parent.verify()
            written = os.write(slot.fd, memoryview(content)[offset:])
            if written <= 0:
                raise _failure()
            offset += written
        os.fsync(slot.fd)
        owned.identity = _identity(os.fstat(slot.fd))
        parent.verify()
    except BaseException as error:
        primary = error
    try:
        slot.close()
    except BaseException as error:
        primary = _select_error(primary, error)
    if slot.closed:
        owned.descriptor = None
    if primary is not None:
        owned.failed = True
        raise primary


class _SessionOutputOwner:
    """session 实际流、文件、目录 birth 和所有 fd 的强 owner。"""

    def __init__(self, operation_root: Path, session_id: UUID, ledger: _LocalOutputLedger) -> None:
        """零 I/O 绑定固定根。参数为根、session UUID 和共享账本；无返回；不出生资源。"""
        self.operation_root = operation_root
        self.session_id = session_id
        self.ledger = ledger
        self.closed = False
        self.clean = False
        self._streams: list[_OwnedBytesIO] = []
        self._files: list[_OwnedFile] = []
        self._failed = False
        self._directory_born = False
        self._fds = _PrivateFDOwner()
        self._root_identity: tuple[int, int, int, int] | None = None
        self._session_identity: tuple[int, int, int, int] | None = None

    @property
    def directory(self) -> Path:
        """返回固定路径。无参数；返回 Path；不执行 I/O。"""
        return self.operation_root / _SESSIONS / str(self.session_id)

    def reserve(self, length: int) -> _OutputReservation:
        """读前收取同一账本额度。参数为可信长度；返回预留；关闭、未知或超额拒绝。"""
        if self.closed or self._failed or self._fds.blocked:
            raise _failure(NativeHistoryErrorCode.CONFLICT)
        return self.ledger.reserve(length)

    def _check(self, reservation: _OutputReservation, content: bytes) -> None:
        """核固定预留和实际长度。参数为预留与数据；无返回；错绑或失效抛 CONFLICT。"""
        self.ledger._check(reservation)
        if (
            self.closed
            or self._failed
            or self._fds.blocked
            or reservation._born
            or type(content) is not bytes
            or len(content) != reservation.length
        ):
            raise _failure(NativeHistoryErrorCode.CONFLICT)

    def _root(self) -> _AnchoredDirectory:
        """重新锚定并匹配本 session 原 operation inode。无参数；返回实际锚；漂移拒绝。"""
        root = _open_directory(self.operation_root, self._fds)
        identity = _identity(os.fstat(root.fd))[:4]
        if self._root_identity is None:
            self._root_identity = identity
        elif self._root_identity != identity:
            raise _failure()
        return root

    def _session(self, root: _AnchoredDirectory) -> _AnchoredDirectory:
        """只打开原 session 目录。参数为原根锚；返回目录锚；目录替换拒绝。"""
        directory = root.child(_SESSIONS).child(str(self.session_id))
        if _identity(os.fstat(directory.fd))[:4] != self._session_identity:
            raise _failure()
        return directory

    def open_bytes(self, reservation: _OutputReservation, content: bytes) -> _OwnedBytesIO:
        """只出生实际流。参数为预留与数据；返回流；分配错误保留占用。"""
        self._check(reservation, content)
        return _OwnedBytesIO(content, reservation, self)

    def materialize(self, reservation: _OutputReservation, content: bytes, suffix: str | None = None) -> Path:
        """全程 FD 锚定创建独立输出。参数为预留、数据、后缀；返回固定路径；失败保全 birth/FD/额度。"""
        ending = _validate_suffix(suffix)
        self._check(reservation, content)
        reservation._born = True
        primary: BaseException | None = None
        path = self.directory / f"{uuid4()}{ending}"
        try:
            root = self._root()
            sessions = root.ensure_child(_SESSIONS)
            if not self._directory_born:
                directory = sessions.ensure_child(str(self.session_id), reuse=False)
                self._directory_born = True
                self._session_identity = _identity(os.fstat(directory.fd))[:4]
            else:
                directory = sessions.child(str(self.session_id))
                if _identity(os.fstat(directory.fd))[:4] != self._session_identity:
                    raise _failure()
            owned = _OwnedFile(path, reservation)
            self._files.append(owned)
            _write_private_file(owned, content, directory, self._fds)
            directory.verify()
            os.fsync(directory.fd)
            directory.verify()
        except BaseException as error:
            primary = error
        try:
            self._fds.finish(primary)
        except BaseException:
            self._failed = True
            raise
        return path

    def close(self) -> None:
        """先失效再逐资源清理；任何未知保留强 owner。无参数和返回；控制优先且原对象传播。"""
        self.closed = True
        error: BaseException | None = None
        for stream in self._streams:
            try:
                stream.close()
            except BaseException as caught:
                error = _select_error(error, caught)
        for owned in self._files:
            if owned.reservation._released or owned.failed:
                continue
            primary: BaseException | None = None
            try:
                directory = self._session(self._root())
                if not owned.removed:
                    directory.verify()
                    try:
                        info = os.stat(owned.path.name, dir_fd=directory.fd, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        _validate_stat(info, False)
                        if _identity(info) != owned.identity:
                            raise _failure()
                        os.unlink(owned.path.name, dir_fd=directory.fd)
                    owned.removed = True
                directory.verify()
                os.fsync(directory.fd)
                directory.verify()
            except BaseException as caught:
                primary = caught
            try:
                self._fds.finish(primary)
                self.ledger._release(owned.reservation)
            except BaseException as caught:
                owned.failed = True
                error = _select_error(error, caught)
        if not self._failed and self.ledger.active_slots == 0 and self._directory_born:
            primary = None
            try:
                root = self._root()
                sessions = root.child(_SESSIONS)
                directory = sessions.child(str(self.session_id))
                if _identity(os.fstat(directory.fd))[:4] != self._session_identity:
                    raise _failure()
                directory.verify()
                os.rmdir(str(self.session_id), dir_fd=sessions.fd)
                sessions.verify()
                os.fsync(sessions.fd)
                sessions.verify()
            except BaseException as caught:
                primary = caught
            try:
                self._fds.finish(primary)
                self._directory_born = False
            except BaseException as caught:
                self._failed = True
                error = _select_error(error, caught)
        try:
            self._fds.finish()
        except BaseException as caught:
            error = _select_error(error, caught)
        self.clean = (
            not self._failed
            and error is None
            and self.ledger.active_slots == 0
            and not self._directory_born
            and self._fds.clean
            and not self._fds.blocked
        )
        if error is not None:
            raise error
        if not self.clean:
            raise _failure()


class _IngestOwner:
    """未知长度输入的单次实际资源 owner；所有路径 mutation 由固定 FD 根锚定。"""

    def __init__(self, operation_root: Path, target_id: UUID, max_object_bytes: int) -> None:
        """零 I/O 绑定。参数为根、目标 UUID 与 M；无返回；非法上限抛 ValueError。"""
        _positive_limit(max_object_bytes)
        self.path = operation_root / _INGEST / f"{target_id}{_TEMP_SUFFIX}"
        self.max_object_bytes = max_object_bytes
        self.closed = False
        self.clean = False
        self._started = False
        self._failed = False
        self._identity: tuple[int, int, int, int, int, int] | None = None
        self._descriptor: int | None = None
        self._byte_length: int | None = None
        self._raw_sha256: str | None = None
        self._fds = _PrivateFDOwner()
        self._root_identity: tuple[int, int, int, int] | None = None
        self._ingest_identity: tuple[int, int, int, int] | None = None

    @property
    def byte_length(self) -> int:
        """返回成功 capture 长度。无参数；返回整数；未成功抛 CONFLICT。"""
        if self._byte_length is None:
            raise _failure(NativeHistoryErrorCode.CONFLICT)
        return self._byte_length

    @property
    def raw_sha256(self) -> str:
        """返回成功 capture 摘要。无参数；返回 SHA256；未成功抛 CONFLICT。"""
        if self._raw_sha256 is None:
            raise _failure(NativeHistoryErrorCode.CONFLICT)
        return self._raw_sha256

    def _root(self) -> _AnchoredDirectory:
        """重开并匹配原 operation inode。无参数；返回根锚；漂移拒绝。"""
        root = _open_directory(self.path.parent.parent, self._fds)
        identity = _identity(os.fstat(root.fd))[:4]
        if self._root_identity is None:
            self._root_identity = identity
        elif self._root_identity != identity:
            raise _failure()
        return root

    def capture(self, stream: BinaryIO) -> Path:
        """在锚定根捕获唯一输入，M+1 真探测。参数为 caller 流；返回耐久副本路径；实际异常原样传播。"""
        if self._started or self.closed:
            raise _failure(NativeHistoryErrorCode.CONFLICT)
        self._started = True
        primary: BaseException | None = None
        slot: _PrivateFD | None = None
        directory: _AnchoredDirectory | None = None
        total = 0
        digest = hashlib.sha256()
        try:
            directory = self._root().ensure_child(_INGEST)
            self._ingest_identity = _identity(os.fstat(directory.fd))[:4]
            directory.verify()
            slot = self._fds.open(self.path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, dir_fd=directory.fd)
            self._descriptor = slot.fd
            _validate_stat(os.fstat(slot.fd), False)
            while True:
                directory.verify()
                requested = min(_CHUNK_BYTES, self.max_object_bytes - total + 1)
                chunk = stream.read(requested)
                if type(chunk) is not bytes:
                    raise _failure(NativeHistoryErrorCode.INVALID_RECORD)
                if not chunk:
                    break
                if len(chunk) > requested or len(chunk) > self.max_object_bytes - total:
                    raise _failure(NativeHistoryErrorCode.CAPACITY)
                offset = 0
                while offset < len(chunk):
                    directory.verify()
                    written = os.write(slot.fd, memoryview(chunk)[offset:])
                    if written <= 0:
                        raise _failure()
                    offset += written
                total += len(chunk)
                digest.update(chunk)
            os.fsync(slot.fd)
        except BaseException as error:
            primary = error
        if slot is not None:
            try:
                self._identity = _identity(os.fstat(slot.fd))
            except BaseException as error:
                self._failed = True
                primary = _select_error(primary, error)
            try:
                slot.close()
            except BaseException as error:
                self._failed = True
                primary = _select_error(primary, error)
            if slot.closed:
                self._descriptor = None
        if primary is None and directory is not None:
            try:
                directory.verify()
                os.fsync(directory.fd)
                directory.verify()
            except BaseException as error:
                primary = error
        self._fds.finish(primary)
        self._byte_length = total
        self._raw_sha256 = digest.hexdigest()
        return self.path

    def close(self) -> None:
        """正式 body 耐久后才清副本。无参数和返回；未知保留强槽，绝不以 identityNone 猜清理完成。"""
        self.closed = True
        if self.clean:
            return
        if self._failed or self._fds.blocked:
            self._fds.finish()
            raise _failure()
        primary: BaseException | None = None
        try:
            if self._identity is not None:
                directory = self._root().child(_INGEST)
                if _identity(os.fstat(directory.fd))[:4] != self._ingest_identity:
                    raise _failure()
                directory.verify()
                try:
                    info = os.stat(self.path.name, dir_fd=directory.fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    _validate_stat(info, False)
                    if _identity(info) != self._identity:
                        raise _failure()
                    os.unlink(self.path.name, dir_fd=directory.fd)
                directory.verify()
                os.fsync(directory.fd)
                directory.verify()
        except BaseException as error:
            primary = error
        self._fds.finish(primary)
        self.clean = self._fds.clean and not self._fds.blocked
