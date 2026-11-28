"""Host 回执历史私有 FD 检查进程的父端传输。"""

from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import errno
from hashlib import sha256
import os
from pathlib import Path
from queue import Queue
import select
import stat
import struct
import subprocess
import sys
from threading import Thread, get_ident
from time import monotonic_ns
from typing import IO, Literal

_HEADER = struct.Struct(">4sBBQI")
_OPEN = struct.Struct(">32s6Q")
_OPEN_REPLY = struct.Struct(">32sQ")
_SEGMENT = struct.Struct(">Q32sQ")
_U64 = struct.Struct(">Q")
_MAGIC = b"RHS1"
_VERSION = 1
_CONTROL = 4096
_LOCATORS, _BIND, _LOCATORS_OK, _BIND_OK = 6, 7, 135, 136
_LOCATOR_BATCH_BYTES = (_CONTROL // _SEGMENT.size) * _SEGMENT.size
_POLL_MAX_MS = (1 << 31) - 1
_NANOSECONDS_PER_MS = 1_000_000
_CODE_CAP = 131072
_MAX_ARCHIVE = 1 << 30
_I64_MAX = (1 << 63) - 1
_WORKER_NAME = "_receipt_history_fd_worker.py"
_OS_RESOURCES = frozenset((errno.ENOMEM, errno.EMFILE, errno.ENFILE))


class _HostStoreReceiptHistoryIntegrityError(ValueError):
    """物理历史来源或受管资源失效。"""

    def __init__(self) -> None:
        """固定诊断不含原数据。

        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_RECEIPT_HISTORY_INTEGRITY_UNTRUSTED")


class _HostStoreReceiptHistoryPendingError(ValueError):
    """已封档段的 pending 证据尚未处置。"""

    def __init__(self) -> None:
        """固定待恢复诊断。

        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_RECEIPT_PENDING_CRASH_RECOVERY_INVALID")


class _HostStoreReceiptHistoryResourceError(ValueError):
    """当前原生资源不能完整承载该范围。"""

    def __init__(self) -> None:
        """固定资源诊断。

        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_RECEIPT_HISTORY_RESOURCE_UNAVAILABLE")


class _HostStoreReceiptHistoryBusyError(ValueError):
    """关闭式历史等待或真实争用。"""

    code: Literal["BUSY"] = "BUSY"

    def __init__(self, reason: Literal["ROTATING", "LOCK_CONTENDED", "SQLITE_BUSY", "DEADLINE"]) -> None:
        """记录固定可重试原因。

        Args:
            reason: 已确认的闭合等待原因。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(self.code)
        self.reason = reason


def _require(ok: bool) -> None:
    """拒绝当前传输的原证据失配。

    Args:
        ok: 实际核对结果。
    Returns:
        无。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 未通过。
    """
    if not ok:
        raise _HostStoreReceiptHistoryIntegrityError()


def _receipt_history_remaining_v1(deadline: int) -> float:
    """从绝对单调截止取得受限等待时间。

    Args:
        deadline: 原可信父时钟的截止纳秒。
    Returns:
        剩余秒数。
    Raises:
        _HostStoreReceiptHistoryBusyError: 已到期。
    """
    remaining = deadline - monotonic_ns()
    if remaining <= 0:
        raise _HostStoreReceiptHistoryBusyError("DEADLINE")
    return remaining / 1_000_000_000


def _wait_parent_pipe(fd: int, event: int, deadline: int) -> None:
    """在原绝对截止前等待真实父管道，支持任意合法 FD。

    Args:
        fd: 同次工人拥有的父端描述符。
        event: 写入或完成通知所需的原 poll 事件。
        deadline: 原不可延长的单调纳秒截止。
    Returns:
        本次实际可读或可写。可读通知可与 HUP 一起到达。
    Raises:
        ValueError: 期限届满，或实际描述符处于不可用状态。
        OSError: 系统等待失败。
    """
    poller = select.poll()
    poller.register(fd, event)
    while True:
        remaining_ns = deadline - monotonic_ns()
        if remaining_ns <= 0:
            raise _HostStoreReceiptHistoryBusyError("DEADLINE")
        timeout_ms = min(_POLL_MAX_MS, (remaining_ns + _NANOSECONDS_PER_MS - 1) // _NANOSECONDS_PER_MS)
        ready = poller.poll(timeout_ms)
        _receipt_history_remaining_v1(deadline)
        if not ready:
            continue
        _require(len(ready) == 1)
        current, flags = ready[0]
        _require(current == fd and not flags & select.POLLNVAL and bool(flags & event)
                 and (event == select.POLLIN or not flags & (select.POLLHUP | select.POLLERR)))
        return


def _segment_locator_bytes(segment_id: int, digest: bytes, length: int) -> bytes:
    """为原有限控制帧编码一组规范 locator。

    Args:
        segment_id: 原已确认正整数段号。
        digest: 原 32 字节段根。
        length: 原单段有界物理长度。
    Returns:
        现有 48 字节 locator。
    Raises:
        ValueError: 参数形状或范围不合。
    """
    _require(type(segment_id) is int and 0 < segment_id <= _I64_MAX and type(digest) is bytes
             and len(digest) == 32 and type(length) is int and 0 < length <= _MAX_ARCHIVE)
    return _SEGMENT.pack(segment_id, digest, length)


def _os_error(error: OSError) -> ValueError:
    """归一物理 I/O 错误，剥离路径和原值。

    Args:
        error: 实际系统错误。
    Returns:
        关闭式资源或完整性错误。
    Raises:
        无。
    """
    if error.errno in _OS_RESOURCES:
        return _HostStoreReceiptHistoryResourceError()
    return _HostStoreReceiptHistoryIntegrityError()


def _worker_error(body: bytes) -> ValueError:
    """翻译原 worker 的单字节固定失败码。

    Args:
        body: ERROR 原 1 字节正文。
    Returns:
        对应私有错误。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 未定义格式或状态。
    """
    _require(len(body) == 1 and 1 <= body[0] <= 5)
    match body[0]:
        case 2:
            return _HostStoreReceiptHistoryBusyError("LOCK_CONTENDED")
        case 3:
            return _HostStoreReceiptHistoryResourceError()
        case 4:
            return _HostStoreReceiptHistoryBusyError("DEADLINE")
        case 5:
            return _HostStoreReceiptHistoryPendingError()
        case _:
            return _HostStoreReceiptHistoryIntegrityError()


def _read_frame(pipe: IO[bytes], sequence: int, opcode: int) -> bytes:
    """从唯一 BufferedReader 消费当前受限控制帧。

    Args:
        pipe: 只由专用读取线程消费的匿名管道。
        sequence: 父当前实际请求序号。
        opcode: 当前唯一预期返回类型。
    Returns:
        原有限控制正文。
    Raises:
        ValueError: 物理或协议失配。
        OSError: 原管道失败。
    """
    raw = pipe.read(_HEADER.size)
    _require(len(raw) == _HEADER.size)
    magic, version, actual_op, actual_seq, size = _HEADER.unpack(raw)
    _require(magic == _MAGIC and version == _VERSION and actual_seq == sequence and size <= _CONTROL)
    body = pipe.read(size)
    _require(len(body) == size)
    if actual_op == 255:
        raise _worker_error(body)
    _require(actual_op == opcode)
    return body


@dataclass(frozen=True, slots=True)
class _Read:
    """唯一等待中的关闭式回复计划。"""

    sequence: int
    opcode: int
    width: int
    archive_size: int | None


@dataclass(frozen=True, slots=True)
class _Completion:
    """同步信号触发前只发布一次完整结果。"""

    data: bytes | None
    error: ValueError | None


def _reader_loop(pipe: IO[bytes], requests: Queue[_Read | None], completed: Queue[_Completion], wake: int) -> None:
    """一个读者完整读取头、原 buffer 和同一次 footer。

    Args:
        pipe: 实际 stdout BufferedReader。
        requests: 当前只有至多一项在途请求。
        completed: 发布整次完整结果。
        wake: 通过 select 监管的完成通知 FD。
    Returns:
        关闭请求或通道异常后停止。
    Raises:
        无。预期 I/O 或资源错误按固定结果转交。
    """
    while (request := requests.get()) is not None:
        try:
            body = _read_frame(pipe, request.sequence, request.opcode)
            _require(len(body) == request.width)
            if request.archive_size is not None:
                _require(_U64.unpack(body)[0] == request.archive_size)
                # 唯一保留完整源的不可变 bytes，由 BufferedReader 直接填入。
                body = pipe.read(request.archive_size)
                _require(len(body) == request.archive_size)
                _require(_read_frame(pipe, request.sequence, 134) == b"")
            if request.opcode == 133:
                _require(pipe.read(1) == b"")
            result = _Completion(body, None)
        except MemoryError:
            result = _Completion(None, _HostStoreReceiptHistoryResourceError())
        except OSError as error:
            result = _Completion(None, _os_error(error))
        except ValueError as error:
            result = _Completion(None, error)
        completed.put(result)
        try:
            os.write(wake, b"\x01")
        except OSError:
            return
        if result.error is not None or request.opcode == 133:
            return


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    """取得工作器文件或父目录的原物理身份。

    Args:
        info: 来自实际路径或 FD 的 stat。
    Returns:
        忽略 atime 的固定查询结果。
    Raises:
        无。
    """
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True, slots=True)
class _WorkerCode:
    """安装工作器的已核实物和包目录 FD。"""

    parent: int
    package: Path
    parent_stamp: tuple[int, ...]
    fd: int
    stamp: tuple[int, ...]

    def check(self) -> None:
        """重核工作器原 FD 与安装路径，没有重开代码。

        Returns:
            无。
        Raises:
            _HostStoreReceiptHistoryIntegrityError: 原安装实物漂移。
            OSError: 描述符校验失败。
        """
        _require(self.stamp == _stamp(os.fstat(self.fd))
                 == _stamp(os.stat(_WORKER_NAME, dir_fd=self.parent, follow_symlinks=False)))
        current = _stamp(os.fstat(self.parent))
        named = _stamp(self.package.lstat())
        _require(self.parent_stamp[:5] == current[:5] == named[:5])


def _hold_code(stack: ExitStack, digest: bytes) -> _WorkerCode:
    """核同安装包中工作器真实物理字节。

    Args:
        stack: 原代码及目录 FD 所有者。
        digest: handler leaf5 固定的真实工作器 SHA。
    Returns:
        已保持打开的原工作器源文件。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 代码或安装目录漂移。
        OSError: 文件系统失败。
    """
    package = Path(__file__).absolute().parent
    parent = os.open(package, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    stack.callback(os.close, parent)
    root = os.fstat(parent)
    _require(stat.S_ISDIR(root.st_mode) and root.st_uid in (0, os.geteuid()) and root.st_mode & 0o022 == 0)
    exact = False
    with os.scandir(parent) as entries:
        for entry in entries:
            if entry.name == _WORKER_NAME:
                exact = True
                break
    _require(exact)
    fd = os.open(_WORKER_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
    stack.callback(os.close, fd)
    found = os.fstat(fd)
    _require(stat.S_ISREG(found.st_mode) and found.st_nlink == 1 and found.st_mode & 0o022 == 0
             and (found.st_uid, found.st_gid) == (root.st_uid, root.st_gid)
             and 0 < found.st_size <= _CODE_CAP)
    raw = os.pread(fd, found.st_size + 1, 0)
    _require(len(raw) == found.st_size and sha256(raw).digest() == digest)
    result = _WorkerCode(parent, package, _stamp(root), fd, _stamp(found))
    result.check()
    return result


@dataclass(slots=True, repr=False)
class _ReceiptHistoryInspectorV1:
    """单次实际私有检查进程、端点与已核代码物理来源。"""

    _proc: subprocess.Popen[bytes]
    _input: int
    _notify: int
    _requests: Queue[_Read | None]
    _completed: Queue[_Completion]
    _thread: Thread
    _deadline: int
    _code: _WorkerCode
    _pid: int
    _thread_id: int
    _sequence: int = 0
    _finished: bool = False

    def _exchange(self, call: int, body: bytes, answer: int, width: int, *, size: int | None = None) -> bytes:
        """同步发送和接收闭合的一次请求。

        Args:
            call: 原命令码。
            body: 已确定范围的原命令。
            answer: 固定应答码。
            width: 固定控制字节数。
            size: READ 的完整不可变 buffer 长度。
        Returns:
            原控制正文或完整归档字节。
        Raises:
            ValueError: 当前范围、期限定、协议或子进程失败。
            OSError: 管道物理失败。
        """
        _require(self._pid == os.getpid() and self._thread_id == get_ident()
                 and not self._finished and self._proc.poll() is None)
        self._code.check()
        self._sequence += 1
        wire = _HEADER.pack(_MAGIC, _VERSION, call, self._sequence, len(body)) + body
        sent = 0
        while sent < len(wire):
            _wait_parent_pipe(self._input, select.POLLOUT, self._deadline)
            try:
                count = os.write(self._input, wire[sent:])
            except BlockingIOError:
                continue
            _require(count > 0)
            sent += count
        self._requests.put(_Read(self._sequence, answer, width, size))
        _wait_parent_pipe(self._notify, select.POLLIN, self._deadline)
        _require(os.read(self._notify, 1) == b"\x01")
        _receipt_history_remaining_v1(self._deadline)
        result = self._completed.get_nowait()
        if result.error is not None:
            raise result.error
        if result.data is None or (call != 5 and self._proc.poll() is not None):
            raise _HostStoreReceiptHistoryIntegrityError()
        self._code.check()
        return result.data

    def recheck(self) -> None:
        """重核本次真实范围和活工人。

        Returns:
            无。
        Raises:
            ValueError: 实际源或生命周期漂移。
        """
        self._exchange(2, b"", 130, 0)

    def bind_segments(self, locators: Iterable[tuple[int, bytes, int]], count: int) -> None:
        """一次性绑定从同次 P15 快照取得的全部段名字。

        Args:
            locators: 原升序的短定位流。
            count: 原已核 checkpoint 数量。
        Returns:
            无。子进程成功查证实际目录中的原全部规范名字。
        Raises:
            ValueError: 原形状、私有状态、目录或截止不合。
        """
        _require(type(count) is int and 0 <= count <= _I64_MAX)
        batch = bytearray()
        sent = 0
        for segment_id, digest, length in locators:
            sent += 1
            _require(segment_id == sent <= count)
            batch.extend(_segment_locator_bytes(segment_id, digest, length))
            if len(batch) == _LOCATOR_BATCH_BYTES:
                self._exchange(_LOCATORS, bytes(batch), _LOCATORS_OK, 0)
                batch.clear()
        _require(sent == count)
        if batch:
            self._exchange(_LOCATORS, bytes(batch), _LOCATORS_OK, 0)
        self._exchange(_BIND, _U64.pack(count), _BIND_OK, 0)

    def read_segment(self, segment_id: int, segment_sha256: bytes, archive_byte_count: int) -> bytes:
        """从固定段 locator 读取原不可变字节。

        Args:
            segment_id: 受证原段坐标。
            segment_sha256: 固定原 final 根。
            archive_byte_count: 预期的完整有界物理长度。
        Returns:
            本地文件的唯一完整原缓冲。
        Raises:
            ValueError: 段坐标或物理读取失配。
        """
        body = _segment_locator_bytes(segment_id, segment_sha256, archive_byte_count)
        return self._exchange(3, body, 131, _U64.size, size=archive_byte_count)

    def recheck_segment(self, segment_id: int) -> None:
        """重核本次原来已经读取的段。

        Args:
            segment_id: 已保留原证据的段坐标。
        Returns:
            无。
        Raises:
            ValueError: 段尚未验证或实际身份漂移。
        """
        _require(type(segment_id) is int and 0 < segment_id <= _I64_MAX)
        self._exchange(4, _U64.pack(segment_id), 132, 0)

    def finish(self) -> None:
        """要求完整终末重核、EOF 及截止内真实退出。

        Returns:
            无。
        Raises:
            ValueError: 子进程、范围、截止或终末状态失配。
        """
        self._exchange(5, b"", 133, 0)
        try:
            status = self._proc.wait(timeout=_receipt_history_remaining_v1(self._deadline))
        except subprocess.TimeoutExpired:
            raise _HostStoreReceiptHistoryBusyError("DEADLINE") from None
        _receipt_history_remaining_v1(self._deadline)
        _require(status == 0)
        self._finished = True


def _stop_process(proc: subprocess.Popen[bytes]) -> None:
    """对同一个当前 child 做有界 TERM/KILL/wait。

    Args:
        proc: 此作用域唯一拥有的子进程。
    Returns:
        已记录退出且回收完成。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 不能证明已回收。
    """
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                raise _HostStoreReceiptHistoryIntegrityError() from None
    _require(proc.poll() is not None)


def _stop_reader(thread: Thread, requests: Queue[_Read | None]) -> None:
    """在 child 端关闭后回收唯一缓冲读取线程。

    Args:
        thread: 此作用域原读者。
        requests: 唯一已监督回复队列。
    Returns:
        无活线程。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 线程不能确认结束。
    """
    requests.put(None)
    thread.join(timeout=1)
    _require(not thread.is_alive())


def _close_reader_pipe(pipe: IO[bytes], thread: Thread) -> None:
    """只有在缓冲读取者确实退出后关闭管道。

    Args:
        pipe: 本次唯一 stdout 管道。
        thread: 监管此缓冲的实际线程。
    Returns:
        已关闭原管道。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 活线程仍可能占有缓冲锁。
        OSError: 原管道关闭失败。
    """
    _require(not thread.is_alive())
    pipe.close()


def _close_inspector_transport(
    proc: subprocess.Popen[bytes], thread: Thread | None, requests: Queue[_Read | None] | None,
) -> None:
    """对取得的真子进程执行唯一清理，兼顾线程尚未建立的失败。

    Args:
        proc: Popen 已经返回的原独占子进程。
        thread: 可能尚未分配或启动的读者。
        requests: 其实际在途请求槽。
    Returns:
        子进程、已启动读者和实际管道均已回收。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 任一生命周期不能证明结束。
        OSError: 原管道关闭错误。
    """
    try:
        _stop_process(proc)
    finally:
        try:
            if thread is not None and thread.ident is not None and requests is not None:
                _stop_reader(thread, requests)
        finally:
            try:
                if proc.stdout is not None:
                    if thread is None:
                        proc.stdout.close()
                    else:
                        _close_reader_pipe(proc.stdout, thread)
            finally:
                if proc.stdin is not None:
                    proc.stdin.close()


@contextmanager
def _hold_receipt_history_inspector_v1(host: int, owner: tuple[int, int], *, digest: bytes,
                                        bootstrap: str, deadline: int) -> Iterator[_ReceiptHistoryInspectorV1]:
    """以原代码 FD 与目录 FD 启动一次受管独立执行。

    Args:
        host: 父当前实际持有的 Host 目录 FD。
        owner: 原范围 owner。
        digest: 唯一固定安装脚本摘要。
        bootstrap: handler 实测固定代码。
        deadline: 本次原单调截止。
    Yields:
        当前只读物理检查客户端，调用者在父 SQLite 关闭后 finish。
    Raises:
        ValueError: 启动、身份、资源、期限或退出失败。
    """
    with ExitStack() as stack:
        try:
            _receipt_history_remaining_v1(deadline)
            info = os.fstat(host)
            code = _hold_code(stack, digest)
            interpreter = Path(sys.executable)
            _require(interpreter.is_absolute())
            read_fd, write_fd = os.pipe()
            stack.callback(os.close, read_fd)
            stack.callback(os.close, write_fd)
            # 在任何队列/线程分配之前建好唯一明确的子进程清理分支。
            thread: Thread | None = None
            requests: Queue[_Read | None] | None = None
            proc = subprocess.Popen(
                (str(interpreter), "-I", "-S", "-B", "-c", bootstrap, str(host), str(code.fd)),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                shell=False, close_fds=True, pass_fds=(host, code.fd),
            )
            try:
                if proc.stdin is None or proc.stdout is None:
                    raise _HostStoreReceiptHistoryIntegrityError()
                requests = Queue()
                completed: Queue[_Completion] = Queue()
                thread = Thread(target=_reader_loop, args=(proc.stdout, requests, completed, write_fd), daemon=True)
                thread.start()
                os.set_blocking(proc.stdin.fileno(), False)
                client = _ReceiptHistoryInspectorV1(proc, proc.stdin.fileno(), read_fd, requests, completed, thread,
                                                     deadline, code, os.getpid(), get_ident())
                nonce = os.urandom(32)
                body = _OPEN.pack(nonce, os.getpid(), info.st_dev, info.st_ino, *owner, deadline)
                confirmed = client._exchange(1, body, 129, _OPEN_REPLY.size)
                _require(_OPEN_REPLY.unpack(confirmed) == (nonce, proc.pid) and proc.poll() is None)
                yield client
            finally:
                _close_inspector_transport(proc, thread, requests)
        except OSError as error:
            raise _os_error(error) from None
        except MemoryError:
            raise _HostStoreReceiptHistoryResourceError() from None
