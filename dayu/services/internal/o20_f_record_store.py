"""独立F有限POSIX候选包算法；只信任调用方提供的owner-rootFD。

不认证ACL、来源或部署；G1/G2/G3及正式opener仍未实现。readonly恒UNKNOWN。
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
import re
import stat
from uuid import uuid4
from typing import Literal

from . import o20_f_ipc_codec as c

_FILE_MODE = 0o400
_DIRECTORY_MODE = 0o700
_CHUNK = 65536
_ORIGIN_MAX = 65536
_ITEM_MAX = 16777216
_TEMP = re.compile(r'\.(.+)\.tmp-([0-9a-f]{32})')
_UUID = re.compile(r'[0-9a-f]{32}')
_VERSION = re.compile(r'[1-9][0-9]{0,18}')
_INTENT = re.compile(r'[0-9a-f]{64}')


@dataclass(frozen=True, slots=True)
class OriginItemBytesV1:
    """一个封闭材料引用的未认证原文。"""
    role: c.OriginRole
    index: int
    raw: bytes


@dataclass(frozen=True, slots=True)
class OriginBundleCandidateV1:
    """canonical清单及全声明材料，不含路径/许可或回调。"""
    manifest_bytes: bytes
    items: tuple[OriginItemBytesV1, ...]


@dataclass(frozen=True, slots=True)
class FileFailureV1:
    """真实阶段、相对名字与原异常对象，不用implicit context充当secondary。"""
    phase: c.ErrorPhase
    relative_name: str
    error: BaseException


class CandidateReadErrorV1(Exception):
    """有限候选失败，put同样使用；原primary/secondary及实际named观察显式保留。"""
    def __init__(self, reason: c.ErrorReason, named: c.NamedFinalObservation,
                 primary: FileFailureV1, secondary: tuple[FileFailureV1, ...] = ()) -> None:
        """参数为封闭错误/实际观察/原异常；返回异常载体；不授来源或耐久成功。"""
        super().__init__(reason.name)
        self.reason = reason
        self.phase = primary.phase
        self.errno = primary.error.errno if isinstance(primary.error, OSError) else None
        self.named_final_observation = named
        self.primary = primary
        self.secondary = secondary


class _Violation(Exception):
    """本算法的封闭候选规则拒绝。"""
    def __init__(self, reason: c.ErrorReason) -> None:
        """参数为封闭原因；返回规则异常；不附候选敏感内容。"""
        super().__init__(reason.name)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _Directory:
    """本操作拥有的目录FD与其父命名绑定；root来自调用方的dup而非path opener。"""
    fd: int
    parent_fd: int | None
    name: str
    initial: c.Stat9V1


class _Operation:
    """单次有限FS操作资源/首错账本，无任意动作或恢复回调。"""
    def __init__(self) -> None:
        """无参数；初始化UNKNOWN及空owned目录；不访问FS。"""
        self.directories: list[_Directory] = []
        self.owned: list[int] = []
        self.errors: list[FileFailureV1] = []
        self.phase = c.ErrorPhase.ORIGIN
        self.name = ''
        self.reason = c.ErrorReason.PUBLICATION_UNKNOWN
        self.named = c.NamedFinalObservation.UNKNOWN

    def add(self, error: BaseException) -> None:
        """参数为真实错误；保留首原因与有序原对象；无返回或原对象替换。"""
        if isinstance(error, CandidateReadErrorV1):
            if self.errors and self.errors[0] is error.primary: return
            if not self.errors:
                self.reason, self.named = error.reason, error.named_final_observation
            self.errors.extend([error.primary, *error.secondary]); return
        if not self.errors:
            if isinstance(error, _Violation): self.reason = error.reason
            elif isinstance(error, c.CandidateCodecError):
                self.reason = c.ErrorReason.ORIGIN_INVALID if self.phase == c.ErrorPhase.ORIGIN else c.ErrorReason.SOURCE_INTEGRITY
        self.errors.append(FileFailureV1(self.phase, self.name, error))

    def close(self, fd: int) -> None:
        """参数为本操作FD；独立close并记secondary；不关闭调用方rootFD。"""
        try: os.close(fd)
        except BaseException as error: self.add(error)

    def finish(self) -> None:
        """无参数；有错抛显式首错载体；成功返回空，绝不自动修复或重试。"""
        if self.errors:
            raise CandidateReadErrorV1(self.reason, self.named, self.errors[0], tuple(self.errors[1:])) from self.errors[0].error


def _stat9(info: os.stat_result) -> c.Stat9V1:
    """参数为实际stat；返回无损九整数；非法类型沿codec抛错。"""
    return c.Stat9V1(info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
                     info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _identity(info: c.Stat9V1) -> tuple[int, int, int, int, int]:
    """参数为stat9；返回稳定身份5；无副作用或异常。"""
    return info.dev, info.ino, info.uid, info.gid, info.mode


def _check(info: c.Stat9V1, directory: bool) -> None:
    """参数为实际stat9/目录标志；返回空；owner/type/mode/nlink异常拒绝，不认证ACL。"""
    if not directory and stat.S_ISREG(info.mode) and info.nlink == 2:
        raise _Violation(c.ErrorReason.INCOMPLETE)
    valid_type = stat.S_ISDIR(info.mode) if directory else stat.S_ISREG(info.mode)
    if (not valid_type or info.uid != os.getuid() or stat.S_IMODE(info.mode) != (_DIRECTORY_MODE if directory else _FILE_MODE)
            or (not directory and info.nlink != 1)):
        raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)


def _components(parent: c.BusinessParentV1) -> tuple[str, str, str, str]:
    """参数为精确原父键；返回唯一K路径；非法原字段抛codec错误，job不另开槽。"""
    if type(parent) is not c.BusinessParentV1: raise c.CandidateCodecError('exact parent required')
    parent.__post_init__()
    return parent.tenant_id.hex, parent.invocation_id.hex, str(parent.invocation_version), parent.intent_sha256.hex()


def _item_name(reference: c.ItemRefV1) -> str:
    """参数为封闭role/index；返回固定六位文件名；坏字段抛codec错误。"""
    reference.__post_init__()
    return f'{reference.role.value}-{reference.index:06d}.raw'


def _valid_item(name: str) -> bool:
    """参数为单个名字；返回是否封闭角色合法索引；不读取FS或接受caller路径。"""
    for role in c.OriginRole:
        prefix = role.value + '-'
        if name.startswith(prefix) and name.endswith('.raw'):
            number = name[len(prefix):-4]
            if len(number) != 6 or not number.isascii() or not number.isdigit(): return False
            index = int(number)
            if role is c.OriginRole.DEFINER_WRAPPER: return index in (1, 2, 3)
            if role in (c.OriginRole.HOST_INSTALL, c.OriginRole.HISTORY_CLOSURE): return 0 <= index < 256
            return index == 0
    return False


def _namespace(fd: int, layer: int, expected: set[str] | None = None) -> None:
    """参数为受限目录FD/层次/声明集合；核固定namespace及保留temp，拒foreign，不读temp内容。"""
    finals: set[str] = set()
    for name in os.listdir(fd):
        info = _stat9(os.stat(name, dir_fd=fd, follow_symlinks=False))
        if layer < 4:
            pattern = _VERSION if layer == 2 else (_INTENT if layer == 3 else _UUID)
            if (pattern.fullmatch(name) is None or (layer in (0, 1) and int(name, 16) == 0)
                    or (layer == 2 and int(name) > (1 << 63) - 1)):
                raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
            _check(info, True)
            continue
        match = _TEMP.fullmatch(name)
        if match is not None:
            owner = match.group(1)
            legal = owner in ('origin.json', 'proof.f') if layer == 4 else _valid_item(owner)
            if (not legal or not stat.S_ISREG(info.mode) or info.uid != os.getuid()
                    or stat.S_IMODE(info.mode) not in (0o600, _FILE_MODE) or info.nlink not in (1, 2)):
                raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
            continue
        if layer == 4 and name == 'items': _check(info, True)
        elif (layer == 4 and name in ('origin.json', 'proof.f')) or (layer == 5 and _valid_item(name)):
            _check(info, False); finals.add(name)
        else: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    if expected is not None and finals != expected:
        raise _Violation(c.ErrorReason.INCOMPLETE if finals < expected else c.ErrorReason.SOURCE_INTEGRITY)


def _root(operation: _Operation, root_fd: int) -> int:
    """参数为操作/rootFD；dup后登记本操作所有权；错误不接管调用方FD。"""
    fd = os.dup(root_fd)
    operation.owned.append(fd)
    operation.directories.append(_Directory(fd, None, '', _stat9(os.fstat(fd))))
    _check(operation.directories[-1].initial, True)
    return fd


def _child(operation: _Operation, parent_fd: int, name: str, create: bool) -> tuple[int, bool]:
    """参数为held父FD/固定子名/创建标志；返回owned子FD与新建事实；collision不重绑。"""
    made = False
    operation.phase = c.ErrorPhase.PARENT; operation.name = name
    before = _stat9(os.fstat(parent_fd))
    if create:
        try:
            os.mkdir(name, _DIRECTORY_MODE, dir_fd=parent_fd)
        except FileExistsError: pass
        else:
            made = True
            os.fsync(parent_fd)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    operation.owned.append(fd)
    info = _stat9(os.fstat(fd))
    operation.directories.append(_Directory(fd, parent_fd, name, info))
    _check(info, True)
    if (_stat9(os.stat(name, dir_fd=parent_fd, follow_symlinks=False)) != info
            or _identity(before) != _identity(_stat9(os.fstat(parent_fd)))):
        raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    if made: os.fsync(fd)
    return fd, made


def _walk(operation: _Operation, root_fd: int, parent: c.BusinessParentV1, create: bool) -> tuple[int, bool]:
    """参数为rootFD/父键/创建标志；返回K目录FD与其新建事实；只走固定四层。"""
    fd = _root(operation, root_fd); made = False
    for layer, name in enumerate(_components(parent)):
        _namespace(fd, layer)
        fd, made = _child(operation, fd, name, create)
    _namespace(fd, 4)
    return fd, made


def _bindings(operation: _Operation, readonly: bool) -> None:
    """参数为本次held目录/只读标志；核持续FD和named身份；漂移拒绝不修复。"""
    for directory in operation.directories:
        now = _stat9(os.fstat(directory.fd)); _check(now, True)
        if _identity(now) != _identity(directory.initial) or (readonly and now != directory.initial):
            raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
        if directory.parent_fd is not None and _stat9(os.stat(directory.name, dir_fd=directory.parent_fd, follow_symlinks=False)) != now:
            raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)


def _once(operation: _Operation, fd: int, name: str, maximum: int) -> tuple[bytes, c.StableReadFactsV1]:
    """参数为held父FD/固定名/cap；返回一次真实独立open事实；读取和close首错不互盖。"""
    operation.phase = c.ErrorPhase.READBACK; operation.name = name
    before = _stat9(os.stat(name, dir_fd=fd, follow_symlinks=False)); _check(before, False)
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    raw = b''; fact: c.StableReadFactsV1 | None = None
    try:
        start = _stat9(os.fstat(opened)); _check(start, False)
        if start.size > maximum: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
        pieces: list[bytes] = []; count = 0
        while count <= maximum:
            piece = os.read(opened, min(_CHUNK, maximum + 1 - count))
            if not piece: break
            pieces.append(piece); count += len(piece)
        raw = b''.join(pieces)
        end = _stat9(os.fstat(opened)); named = _stat9(os.stat(name, dir_fd=fd, follow_symlinks=False))
        fact = c.StableReadFactsV1(before, start, end, named, len(raw), sha256(raw).digest())
        if len(raw) > maximum: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    except BaseException as error: operation.add(error)
    operation.close(opened); operation.finish()
    assert fact is not None
    if _stat9(os.stat(name, dir_fd=fd, follow_symlinks=False)) != fact.named_after:
        raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    return raw, fact


def _twice(operation: _Operation, fd: int, name: str, maximum: int,
           kind: Literal['ORIGIN', 'ITEM', 'PROOF'], ref: c.ItemRefV1 | None = None) -> tuple[bytes, c.CandidateFileReadFactsV1]:
    """参数为固定文件/cap/角色；两次真正独立open同bytes/stat才返事实；不以dup/seek代替。"""
    raw, first = _once(operation, fd, name, maximum)
    second_raw, second = _once(operation, fd, name, maximum)
    if raw != second_raw: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    return raw, c.CandidateFileReadFactsV1(kind, ref, first, second)


def _presence(fd: int, name: str) -> bool:
    """参数为heldFD/固定名；返回实际lstat存在性；仅ENOENT作absent，其余异常透传。"""
    try: os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError: return False
    return True


def _observe(
    operation: _Operation, leaf: int, parent: c.BusinessParentV1,
    definition_wrappers: list[bytes] | None = None,
) -> c.OpaqueObservedCandidateV1:
    """参数为held K目录/父键；完整只读包与双open事实相干才返回UNKNOWN；缺/不稳抛错。"""
    has_f = _presence(leaf, 'proof.f'); has_origin = _presence(leaf, 'origin.json')
    operation.named = c.NamedFinalObservation.PRESENT if has_f else c.NamedFinalObservation.ABSENT
    if not has_f and not has_origin: raise _Violation(c.ErrorReason.MISSING)
    if not has_f or not has_origin: raise _Violation(c.ErrorReason.INCOMPLETE)
    origin_raw, origin_fact = _twice(operation, leaf, 'origin.json', _ORIGIN_MAX, 'ORIGIN')
    operation.phase = c.ErrorPhase.ORIGIN
    manifest = c.decode_origin_manifest_v1(origin_raw)
    operation.phase = c.ErrorPhase.READBACK
    if manifest.parent != parent: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    items, _ = _child(operation, leaf, 'items', False)
    _namespace(items, 5, {_item_name(item.ref) for item in manifest.items})
    files = [(leaf, 'origin.json', origin_fact)]
    for item in manifest.items:
        retain = definition_wrappers is not None and item.ref.role is c.OriginRole.DEFINER_WRAPPER
        name = _item_name(item.ref)
        item_raw, item_fact = _twice(
            operation, items, name, c.WRAPPER_MAX_BYTES if retain else _ITEM_MAX, 'ITEM', item.ref,
        )
        if retain and definition_wrappers is not None:
            definition_wrappers.append(item_raw)
        files.append((items, name, item_fact))
    f, f_fact = _twice(operation, leaf, 'proof.f', c.F_MAX_BYTES, 'PROOF')
    files.append((leaf, 'proof.f', f_fact))
    _namespace(leaf, 4, {'origin.json', 'proof.f'})
    _namespace(items, 5, {_item_name(item.ref) for item in manifest.items})
    for parent_fd, name, fact in files:
        operation.name = name
        current = _stat9(os.stat(name, dir_fd=parent_fd, follow_symlinks=False))
        if current != fact.open2.named_after:
            raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    return c.OpaqueObservedCandidateV1(
        parent, f, sha256(f).digest(), sha256(origin_raw).digest(), origin_raw,
        tuple(fact for _, _, fact in files),
    )


def _bundle(parent: c.BusinessParentV1, raw_f: bytes, origin: OriginBundleCandidateV1) -> c.OriginManifestCandidateV1:
    """参数为父键/F/全声明材料；返回同包候选声明；错对应/预算抛codec错误，不授G2资格。"""
    if type(origin) is not OriginBundleCandidateV1: raise c.CandidateCodecError('exact bundle required')
    _components(parent)
    manifest = c.decode_origin_manifest_v1(origin.manifest_bytes)
    if (manifest.parent != parent or type(raw_f) is not bytes or not 1 <= len(raw_f) <= c.F_MAX_BYTES
            or manifest.f_byte_count != len(raw_f) or manifest.f_transport_sha256 != sha256(raw_f).digest()
            or type(origin.items) is not tuple or len(origin.items) != len(manifest.items)):
        raise c.CandidateCodecError('candidate package mismatch')
    for item, declared in zip(origin.items, manifest.items, strict=True):
        if (type(item) is not OriginItemBytesV1 or type(item.raw) is not bytes
                or c.ItemRefV1(item.role, item.index) != declared.ref or len(item.raw) != declared.byte_count
                or sha256(item.raw).digest() != declared.raw_sha256):
            raise c.CandidateCodecError('candidate declared bytes/order mismatch')
    return manifest


def _publish(operation: _Operation, parent_fd: int, name: str, raw: bytes) -> bool:
    """参数为held目录/合法finalleaf/原bytes；返回本次新建否；全部屏障/成功自有temp清理，不覆盖。"""
    operation.phase = c.ErrorPhase.TEMP; operation.name = name
    temporary = '.' + name + '.tmp-' + uuid4().hex
    operation.name = temporary
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd)
    try:
        offset = 0
        while offset < len(raw):
            count = os.write(fd, raw[offset:])
            if count <= 0: raise OSError('zero write')
            offset += count
        if os.fstat(fd).st_size != len(raw): raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
        os.fchmod(fd, _FILE_MODE); os.fsync(fd)
    except BaseException as error: operation.add(error)
    operation.close(fd); operation.finish()
    written, _ = _twice(operation, parent_fd, temporary, max(len(raw), 1), 'ORIGIN')
    if written != raw: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    operation.phase = c.ErrorPhase.CLAIM
    made = True
    try: os.link(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
    except FileExistsError:
        made = False
        existing, _ = _twice(operation, parent_fd, name, max(len(raw), 1), 'ORIGIN')
        if existing != raw: raise _Violation(c.ErrorReason.CONFLICT)
        existing_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
        try: os.fsync(existing_fd)
        except BaseException as error: operation.add(error)
        operation.close(existing_fd); operation.finish()
    operation.phase = c.ErrorPhase.PARENT; os.fsync(parent_fd)
    os.unlink(temporary, dir_fd=parent_fd); os.fsync(parent_fd)
    check, _ = _twice(operation, parent_fd, name, max(len(raw), 1), 'ORIGIN')
    if check != raw: raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
    return made


def _close_directories(operation: _Operation) -> None:
    """参数为本操作账本；逆序独立close所有ownedFD，不重复关闭或掩盖首错。"""
    for fd in reversed(operation.owned): operation.close(fd)
    operation.finish()


def _read_candidate(
    root_fd: int, parent: c.BusinessParentV1, definition_wrappers: list[bytes] | None,
) -> c.OpaqueObservedCandidateV1:
    """在调用方持有的可信根下完整冷读候选包。

    不执行mkdir/fsync/unlink/repair/put，不认证ACL、来源或部署。

    Args:
        root_fd: 调用方持有且不由本操作关闭的可信 owner 根目录 FD。
        parent: 用于固定命名空间定位与读回核对的原业务父键。
        definition_wrappers: 可选的原定义 wrapper 收集列表，按声明顺序追加原字节。
    Returns:
        包含原文与文件观察的候选，历史持久性始终为 UNKNOWN。
    Raises:
        CandidateReadErrorV1: 路径、文件、原文、关闭或一致性检查失败，保留原主次错误。
    """
    operation = _Operation(); operation.reason = c.ErrorReason.SOURCE_INTEGRITY
    result: c.OpaqueObservedCandidateV1 | None = None
    try:
        leaf, _ = _walk(operation, root_fd, parent, False)
        result = _observe(operation, leaf, parent, definition_wrappers)
        _bindings(operation, True)
    except FileNotFoundError as error:
        operation.reason = c.ErrorReason.MISSING if not operation.directories or len(operation.directories) < 5 else c.ErrorReason.INCOMPLETE
        operation.add(error)
    except BaseException as error: operation.add(error)
    _close_directories(operation)
    assert result is not None
    return result


def read_candidate_v1(root_fd: int, parent: c.BusinessParentV1) -> c.OpaqueObservedCandidateV1:
    """按原业务父键冷读候选及文件观察。

    Args:
        root_fd: 调用方持有的可信 owner 根目录 FD，本函数不接管其所有权。
        parent: 用于精确定位与读回核对的原业务父键。
    Returns:
        完整候选包的原文与双次打开观察，历史持久性为 UNKNOWN。
    Raises:
        CandidateReadErrorV1: 文件缺失、不稳定、内容不符或操作关闭失败。
    """
    return _read_candidate(root_fd, parent, None)


def read_candidate_with_definition_v1(
    root_fd: int, parent: c.BusinessParentV1,
) -> tuple[c.OpaqueObservedCandidateV1, tuple[bytes, bytes, bytes]]:
    """按同一持有期冷读候选及三条原定义 wrapper。

    Args:
        root_fd: 调用方持有的可信 owner 根目录 FD，本函数不接管其所有权。
        parent: 用于精确定位与读回核对的原业务父键。
    Returns:
        历史持久性为 UNKNOWN 的完整观察，以及每条不超过 WRAPPER_MAX_BYTES 的三条原 wrapper。
    Raises:
        CandidateReadErrorV1: 文件、原文、一致性或关闭检查失败。
        CandidateCodecError: 读回的定义 wrapper 数量不是三条。
    """
    wrappers: list[bytes] = []
    observation = _read_candidate(root_fd, parent, wrappers)
    if len(wrappers) != 3:
        raise c.CandidateCodecError('canonical F definition wrapper count mismatch')
    return observation, (wrappers[0], wrappers[1], wrappers[2])


def store_candidate_once_v1(root_fd: int, parent: c.BusinessParentV1, f_bytes: bytes,
                            origin: OriginBundleCandidateV1) -> c.OpaqueStoredCandidateV1:
    """参数为可信rootFD/原父键/F/全origin；全部自身barriers/close/readback才返本次候选DURABLE。

    不提供opener/CLI/认证或旧partial修复，错误保留所有原件及本次失败temp。
    """
    operation = _Operation(); disposition = c.PublicationDisposition.CREATED_CANDIDATE_DURABLE
    manifest: c.OriginManifestCandidateV1 | None = None
    try:
        manifest = _bundle(parent, f_bytes, origin)
        leaf, new_leaf = _walk(operation, root_fd, parent, True)
        if not new_leaf:
            if not _presence(leaf, 'origin.json') or not _presence(leaf, 'proof.f'):
                raise _Violation(c.ErrorReason.INCOMPLETE)
            existing_origin, _ = _twice(operation, leaf, 'origin.json', _ORIGIN_MAX, 'ORIGIN')
            operation.phase = c.ErrorPhase.ORIGIN
            existing_manifest = c.decode_origin_manifest_v1(existing_origin)
            if _components(existing_manifest.parent) != _components(parent):
                raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
            observed = _observe(operation, leaf, existing_manifest.parent)
            if observed.f_bytes != f_bytes or observed.origin_manifest_bytes != origin.manifest_bytes:
                raise _Violation(c.ErrorReason.CONFLICT)
            for fact, item in zip(observed.read_facts[1:-1], origin.items, strict=True):
                if fact.open1.raw_sha256 != sha256(item.raw).digest(): raise _Violation(c.ErrorReason.CONFLICT)
            disposition = c.PublicationDisposition.EQUAL_CANDIDATE_DURABLE
        items, _ = _child(operation, leaf, 'items', True)
        _namespace(items, 5, set() if new_leaf else {_item_name(item.ref) for item in manifest.items})
        for item in origin.items: _publish(operation, items, _item_name(c.ItemRefV1(item.role, item.index)), item.raw)
        _publish(operation, leaf, 'origin.json', origin.manifest_bytes)
        _publish(operation, leaf, 'proof.f', f_bytes)
        observed = _observe(operation, leaf, parent)
        if observed.f_bytes != f_bytes or observed.origin_manifest_bytes != origin.manifest_bytes:
            raise _Violation(c.ErrorReason.SOURCE_INTEGRITY)
        for directory in reversed(operation.directories): os.fsync(directory.fd)
        _bindings(operation, False)
    except BaseException as error: operation.add(error)
    _close_directories(operation)
    assert manifest is not None
    return c.OpaqueStoredCandidateV1(parent, f_bytes, sha256(f_bytes).digest(), sha256(origin.manifest_bytes).digest(), disposition)
