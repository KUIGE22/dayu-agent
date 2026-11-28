"""独立进程持有 Host 回执历史的原生只读文件描述符。"""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import dataclass, field
import errno
import fcntl
import os
import select
import stat
import struct
import sys
from time import monotonic_ns, sleep

_HEADER = struct.Struct(">4sBBQI")
_OPEN = struct.Struct(">32s6Q")
_OPEN_REPLY = struct.Struct(">32sQ")
_SEGMENT = struct.Struct(">Q32sQ")
_U64 = struct.Struct(">Q")
_MAGIC = b"RHS1"
_VERSION = 1
_CONTROL = 4096
_LOCATORS, _BIND, _LOCATORS_OK, _BIND_OK = 6, 7, 135, 136
_BLOCK = 65536
_MAX_ARCHIVE = 1 << 30
_I64_MAX = (1 << 63) - 1
_HOST_FILES = frozenset(("dayu_host.db", "dayu_host.db-wal", "dayu_host.db-shm"))
_JOURNAL = "dayu_host.db-journal"
_ARCHIVE = "operation-receipts-v1"
_HOST_NAMES = _HOST_FILES | {_ARCHIVE}
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_INTEGRITY, _CONTENDED, _RESOURCE, _DEADLINE, _PENDING = range(1, 6)
_RESOURCES = frozenset((errno.ENOMEM, errno.EMFILE, errno.ENFILE))


class _WorkerError(RuntimeError):
    """无原始值的关闭式子进程诊断。"""

    def __init__(self, code: int) -> None:
        """记录固定失败码。

        Args:
            code: 一个 R2 明确准许的失败码。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__()
        self.code = code


def _require(ok: bool) -> None:
    """在原生证据不完整时拒绝。

    Args:
        ok: 实际检查结果。
    Returns:
        无。
    Raises:
        _WorkerError: 证据不合。
    """
    if not ok:
        raise _WorkerError(_INTEGRITY)


def _remaining(deadline: int | None) -> float | None:
    """返回同一单调截止点的剩余秒数。

    Args:
        deadline: 已验证父截止。首帧前由父监管。
    Returns:
        可用于 select 的剩余秒数。
    Raises:
        _WorkerError: 本次操作已过期。
    """
    if deadline is None:
        return None
    remaining = deadline - monotonic_ns()
    if remaining <= 0:
        raise _WorkerError(_DEADLINE)
    return remaining / 1_000_000_000


def _wait(fd: int, *, read: bool, deadline: int | None) -> None:
    """等待匿名管道可读或可写。

    Args:
        fd: 一个已固定的标准匿名管道。
        read: 等待读取端。
        deadline: 本次物理快照原截止。
    Returns:
        无。
    Raises:
        _WorkerError: 到期。
        OSError: 原管道异常。
    """
    incoming, outgoing, _ = select.select([fd] if read else [], [] if read else [fd], [], _remaining(deadline))
    if not (incoming or outgoing):
        raise _WorkerError(_DEADLINE)


def _receive(n: int, deadline: int | None) -> bytes:
    """只为有限控制字段积累原输入。

    Args:
        n: 已验证的控制字节数。
        deadline: 当前截止。
    Returns:
        确切请求字节。
    Raises:
        _WorkerError: 到期或管道被截断。
        OSError: 原读失败。
    """
    raw = bytearray()
    while len(raw) < n:
        _wait(0, read=True, deadline=deadline)
        block = os.read(0, n - len(raw))
        _require(bool(block))
        raw.extend(block)
    return bytes(raw)


def _send(raw: bytes, deadline: int | None) -> None:
    """在截止内传递一个控制块或最多 64 KiB 源数据。

    Args:
        raw: 同次原输出字节。
        deadline: 当前截止。
    Returns:
        无。
    Raises:
        _WorkerError: 超期或异常写入。
        OSError: 原管道失效。
    """
    view = memoryview(raw)
    offset = 0
    while offset < len(view):
        _wait(1, read=False, deadline=deadline)
        try:
            count = os.write(1, view[offset:])
        except BlockingIOError:
            continue
        _require(count > 0)
        offset += count


def _reply(opcode: int, sequence: int, body: bytes, deadline: int | None) -> None:
    """写唯一规范控制帧。

    Args:
        opcode: 当前固定返回码。
        sequence: 同次请求序号。
        body: 关闭式返回字段。
        deadline: 当前截止。
    Returns:
        无。
    Raises:
        OSError: 原输出管道异常。
        _WorkerError: 到期。
    """
    _send(_HEADER.pack(_MAGIC, _VERSION, opcode, sequence, len(body)) + body, deadline)


def _command(sequence: int, deadline: int | None) -> tuple[int, bytes]:
    """读取下一条严格连续的有限控制帧。

    Args:
        sequence: 唯一可接受的序号。
        deadline: 当前截止。
    Returns:
        操作与原有限 body。
    Raises:
        _WorkerError: 魔数、版本、序号、长度或 I/O 失配。
    """
    magic, version, opcode, actual, size = _HEADER.unpack(_receive(_HEADER.size, deadline))
    _require(magic == _MAGIC and version == _VERSION and actual == sequence and size <= _CONTROL)
    return opcode, _receive(size, deadline)


def _check_acl(fd: int, *, directory: bool) -> None:
    """按实际平台 ABI 经持有的描述符验证扩展 ACL 缺席。

    Args:
        fd: 原已固定文件或目录。
        directory: 是否同时检查 Linux 默认 ACL。
    Returns:
        无。
    Raises:
        _WorkerError: ACL 存在或不能证明缺席。
        OSError: 底层查询失败。
    """
    if sys.platform == "darwin":
        library = ctypes.CDLL(None, use_errno=True)
        getter = library["acl_get_fd_np"]
        getter.argtypes = [ctypes.c_int, ctypes.c_int]
        getter.restype = ctypes.c_void_p
        release = library["acl_free"]
        release.argtypes = [ctypes.c_void_p]
        release.restype = ctypes.c_int
        ctypes.set_errno(0)
        acl: int | None = getter(fd, 0x100)
        code = ctypes.get_errno()
        if acl is not None:
            release(acl)
            raise _WorkerError(_INTEGRITY)
        _require(code == errno.ENOENT)
    elif sys.platform == "linux":
        names = ("system.posix_acl_access", "system.posix_acl_default") if directory else ("system.posix_acl_access",)
        for name in names:
            try:
                os.getxattr(fd, name)
            except OSError as error:
                if error.errno != errno.ENODATA:
                    raise
            else:
                raise _WorkerError(_INTEGRITY)
    else:
        raise _WorkerError(_INTEGRITY)


def _identity(info: os.stat_result, *, full: bool) -> tuple[int, ...]:
    """取不同物理对象的稳定身份。

    Args:
        info: 来自同一 held FD 或不跟随的目录项。
        full: 对归档文件或段锁纳入不可变尺寸和时间。
    Returns:
        原物理身份元组，忽略 atime。
    Raises:
        无。
    """
    pin = (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
           0 if stat.S_ISDIR(info.st_mode) else info.st_nlink)
    return pin + (info.st_size, info.st_mtime_ns, info.st_ctime_ns) if full else pin


def _private(info: os.stat_result, owner: tuple[int, int], *, directory: bool) -> bool:
    """验证原 owner、种类、模式和普通文件链接数。

    Args:
        info: 真实 POSIX 文件信息。
        owner: 本 scope 的 UID/GID。
        directory: 需要私有目录。
    Returns:
        当前文件符合该角色的固定属性。
    Raises:
        无。
    """
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    return (kind and (info.st_uid, info.st_gid) == owner
            and stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600)
            and (directory or info.st_nlink == 1))


@dataclass(frozen=True, slots=True)
class _Binding:
    """单一原生文件与目录项的 held pin。"""

    parent: int
    name: str
    fd: int
    identity: tuple[int, ...]
    directory: bool
    full: bool

    def verify(self) -> None:
        """复核实际 FD、同名目录项和 FD ACL。

        Returns:
            无。
        Raises:
            _WorkerError: 物理身份或 ACL 变化。
            OSError: 原系统观察失败。
        """
        _require(self.identity == _identity(os.fstat(self.fd), full=self.full))
        _require(self.identity == _identity(os.stat(self.name, dir_fd=self.parent, follow_symlinks=False), full=self.full))
        _check_acl(self.fd, directory=self.directory)


def _bind(stack: ExitStack, parent: int, name: str, owner: tuple[int, int],
          *, directory: bool = False, full: bool = False) -> _Binding:
    """只打开已存在的实际目录项，不允许链接、创建或修改。

    Args:
        stack: 原新 FD 的关闭所有者。
        parent: 已打开的原父目录。
        name: 已固定名字。
        owner: 原 UID/GID。
        directory: 指定目录角色。
        full: 核不可变文件全部身份。
    Returns:
        已复核的原 FD 绑定。
    Raises:
        OSError: 相对原 FD 打开或观察失败。
        _WorkerError: 所有权、ACL 或路径不符。
    """
    named = os.stat(name, dir_fd=parent, follow_symlinks=False)
    _require(_private(named, owner, directory=directory))
    fd = os.open(name, _DIR if directory else _FILE, dir_fd=parent)
    stack.callback(os.close, fd)
    binding = _Binding(parent, name, fd, _identity(named, full=full), directory, full)
    binding.verify()
    return binding


def _exists(parent: int, name: str) -> bool:
    """从原父 FD 观察包括别名命中的实际条目。

    Args:
        parent: 原父目录。
        name: 规范 ASCII 名字。
    Returns:
        有实际相对查找命中。
    Raises:
        OSError: 除实际缺席之外的原错误。
    """
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _scan(fd: int, deadline: int, expected: set[str] | frozenset[str]) -> set[str]:
    """沿持有目录流式确认预期资源的实际拼写。

    Args:
        fd: 原 Host 目录或归档目录。
        deadline: 原绝对截止。
        expected: 本次实际需要查证的精确目录项。
    Returns:
        原实际规范拼写。
    Raises:
        _WorkerError: 目录迭代超期。
        OSError: 原目录无法读取。
    """
    names: set[str] = set()
    with os.scandir(fd) as entries:
        for entry in entries:
            _remaining(deadline)
            if entry.name in expected:
                names.add(entry.name)
    return names


@dataclass(frozen=True, slots=True)
class _Segment:
    """一次已检查段实际路径和原元数据，后续不得重认证。"""

    digest: bytes
    length: int
    file_pin: tuple[int, ...]
    lock_pin: tuple[int, ...]


@dataclass(slots=True)
class _Scope:
    """独立进程中持有实际 SQLite 旁路和归档目录。"""

    host: int
    host_pin: tuple[int, ...]
    owner: tuple[int, int]
    deadline: int
    db: tuple[_Binding, ...]
    archive: _Binding | None
    segments: dict[int, _Segment]
    names: set[str] = field(default_factory=set)
    locators: list[tuple[bytes, int]] = field(default_factory=list)
    bound_names: bool = False
    names_time: tuple[int, int] | None = None
    host_names_time: tuple[int, int] | None = None

    def check(self, *, scan: bool = False) -> None:
        """复核不重新认领的 SQLite 三件套及归档根。

        Args:
            scan: 是否重做实际目录拼写核验。
        Returns:
            无。
        Raises:
            _WorkerError: 期限、目录项、ACL 或数据库族漂移。
            OSError: 原系统失败。
        """
        _remaining(self.deadline)
        current = os.fstat(self.host)
        _require(self.host_pin == _identity(current, full=False))
        host_time = (current.st_mtime_ns, current.st_ctime_ns)
        _check_acl(self.host, directory=True)
        _require(not _exists(self.host, _JOURNAL))
        for binding in self.db:
            binding.verify()
        if self.archive is not None:
            self.archive.verify()
        else:
            _require(not _exists(self.host, _ARCHIVE))
        if scan or self.host_names_time != host_time:
            names = _scan(self.host, self.deadline, _HOST_NAMES)
            _require(_HOST_FILES.issubset(names) and ((_ARCHIVE in names) == (self.archive is not None)))
            after = os.fstat(self.host)
            _require((after.st_mtime_ns, after.st_ctime_ns) == host_time)
            self.host_names_time = host_time
        if scan and self.bound_names:
            self.check_archive_names(force=True)

    def declare_locators(self, body: bytes) -> None:
        """登记本次物理范围的有序定宽定位批。

        Args:
            body: 原控制帧中的连续、有界段 locator。
        Returns:
            无。仅保留同次原定位及其规范名字。
        Raises:
            _WorkerError: 原状态、编码、段序号、重复根或长度不合。
        """
        _require(not self.bound_names and 0 < len(body) <= _CONTROL and len(body) % _SEGMENT.size == 0)
        for segment_id, digest, length in _SEGMENT.iter_unpack(body):
            _remaining(self.deadline)
            _require(segment_id == len(self.locators) + 1 <= _I64_MAX and 0 < length <= _MAX_ARCHIVE)
            final = digest.hex() + ".cbor"
            _require(final not in self.names)
            self.locators.append((digest, length))
            self.names.add(final)
            self.names.add(f"segment.{segment_id}.lock-v1")

    def bind_locators(self, count: int) -> None:
        """一次性核验完整已声明名字与实际目录拼写。

        Args:
            count: 父同次精确声明的数量。
        Returns:
            无。后续只能选择原声明。
        Raises:
            _WorkerError: 已绑定、数目不合、原名字缺失或目录漂移。
        """
        _require(not self.bound_names and count == len(self.locators))
        self.check_archive_names(force=True)
        self.bound_names = True

    def check_archive_names(self, *, force: bool = False) -> None:
        """在真实目录首次、末次或目录变化时复核原声明名字。

        Args:
            force: 物理范围的首次或末次固定复核。
        Returns:
            无。稳定目录命中只比较时间，不复制名字集合。
        Raises:
            _WorkerError: 原名字不合或扫描中发生目录变化。
            OSError: 原目录读取失败。
        """
        if not self.names:
            return
        if self.archive is None:
            raise _WorkerError(_INTEGRITY)
        fd = self.archive.fd
        before = os.fstat(fd)
        timing = (before.st_mtime_ns, before.st_ctime_ns)
        if force or self.names_time != timing:
            found = _scan(fd, self.deadline, self.names)
            after = os.fstat(fd)
            _require(found == self.names and (after.st_mtime_ns, after.st_ctime_ns) == timing)
            self.names_time = timing


@contextmanager
def _segment(scope: _Scope, segment_id: int, digest: bytes, length: int) -> Iterator[tuple[_Binding, _Binding]]:
    """拿到原段的共享锁和已有 final FD，返回前重核原 pin。

    Args:
        scope: 同次实际文件作用域。
        segment_id: 正整数段标号。
        digest: 规范 final locator 的原根。
        length: 该段有界完整外部字节长。
    Yields:
        确切 final 与其原共享锁 FD。
    Raises:
        _WorkerError: 文件、共享锁、前后身份或 pending 不合。
        OSError: 真实 FD 观察错误。
    """
    _require(scope.bound_names and 0 < segment_id <= len(scope.locators)
             and scope.locators[segment_id - 1] == (digest, length))
    if scope.archive is None:
        raise _WorkerError(_INTEGRITY)
    final_name = digest.hex() + ".cbor"
    lock_name = f"segment.{segment_id}.lock-v1"
    pending_name = final_name + ".pending-v1"
    parent = scope.archive.fd
    scope.check_archive_names()
    with ExitStack() as stack:
        lock = _bind(stack, parent, lock_name, scope.owner, full=True)
        _require(os.fstat(lock.fd).st_size == 0)
        while True:
            try:
                _remaining(scope.deadline)
                fcntl.flock(lock.fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = scope.deadline - monotonic_ns()
                if remaining <= 0:
                    raise _WorkerError(_CONTENDED) from None
                sleep(min(0.01, remaining / 1_000_000_000))
            except _WorkerError:
                raise _WorkerError(_CONTENDED) from None
        lock.verify()
        if _exists(parent, pending_name):
            raise _WorkerError(_PENDING)
        final = _bind(stack, parent, final_name, scope.owner, full=True)
        _require(os.fstat(final.fd).st_size == length)
        expected = _Segment(digest, length, final.identity, lock.identity)
        prior = scope.segments.get(segment_id)
        _require(prior is None or prior == expected)
        yield final, lock
        final.verify()
        lock.verify()
        if _exists(parent, pending_name):
            raise _WorkerError(_PENDING)
        scope.check_archive_names()
        scope.check()
        scope.segments[segment_id] = expected


def _read_segment(scope: _Scope, segment_id: int, digest: bytes, length: int, sequence: int) -> None:
    """从已持段逐块传递全部原字节。

    Args:
        scope: 原已认证物理范围。
        segment_id: 原段号。
        digest: 规范最终文件名的原根。
        length: 精确期望长度。
        sequence: 本次请求的序号。
    Returns:
        无。
    Raises:
        _WorkerError: 证据、原字节或期限不合。
        OSError: 原资源失效。
    """
    with _segment(scope, segment_id, digest, length) as (final, _):
        _reply(131, sequence, _U64.pack(length), scope.deadline)
        remaining = length
        while remaining:
            _remaining(scope.deadline)
            raw = os.read(final.fd, min(_BLOCK, remaining))
            _require(bool(raw))
            _send(raw, scope.deadline)
            remaining -= len(raw)
        _require(os.read(final.fd, 1) == b"")
    _reply(134, sequence, b"", scope.deadline)


def _recheck_segment(scope: _Scope, segment_id: int) -> None:
    """重新锁定已验证的同一段及其未改变的原 pins。

    Args:
        scope: 原 held 范围。
        segment_id: 已在同范围验证的段号。
    Returns:
        无。
    Raises:
        _WorkerError: 未曾登记或原物理段已漂移。
    """
    original = scope.segments.get(segment_id)
    if original is None:
        raise _WorkerError(_INTEGRITY)
    with _segment(scope, segment_id, original.digest, original.length):
        pass


def _serve(host: int) -> None:
    """执行唯一匿名管道上的窄文件检查循环。

    Args:
        host: 从父继承的已持 Host 目录 FD。
    Returns:
        FINISH 核对后向父进程报告并正常退出。
    Raises:
        SystemExit: 原子进程失败，父侧拒绝结果。
    """
    sequence, deadline = 1, None
    os.set_blocking(1, False)
    try:
        with ExitStack() as stack:
            stack.callback(os.close, host)
            opcode, body = _command(sequence, None)
            _require(opcode == 1 and len(body) == _OPEN.size)
            nonce, parent_pid, dev, ino, uid, gid, deadline = _OPEN.unpack(body)
            _remaining(deadline)
            owner = (uid, gid)
            root = os.fstat(host)
            _require(parent_pid == os.getppid() and owner == (os.geteuid(), os.getegid())
                     and (dev, ino) == (root.st_dev, root.st_ino) and _private(root, owner, directory=True))
            names = _scan(host, deadline, _HOST_NAMES)
            _require(_HOST_FILES.issubset(names) and not _exists(host, _JOURNAL))
            archive = _bind(stack, host, _ARCHIVE, owner, directory=True) if _ARCHIVE in names else None
            db = tuple(_bind(stack, host, name, owner) for name in sorted(_HOST_FILES))
            scope = _Scope(host, _identity(root, full=False), owner, deadline, db, archive, {})
            scope.check(scan=True)
            _reply(129, sequence, _OPEN_REPLY.pack(nonce, os.getpid()), deadline)
            while True:
                sequence += 1
                opcode, body = _command(sequence, deadline)
                if opcode == 2 and not body:
                    scope.check()
                    _reply(130, sequence, b"", deadline)
                elif opcode == 3 and len(body) == _SEGMENT.size:
                    segment_id, digest, length = _SEGMENT.unpack(body)
                    _read_segment(scope, segment_id, digest, length, sequence)
                elif opcode == 4 and len(body) == _U64.size:
                    _recheck_segment(scope, _U64.unpack(body)[0])
                    _reply(132, sequence, b"", deadline)
                elif opcode == _LOCATORS:
                    scope.declare_locators(body)
                    _reply(_LOCATORS_OK, sequence, b"", deadline)
                elif opcode == _BIND and len(body) == _U64.size:
                    scope.bind_locators(_U64.unpack(body)[0])
                    _reply(_BIND_OK, sequence, b"", deadline)
                elif opcode == 5 and not body:
                    _require(scope.bound_names or not scope.locators)
                    scope.check(scan=True)
                    for segment_id in range(1, len(scope.locators) + 1):
                        _remaining(deadline)
                        if segment_id in scope.segments:
                            _recheck_segment(scope, segment_id)
                    break
                else:
                    raise _WorkerError(_INTEGRITY)
        _reply(133, sequence, b"", deadline)
    except (OSError, MemoryError, _WorkerError, AttributeError) as error:
        code = (error.code if isinstance(error, _WorkerError) else _RESOURCE
                if isinstance(error, MemoryError) or isinstance(error, OSError) and error.errno in _RESOURCES else _INTEGRITY)
        try:
            _reply(255, sequence, bytes((code,)), deadline)
        except (OSError, _WorkerError):
            raise SystemExit(1) from None
        raise SystemExit(1) from None
