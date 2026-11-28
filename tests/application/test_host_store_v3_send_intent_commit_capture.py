"""在独占 SQLite 上验证同一原物理提交的首 SEND 证据采集。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from selectors import EVENT_READ, DefaultSelector
from time import monotonic_ns, sleep
from typing import Literal, cast

import pytest

from dayu.contracts.agent_execution import parse_receipt_entry_v1
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_send_projection import HostSendCommitScopeV1
from dayu.packaging.host_store_v3 import receipt_archive as archive
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from tests.application import test_host_store_v3_first_admin_preimage as first
from tests.application import test_host_store_v3_first_send_intent_owner as send
from tests.application import test_host_store_v3_receipt_archive as a0
from tests.application import test_host_store_v3_receipt_history_owner as history
from tests.application import test_host_store_v3_runtime_slot_owner as slot
from tests.application import test_host_store_v3_schema_fence as generation

pytestmark = pytest.mark.unit
native_first_admin = history.native_first_admin
native_workspace = history.native_workspace
legacy = history.legacy
legacy_base = history.legacy_base
legacy_mode = history.legacy_mode
golden = history.golden
_startup_authority = history._startup_authority

_CODEC = archive.HostStoreReceiptArchiveSerializerV1
_INVALID = broker._HostStoreOpenAppendError
_LIMIT_NS = 15_000_000_000
_ARCHIVE = "operation-receipts-v1"
_LOCK = ".host_store_schema_generation.lock"
_DML = frozenset((sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE))
_Origin = HostSendCommitScopeV1
_Capture = broker._FirstSendCommitCaptureV1
_Request = contract.HostStoreFirstSendIntentRequestV1
_A0 = archive.HostStoreOperationReceiptV1

_CHILD_KEEPER = """
import pathlib, sqlite3, sys
p = pathlib.Path(sys.argv[1])
with sqlite3.connect(p, isolation_level=None) as db:
    assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    assert db.execute("SELECT count(*) FROM main.host_store_writer_state").fetchone() == (1,)
    print("ready", flush=True)
    assert sys.stdin.readline() == "stop\\n"
"""
_CHILD_CAPTURE = """
import json, os, sys
from pathlib import Path
from time import monotonic_ns, sleep
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_send_projection import HostSendCommitScopeV1
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
p, ticket = sys.argv[1:]
o, request, expected_inode = json.loads(ticket)
for key in ("scope_sha256", "slot_sha256", "database_observation_sha256", "catalog_sha256",
            "activation_manifest_sha256", "defining_sha256"):
    o[key] = bytes.fromhex(o[key])
result = broker._capture_host_store_first_send_commit_v1(
    p, HostSendCommitScopeV1(**o),
    contract.decode_host_store_first_send_intent_request_v1(bytes.fromhex(request)),
    deadline_monotonic_ns=monotonic_ns()+15000000000,
)
path = broker.build_host_store_default_path(Path(p))
physical = path.stat()
assert [physical.st_dev, physical.st_ino] == expected_inode
for name, module in tuple(sys.modules.items()):
    if name == "dayu" or name.startswith("dayu."):
        for origin in (getattr(module, "__file__", None), *(getattr(module, "__path__", None) or ())):
            if origin is not None:
                assert Path(origin).resolve().is_relative_to(Path.cwd().resolve()), origin
print(json.dumps([os.getpid(), result.no_io.raw_wrapper.hex(), result.send.raw_wrapper.hex(),
                  result.first_leaf_bytes.hex(), result.first_leaf_sha256]))
"""


def _store(native: first._NativeFirstAdmin, encoding: str = "UTF-8") -> send._Store:
    """实际提交三段 ADMIN，返回同一规范工作区；指定编码异常通过 SQLite 传播。"""
    _, seed = history._s2_native_admin(native)
    path = native.inputs.maintenance.canonical_db_path
    if encoding != "UTF-8":
        # 仅在此次写 fixture 的 origin 取样前重建相同目录槽，SQLite 使用真实 UTF-16。
        with closing(sqlite3.connect(path)) as old:
            assert old.execute("PRAGMA main.user_version").fetchone() == (broker.HOST_STORE_USER_VERSION,)
            dump = "\n".join(old.iterdump())
        path.unlink()
        with closing(sqlite3.connect(path)) as rebuilt:
            rebuilt.execute("PRAGMA encoding=" + repr(encoding))
            rebuilt.executescript(dump)
            rebuilt.execute(f"PRAGMA main.user_version={broker.HOST_STORE_USER_VERSION}")
            with closing(rebuilt.cursor()) as cursor:
                assert broker._catalog_sha256(cursor) == broker._V3_CATALOG_SHA256
            assert rebuilt.execute("PRAGMA encoding").fetchone() == (encoding,)
            assert rebuilt.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        path.chmod(0o600)
    return send._Store(native.inputs.workspace, path, seed)


def _child_message(child: subprocess.Popen[str]) -> str:
    """在有界等待后读取一个完整合成就绪消息；失败时结束该测试子进程并保留诊断。"""
    assert child.stdout is not None
    with DefaultSelector() as selector:
        selector.register(child.stdout, EVENT_READ)
        if not selector.select(timeout=10):
            child.kill()
            _, stderr = child.communicate()
            pytest.fail(stderr or "synthetic child readiness timeout")
    received = child.stdout.readline()
    if not received:
        child.kill()
        _, stderr = child.communicate()
        pytest.fail(stderr or "synthetic child returned no readiness message")
    return received


def _stop_child(child: subprocess.Popen[str], command: str) -> None:
    """向测试子进程发送唯一完成行并确认原生退出，超时先回收再传播。"""
    try:
        _, stderr = child.communicate(command, timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        raise
    assert child.returncode == 0, stderr


@contextmanager
def _process_keeper(store: send._Store) -> Iterator[None]:
    """用独立 SQLite 进程保留原 WAL/SHM，退出检查真实进程与异常。"""
    with subprocess.Popen(
        (sys.executable, "-B", "-c", _CHILD_KEEPER, str(store.source)),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as child:
        try:
            assert _child_message(child) == "ready\n"
            yield
        finally:
            if child.poll() is None:
                _stop_child(child, "stop\n")


def _commit_no_io(store: send._Store) -> _Request:
    """用实际原 owner 写入并提交独立 NO_IO，返回首叶原请求。"""
    with send._owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as conn:
        request = send._reserve(conn)
        conn.commit()
    return request


def _commit_send(store: send._Store, request: _Request, *, delay: int = 1) -> _Origin:
    """在原 root 取 observation 后实际提交 SEND，丢弃 Applied 而仅返回原观察。"""
    with send._owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as conn:
        origin = broker._observe_host_store_first_send_origin_v1(held, conn)
        now = first._writer(conn).last_committed_utc_us + delay
        send._apply(held, conn, request, utc=now)
        conn.commit()
    return origin


def _observe(store: send._Store) -> _Origin:
    """在实际未提交的 RW root 只取本地期待，返回不含承诺的观察。"""
    with send._owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as conn:
        return broker._observe_host_store_first_send_origin_v1(held, conn)


def _capture(store: send._Store, origin: _Origin, request: _Request) -> _Capture:
    """通过实际只读 owner 返回提交事实，原物理或业务拒绝向测试传播。"""
    return broker._capture_host_store_first_send_commit_v1(
        str(store.workspace), origin, request, deadline_monotonic_ns=monotonic_ns() + _LIMIT_NS,
    )


def _live_receipts(conn: sqlite3.Connection) -> tuple[_A0, ...]:
    """从既有物理 106 列转换实际当前 A0，非法列由原 serializer 拒绝。"""
    rows = conn.execute(broker._ROTATION_LIVE_SQL, (16,)).fetchall()
    return tuple(_CODEC.read_physical_row(dict(zip(archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, row, strict=True)))
                 for row in rows)


def _check_a0(selected: broker._FirstSendCaptureA0V1, actual: _A0, kind: Literal["LIVE", "SEALED"]) -> None:
    """对照实际持久 A0 的全部定位、域和证据，任一漂移抛断言。"""
    body = actual.body.fields
    raw = _CODEC.encode_receipt(actual)
    assert selected.source == kind and selected.raw_wrapper == raw
    assert _CODEC.decode_receipt(selected.raw_wrapper) == actual
    assert (selected.ordinal, selected.segment_id, selected.segment_receipt_ordinal) == body[:3]
    assert selected.receipt_sha256 == bytes.fromhex(actual.receipt_sha256)
    assert (selected.operation_id, selected.version) == body[3:5]
    assert (selected.request_sha256, selected.request_bytes) == body[6:8]
    assert selected.post_writer_epoch == body[10] == selected.ordinal
    assert selected.post_business_root_sha256 == body[12]
    assert (selected.result_sha256, selected.result_bytes, selected.post_activation_manifest_sha256) == body[14:17]
    assert selected.result_sha256 != sha256(selected.result_bytes).digest()


def _check_leaf(observed: _Capture, conn: sqlite3.Connection, request: _Request) -> None:
    """比较真实首叶与 escrow 原外键及独立 A0 result/请求，失配抛断言。"""
    leaf = conn.execute(broker._FIRST_SEND_LEAF_READ, (request.authority[3],)).fetchone()
    assert leaf is not None
    assert leaf[12:17] == (0, 0, "SEND_INTENT", "NOT_OBSERVED", None)
    assert (observed.first_leaf_bytes, observed.first_leaf_sha256) == leaf[18:20]
    assert observed.first_leaf_sha256 == sha256(b"dayu.agent.provider-receipt/v1\x00" + leaf[18]).hexdigest()
    assert leaf[:12] == conn.execute(broker._NO_IO_ESCROW_READ, (request.authority[3],)).fetchone()[:12]
    decoded = parse_receipt_entry_v1(observed.send.result_bytes)
    assert decoded.request_fingerprint == observed.provider_request_fingerprint.hex()
    assert observed.authority == request.authority
    assert (observed.no_io.ordinal, observed.no_io.receipt_sha256) == (
        request.no_io_receipt_ordinal, request.no_io_receipt_sha256,
    )


def test_commit_capture_open_actual(native_first_admin: first._NativeFirstAdmin) -> None:
    """在原 workspace 独立只读观察真实提交、丢结果恢复与无关 W19 后继。"""
    store = _store(native_first_admin)
    with _process_keeper(store), history._keeper(store.source) as observer:
        request = _commit_no_io(store)
        origin = _observe(store)
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        public_reader = broker.HostStoreFirstSendCommitCaptureReaderV1(str(store.workspace), origin)
        with pytest.raises(_INVALID):
            public_reader.capture(request, deadline_monotonic_ns=monotonic_ns() + _LIMIT_NS)
        assert _commit_send(store, request) == origin
        public = public_reader.capture(request, deadline_monotonic_ns=monotonic_ns() + _LIMIT_NS)
        original = _capture(store, origin, request)
        leaf = parse_receipt_entry_v1(original.send.result_bytes)
        assert public.scope == origin and public.authority == original.authority
        assert public.operation_receipt_ordinal == public.writer_epoch == original.send.ordinal
        assert public.operation_receipt_sha256 == original.send.receipt_sha256.hex()
        assert public.request_sha256 == original.send.request_sha256.hex()
        assert public.result_sha256 == original.send.result_sha256.hex()
        assert public.post_root_sha256 == original.send.post_business_root_sha256.hex()
        assert public.provider_request_fingerprint == original.provider_request_fingerprint.hex()
        assert public.request_ordinal == leaf.receipt.request_ordinal
        assert public.lifecycle_ordinal == leaf.lifecycle_ordinal
        assert public.send_intent_receipt_bytes == original.first_leaf_bytes
        assert public.send_intent_receipt_sha256 == original.first_leaf_sha256
        assert "first_leaf_bytes" not in repr(public)
        before = send._snapshot(observer)
        got = _capture(store, origin, request)
        assert send._snapshot(observer) == before
        init, rewrite, strip, no_io, actual_send = _live_receipts(observer)
        _check_a0(got.no_io, no_io, "LIVE")
        _check_a0(got.send, actual_send, "LIVE")
        _check_leaf(got, observer, request)
        assert got.scope_observation == origin and len(got.definition) == 3
        assert tuple((d.ordinal, d.receipt_sha256, d.post_M) for d in got.definition) == tuple(
            (item.body.fields[0], bytes.fromhex(item.receipt_sha256), item.body.fields[16])
            for item in (init, rewrite, strip)
        )
        assert got.observed_writer_epoch == got.send.post_writer_epoch
        assert got.observed_chain_head_sha256 == got.send.receipt_sha256
        with send._owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as writer:
            send._reserve(writer, "run_" + "39" * 16)
            assert broker._observe_host_store_first_send_origin_v1(held, writer) == origin
            writer.commit()
        later = _capture(store, origin, request)
        assert (later.no_io, later.send, later.first_leaf_bytes) == (got.no_io, got.send, got.first_leaf_bytes)
        assert later.observed_writer_epoch == got.observed_writer_epoch + 1
        assert later.observed_chain_head_sha256 != got.observed_chain_head_sha256
        stamp = store.source.stat()
        flat = asdict(origin)
        flat = {key: val.hex() if type(val) is bytes else val for key, val in flat.items()}
        ticket = json.dumps((flat, contract.encode_host_store_first_send_intent_request_v1(request).hex(),
                             [stamp.st_dev, stamp.st_ino]))
        cold = subprocess.run(
            (sys.executable, "-B", "-c", _CHILD_CAPTURE, str(store.workspace), ticket),
            capture_output=True, text=True, timeout=20, check=False,
        )
        assert cold.returncode == 0, cold.stderr
        pid, old_no_io, old_send, raw, digest = json.loads(cold.stdout)
        assert pid != os.getpid()
        assert (old_no_io, old_send, raw, digest) == (
            got.no_io.raw_wrapper.hex(), got.send.raw_wrapper.hex(), got.first_leaf_bytes.hex(), got.first_leaf_sha256,
        )


def _structural_archive(
    store: send._Store, doc: a0._Fixture, *, mixed: bool,
) -> tuple[_A0, _A0, Path]:
    """在实际夹具库持久化规范 P15/档案/FINALIZE，保留原 writer 的证据来源分类。"""
    directory = store.source.parent / _ARCHIVE
    directory.mkdir(mode=0o700)
    with closing(sqlite3.connect(store.source, isolation_level=None)) as conn:
        first._begin_admin_fixture(conn)
        live = _live_receipts(conn)
        no_io, send_a0 = live[-2:]
        writer = first._writer(conn)
        tail = live
        if mixed:
            conn.execute("DELETE FROM main.host_store_operation_receipts WHERE receipt_ordinal=?", (writer.writer_epoch,))
            no_io_wrapper = len(_CODEC.encode_receipt(no_io))
            no_io_index = _CODEC.measure_index_bytes(no_io)
            send_wrapper = len(_CODEC.encode_receipt(send_a0))
            send_index = _CODEC.measure_index_bytes(send_a0)
            assert no_io_wrapper > 0 and no_io_index > 0
            digest = bytes.fromhex(no_io.receipt_sha256)
            writer = replace(
                writer, writer_epoch=writer.writer_epoch - 1, receipt_chain_head_sha256=digest,
                last_committed_utc_us=cast(int, no_io.body.fields[101]),
                last_clock_monotonic_us=writer.last_clock_monotonic_us - 1,
                last_transaction_sha256=digest, active_segment_receipt_count=writer.active_segment_receipt_count - 1,
                active_segment_canonical_byte_count=writer.active_segment_canonical_byte_count - send_wrapper,
                active_segment_archive_index_byte_count=writer.active_segment_archive_index_byte_count - send_index,
            )
            tail = live[:-1]
        prepare, prepared, _ = history._s2_structural_prepare(conn, writer, 0)
        sealed = history._s2_seal_fixture(directory, conn, (*tail, prepare), ())
        finalize = history._s2_adjacent(history._s2_template(doc, "internal-rotate-finalize"), prepare, 2, 1,
                                        writer.activation_manifest_sha256)
        after = slot._stage_following_archive_fixture(conn, prepared, finalize, archived=sealed)
        if mixed:
            # 只结构重排 SEND A0 坐标和祖先，保留真实 leaf/escrow 及原业务请求结果。
            fields = send_a0.body.fields
            send_a0 = a0._amend_receipt(send_a0, {
                0: after.writer_epoch + 1, 1: 2, 2: 2, 9: after.writer_epoch, 10: after.writer_epoch + 1,
                99: after.boot_id, 102: after.receipt_chain_head_sha256,
            })
            assert cast(int, fields[101]) > after.last_committed_utc_us
            post = slot._stage_following_archive_fixture(conn, after, send_a0)
            txn = broker._admin_digest(
                broker._FIRST_SEND_TX_DOMAIN,
                broker._run_map((1, bytes.fromhex(send_a0.receipt_sha256), post.last_clock_monotonic_us)),
            )
            conn.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", (txn.hex(),))
        conn.commit()
    return no_io, send_a0, directory / (sealed.segment_sha256 + ".cbor")


@pytest.mark.parametrize("mixed", [False, True], ids=["both-sealed", "mixed-structural"])
def test_commit_capture_archive_actual(
    native_first_admin: first._NativeFirstAdmin, golden: a0._Fixture, mixed: bool,
) -> None:
    """真实归档 reader 验 SELECT，区分真双 SEND/NO_IO 原 A0 与混合拓扑结构夹具。"""
    store = _store(native_first_admin)
    with _process_keeper(store), history._keeper(store.source) as observer:
        request = _commit_no_io(store)
        origin = _commit_send(store, request, delay=150)
        no_io, original_send, archive_path = _structural_archive(store, golden, mixed=mixed)
        baseline = send._snapshot(observer)
        captured = _capture(store, origin, request)
        _check_a0(captured.no_io, no_io, "SEALED")
        _check_a0(captured.send, original_send, "LIVE" if mixed else "SEALED")
        _check_leaf(captured, observer, request)
        assert send._snapshot(observer) == baseline
        raw = archive_path.read_bytes()
        archive_path.write_bytes(raw[:-1] + bytes((raw[-1] ^ 1,)))
        with pytest.raises(archive.HostStoreReceiptArchiveError, match="HOST_STORE_ARCHIVE_INDEX_ENCODING_INVALID"):
            _capture(store, origin, request)
        archive_path.write_bytes(raw)
        observer.execute("DELETE FROM main.host_store_receipt_segments")
        with pytest.raises(broker._HostStoreReceiptHistoryIntegrityError):
            _capture(store, origin, request)


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_commit_capture_native_width(
    native_first_admin: first._NativeFirstAdmin, encoding: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实单列原生限读取相等值和 signed rowid，过宽 TEXT/BLOB/非空见证拒绝且复原限额。"""
    store = _store(native_first_admin, encoding)
    with _process_keeper(store), history._keeper(store.source) as observer:
        request = _commit_no_io(store)
        origin = _commit_send(store, request)
        original = observer.execute("SELECT metadata_json FROM main.runs WHERE run_id=?", (request.authority[3],)).fetchone()[0]
        for physical_id in (-(1 << 63), (1 << 63) - 1):
            for table in ("runs", "run_outcome_escrows"):
                observer.execute(f"UPDATE main.{table} SET rowid=? WHERE run_id=?", (physical_id, request.authority[3]))
            _check_leaf(_capture(store, origin, request), observer, request)
        got = _capture(store, origin, request)

        with history._snapshot(store.workspace) as held, broker._history_cursor_v1(held) as cursor:
            key = request.authority[3]
            key_raw = key.encode(encoding)
            previous = held._connection.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
            statements = (
                (broker._FIRST_SEND_CAPTURE_VALUE_SQL["run_provider_receipts", "lifecycle_ordinal"], 0, len(key_raw)),
                (broker._FIRST_SEND_CAPTURE_TEXT_SQL["run_provider_receipts", "run_id"], key_raw, len(key_raw)),
                (broker._FIRST_SEND_CAPTURE_VALUE_SQL["run_provider_receipts", "receipt_bytes"],
                 got.first_leaf_bytes, len(got.first_leaf_bytes)),
            )
            for sql, expected, width in statements:
                with pytest.raises(_INVALID):
                    broker._first_send_capture_scalar_v1(held, cursor, sql, key, width - 1)
                for capacity in (width, width + 1):
                    assert broker._first_send_capture_scalar_v1(held, cursor, sql, key, capacity) == expected
                assert held._connection.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == previous
            limited = len(key_raw) - 1
            held._connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, limited)
            try:
                with pytest.raises(sqlite3.DataError) as too_small:
                    broker._first_send_capture_scalar_v1(held, cursor, statements[0][0], key, len(key_raw))
                assert too_small.value.sqlite_errorcode == sqlite3.SQLITE_TOOBIG
                assert held._connection.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) == limited
            finally:
                held._connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, previous)

        final_limits: list[int] = []
        close = broker._history_close_sqlite_v1

        def inspect_close(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> bool:
            """在原实际关闭前取原连接限额，随后保留真正的关闭证明。"""
            final_limits.append(held._connection.getlimit(sqlite3.SQLITE_LIMIT_LENGTH))
            return close(held)

        monkeypatch.setattr(broker, "_history_close_sqlite_v1", inspect_close)
        observer.execute("UPDATE main.runs SET metadata_json=? WHERE run_id=?", ('"' + '界' * 20000 + '"', request.authority[3]))
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        observer.execute("UPDATE main.runs SET metadata_json=? WHERE run_id=?", (original, request.authority[3]))
        observer.execute("UPDATE main.run_provider_receipts SET receipt_bytes=? WHERE run_id=?",
                         (got.first_leaf_bytes + bytes(4096), request.authority[3]))
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        observer.execute("UPDATE main.run_provider_receipts SET receipt_bytes=? WHERE run_id=?",
                         (got.first_leaf_bytes, request.authority[3]))
        observer.execute(
            "UPDATE main.run_outcome_escrows SET envelope_bytes=?,envelope_sha256=? WHERE run_id=?",
            (bytes(64_000), "a" * 64, request.authority[3]),
        )
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        observer.execute("UPDATE main.run_outcome_escrows SET envelope_bytes=NULL,envelope_sha256=NULL")
        assert _capture(store, origin, request) == got
        assert final_limits == [observer.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)] * 4


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
@pytest.mark.parametrize("ordinal", ["request_ordinal", "lifecycle_ordinal"])
@pytest.mark.parametrize("storage", ["text", "blob"])
def test_commit_capture_leaf_metadata_rejects_wide_wrong_type(
    encoding: str, ordinal: str, storage: str,
) -> None:
    """在独占错型数据原语中核实际元数据 SQL；不修改 V3 DDL，也不代表完整 capture 验收。"""
    columns = broker._FIRST_SEND_CAPTURE_COLUMNS["run_provider_receipts"]
    run_id = "run_" + "42" * 16
    oversized: str | bytes = "界" * 1_000_000 if storage == "text" else bytes(3_000_000)
    values: dict[str, str | bytes | int | None] = dict.fromkeys(columns)
    values.update(run_id=run_id, request_ordinal=0, lifecycle_ordinal=0)
    values[ordinal] = oversized
    declarations = ", ".join(
        column + (" TEXT" if column == "run_id" else " INTEGER" if column.endswith("_ordinal") else "")
        for column in columns
    )
    with closing(sqlite3.connect(":memory:")) as connection, closing(connection.cursor()) as cursor:
        connection.execute("PRAGMA encoding=" + repr(encoding))
        # 仅模拟已损坏 storage class 的读取入口，不用 canonical 写接口生成无效生产记录。
        connection.execute(
            "CREATE TABLE run_provider_receipts (" + declarations
            + ", PRIMARY KEY(run_id,request_ordinal,lifecycle_ordinal)) WITHOUT ROWID",
        )
        connection.execute(
            "INSERT INTO run_provider_receipts VALUES (" + ",".join("?" for _ in columns) + ")",
            tuple(values[column] for column in columns),
        )
        assert connection.execute("PRAGMA encoding").fetchone() == (encoding,)
        limit = sqlite3.SQLITE_LIMIT_LENGTH
        # 该限额远小于任一原大键；若 SQL 投影原值，原生读取本身先报 SQLITE_TOOBIG。
        cap = 512
        connection.setlimit(limit, cap)
        rows = cursor.execute(broker._FIRST_SEND_CAPTURE_META_SQL["run_provider_receipts"], (run_id,)).fetchall()
        expected_keys = (None, 0) if ordinal == "request_ordinal" else (0, None)
        expected_types = tuple(
            storage if column == ordinal else "text" if column == "run_id"
            else "integer" if column.endswith("_ordinal") else "null"
            for column in columns
        )
        assert rows == [(*expected_keys, *expected_types)]
        with pytest.raises(_INVALID):
            broker._first_send_capture_row_meta_v1(cursor, "run_provider_receipts", run_id)
        assert connection.getlimit(limit) == cap


_CHILD_WRITER = """
from dataclasses import asdict
import json, sqlite3, sys
from contextlib import closing
from pathlib import Path
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from tests.application import test_host_store_v3_first_admin_preimage as first
from tests.application import test_host_store_v3_first_send_intent_owner as send
workspace = Path(sys.argv[1])
path = broker.build_host_store_default_path(workspace)
request = contract.decode_host_store_first_send_intent_request_v1(bytes.fromhex(sys.argv[2]))
with closing(sqlite3.connect(path)) as observer:
    writer = first._writer(observer)
store = send._Store(workspace, path, writer)
with send._owner(store) as held, broker._open_host_store_first_send_intent_database_v1(held, mode="rw") as conn:
    origin = broker._observe_host_store_first_send_origin_v1(held, conn)
    send._apply(held, conn, request)
    print(json.dumps({key: val.hex() if type(val) is bytes else val for key, val in asdict(origin).items()}), flush=True)
    assert sys.stdin.readline() == "commit\\n"
    conn.commit()
"""


def _child_origin(raw: str) -> _Origin:
    """恢复独立合成 writer 实际取得的 observation；坏测试消息抛解析错误。"""
    data: dict[str, str | int] = json.loads(raw)
    return _Origin(
        bytes.fromhex(cast(str, data["scope_sha256"])), bytes.fromhex(cast(str, data["slot_sha256"])),
        bytes.fromhex(cast(str, data["database_observation_sha256"])), cast(int, data["fence_device"]),
        cast(int, data["fence_inode"]), cast(int, data["schema_user_version"]),
        bytes.fromhex(cast(str, data["catalog_sha256"])), bytes.fromhex(cast(str, data["activation_manifest_sha256"])),
        cast(int, data["transform_bitmap"]), cast(int, data["defining_segment_id"]), cast(int, data["defining_ordinal"]),
        bytes.fromhex(cast(str, data["defining_sha256"])),
    )


def test_commit_capture_uncommitted_other_process(native_first_admin: first._NativeFirstAdmin) -> None:
    """独立写进程保留真实未提交根，随同一真实 COMMIT 才从另一个 SQLite 根得证。"""
    store = _store(native_first_admin)
    with _process_keeper(store), history._keeper(store.source) as observer:
        request = _commit_no_io(store)
        wire = contract.encode_host_store_first_send_intent_request_v1(request).hex()
        with subprocess.Popen(
            (sys.executable, "-B", "-c", _CHILD_WRITER, str(store.workspace), wire),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as writer:
            try:
                origin = _child_origin(_child_message(writer))
                before = send._snapshot(observer)
                with pytest.raises(_INVALID):
                    _capture(store, origin, request)
                assert send._snapshot(observer) == before and not before[2]
            finally:
                if writer.poll() is None:
                    _stop_child(writer, "commit\n")
        result = _capture(store, origin, request)
        _check_leaf(result, observer, request)
        previous = before[-1][0][1]
        assert type(previous) is int and result.observed_writer_epoch == previous + 1


def test_commit_capture_scope_and_identity_refusals(
    native_first_admin: first._NativeFirstAdmin, tmp_path: Path,
) -> None:
    """原相同字节不替代原请求、磁盘槽位的实物或当前 schema fence。"""
    store = _store(native_first_admin)
    with _process_keeper(store), history._keeper(store.source) as observer:
        request = _commit_no_io(store)
        origin = _commit_send(store, request)
        pristine = _capture(store, origin, request)
        for wrong in (
            replace(request, provider_request_fingerprint=b"x" * 32),
            replace(request, no_io_receipt_sha256=b"x" * 32),
            replace(request, no_io_receipt_ordinal=pristine.send.ordinal),
            replace(request, authority=(*request.authority[:7], request.authority[7] - 1, *request.authority[8:])),
        ):
            with pytest.raises(_INVALID):
                _capture(store, origin, wrong)
        with pytest.raises(_INVALID):
            _capture(store, replace(origin, defining_sha256=b"x" * 32), request)
        before = send._snapshot(observer)
        observer.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", ("a" * 64,))
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        observer.execute("UPDATE main.host_store_writer_state SET last_transaction_sha256=?", (before[-1][0][5],))
        assert _capture(store, origin, request) == pristine

    lock = store.source.parent / _LOCK
    lock_replacement = lock.with_name(lock.name + ".synthetic-copy")
    lock_replacement.touch(mode=0o600)
    lock_before = lock.stat().st_ino
    os.replace(lock_replacement, lock)
    assert lock.stat().st_ino != lock_before
    with _process_keeper(store):
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        same_slot_new_fence = _observe(store)
        assert same_slot_new_fence.fence_inode == lock.stat().st_ino
        assert same_slot_new_fence.database_observation_sha256 == origin.database_observation_sha256
        assert _capture(store, same_slot_new_fence, request).send == pristine.send

    other_root = tmp_path / "synthetic-other-workspace"
    other_path = broker.build_host_store_default_path(other_root)
    other_path.parent.mkdir(mode=0o700, parents=True)
    with closing(sqlite3.connect(store.source.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(other_path)) as target:
        source.backup(target)
        assert target.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    other_path.chmod(0o600)
    generation._publish(other_root)
    other = send._Store(other_root, other_path, store.seed)
    with _process_keeper(other), pytest.raises(broker._HostStoreReceiptHistoryIntegrityError):
        _capture(other, same_slot_new_fence, request)

    clone = store.source.with_name("synthetic-same-slot-copy.sqlite")
    initial = store.source.stat().st_ino
    with closing(sqlite3.connect(store.source.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(clone)) as target:
        source.backup(target)
    clone.chmod(0o600)
    os.replace(clone, store.source)
    assert store.source.stat().st_ino != initial
    with _process_keeper(store):
        new_observation = _observe(store)
        assert new_observation.slot_sha256 == same_slot_new_fence.slot_sha256
        assert new_observation.database_observation_sha256 != same_slot_new_fence.database_observation_sha256
        with pytest.raises(_INVALID):
            _capture(store, same_slot_new_fence, request)


def test_commit_capture_after_lifecycle_or_missing_leaf(
    native_first_admin: first._NativeFirstAdmin,
) -> None:
    """真实首提交后，同 run 演进或部分原业务行无法生成此首次采集。"""
    store = _store(native_first_admin)
    with _process_keeper(store), history._keeper(store.source) as writer:
        request = _commit_no_io(store)
        origin = _commit_send(store, request)
        got = _capture(store, origin, request)
        leaf = writer.execute(broker._FIRST_SEND_LEAF_READ, (request.authority[3],)).fetchone()
        assert leaf is not None
        second = (*leaf[:13], 1, "LOGICAL_PONR_CONSUMED", *leaf[15:])
        writer.execute(broker._FIRST_SEND_LEAF_INSERT, second)
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        writer.execute("DELETE FROM main.run_provider_receipts WHERE lifecycle_ordinal=1")
        writer.execute("UPDATE main.run_outcome_escrows SET version=2,state='COLLECTING' WHERE run_id=?", (request.authority[3],))
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        writer.execute("UPDATE main.run_outcome_escrows SET version=1,state='SEND_INTENT_COMMITTED' WHERE run_id=?",
                       (request.authority[3],))
        writer.execute("UPDATE main.run_provider_receipts SET receipt_sha256=? WHERE run_id=?", ("a" * 64, request.authority[3]))
        with pytest.raises(_INVALID):
            _capture(store, origin, request)
        writer.execute("UPDATE main.run_provider_receipts SET receipt_sha256=? WHERE run_id=?",
                       (got.first_leaf_sha256, request.authority[3]))
        assert _capture(store, origin, request) == got


def test_commit_capture_cleanup_priority_and_no_dml(
    native_first_admin: first._NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实只读 SQLite 未发 DML，真实 inspector 退出失败优先于成功或业务拒绝。"""
    store = _store(native_first_admin)
    with _process_keeper(store):
        request = _commit_no_io(store)
        origin = _commit_send(store, request)
        attempted: list[int] = []
        finished: list[bool] = []
        begin = broker._begin_receipt_history_v1
        finish = broker._ReceiptHistoryInspectorV1.finish

        def authorizer(action: int, _a: str | None, _b: str | None, _db: str | None, _origin: str | None) -> int:
            """记录任何 DML；禁止该物理读根原生写入。"""
            if action in _DML:
                attempted.append(action)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        def record_scope(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> None:
            """真实 BEGIN 后观察这一个已登记物理根。"""
            begin(held)
            assert held._connection.in_transaction
            held._connection.set_authorizer(authorizer)

        def fail_finish(inspector: broker._ReceiptHistoryInspectorV1) -> None:
            """完成真实 inspector 收尾，再注入本次物理证据丢失。"""
            finish(inspector)
            finished.append(True)
            raise broker._HostStoreReceiptHistoryIntegrityError()

        monkeypatch.setattr(broker, "_begin_receipt_history_v1", record_scope)
        assert _capture(store, origin, request).send.source == "LIVE"
        assert not attempted
        monkeypatch.setattr(broker._ReceiptHistoryInspectorV1, "finish", fail_finish)
        for candidate in (request, replace(request, provider_request_fingerprint=b"x" * 32)):
            with pytest.raises(broker._HostStoreReceiptHistoryIntegrityError):
                _capture(store, origin, candidate)
        assert finished == [True, True] and not attempted
        monkeypatch.setattr(broker._ReceiptHistoryInspectorV1, "finish", finish)
        assert _capture(store, origin, request).send.source == "LIVE"


def test_commit_capture_deadline_after_actual_finish(
    native_first_admin: first._NativeFirstAdmin, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 SQLite 与 inspector 正常结束后若截止已过，不发布提交事实。"""
    store = _store(native_first_admin)
    with _process_keeper(store):
        request = _commit_no_io(store)
        origin = _commit_send(store, request)
        finish = broker._ReceiptHistoryInspectorV1.finish
        deadline = monotonic_ns() + 750_000_000
        observed: list[int] = []

        def finish_late(inspector: broker._ReceiptHistoryInspectorV1) -> None:
            """先完成真实收尾再跨越这一个绝对截止，保留原实现异常。"""
            finish(inspector)
            observed.append(monotonic_ns())
            sleep(max(0.0, (deadline - monotonic_ns()) / 1_000_000_000) + 0.02)

        monkeypatch.setattr(broker._ReceiptHistoryInspectorV1, "finish", finish_late)
        with pytest.raises(broker._HostStoreReceiptHistoryBusyError) as expired:
            broker._capture_host_store_first_send_commit_v1(
                str(store.workspace), origin, request, deadline_monotonic_ns=deadline,
            )
        assert expired.value.reason == "DEADLINE" and len(observed) == 1 and observed[0] < deadline
