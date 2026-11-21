"""真实只读物理快照、独立 FD 进程和登记 SQLite 语句的合成验收。"""

from collections.abc import Generator, Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import astuple, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import sqlite3
import struct
import subprocess
import sys
from threading import Thread
from time import monotonic_ns, sleep
from typing import cast

import pytest

from dayu.host import host_store_v3_operation_contracts as contracts
from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.packaging.host_store_v3 import _receipt_history_fd_worker as receipt_worker
from dayu.packaging.host_store_v3 import _receipt_history_files as receipt_files
from dayu.packaging.host_store_v3 import receipt_archive as archive
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.packaging.host_store_v3._receipt_history_files import (
    _HostStoreReceiptHistoryBusyError,
    _HostStoreReceiptHistoryIntegrityError,
    _HostStoreReceiptHistoryPendingError,
    _HostStoreReceiptHistoryResourceError,
)
from dayu.workspace_paths import build_host_store_default_path
from tests.application import test_host_store_v3_admin_transforms as admin
from tests.application import test_host_store_v3_first_admin_preimage as first
from tests.application import test_host_store_v3_receipt_archive as a0
from tests.application import test_host_store_v3_runtime_slot_owner as runtime_slot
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
    locator = ((1, _DIGEST, len(payload)),)
    with _keeper(db):
        with _snapshot(workspace) as held:
            held._inspector.bind_segments(locator, len(locator))
            assert held._inspector.read_segment(1, _DIGEST, len(payload)) == payload
            held._inspector.recheck_segment(1)
        pending = final.with_suffix(".cbor.pending-v1")
        pending.touch(mode=0o600)
        with pytest.raises(_HostStoreReceiptHistoryPendingError):
            with _snapshot(workspace) as held:
                held._inspector.bind_segments(locator, len(locator))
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
                    held._inspector.bind_segments(((1, _DIGEST, len(fixture)),), 1)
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
                held._inspector.bind_segments(((1, _DIGEST, len(fixture)),), 1)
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
                                          monotonic_ns() + _LIMIT_NS, (), bound, {})
            worker.check(scan=True)
            assert not worker.names
            worker.declare_locators(receipt_worker._SEGMENT.pack(1, _DIGEST, len(payload)))
            worker.bind_locators(1)
            worker.check_archive_names(force=True)
            assert worker.names == wanted
        with _snapshot(workspace) as held:
            held._inspector.bind_segments(((1, _DIGEST, len(payload)),), 1)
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


native_first_admin = admin.native_first_admin
native_workspace = admin.native_workspace
legacy = admin.legacy
legacy_base = admin.legacy_base
legacy_mode = admin.legacy_mode
archive_golden = a0.archive_golden
golden = a0.golden

_HISTORY_CODEC = archive.HostStoreReceiptArchiveSerializerV1
_A0 = archive.HostStoreOperationReceiptV1
_DURABLE_HISTORY_TABLES = (
    "sessions", "runs", "pending_conversation_turns", "reply_outbox", "permits",
    "host_store_operation_receipts", "host_store_receipt_segments", "host_store_writer_state",
)


@dataclass(frozen=True, slots=True)
class _NativeHistory:
    """真实合成 SQLite 提交对应的独立原段、活回执与 W19。"""

    receipts: tuple[_A0, ...]
    sealed: tuple[archive.HostStoreReceiptArchiveSegmentV1, ...]
    writer: contracts.WriterRecordV1

    @property
    def begin(self) -> _A0:
        """返回实际第一封档的 BEGIN 原回执。"""
        return self.receipts[3]


@contextmanager
def _s2_history(workspace_root: Path) -> Iterator[broker._OwnedHostStoreReceiptHistoryV1]:
    """从正式私有 S2 入口打开真实历史，使用本地合成测试期限。"""
    with broker._hold_host_store_receipt_history_v1(
        str(workspace_root), deadline_monotonic_ns=monotonic_ns() + _LIMIT_NS,
    ) as held:
        yield held


def _s2_template(golden_doc: a0._Fixture, name: str) -> _A0:
    """从未经修改的独立原 A0 黄金取得结构模板。"""
    return a0._decode_golden(next(vector for vector in golden_doc["vectors"] if vector["id"] == name))


def _s2_adjacent(
    template: _A0, previous: _A0, segment: int, local: int, manifest: bytes, *, boot: bytes | None = None,
) -> _A0:
    """连接先前实际回执和本次原模板，设置精确合成 M 与相邻坐标。

    Args:
        template: 独立结构 A0 参考向量。
        previous: 实际已形成的原直接前驱。
        segment: 当前真实段号。
        local: 该段本地序位。
        manifest: 实际定义 ADMIN 的当前 M。
        boot: 可选新原 boot，用于明确的跨 boot 正反例。
    Returns:
        已按原 serializer 重封的相邻回执。
    Raises:
        ValueError: 模板与原 schema 不合。
    """
    fields = previous.body.fields
    candidate = a0._lineage_receipt(
        template, previous, ordinal=cast(int, fields[0]) + 1, segment=segment, local=local,
        boot=cast(bytes, fields[100]) if boot is None else boot, utc_us=cast(int, fields[101]) + 1,
    )
    return a0._amend_receipt(candidate, {16: manifest})


def _s2_seal_fixture(
    directory: Path, connection: sqlite3.Connection, receipts: tuple[_A0, ...],
    prior: tuple[archive.HostStoreReceiptArchiveSegmentV1, ...],
) -> archive.HostStoreReceiptArchiveSegmentV1:
    """合成测试写入真实 canonical 实物、P15 和规范锁，不模拟发布者授权。

    Args:
        directory: 真实合成归档目录。
        connection: 当前本测试独占的根事务。
        receipts: 已形成的原相邻 A0。
        prior: 已写入的同一历史段。
    Returns:
        由原 serializer 核验的段及实际落盘字节。
    Raises:
        ValueError 或 sqlite3.Error: 原归档不合。
    """
    segment = a0._seal_history(receipts, prior)
    checkpoint = a0._history_checkpoint(segment)
    final = directory / (segment.segment_sha256 + ".cbor")
    lock = directory / f"segment.{segment.segment_id}.lock-v1"
    for path, raw in ((final, segment.canonical_bytes), (lock, b"")):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as opened:
            opened.write(raw)
    connection.execute(
        "INSERT INTO main.host_store_receipt_segments VALUES (" + ",".join("?" for _ in range(15)) + ")",
        astuple(checkpoint),
    )
    return segment


def _s2_history_contents(connection: sqlite3.Connection) -> tuple[tuple[tuple[archive.HostStoreReceiptScalarV1, ...], ...], ...]:
    """独立测试连接依固定表顺序保留所有实际持久值，供零业务写核对。"""
    return tuple(tuple(cast(
        list[tuple[archive.HostStoreReceiptScalarV1, ...]],
        connection.execute("SELECT * FROM main." + table + " ORDER BY 1").fetchall(),
    )) for table in _DURABLE_HISTORY_TABLES)


def _s2_native_admin(native: first._NativeFirstAdmin) -> tuple[tuple[_A0, ...], contracts.WriterRecordV1]:
    """真实提交 INIT、REWRITE，跨新父读取 VERIFY2 后真实提交 STRIP。"""
    owner, identity = admin._parent(native)
    admin._step(owner, identity, 1)
    admin._step(owner, identity, 2)
    restarted, new_identity = admin._parent(native, 2)
    admin._step(restarted, new_identity, 1)
    _, readback2 = admin._step(restarted, new_identity, 2)
    assert contracts._decode_host_store_admin_transform_readback_v1(readback2).current_bitmap == 1
    stage3, _ = admin._step(restarted, new_identity, 3)
    assert contracts._decode_host_store_admin_transform_request_v1(stage3[1]).prior_stage_bytes == readback2

    path = native.inputs.maintenance.canonical_db_path
    with closing(sqlite3.connect(path)) as observed:
        writer = first._writer(observed)
        native_rows = observed.execute(broker._ROTATION_LIVE_SQL, (4,)).fetchall()
    receipts = tuple(_HISTORY_CODEC.read_physical_row(dict(zip(
        archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, raw, strict=True,
    ))) for raw in native_rows)
    assert tuple(r.body.fields[20] for r in receipts) == (None, 1, 3)
    return receipts, writer


def _s2_structural_prepare(
    connection: sqlite3.Connection, before: contracts.WriterRecordV1, members: int,
) -> tuple[_A0, contracts.WriterRecordV1, contracts.WriterRecordV1]:
    """在合成盘上写入由实际前缀独立确定的规范 PREPARE。

    Args:
        connection: 测试中的实际写连接，只用于组装合成历史。
        before: 当前测试已经提交或实际写入的段内 W19 原窗口。
        members: 本段原 operation/status members 数，夹具中两者相同。
    Returns:
        原回执、结构 OPEN 物理记录与实际 ROTATING 原 T 的期望。
    Raises:
        sqlite3.Error 或 ValueError: 合成结构和原契约失配。
    """
    sample = first._rotation_sample(before)
    prepare = broker._seal_active_rotation_prepare_v1(
        before, operation_member_count=members, status_member_count=members,
        sample=sample, chain_boot_ids=frozenset({before.boot_id}),
    )
    projected = runtime_slot._stage_following_archive_fixture(connection, before, prepare)
    return prepare, projected, first._expected_rotation_after(before, prepare, sample)


def _s2_install_split_history(
    native: first._NativeFirstAdmin, golden_doc: a0._Fixture, history_doc: a0._ArchiveFixture, *,
    fault: str = "", expanded: bool = False, rotating: bool = False,
) -> _NativeHistory:
    """用真实 ADMIN 构造两封档和当前 SQLite 活段的独立原生合成源。

    Args:
        native: 原真实五表、scope、C 前像与既有 ADMIN owner。
        golden_doc: 原旋转或普通参考向量。
        history_doc: 独立 token/续接 A0 refs。
        fault: 可选仅修改真实物理证据的变异。
        expanded: 在真实活段内放入原 33MB 格式回执。
        rotating: 在当前实际活段写入结构上已核的非首段 PREPARE。
    Returns:
        同一合成盘实际提交的原定位和 W19。
    Raises:
        ValueError 或 sqlite3.Error: 任一测试证据未正确构造。
    """
    history, before = _s2_native_admin(native)
    manifest, boot = before.activation_manifest_sha256, before.boot_id
    path = native.inputs.maintenance.canonical_db_path
    directory = path.parent / _ARCHIVE
    directory.mkdir(mode=0o700)
    token_templates = a0._archive_receipts(a0._archive_case(history_doc, "same-segment-all-statuses"))
    if fault == "historical-report":
        previous, target = history[-2:]
        request = contracts._decode_host_store_admin_transform_request_v1(cast(bytes, target.body.fields[7]))
        report = contracts._decode_host_store_admin_transform_readback_v1(request.prior_stage_bytes)
        wrong = contracts._encode_host_store_admin_transform_readback_v1(replace(report, original_result_sha256=b"x" * 32))
        request = replace(request, prior_stage_bytes=wrong, prior_stage_result_sha256=sha256(wrong).digest())
        result = contracts._decode_host_store_admin_transform_result_v1(cast(bytes, target.body.fields[15]))
        result = replace(result, request_sha256=sha256(contracts._encode_host_store_admin_transform_request_v1(request)).digest(),
                         prior_stage_result_sha256=request.prior_stage_result_sha256)
        modified = _HISTORY_CODEC.seal(broker._admin_pending_body_v1(
            request, result, previous, broker.HostStoreClockSampleV1(
                boot, before.last_committed_utc_us, before.last_clock_monotonic_us,
            ),
        ))
        history = (*history[:2], modified)
        before = replace(before, defining_receipt_sha256=bytes.fromhex(modified.receipt_sha256),
                         receipt_chain_head_sha256=bytes.fromhex(modified.receipt_sha256))
    begin = _s2_adjacent(token_templates[0], history[-1], 1, 4, manifest)
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        first._begin_admin_fixture(connection)
        prefix1 = runtime_slot._stage_following_archive_fixture(connection, before, begin)
        prepare1, prepared1, _ = _s2_structural_prepare(connection, prefix1, 1)
        sealed1 = (*history, begin, prepare1)
        first_seal = _s2_seal_fixture(directory, connection, sealed1, ())

        finalize_template = _s2_template(golden_doc, "internal-rotate-finalize")
        create_template = _s2_template(golden_doc, "run-create")
        finalize2 = _s2_adjacent(finalize_template, prepare1, 2, 1, manifest,
                                 boot=b"B" * 16 if fault == "retired-boot" else None)
        segment2 = runtime_slot._stage_following_archive_fixture(connection, prepared1, finalize2, archived=first_seal)
        if fault == "retired-boot":
            connection.execute("UPDATE main.host_store_writer_state SET boot_id=?", (finalize2.body.fields[100],))
            segment2 = first._writer(connection)
        fail = _s2_adjacent(token_templates[1], finalize2, 2, 2, manifest)
        segment2 = runtime_slot._stage_following_archive_fixture(connection, segment2, fail, begin=begin)
        sealed_role = finalize_template if fault == "extra-sealed-finalize" else create_template
        normal = _s2_adjacent(sealed_role, fail, 2, 3, b"m" * 32 if fault == "sealed-manifest" else manifest)
        prefix2 = runtime_slot._stage_following_archive_fixture(connection, segment2, normal)
        if fault == "missing-sealed-prepare":
            sealed2 = finalize2, fail, normal
            prepared2 = prefix2
        else:
            prepare2, prepared2, _ = _s2_structural_prepare(
                connection, prefix2, 0 if fault == "sealed-prepare-counter" else 1,
            )
            sealed2 = finalize2, fail, normal, prepare2
        second_seal = _s2_seal_fixture(directory, connection, sealed2, (first_seal,))

        anchor = create_template if fault == "ordinary-anchor" else finalize_template
        final_manifest = b"m" * 32 if fault == "finalize-manifest" else manifest
        finalize3 = _s2_adjacent(anchor, sealed2[-1], 3, 1, final_manifest, boot=boot if fault == "retired-boot" else None)
        staged_writer = runtime_slot._stage_following_archive_fixture(connection, prepared2, finalize3, archived=second_seal)
        if fault == "retired-boot":
            connection.execute("UPDATE main.host_store_writer_state SET boot_id=?", (boot,))
            staged_writer = first._writer(connection)
        repair = _s2_adjacent(token_templates[2], finalize3, 3, 2, manifest)
        staged_writer = runtime_slot._stage_following_archive_fixture(connection, staged_writer, repair, begin=begin)
        complete = _s2_adjacent(token_templates[3], repair, 3, 3, manifest)
        source_begin = begin
        if fault == "duplicate-token":
            complete = a0._amend_receipt(_s2_adjacent(token_templates[0], repair, 3, 3, manifest), {26: 12})
            source_begin = None
        if fault == "duplicate-operation":
            complete = a0._amend_receipt(_s2_adjacent(create_template, repair, 3, 3, manifest), {8: normal.body.fields[8]})
            source_begin = None
        if fault == "status-splice":
            source_begin = a0._amend_receipt(begin, {23: b"x" * 32})
            complete = a0._amend_receipt(complete, {23: b"x" * 32})
        staged_writer = runtime_slot._stage_following_archive_fixture(connection, staged_writer, complete, begin=source_begin)
        live = (finalize3, repair, complete)
        if fault in ("live-manifest", "extra-live-finalize"):
            live_role = finalize_template if fault == "extra-live-finalize" else create_template
            another = _s2_adjacent(live_role, complete, 3, 4, b"m" * 32 if fault == "live-manifest" else manifest)
            staged_writer = runtime_slot._stage_following_archive_fixture(connection, staged_writer, another)
            live = (*live, another)
        if expanded:
            payload = b"\xa5\x00\x02" + bytes(33_688_579 - 3)
            large = _s2_adjacent(_s2_template(golden_doc, "run-cancel-applied"), complete, 3, 4, manifest)
            large = a0._amend_receipt(large, {14: sha256(payload).digest(), 15: payload})
            staged_writer = runtime_slot._stage_following_archive_fixture(connection, staged_writer, large)
            live = (*live, large)
        if rotating or fault in ("false-rotating", "prepare-counter", "prepare-t", "open-prepare"):
            if fault != "false-rotating":
                prepare, _, after = _s2_structural_prepare(
                    connection, staged_writer, 1 if fault == "prepare-counter" else 2,
                )
                digest = (b"x" * 32).hex() if fault == "prepare-t" else after.last_transaction_sha256.hex()
                connection.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", (digest,))
                live = (*live, prepare)
            if fault != "open-prepare":
                connection.execute("UPDATE main.host_store_writer_state SET receipt_rotation_state='ROTATING'")
        if fault == "older-definer":
            connection.execute(
                "UPDATE main.host_store_writer_state SET defining_receipt_ordinal=2,defining_receipt_sha256=?",
                (history[1].receipt_sha256,),
            )
        if fault == "ordinary-definer":
            connection.execute(
                "UPDATE main.host_store_writer_state SET defining_receipt_segment_id=3,defining_receipt_ordinal=?,"
                "defining_receipt_sha256=?", (complete.body.fields[0], complete.receipt_sha256),
            )
        if fault == "count":
            connection.execute("UPDATE main.host_store_writer_state SET active_segment_canonical_byte_count=active_segment_canonical_byte_count+1")
        if fault == "missing-checkpoint":
            connection.execute("DELETE FROM main.host_store_receipt_segments WHERE segment_id=1")
        if fault == "missing-live":
            connection.execute("DELETE FROM main.host_store_operation_receipts WHERE segment_receipt_ordinal=2")
        observed = first._writer(connection)
        connection.commit()
    if fault in ("archive-bytes", "rotating-archive-bytes"):
        file = directory / (first_seal.segment_sha256 + ".cbor")
        raw = bytearray(file.read_bytes())
        raw[-1] ^= 1
        file.write_bytes(raw)
    return _NativeHistory((*sealed1, *sealed2, *live), (first_seal, second_seal), observed)


_S2_COLD_CHILD = """
from hashlib import sha256
import json, sys
from time import monotonic_ns
from dayu.packaging.host_store_v3 import runtime_broker_handlers as b
root, id_hex, digest_hex, semantic_hex, session, incarnation, generation = sys.argv[1:]
with b._hold_host_store_receipt_history_v1(root, deadline_monotonic_ns=monotonic_ns()+15000000000) as owner:
    token = owner.find_begin_by_token_id(bytes.fromhex(id_hex))
    assert token is not None
    semantic = owner.find_operation("SESSION_CLEAR_INTENT_BEGIN_V1", 1, bytes.fromhex(semantic_hex))
    assert semantic is not None and semantic.canonical_bytes == token.canonical_bytes
    assert owner.find_begin_by_token_id(bytes.fromhex(digest_hex)) is None
    assert owner.read_ordinal(owner.writer.writer_epoch + 1) is None
    matches = [r.ordinal for r in owner.iter_clear_intent(session, int(incarnation), int(generation))]
    members = [(r.source, r.segment_id, r.ordinal, r.receipt_sha256.hex(), sha256(r.canonical_bytes).hexdigest())
               for r in owner.iter_verified_range(1, owner.writer.writer_epoch)]
    pinned = owner.read_ordinal(token.ordinal, expected_sha256=token.receipt_sha256)
    assert pinned is not None and pinned.canonical_bytes == token.canonical_bytes
    result = [owner.writer.transform_bitmap, token.ordinal, matches, members]
print(json.dumps(result))
"""


def test_host_store_v3_receipt_history_owner_split_native_cold(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, archive_golden: a0._ArchiveFixture,
) -> None:
    """独立 PID 从两段真实文件和同一 SQLite 冷读五类索引并证明零持久写。"""
    staged = _s2_install_split_history(native_first_admin, golden, archive_golden)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    fields = staged.begin.body.fields
    with _keeper(path) as keeper:
        before = _s2_history_contents(keeper)
        archive_before = tuple((item, item.stat(), item.read_bytes()) for item in (path.parent / _ARCHIVE).iterdir())
        child = subprocess.run((
            sys.executable, "-B", "-c", _S2_COLD_CHILD, str(native_first_admin.inputs.workspace),
            cast(bytes, fields[22]).hex(), cast(bytes, fields[23]).hex(), cast(bytes, fields[8]).hex(),
            cast(str, fields[25]), str(fields[29]), str(fields[26]),
        ), capture_output=True, text=True, check=False, timeout=20)
        assert child.returncode == 0, child.stderr
        assert _s2_history_contents(keeper) == before
        for name, stat, raw in archive_before:
            post = name.stat()
            # 真实读取可更新 atime；不把这一易失读取时间误当业务写。
            assert (post.st_dev, post.st_ino, post.st_mode, post.st_uid, post.st_gid, post.st_nlink, post.st_size,
                    post.st_mtime_ns, post.st_ctime_ns) == (
                stat.st_dev, stat.st_ino, stat.st_mode, stat.st_uid, stat.st_gid, stat.st_nlink, stat.st_size,
                stat.st_mtime_ns, stat.st_ctime_ns,
            )
            assert name.read_bytes() == raw
    expected = [
        ["SEALED" if r.body.fields[1] in (1, 2) else "LIVE", r.body.fields[1], r.body.fields[0],
         r.receipt_sha256, sha256(_HISTORY_CODEC.encode_receipt(r)).hexdigest()]
        for r in staged.receipts
    ]
    assert json.loads(child.stdout) == [3, 4, [4, 7, 11, 12], expected]


def test_host_store_v3_receipt_history_owner_seed_and_expired_scope(workspace: Path, db: Path) -> None:
    """只认可实际 seed 空链，原 scope 外的句柄与参数不能交付新结果。"""
    with _keeper(db):
        with _s2_history(workspace) as empty:
            assert empty.writer.writer_epoch == 0
            assert empty.read_ordinal(1) is None and empty.find_operation("RUN_CREATE_V1", 1, bytes(32)) is None
            assert empty.find_begin_by_token_id(bytes(32)) is None
            assert tuple(empty.iter_clear_intent("absent", 1, 1)) == ()
            saved = empty.iter_verified_range(1, 1)
            with pytest.raises(StopIteration):
                next(saved)
            for invalid in (
                lambda: empty.read_ordinal(True),
                lambda: empty.read_ordinal(1, expected_sha256=bytes(32)),
                lambda: empty.find_operation("RUN_CREATE_V1", True, bytes(32)),
                lambda: empty.find_operation("", 1, bytes(32)),
                lambda: empty.find_operation("RUN_CREATE_V1", 1, bytes(31)),
                lambda: empty.find_begin_by_token_id(b"x"),
                lambda: empty.iter_clear_intent("bad", 0, 1),
                lambda: empty.iter_verified_range(2, 1),
            ):
                with pytest.raises(_INTEGRITY):
                    invalid()
        with pytest.raises(_INTEGRITY):
            empty.find_begin_by_token_id(bytes(32))
        with pytest.raises(_INTEGRITY):
            next(saved)


def _s2_foreign_next(
    iterators: tuple[Iterator[broker._ScopedHistoryReceiptV1], ...], errors: list[Exception],
) -> None:
    """另线程在原活 scope 中尝试推进两个未读完的私有迭代器。"""
    for iterator in iterators:
        try:
            next(iterator)
        except Exception as error:
            errors.append(error)


def test_host_store_v3_receipt_history_owner_scopes_real_live_and_sealed(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, archive_golden: a0._ArchiveFixture,
) -> None:
    """留住一个未消费完的真实迭代和结果，退出后没有活读根或可用句柄。"""
    staged = _s2_install_split_history(native_first_admin, golden, archive_golden)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with _keeper(path):
        with _s2_history(native_first_admin.inputs.workspace) as owner:
            saved = owner.iter_verified_range(1, staged.writer.writer_epoch)
            fields = staged.begin.body.fields
            saved_intent = owner.iter_clear_intent(cast(str, fields[25]), cast(int, fields[29]), cast(int, fields[26]))
            first_result = next(saved)
            assert first_result.ordinal == 1 and first_result.source == "SEALED"
            assert next(saved_intent).ordinal == 4
            assert owner.read_ordinal(staged.writer.writer_epoch + 1) is None
            foreign_errors: list[Exception] = []
            thread = Thread(target=_s2_foreign_next, args=((saved, saved_intent), foreign_errors))
            thread.start()
            thread.join(5)
            assert not thread.is_alive() and len(foreign_errors) == 2
            assert all(type(error) is _INTEGRITY for error in foreign_errors)
            with pytest.raises(_INTEGRITY):
                owner.read_ordinal(1, expected_sha256=bytes(32))
            assert not _exclusive(path)
        assert _exclusive(path)
        assert not owner._archives and not owner._lookups.ordinals and not owner._scan.begins
        for iterator in (saved, saved_intent):
            with pytest.raises(_INTEGRITY):
                next(iterator)
        with pytest.raises(_INTEGRITY):
            _ = first_result.canonical_bytes
        with pytest.raises(_INTEGRITY):
            _ = owner.writer
        with pytest.raises(_INTEGRITY):
            owner.read_ordinal(1)


@pytest.mark.parametrize("fault", (
    "historical-report", "status-splice", "duplicate-token", "duplicate-operation", "retired-boot",
    "count", "missing-live", "missing-checkpoint", "archive-bytes", "ordinary-anchor", "finalize-manifest",
    "sealed-manifest", "live-manifest", "missing-sealed-prepare", "extra-sealed-finalize", "extra-live-finalize",
    "sealed-prepare-counter", "open-prepare",
    "older-definer", "ordinary-definer", "false-rotating", "prepare-counter", "prepare-t", "rotating-archive-bytes",
))
def test_host_store_v3_receipt_history_owner_rejects_whole_chain_fault(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, archive_golden: a0._ArchiveFixture, fault: str,
) -> None:
    """全链任一实物或连贯重封失配在第一次查找前拒绝，原库和当前记录不变。"""
    _s2_install_split_history(
        native_first_admin, golden, archive_golden, fault=fault, rotating=fault == "rotating-archive-bytes",
    )
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with _keeper(path) as keeper:
        before = _s2_history_contents(keeper)
        with pytest.raises((_INTEGRITY, archive.HostStoreReceiptArchiveError,
                            archive.HostStoreOperationReceiptSchemaError)):
            with _s2_history(native_first_admin.inputs.workspace):
                pytest.fail("exposed a partly verified history")
        assert _s2_history_contents(keeper) == before


def test_host_store_v3_receipt_history_owner_actual_first_prepare(native_first_admin: first._NativeFirstAdmin) -> None:
    """使用真实首段 PREPARE owner 的持久提交核 BUSY，保留全部两条原 A0。"""
    owner, identity = admin._parent(native_first_admin)
    admin._step(owner, identity, 1)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with _keeper(path) as keeper:
        first._begin_admin_fixture(keeper)
        before = first._writer(keeper)
        (initialized,) = first._load_rotation_rows(keeper, before.activation_manifest_sha256)
        actual = broker._persist_host_store_first_segment_rotation_prepare_v1(
            keeper, first._rotation_sample(before), expected_initialization=initialized,
        )
        keeper.commit()
        previous = _s2_history_contents(keeper)
        with pytest.raises(_HostStoreReceiptHistoryBusyError, match="^BUSY$") as failed:
            with _s2_history(native_first_admin.inputs.workspace):
                pytest.fail("valid ROTATING must not yield history")
        assert failed.value.reason == "ROTATING"
        assert first._load_rotation_rows(keeper, before.activation_manifest_sha256) == (initialized, actual)
        assert _s2_history_contents(keeper) == previous


def test_host_store_v3_receipt_history_owner_structural_prepare_after_real_cross_sealed_begin(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, archive_golden: a0._ArchiveFixture,
) -> None:
    """同一实物含跨段 BEGIN 的晚段 PREPARE 核计数，忽略当前未封档附件。"""
    staged = _s2_install_split_history(native_first_admin, golden, archive_golden, rotating=True)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    directory = path.parent / _ARCHIVE
    pending = directory / (staged.writer.receipt_chain_head_sha256.hex() + ".cbor.pending-v1")
    pending.mkdir(mode=0o700)
    (directory / "segment.3.lock-v1").mkdir(mode=0o700)
    with _keeper(path) as keeper:
        before = _s2_history_contents(keeper)
        with pytest.raises(_HostStoreReceiptHistoryBusyError) as failed:
            with _s2_history(native_first_admin.inputs.workspace):
                pytest.fail("valid ROTATING must not yield history")
        assert failed.value.reason == "ROTATING"
        assert _s2_history_contents(keeper) == before and pending.is_dir()


def test_host_store_v3_receipt_history_owner_actual_max_live_wrapper(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, archive_golden: a0._ArchiveFixture,
) -> None:
    """真实 SQLite 物理列中的原扩容 RUN_CANCEL 保持精确字节并通过同一活段。"""
    staged = _s2_install_split_history(native_first_admin, golden, archive_golden, expanded=True)
    payload = _HISTORY_CODEC.encode_receipt(staged.receipts[-1])
    assert len(payload) > 33_688_579
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with _keeper(path):
        with _s2_history(native_first_admin.inputs.workspace) as owner:
            actual = owner.read_ordinal(staged.writer.writer_epoch)
            assert actual is not None and actual.source == "LIVE" and actual.canonical_bytes == payload
            assert actual.receipt_sha256.hex() == staged.receipts[-1].receipt_sha256


def test_host_store_v3_receipt_history_owner_live_begin_persisted_id(
    native_first_admin: first._NativeFirstAdmin, archive_golden: a0._ArchiveFixture,
) -> None:
    """活 BLOB ID 命中真实 BEGIN，原索引摘要、未知键与其他意图区分。"""
    receipts, before = _s2_native_admin(native_first_admin)
    template = a0._archive_receipts(a0._archive_case(archive_golden, "clear-begin-history"))[0]
    begin = _s2_adjacent(template, receipts[-1], 1, 4, before.activation_manifest_sha256)
    fields = begin.body.fields
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with _keeper(path) as keeper:
        first._begin_admin_fixture(keeper)
        runtime_slot._stage_following_archive_fixture(keeper, before, begin)
        keeper.commit()
        with _s2_history(native_first_admin.inputs.workspace) as owner:
            result = owner.find_begin_by_token_id(cast(bytes, fields[22]))
            assert result is not None and result.source == "LIVE" and result.ordinal == 4
            assert result.receipt == begin and result.canonical_bytes == _HISTORY_CODEC.encode_receipt(begin)
            assert owner.find_begin_by_token_id(cast(bytes, fields[23])) is None
            assert tuple(owner.iter_clear_intent(cast(str, fields[25]), cast(int, fields[29]) + 1, cast(int, fields[26]))) == ()


def _aggregate_segment_files(db: Path, count: int) -> tuple[Path, bytes, tuple[tuple[int, bytes, int], ...]]:
    """构造只有原命名的合成对象和段锁，供真实文件协议验证。"""
    directory = db.parent / _ARCHIVE
    directory.mkdir(mode=0o700)
    payload = b"synthetic aggregate native archive"
    locators = tuple((index, index.to_bytes(32, "big"), len(payload)) for index in range(1, count + 1))
    for index, digest, _ in locators:
        (directory / f"segment.{index}.lock-v1").touch(mode=0o600)
        (directory / (digest.hex() + ".cbor")).write_bytes(payload)
    return directory, payload, locators


@pytest.mark.parametrize("count, unrelated", ((32, False), (64, False), (128, False), (32, True)))
def test_host_store_v3_receipt_history_snapshot_aggregate_directory_scans(
    workspace: Path, db: Path, count: int, unrelated: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """计量真实 scandir 和实际原生段重核，并用 fresh exec 验证真实分帧。"""
    with _keeper(db):
        directory, payload, locators = _aggregate_segment_files(db, count)
        with ExitStack() as stack:
            host = os.open(db.parent, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
            stack.callback(os.close, host)
            owner = os.geteuid(), os.getegid()
            bound = receipt_worker._bind(stack, host, _ARCHIVE, owner, directory=True)
            worker = receipt_worker._Scope(host, receipt_worker._identity(os.fstat(host), full=False), owner,
                                          monotonic_ns() + _LIMIT_NS, (), bound, {})
            scans: list[int] = []
            scandir = os.scandir

            def visits(entries: Iterator[os.DirEntry[str]]) -> Iterator[os.DirEntry[str]]:
                """在同一次真实遍历中计数目录项。"""
                for entry in entries:
                    scans[-1] += 1
                    yield entry

            @contextmanager
            def observe(fd: int) -> Iterator[Iterator[os.DirEntry[str]]]:
                """只对当前实际档目录的 scandir 记录访问计数。"""
                with scandir(fd) as entries:
                    if fd == bound.fd:
                        scans.append(0)
                        yield visits(entries)
                    else:
                        yield entries

            with monkeypatch.context() as counted:
                counted.setattr(receipt_worker.os, "scandir", observe)
                worker.check(scan=True)
                assert not scans
                per_batch = receipt_worker._CONTROL // receipt_worker._SEGMENT.size
                for start in range(0, count, per_batch):
                    worker.declare_locators(b"".join(
                        receipt_worker._SEGMENT.pack(*locator) for locator in locators[start:start + per_batch]
                    ))
                worker.bind_locators(count)
                if unrelated:
                    prior_epoch = os.fstat(bound.fd)
                    (directory / ("f" * 64 + ".cbor")).touch(mode=0o600)
                    # 原生目录的两个操作可能落在 Linux 同一计时刻度。
                    os.utime(bound.fd, ns=(prior_epoch.st_atime_ns, prior_epoch.st_mtime_ns + 1_000_000_000))
                    actual_epoch = os.fstat(bound.fd)
                    assert (actual_epoch.st_mtime_ns, actual_epoch.st_ctime_ns) != (
                        prior_epoch.st_mtime_ns, prior_epoch.st_ctime_ns,
                    )
                for locator in locators:
                    with receipt_worker._segment(worker, *locator) as (opened, _):
                        assert os.read(opened.fd, len(payload)) == payload
                    receipt_worker._recheck_segment(worker, locator[0])
                worker.check(scan=True)
                for locator in locators:
                    receipt_worker._recheck_segment(worker, locator[0])
                assert len(worker.names) == 2 * count
                expected = [2 * count, 2 * count + 1, 2 * count + 1] if unrelated else [2 * count, 2 * count]
                assert scans == expected
        with _snapshot(workspace) as held:
            actual = held._inspector
            actual.bind_segments(iter(locators), count)
            assert actual.read_segment(*locators[-1]) == payload
            assert actual.read_segment(*locators[0]) == payload
            assert actual.read_segment(*locators[-1]) == payload
            actual.recheck_segment(count)
        assert _exclusive(db)


@pytest.mark.parametrize("failure", (
    "no-bind-read", "no-bind-recheck", "partial-finish", "empty-batch", "bad-batch-size", "duplicate-id",
    "duplicate-final", "wrong-count", "duplicate-bind", "declare-after-bind", "unregistered-read",
    "wrong-locator", "untouched-recheck", "case-alias", "replacement",
))
def test_host_store_v3_receipt_history_snapshot_aggregate_closed_locator_states(
    workspace: Path, db: Path, failure: str,
) -> None:
    """原生 worker 拒非法绑定、异名 inode 与重复 read 的实际物理漂移。"""
    directory, payload, locators = _aggregate_segment_files(db, 2)
    with _keeper(db), pytest.raises(_INTEGRITY), _snapshot(workspace) as held:
        probe = held._inspector
        first_locator, second_locator = locators
        first_wire = receipt_files._SEGMENT.pack(*first_locator)
        if failure == "no-bind-read":
            probe.read_segment(*first_locator)
        elif failure == "no-bind-recheck":
            probe.recheck_segment(1)
        elif failure == "partial-finish":
            probe._exchange(receipt_files._LOCATORS, first_wire, receipt_files._LOCATORS_OK, 0)
        elif failure in ("empty-batch", "bad-batch-size", "duplicate-id", "duplicate-final"):
            invalid = {
                "empty-batch": b"", "bad-batch-size": first_wire + b"x", "duplicate-id": first_wire * 2,
                "duplicate-final": first_wire + receipt_files._SEGMENT.pack(2, first_locator[1], first_locator[2]),
            }
            probe._exchange(receipt_files._LOCATORS, invalid[failure], receipt_files._LOCATORS_OK, 0)
        elif failure == "wrong-count":
            probe._exchange(receipt_files._LOCATORS, first_wire, receipt_files._LOCATORS_OK, 0)
            probe._exchange(receipt_files._BIND, receipt_files._U64.pack(2), receipt_files._BIND_OK, 0)
        else:
            declared = locators if failure == "untouched-recheck" else (first_locator,)
            probe.bind_segments(declared, len(declared))
            if failure == "duplicate-bind":
                probe.bind_segments((), 0)
            elif failure == "declare-after-bind":
                probe._exchange(receipt_files._LOCATORS, first_wire, receipt_files._LOCATORS_OK, 0)
            elif failure == "unregistered-read":
                probe.read_segment(*second_locator)
            elif failure == "wrong-locator":
                probe.read_segment(1, first_locator[1], first_locator[2] + 1)
            elif failure == "untouched-recheck":
                assert probe.read_segment(*first_locator) == payload
                probe.recheck_segment(2)
            else:
                actual = directory / (first_locator[1].hex() + ".cbor")
                assert probe.read_segment(*first_locator) == payload
                if failure == "case-alias":
                    actual.rename(actual.with_suffix(".CBOR"))
                else:
                    different = directory / "replacement"
                    different.write_bytes(payload)
                    os.replace(different, actual)
                probe.read_segment(*first_locator)
    assert _exclusive(db)


def test_host_store_v3_receipt_history_snapshot_aggregate_zero_bound(
    workspace: Path, db: Path,
) -> None:
    """零档可显式绑定；S1 物理快照也可不声明档案正常退出。"""
    with _keeper(db):
        assert not (db.parent / _ARCHIVE).exists()
        with _snapshot(workspace) as held:
            held._inspector.bind_segments((), 0)
        with _snapshot(workspace) as physical_only:
            assert physical_only.writer.writer_epoch == 0
        assert not (db.parent / _ARCHIVE).exists() and _exclusive(db)


_HIGH_HISTORY_FDS = """
import os, resource, sys
from contextlib import ExitStack
from time import monotonic_ns
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
assert hard == resource.RLIM_INFINITY or hard >= 1232
if soft != resource.RLIM_INFINITY and soft < 1232:
    resource.setrlimit(resource.RLIMIT_NOFILE, (1232, hard))
with ExitStack() as stack:
    fd = 0
    while fd < 1200:
        fd = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)
        stack.callback(os.close, fd)
    with broker._hold_host_store_receipt_history_snapshot_v1(
        sys.argv[1], deadline_monotonic_ns=monotonic_ns()+15000000000,
    ) as held:
        inspector = held._inspector
        assert min(inspector._input, inspector._notify) >= 1024
        inspector.bind_segments((), 0)
        held.recheck()
        print(inspector._input, inspector._notify)
    assert inspector._proc.returncode == 0
"""


def test_host_store_v3_receipt_history_snapshot_aggregate_native_high_parent_fds(workspace: Path, db: Path) -> None:
    """在合法高 FD 条件下走真实匿名管道和完整原快照。"""
    with _keeper(db):
        child = subprocess.run((sys.executable, "-B", "-c", _HIGH_HISTORY_FDS, str(workspace)),
                               capture_output=True, check=False, text=True, timeout=20)
        assert child.returncode == 0, child.stderr
        handles = tuple(map(int, child.stdout.split()))
        assert len(handles) == 2 and min(handles) >= 1024
        assert _exclusive(db)


def test_host_store_v3_receipt_history_snapshot_aggregate_pipe_readiness_and_eof() -> None:
    """可读数据先于关闭处理；实际无效或仅关闭的写端拒绝。"""
    with ExitStack() as stack:
        read_end, write_end = os.pipe()
        stack.callback(os.close, read_end)
        assert os.write(write_end, b"x") == 1
        os.close(write_end)
        large_timeout = (receipt_files._POLL_MAX_MS + 1) * receipt_files._NANOSECONDS_PER_MS
        receipt_files._wait_parent_pipe(read_end, select.POLLIN, monotonic_ns() + large_timeout)
        assert os.read(read_end, 1) == b"x" and os.read(read_end, 1) == b""
        with pytest.raises(_INTEGRITY):
            receipt_files._wait_parent_pipe(write_end, select.POLLOUT, monotonic_ns() + _LIMIT_NS)


@pytest.mark.parametrize("where", ("scope", "release", "original-error"))
def test_host_store_v3_receipt_history_snapshot_aggregate_final_deadline(
    workspace: Path, db: Path, where: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在真实 FINISH 之后越过截止，保留已发生的原错误且完整关闭。"""
    actual_finish = receipt_files._ReceiptHistoryInspectorV1.finish
    actual_revalidate = broker._HeldMaintenanceScope.revalidate
    actual_reserve = broker._reserve_receipt_history_v1
    deadline = monotonic_ns() + 1_000_000_000
    completed: list[int] = []
    late = False

    def finish(inspector: receipt_files._ReceiptHistoryInspectorV1) -> None:
        """记录原生子 FINISH 已经退出的即时单调坐标。"""
        actual_finish(inspector)
        assert inspector._proc.returncode == 0
        completed.append(monotonic_ns())

    def cross_deadline() -> None:
        """让测试晚于同一次原绝对截止，不替换生产时钟。"""
        nonlocal late
        sleep(max((deadline - monotonic_ns()) / 1_000_000_000, 0) + 0.02)
        late = True

    def revalidate(scope: broker._HeldMaintenanceScope) -> None:
        """在原 FINISH 后的真正 scope 核验完成时制造晚退出。"""
        actual_revalidate(scope)
        if completed and not late and where == "scope":
            cross_deadline()

    @contextmanager
    def reserve(actual_deadline: int) -> Iterator[None]:
        """在原完整 reservation 和实际 generation 释放后使整个出口晚到。"""
        try:
            with actual_reserve(actual_deadline):
                yield
        finally:
            if where != "scope":
                assert _exclusive(db)
                cross_deadline()

    monkeypatch.setattr(receipt_files._ReceiptHistoryInspectorV1, "finish", finish)
    monkeypatch.setattr(broker._HeldMaintenanceScope, "revalidate", revalidate)
    monkeypatch.setattr(broker, "_reserve_receipt_history_v1", reserve)
    with _keeper(db):
        if where == "original-error":
            with pytest.raises(_HostStoreReceiptHistoryPendingError):
                with broker._hold_host_store_receipt_history_snapshot_v1(str(workspace), deadline_monotonic_ns=deadline):
                    raise _HostStoreReceiptHistoryPendingError()
            assert late and not completed
        else:
            with pytest.raises(_HostStoreReceiptHistoryBusyError) as busy:
                with broker._hold_host_store_receipt_history_snapshot_v1(str(workspace), deadline_monotonic_ns=deadline):
                    pass
            assert busy.value.reason == "DEADLINE"
            assert late and len(completed) == 1 and completed[0] < deadline
        assert _exclusive(db)
