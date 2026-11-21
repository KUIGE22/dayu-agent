"""真实只读物理快照、独立 FD 进程和登记 SQLite 语句的合成验收。"""

from collections.abc import Generator, Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
from threading import Thread
from time import monotonic_ns, sleep

import pytest

from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.packaging.host_store_v3 import _receipt_history_fd_worker as receipt_worker
from dayu.packaging.host_store_v3 import _receipt_history_files as receipt_files
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.packaging.host_store_v3._receipt_history_files import (
    _HostStoreReceiptHistoryBusyError,
    _HostStoreReceiptHistoryIntegrityError,
    _HostStoreReceiptHistoryPendingError,
    _HostStoreReceiptHistoryResourceError,
)
from dayu.workspace_paths import build_host_store_default_path
from tests.application import test_host_store_v3_schema_fence as generation

pytestmark = pytest.mark.unit
workspace = generation.workspace
_startup_authority = generation._startup_authority
_INTEGRITY = _HostStoreReceiptHistoryIntegrityError
_QUERY = "SELECT name FROM main.sqlite_schema ORDER BY name"
_LIMIT_NS = 15_000_000_000
_LOCK = ".host_store_schema_generation.lock"
_DIGEST = b"t" * 32
_ARCHIVE = "operation-receipts-v1"

_LOCK_CHECK = """
import fcntl, json, os, struct, sys
if sys.platform == "darwin":
    def lock(fd, offset, width):
        raw = struct.pack("@qqihh", offset, width, 0, fcntl.F_WRLCK, os.SEEK_SET)
        _, _, pid, kind, _ = struct.unpack("@qqihh", fcntl.fcntl(fd, fcntl.F_GETLK, raw))
        return None if kind == fcntl.F_UNLCK else pid
elif sys.platform == "linux":
    def lock(fd, offset, width):
        raw = struct.pack("@hhqqi4x", fcntl.F_WRLCK, os.SEEK_SET, offset, width, 0)
        kind, _, _, _, pid = struct.unpack("@hhqqi4x", fcntl.fcntl(fd, fcntl.F_GETLK, raw))
        return None if kind == fcntl.F_UNLCK else pid
else:
    raise SystemExit(1)

def probe(db, main=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    own_main = main is None
    if own_main:
        main = os.open(db, flags)
    shm = os.open(db + "-shm", flags)
    try:
        return [lock(main, 0x40000000, 512)] + [lock(shm, i, 1) for i in range(120, 128)]
    finally:
        os.close(shm)
        if own_main:
            os.close(main)
"""

_KEEPER = _LOCK_CHECK + """
import sqlite3
from pathlib import Path
db = sys.argv[1]
# 此主库 aux FD 在本进程 SQLite 前取得，最后一个本进程连接关闭后才关闭。
main = os.open(db, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
conn = sqlite3.connect(Path(db).as_uri(), uri=True, isolation_level=None)
assert conn.execute("PRAGMA main.journal_mode").fetchone() == ("wal",)
assert conn.execute("SELECT count(*) FROM main.host_store_writer_state").fetchone() == (1,)
print("ready", flush=True)
for command in sys.stdin:
    if command == "lock\\n":
        print(json.dumps(lock(main, 0x40000000, 512)), flush=True)
    elif command == "exit\\n":
        break
    else:
        raise SystemExit(2)
conn.close()
os.close(main)
"""

_POISON = """
import gc, sqlite3, sys
from threading import Thread
from time import monotonic_ns, sleep
from dayu.packaging.host_store_v3 import runtime_broker_handlers as host
workspace = sys.argv[1]
lease = None
cursor = None
def failure(*args):
    raise sqlite3.OperationalError("synthetic unprovable active cursor close")
try:
    with host._hold_host_store_receipt_history_snapshot_v1(workspace, deadline_monotonic_ns=monotonic_ns()+15000000000) as held:
        lease = host._history_cursor_v1(held)
        cursor = lease.__enter__()
        assert cursor.execute("SELECT name FROM main.sqlite_schema ORDER BY name").fetchone()
        host._history_close_cursor_v1 = failure
except host._HostStoreReceiptHistoryIntegrityError:
    pass
else:
    raise SystemExit(3)
gc.collect()
assert host._HISTORY_POISONED is not None
for allowance in (-1, 4000000000):
    try:
        with host._hold_host_store_receipt_history_snapshot_v1(workspace, deadline_monotonic_ns=monotonic_ns()+allowance):
            raise SystemExit(4)
    except host._HostStoreReceiptHistoryIntegrityError:
        pass
print("quarantined", flush=True)
sys.stdin.read()
"""


@pytest.fixture
def db(workspace: Path) -> Path:
    """发布真实 V3 合成库与原 schema generation。

    Args:
        workspace: 本测试独占的工作区。
    Returns:
        已发布的规范 SQLite 叶。
    Raises:
        sqlite3.Error: 原 DDL 或 seed 无法写入。
    """
    path = build_host_store_default_path(workspace)
    previous = os.umask(0o077)
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as connection:
            assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
            initialize_host_store_v3_staging(connection)
            connection.commit()
        generation._publish(workspace)
    finally:
        os.umask(previous)
    return path


@contextmanager
def _keeper(db: Path) -> Iterator[sqlite3.Connection]:
    """让真实父 SQLite 连接持续保有实际 WAL 与 SHM。

    Args:
        db: 合成原 V3 文件。
    Yields:
        已读入 WAL 模式的原 SQLite owner。
    Raises:
        sqlite3.Error: 原 SQLite 文件或配置不能使用。
    """
    with closing(sqlite3.connect(db, isolation_level=None)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("SELECT count(*) FROM main.host_store_writer_state").fetchone() == (1,)
        assert all(db.with_name(db.name + suffix).is_file() for suffix in ("-wal", "-shm"))
        yield connection


@contextmanager
def _snapshot(workspace: Path) -> Iterator[broker._HeldHostStoreReceiptHistorySnapshotV1]:
    """使用正式 S1 私有入口开启一个原生快照。

    Args:
        workspace: 发布后的实际合成路径。
    Yields:
        当前线程拥有的实际只读来源。
    Raises:
        ValueError: 原 binder 或真正只读根失败。
    """
    with broker._hold_host_store_receipt_history_snapshot_v1(
        str(workspace), deadline_monotonic_ns=monotonic_ns() + _LIMIT_NS,
    ) as held:
        yield held


@contextmanager
def _child(code: str, path: Path, *, isolated: bool = True) -> Iterator[subprocess.Popen[str]]:
    """启动真正独立进程，不继承生产 SQLite 连接。

    Args:
        code: 本文件固定的合成探针。
        path: 当前合成文件或目录。
        isolated: 是否关闭导入站点。
    Yields:
        用毕明确回收的独立进程。
    Raises:
        OSError: 不能创建原进程。
    """
    flags = ("-I", "-S", "-B") if isolated else ("-B",)
    child = subprocess.Popen((sys.executable, *flags, "-c", code, str(path)),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        if child.stdin is not None:
            child.stdin.close()
        if child.stdout is not None:
            child.stdout.close()


def _line(child: subprocess.Popen[str]) -> str:
    """读一个固定合成探针的完整状态回复。

    Args:
        child: 由当前测试实持的独立进程。
    Returns:
        单个固定终端行。
    Raises:
        AssertionError: 子进程无结果。
    """
    assert child.stdout is not None
    return child.stdout.readline().strip()


def _command(child: subprocess.Popen[str], command: str) -> str:
    """命令外部 keeper 按真实 FD 观察主库冲突。

    Args:
        child: 真实外部 WAL keeper。
        command: 测试文件的原固定命令。
    Returns:
        单个实际结果。
    Raises:
        AssertionError: 缺失匿名输入管道。
    """
    assert child.stdin is not None
    child.stdin.write(command + "\n")
    child.stdin.flush()
    return _line(child)


def _locks(db: Path) -> list[int | None]:
    """从独立第三进程读取真实 POSIX main 与八个 SHM 字节的锁。

    Args:
        db: 当前合成 SQLite DB。
    Returns:
        主锁和各 shm byte 冲突 PID。
    Raises:
        subprocess.SubprocessError: 实际旁路查询失败。
    """
    command = _LOCK_CHECK + "\nprint(json.dumps(probe(sys.argv[1])))"
    result = subprocess.run((sys.executable, "-I", "-S", "-B", "-c", command, str(db)),
                            capture_output=True, text=True, check=True, timeout=5)
    observed: list[int | None] = json.loads(result.stdout)
    return observed


def _exclusive(db: Path) -> bool:
    """从另一个进程对实际 generation 锁检查 EX 能否取得。

    Args:
        db: generation 位于实际 DB 父目录。
    Returns:
        原锁允许独占则 True。
    Raises:
        subprocess.SubprocessError: 原生探针失败。
    """
    code = """
import os,sys,fcntl
fd=os.open(sys.argv[1],os.O_RDWR|os.O_NOFOLLOW)
try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError: print("busy")
else: print("held")
os.close(fd)
"""
    result = subprocess.run((sys.executable, "-I", "-S", "-B", "-c", code, str(db.parent / _LOCK)),
                            capture_output=True, text=True, check=True, timeout=5)
    assert result.stdout in ("held\n", "busy\n")
    return result.stdout == "held\n"


@pytest.mark.parametrize("kill", (False, True))
def test_host_store_v3_receipt_history_snapshot_same_pid_native_lock_lifetime(
    workspace: Path, db: Path, kill: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同 PID 真 RW 和 RO 加独立 FD helper，确认无自解原 SQLite 锁。

    Args:
        workspace: 实际发布的合成工作区。
        db: 原真实 SQLite 叶。
        kill: 是否给原 child 发送真实 SIGKILL。
        monkeypatch: 只观测父 Python 的潜在辅助打开。
    Returns:
        无。
    Raises:
        AssertionError: 原 scope、锁或 IPC 寿命变化。
    """
    prefix = (db.name, db.name + "-wal", db.name + "-shm")
    original_open = os.open

    def forbid_raw(path: str | bytes | os.PathLike[str] | os.PathLike[bytes], flags: int,
                   mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """排除父 Python 对三个原 inode 额外打开。

        Args:
            path: 真实传给 os.open 的路径。
            flags: 原系统 flags。
            mode: 原系统 mode。
            dir_fd: 原相对目录。
        Returns:
            其它真实文件的原描述符。
        Raises:
            AssertionError: 父试图开启 SQLite 族辅助 FD。
        """
        assert os.path.basename(os.fsdecode(path)) not in prefix
        return original_open(path, flags, mode, dir_fd=dir_fd)

    with _keeper(db):
        monkeypatch.setattr(os, "open", forbid_raw)
        original = _locks(db)
        assert original[0] == os.getpid()
        error = pytest.raises(_INTEGRITY) if kill else nullcontext()
        with error:
            with _snapshot(workspace) as held:
                assert held.writer.writer_epoch == 0
                active = _locks(db)
                assert active[0] == os.getpid() and os.getpid() in active[1:]
                assert not _exclusive(db)
                child = held._inspector._proc
                assert child.pid != os.getpid()
                held.recheck()
                if kill:
                    child.kill()
                    assert child.wait(timeout=4) < 0
                    assert not _exclusive(db)
                    assert _locks(db) == active
                    held.recheck()
        assert _locks(db)[0] == original[0]
        assert _exclusive(db)
        assert child.poll() is not None
        with _snapshot(workspace) as next_scope:
            assert next_scope.writer.writer_epoch == 0


@pytest.mark.parametrize("kill", (False, True))
def test_host_store_v3_receipt_history_snapshot_abandoned_statement_closes_before_generation(
    workspace: Path, db: Path, kill: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """独立 keeper 区分 SQLite read root 关闭和 generation 解围时刻。

    Args:
        workspace: 实际合成 scope。
        db: 原 SQLite 叶。
        kill: 是否真实中断检查进程。
        monkeypatch: 观察真正的 SQLite 清理边界。
    Returns:
        无。
    Raises:
        AssertionError: 原游标、原读取锁或 generation 泄漏。
    """
    with _child(_KEEPER, db) as keeper:
        assert _line(keeper) == "ready"
        observed: list[tuple[bool, str, list[int | None]]] = []
        original_close = broker._history_close_sqlite_v1

        def close_and_observe(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> bool:
            """结束原处理器实际 SQL 后观察原 generation。

            Args:
                held: 实际原只读事务。
            Returns:
                原实际清理结果。
            Raises:
                AssertionError: 清理后原 read mark 仍在。
            """
            result = original_close(held)
            observed.append((_exclusive(db), _command(keeper, "lock"), _locks(db)))
            return result

        monkeypatch.setattr(broker, "_history_close_sqlite_v1", close_and_observe)
        borrowed = None
        raw_cursor = None
        stream = None

        def rows(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> Generator[str, None, None]:
            """固定多行实际 SQL，只消费第一项作为遗留扫描。

            Args:
                held: 原实际同一读根。
            Yields:
                原业务测试目录的下一名称。
            Raises:
                sqlite3.Error: 原读取失败。
            """
            with broker._history_cursor_v1(held) as cursor:
                for row in cursor.execute(_QUERY):
                    name: str = row[0]
                    yield name

        error = pytest.raises(_INTEGRITY) if kill else nullcontext()
        with error:
            with _snapshot(workspace) as held:
                assert _command(keeper, "lock") == str(os.getpid())
                assert os.getpid() in _locks(db)[1:]
                borrowed = broker._history_cursor_v1(held)
                raw_cursor = borrowed.__enter__()
                assert raw_cursor.execute(_QUERY).fetchone() is not None
                stream = broker._HistoryIterationV1(held, rows(held))
                assert next(stream)
                if kill:
                    child = held._inspector._proc
                    child.kill()
                    assert child.wait(timeout=4) < 0
                    assert not _exclusive(db)
                    held.recheck()
        assert len(observed) == 1
        generation_was_free, reader_in_main, all_locks = observed[0]
        assert not generation_was_free and reader_in_main == "null"
        assert os.getpid() not in all_locks[1:]
        assert _exclusive(db) and raw_cursor is not None and borrowed is not None and stream is not None
        with pytest.raises(sqlite3.ProgrammingError):
            raw_cursor.fetchone()
        with pytest.raises(StopIteration):
            next(stream)
        borrowed.__exit__(None, None, None)


def test_host_store_v3_receipt_history_snapshot_unproven_sqlite_cleanup_quarantine(workspace: Path, db: Path) -> None:
    """真正故障子进程在 GC 后继续阻住 generation，OS 退出才释放。

    Args:
        workspace: 实际合成 scope。
        db: 原 SQLite 叶。
    Returns:
        无。
    Raises:
        AssertionError: 原锁被 GC、重入或错误收尾释放。
    """
    with _child(_KEEPER, db) as keeper:
        assert _line(keeper) == "ready"
        with _child(_POISON, workspace, isolated=False) as owner:
            assert _line(owner) == "quarantined"
            assert not _exclusive(db)
            assert owner.pid in _locks(db)[1:]
            owner.kill()
            assert owner.wait(timeout=4) < 0
        assert _exclusive(db) and owner.pid not in _locks(db)[1:]


@pytest.mark.parametrize("missing", ("wal", "shm", "both"))
def test_host_store_v3_receipt_history_snapshot_missing_sidecar_never_connects(
    workspace: Path, db: Path, missing: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """曾存在或缺席一叶均不得借 SQLite 创建新 sidecar。

    Args:
        workspace: 实际合成 scope。
        db: 已建立的实际 SQLite 叶。
        missing: 被预检拒绝的缺失组合。
        monkeypatch: 记录父 SQLite 原入口不会执行。
    Returns:
        无。
    Raises:
        AssertionError: 因缺失侧文件意外触发 SQLite。
    """
    def forbidden() -> None:
        """父尝试打开 SQLite 即使本意是只读也为失败。

        Returns:
            无。
        Raises:
            AssertionError: 预检后意外连接。
        """
        raise AssertionError("unexpected connect")

    with _keeper(db):
        for suffix in ("wal", "shm") if missing == "both" else (missing,):
            db.with_name(db.name + "-" + suffix).unlink()
        before = sorted(db.parent.iterdir())
        monkeypatch.setattr(sqlite3, "connect", forbidden)
        with pytest.raises(_INTEGRITY), _snapshot(workspace):
            pytest.fail("missing sidecar accepted")
        assert sorted(db.parent.iterdir()) == before


def test_host_store_v3_receipt_history_snapshot_segment_bytes_and_pending(workspace: Path, db: Path) -> None:
    """通过真实管道取得大于单块的物理原字节并拒绝原 pending。

    Args:
        workspace: 原合成真正目录。
        db: 已发布 SQLite 叶。
    Returns:
        无。
    Raises:
        AssertionError: 段字节被截断，或 pending 被错误接受。
    """
    archive = db.parent / _ARCHIVE
    archive.mkdir(mode=0o700)
    lock = archive / "segment.1.lock-v1"
    final = archive / (_DIGEST.hex() + ".cbor")
    payload = bytes(range(256)) * 601
    for path, body in ((lock, b""), (final, payload)):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
    with _keeper(db):
        with _snapshot(workspace) as held:
            assert held._inspector.read_segment(1, _DIGEST, len(payload)) == payload
            held._inspector.recheck_segment(1)
        pending = final.with_suffix(".cbor.pending-v1")
        pending.touch(mode=0o600)
        with pytest.raises(_HostStoreReceiptHistoryPendingError):
            with _snapshot(workspace) as held:
                held._inspector.read_segment(1, _DIGEST, len(payload))
        assert pending.exists() and final.read_bytes() == payload


@pytest.mark.parametrize("directory", (False, True))
def test_host_store_v3_receipt_history_snapshot_actual_native_acl_reject(
    workspace: Path, db: Path, directory: bool,
) -> None:
    """真实扩展/默认 ACL 保持私有模式却被实际 FD 检查拒绝。

    Args:
        workspace: 已发布的合成 scope。
        db: 原 SQLite 叶。
        directory: 是否检查 Host 私有父目录。
    Returns:
        无。
    Raises:
        AssertionError: 原文件权限不足或 real ACL 意外通过。
    """
    target = db.parent if directory else db
    with _keeper(db):
        if sys.platform == "darwin":
            subprocess.run(("/bin/chmod", "+a", "everyone allow read", str(target)), check=True, timeout=4)
        elif sys.platform == "linux":
            rows = ((1, 7 if directory else 6, 0xffffffff), (2, 0, os.getuid() + 1),
                    (4, 0, 0xffffffff), (16, 0, 0xffffffff), (32, 0, 0xffffffff))
            attribute = "system.posix_acl_default" if directory else "system.posix_acl_access"
            wire = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *row) for row in rows)
            os.setxattr(target, attribute, wire)
        else:
            pytest.fail("native Unix platform required")
        assert target.stat().st_mode & 0o7777 == (0o700 if directory else 0o600)
        with pytest.raises(_INTEGRITY), _snapshot(workspace):
            pytest.fail("extended ACL accepted")


_OPEN_HOSTILE = """
import os,struct,time
header=struct.Struct(">4sBBQI")
request=os.read(0,4096)
mode={mode!r}
magic,version,op,seq,n=header.unpack_from(request)
assert (magic,version,op,seq,n)==(b"RHS1",1,1,1,80)
nonce=request[header.size:header.size+32]
pid=os.getpid()
if mode=="late":
    time.sleep(3)
if mode=="nonce":
    nonce=bytes((nonce[0]^1,))+nonce[1:]
if mode=="pid":
    pid+=1
if mode=="sequence":
    seq+=1
if mode=="oversized":
    os.write(1,header.pack(b"RHS1",1,129,seq,4097))
elif mode=="short":
    os.write(1,b"RHS1")
else:
    frame=header.pack(b"RHS1",1,129,seq,40)+nonce+pid.to_bytes(8,"big")
    os.write(1,frame*2 if mode=="extra" else frame)
if mode!="short":
    os.read(0,4096)
"""

_SEGMENT_EX = """
import fcntl,os,sys
fd=os.open(sys.argv[1],os.O_RDWR|os.O_NOFOLLOW)
fcntl.flock(fd,fcntl.LOCK_EX)
print("held",flush=True)
assert sys.stdin.readline()=="release\\n"
os.close(fd)
print("released",flush=True)
"""


@pytest.mark.parametrize("variant", ("nonce", "pid", "sequence", "oversized", "short", "extra", "late"))
def test_host_store_v3_receipt_history_snapshot_closed_pipe_controls(
    workspace: Path, db: Path, variant: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实匿名管道错首帧、额外帧或迟到均无来源输出。

    Args:
        workspace: 实际合成库的根。
        db: 有真实 owner 的 SQLite 叶。
        variant: 当前合成传输故障。
        monkeypatch: 在单次合成运行替换编译期 worker 程序，制造真实 pipe 事件。
    Returns:
        无。
    Raises:
        AssertionError: 非规范反例被接纳或父 generation 未释放。
    """
    monkeypatch.setattr(broker, "_HISTORY_WORKER_BOOTSTRAP", _OPEN_HOSTILE.format(mode=variant))
    deadline = monotonic_ns() + (600_000_000 if variant == "late" else _LIMIT_NS)
    with _keeper(db):
        if variant == "late":
            with pytest.raises(_HostStoreReceiptHistoryBusyError) as busy:
                with broker._hold_host_store_receipt_history_snapshot_v1(str(workspace), deadline_monotonic_ns=deadline):
                    pytest.fail("late child published")
            assert busy.value.reason == "DEADLINE"
        else:
            with pytest.raises(_INTEGRITY), broker._hold_host_store_receipt_history_snapshot_v1(
                str(workspace), deadline_monotonic_ns=deadline,
            ):
                pytest.fail("noncanonical worker reply published")
        assert _exclusive(db)


def test_host_store_v3_receipt_history_snapshot_worker_file_pin_never_rebinds(
    workspace: Path, db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """错误的固定代码摘要无法开启任何 SQLite 快照。

    Args:
        workspace: 原测试工作区路径。
        db: 真实 owner 打开的库。
        monkeypatch: 控制者固定代码 pin 错位的合成测试。
    Returns:
        无。
    Raises:
        AssertionError: 错误摘要仍运行文件检查器或只读查询。
    """
    monkeypatch.setattr(broker, "_HISTORY_WORKER_SHA", bytes(32))
    with _keeper(db), pytest.raises(_INTEGRITY), _snapshot(workspace):
        pytest.fail("wrong code digest")


@pytest.mark.parametrize("drift", ("case", "clone", "opening_shm"))
def test_host_store_v3_receipt_history_snapshot_nofollow_file_drift(
    workspace: Path, db: Path, drift: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """拒绝改大小写、同内容新 inode 和 SQLite opening sidecar 非协作漂移。

    Args:
        workspace: 实际合成 scope。
        db: 实际库文件。
        drift: 当前测试真实文件状态的变化。
        monkeypatch: 只在 opening 负对照模拟外部时序。
    Returns:
        无。
    Raises:
        AssertionError: 漂移接受，或最初物理证据被清理。
    """
    moved = db.parent / "retained-foreign-inode"
    shm = db.with_name(db.name + "-shm")
    wal = db.with_name(db.name + "-wal")
    with _child(_KEEPER, db) as keeper:
        assert _line(keeper) == "ready"
        if drift == "case":
            alternate = wal.with_name(wal.name.upper())
            wal.rename(alternate)
            with pytest.raises(_INTEGRITY), _snapshot(workspace):
                pytest.fail("archive casing alias published")
            assert alternate in wal.parent.iterdir()
        elif drift == "clone":
            with pytest.raises(_INTEGRITY):
                with _snapshot(workspace) as held:
                    old_inode = wal.stat().st_ino
                    wal.rename(moved)
                    wal.write_bytes(moved.read_bytes())
                    assert wal.stat().st_ino != old_inode
                    held.recheck()
            assert moved.exists() and wal.exists()
        else:
            native = sqlite3.connect

            def with_drift(path: str, *, uri: bool, timeout: float, isolation_level: None) -> sqlite3.Connection:
                """在真实 sqlite3 连接打开前移动已验证 shm。

                Args:
                    path: 实际新连接的只读 URI。
                    uri: 使用 URI 原选项。
                    timeout: 原零等待。
                    isolation_level: 原显式事务模式。
                Returns:
                    真实原 SQLite 读连接。
                Raises:
                    sqlite3.Error: SQLite 自身发现实际数据漂移。
                """
                assert path.endswith("?mode=ro")
                shm.rename(moved)
                return native(path, uri=uri, timeout=timeout, isolation_level=isolation_level)

            monkeypatch.setattr(sqlite3, "connect", with_drift)
            with pytest.raises(_INTEGRITY), _snapshot(workspace):
                pytest.fail("opening sidecar drift published")
            assert moved.exists()
            if shm.exists():
                assert shm.stat().st_ino != moved.stat().st_ino
            assert _exclusive(db)


def test_host_store_v3_receipt_history_snapshot_segment_contention_and_nearest_release(
    workspace: Path, db: Path,
) -> None:
    """真实段独占冲突先期限拒绝，邻近释放时下一实际读取成功。

    Args:
        workspace: 实际已发布的 scope。
        db: 当前真实 SQLite 叶。
    Returns:
        无。
    Raises:
        AssertionError: 实际锁竞争没有约束读取或释放后仍读不到原数据。
    """
    archive = db.parent / _ARCHIVE
    archive.mkdir(mode=0o700)
    lock = archive / "segment.1.lock-v1"
    final = archive / (_DIGEST.hex() + ".cbor")
    lock.touch(mode=0o600)
    fixture = b"synthetic existing archive payload"
    final.write_bytes(fixture)
    with _keeper(db):
        with _child(_SEGMENT_EX, lock) as owner:
            assert _line(owner) == "held"
            with pytest.raises(_HostStoreReceiptHistoryBusyError) as busy:
                with broker._hold_host_store_receipt_history_snapshot_v1(
                    str(workspace), deadline_monotonic_ns=monotonic_ns() + 600_000_000,
                ) as held:
                    held._inspector.read_segment(1, _DIGEST, len(fixture))
            assert busy.value.reason in ("LOCK_CONTENDED", "DEADLINE")
            assert _exclusive(db) and _command(owner, "release") == "released"
        with _child(_SEGMENT_EX, lock) as owner:
            assert _line(owner) == "held"

            def release_nearby() -> None:
                """实际释放外部独占段锁。

                Returns:
                    无。
                Raises:
                    AssertionError: 外部原段锁未确实释放。
                """
                sleep(0.05)
                assert _command(owner, "release") == "released"

            release = Thread(target=release_nearby)
            with _snapshot(workspace) as held:
                release.start()
                try:
                    assert held._inspector.read_segment(1, _DIGEST, len(fixture)) == fixture
                finally:
                    release.join(timeout=5)
                assert not release.is_alive()



def test_host_store_v3_receipt_history_snapshot_actual_popen_reaps_if_queue_fails(
    workspace: Path, db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在真实 Popen 返回后、线程启动前制造资源失败，实查已回收进程和管道。

    Args:
        workspace: 已核合成工作区。
        db: 本测试的实际 SQLite。
        monkeypatch: 局部注入原队列分配失败并记录实际 child。
    Returns:
        无。
    Raises:
        AssertionError: 子仍活着、管道泄漏或 generation 未解除。
    """
    observed: list[subprocess.Popen[bytes]] = []
    original = subprocess.Popen

    def start(args: Sequence[str], *, stdin: int, stdout: int, stderr: int, shell: bool,
              close_fds: bool, pass_fds: tuple[int, ...]) -> subprocess.Popen[bytes]:
        """通过实际系统启动子进程。

        Args:
            args: 原固定测试执行参数。
            stdin: 原匿名输入。
            stdout: 原匿名输出。
            stderr: 固定错误目的。
            shell: 原进程 shell 标志。
            close_fds: 原无其它继承选择。
            pass_fds: 原两个授权 FD。
        Returns:
            已由操作系统实际启动的对象。
        Raises:
            OSError: 原系统不能启动。
        """
        child = original(args, stdin=stdin, stdout=stdout, stderr=stderr, shell=shell,
                         close_fds=close_fds, pass_fds=pass_fds)
        observed.append(child)
        return child

    def fail_queue() -> None:
        """拒绝首次队列分配。

        Returns:
            无。
        Raises:
            MemoryError: 合成资源不足。
        """
        raise MemoryError()

    with _keeper(db):
        with monkeypatch.context() as local:
            local.setattr(receipt_files.subprocess, "Popen", start)
            local.setattr(receipt_files, "Queue", fail_queue)
            with pytest.raises(_HostStoreReceiptHistoryResourceError), _snapshot(workspace):
                pytest.fail("allocation failed without resource diagnostic")
        assert len(observed) == 1
        actual = observed[0]
        assert actual.returncode is not None
        assert actual.stdin is not None and actual.stdin.closed
        assert actual.stdout is not None and actual.stdout.closed
        assert _exclusive(db)


def test_host_store_v3_receipt_history_snapshot_archive_filters_only_actual_target(workspace: Path, db: Path) -> None:
    """真实无关规范形状文件不进入实际 worker 的名称缓存。

    Args:
        workspace: 合成已核 Host 目录。
        db: 已发布的真实 SQLite 叶。
    Returns:
        无。
    Raises:
        AssertionError: 缓存不受当前选择范围约束。
    """
    archive = db.parent / _ARCHIVE
    archive.mkdir(mode=0o700)
    lock = "segment.1.lock-v1"
    final = _DIGEST.hex() + ".cbor"
    wanted = frozenset((lock, final))
    for index in range(2, 50):
        (archive / f"segment.{index}.lock-v1").touch(mode=0o600)
        (archive / (index.to_bytes(32, "big").hex() + ".cbor")).touch(mode=0o600)
    (archive / lock).touch(mode=0o600)
    payload = b"only actual requested synthetic bytes"
    (archive / final).write_bytes(payload)
    with _keeper(db):
        with ExitStack() as stack:
            host = os.open(db.parent, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
            stack.callback(os.close, host)
            owner = os.geteuid(), os.getegid()
            bound = receipt_worker._bind(stack, host, _ARCHIVE, owner, directory=True)
            worker = receipt_worker._Scope(host, receipt_worker._identity(os.fstat(host), full=False), owner,
                                          monotonic_ns() + _LIMIT_NS, (), bound, {}, set())
            worker.check(scan=True)
            assert worker.names == set()
            assert worker.archive_names(required=wanted) == wanted
            assert worker.archive_names(force=True) == wanted
        with _snapshot(workspace) as held:
            assert held._inspector.read_segment(1, _DIGEST, len(payload)) == payload
            held._inspector.recheck_segment(1)


def test_host_store_v3_receipt_history_snapshot_reservation_and_expired_handle(workspace: Path, db: Path) -> None:
    """验证真实进程内互斥、同线程重入、原截止与失效快照。

    Args:
        workspace: 合成已核 Host 根。
        db: 实际合成 SQLite。
    Returns:
        无。
    Raises:
        AssertionError: 第二个实际快照或失效原句柄绕过内部边界。
    """
    with pytest.raises(_HostStoreReceiptHistoryBusyError) as expired:
        with broker._hold_host_store_receipt_history_snapshot_v1(
            str(workspace), deadline_monotonic_ns=monotonic_ns() - 1,
        ):
            pytest.fail("already expired snapshot entered")
    assert expired.value.reason == "DEADLINE"
    with pytest.raises(_INTEGRITY), broker._hold_host_store_receipt_history_snapshot_v1(
        str(workspace), deadline_monotonic_ns=True,
    ):
        pytest.fail("bool deadline")
    reasons: list[str] = []

    def collide() -> None:
        """在持有其他线程的 scope 时测试实际互斥。

        Returns:
            无。
        Raises:
            AssertionError: 争用的第二根进入。
        """
        try:
            with broker._hold_host_store_receipt_history_snapshot_v1(
                str(workspace), deadline_monotonic_ns=monotonic_ns() + 100_000_000,
            ):
                pytest.fail("concurrent second read root")
        except _HostStoreReceiptHistoryBusyError as error:
            reasons.append(error.reason)

    with _keeper(db):
        with _snapshot(workspace) as held:
            with pytest.raises(_INTEGRITY), _snapshot(workspace):
                pytest.fail("same thread reentered")
            other = Thread(target=collide)
            other.start()
            other.join(timeout=5)
            assert not other.is_alive() and reasons == ["LOCK_CONTENDED"]
        with pytest.raises(_INTEGRITY):
            _ = held.writer
        with pytest.raises(_INTEGRITY):
            held.recheck()


def test_host_store_v3_receipt_history_snapshot_actual_readonly_dml_and_catalog_guard(
    workspace: Path, db: Path,
) -> None:
    """实际 SQLite 拒绝写入，已改目录的真合成库也被拒绝。

    Args:
        workspace: 已建好的正向合成范围。
        db: 原 SQLite 叶。
    Returns:
        无。
    Raises:
        AssertionError: 只读写入成功或错误 catalog 被接纳。
    """
    with _keeper(db) as keeper:
        with pytest.raises(_INTEGRITY):
            with _snapshot(workspace) as held, broker._history_cursor_v1(held) as cursor:
                cursor.execute("DELETE FROM main.host_store_writer_state")
        assert keeper.execute("SELECT count(*) FROM main.host_store_writer_state").fetchone() == (1,)
        keeper.execute("CREATE TABLE synth_only_catalog_drift (x)")
        with pytest.raises(_INTEGRITY), _snapshot(workspace):
            pytest.fail("drifted real catalog")
        assert _exclusive(db)
