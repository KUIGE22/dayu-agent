"""从真实合成归档与 SQLite 独立复算 S3 证据。"""

from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import cast

import pytest

from tests.application import test_host_store_v3_receipt_archive as archive_fixture
from tests.application import test_host_store_v3_receipt_history_owner as history_fixture
from tests.application import test_host_store_v3_first_admin_preimage as first_fixture

pytestmark = pytest.mark.unit
native_first_admin = history_fixture.native_first_admin
native_workspace = history_fixture.native_workspace
_startup_authority = history_fixture._startup_authority
legacy = history_fixture.legacy
legacy_base = history_fixture.legacy_base
legacy_mode = history_fixture.legacy_mode
archive_golden = history_fixture.archive_golden
golden = history_fixture.golden

_Scalar = int | str | bytes | None
_SQLScalar = _Scalar | float
_Checkpoint = tuple[int, int, int, int, int, int, int, str, str, str, str, int, str, int, str]
_ARRAY_DOMAINS = (
    b"DAYU_HOST_STORE_ARCHIVE_RECEIPTS_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_IDENTITY_INDEX_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_OPERATION_READBACK_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_STATUS_TOKEN_ARRAY_ROOT_V1\0",
)
_SEGMENT_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_SEGMENT_ROOT_V1\0"
_BODY_DOMAIN = b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0"
_STATUS_KINDS = {
    ("SESSION_CLEAR_INTENT_BEGIN_V1", "BEGIN"): 1,
    ("SESSION_CLEAR_FAIL_RECOVERABLE_V1", "FAIL_RECOVERABLE"): 2,
    ("SESSION_CLEAR_REPAIR_RESUME_V1", "REPAIR_RESUME"): 3,
    ("SESSION_CLEAR_INTENT_ADVANCE_V1", "COMPLETE"): 4,
}
_ARCHIVE_MEMBERS = 4
_RECEIPT_BODY_MEMBERS = 103
_EXPECTED_TABLES = frozenset({
    "sessions", "runs", "pending_conversation_turns", "reply_outbox", "permits",
    "host_store_operation_receipts", "host_store_receipt_segments", "host_store_writer_state",
    "run_outcome_escrows", "run_provider_receipts",
})


def _head(major: int, size: int) -> bytes:
    """编码原归档 oracle 所需的最短 CBOR 头。

    Args:
        major: 原 CBOR major type。
        size: 实际标量或集合宽度。
    Returns:
        原最短表示。
    Raises:
        AssertionError: 整数越界。
    """
    assert 0 <= size < 1 << 64
    if size < 24:
        return bytes(((major << 5) | size,))
    for marker, count in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if size < 1 << (count * 8):
            return bytes(((major << 5) | marker,)) + size.to_bytes(count, "big")
    raise AssertionError("CBOR integer is out of range")


def _scalar(value: _Scalar) -> bytes:
    """编码原测试数据的非负整数、原 bstr、tstr 或 null。"""
    if type(value) is int:
        return _head(0, value)
    if type(value) is bytes:
        return _head(2, len(value)) + value
    if type(value) is str:
        encoded = value.encode("utf-8")
        return _head(3, len(encoded)) + encoded
    assert value is None
    return b"\xf6"


def _pairs(values: tuple[_Scalar, ...]) -> bytes:
    """按原顺序编码封闭整数键索引成员。"""
    return _head(5, len(values)) + b"".join(_head(0, key) + _scalar(value) for key, value in enumerate(values))


@dataclass(slots=True)
class _ObservedCbor:
    """只认识此次独立验证所需的标量、定长数组和有序整数键。"""

    raw: bytes
    offset: int = 0

    def take(self, count: int) -> bytes:
        """取得严格有界的实际原切片，短读抛 AssertionError。"""
        stop = self.offset + count
        assert 0 <= count and stop <= len(self.raw)
        captured = self.raw[self.offset:stop]
        self.offset = stop
        return captured

    def head(self, major: int) -> int:
        """取类型精确且最短的编码宽度。"""
        start = self.offset
        first = self.take(1)[0]
        assert first >> 5 == major
        marker = first & 31
        width = {24: 1, 25: 2, 26: 4, 27: 8}.get(marker, 0)
        assert width or marker < 24
        value = int.from_bytes(self.take(width), "big") if width else marker
        assert self.raw[start:self.offset] == _head(major, value)
        return value

    def ordered(self, count: int) -> Iterator[int]:
        """验证整数 map 的确切键序和字段数，并迭代对应原序。"""
        assert self.head(5) == count
        for key in range(count):
            assert self.head(0) == key
            yield key

    def scalar(self) -> _Scalar:
        """读取封闭 CBOR 标量；坏值或尾部错误抛异常。"""
        marker = self.raw[self.offset]
        if marker == 0xf6:
            self.take(1)
            return None
        major = marker >> 5
        count = self.head(major)
        if major == 0:
            return count
        assert major in (2, 3)
        raw = self.take(count)
        return raw if major == 2 else raw.decode("utf-8")


@dataclass(frozen=True, slots=True)
class _ObservedReceipt:
    """从实物 wrapper 独立解析的原 Body、原 SHA 与原长度。"""

    values: tuple[_Scalar, ...]
    digest: bytes
    size: int


def _receipt(reader: _ObservedCbor) -> _ObservedReceipt:
    """独立核 Body 原域 SHA，再返回原 wrapper 的字段和精确大小。"""
    start = reader.offset
    assert reader.head(5) == 2 and reader.head(0) == 0
    body_start = reader.offset
    fields = tuple(reader.scalar() for _ in reader.ordered(_RECEIPT_BODY_MEMBERS))
    body_raw = reader.raw[body_start:reader.offset]
    assert reader.head(0) == 1 and reader.head(2) == 32
    actual = reader.take(32)
    assert actual == sha256(_BODY_DOMAIN + len(body_raw).to_bytes(8, "big") + body_raw).digest()
    return _ObservedReceipt(fields, actual, reader.offset - start)


def _index_members(
    receipt: _ObservedReceipt, origins: dict[bytes, _ObservedReceipt],
) -> tuple[bytes, bytes | None, bytes | None]:
    """从实际 Body 重建本验收使用的三类原索引成员。

    Args:
        receipt: 已独立核摘要的原 A0。
        origins: 此次原连续归档已经收到的真实 BEGIN。
    Returns:
        真实 identity 和适用的 clear operation、status 原规范成员。
    Raises:
        AssertionError: 测试布局或跨段身份不符合原定义。
    """
    fields, digest = receipt.values, receipt.digest
    ordinal, segment_ordinal, operation, version = fields[0], fields[2], fields[3], fields[4]
    identity = _pairs((1, operation, version, fields[8], fields[6], ordinal, segment_ordinal, digest))
    stage = fields[44]
    if stage is None:
        return identity, None, None
    assert type(operation) is str and type(stage) is str
    token, session, incarnation, generation = fields[22], fields[25], fields[29], fields[26]
    op_member = _pairs((1, 1, session, incarnation, generation, stage, fields[45], ordinal, digest))
    assert type(token) is bytes and len(token) == 32
    kind = _STATUS_KINDS[(operation, stage)]
    if kind == 1:
        assert token not in origins
        origins[token] = receipt
    origin = origins[token]
    values = tuple(fields[index] for index in (22, 23, 25, 29, 26, 21))
    assert values == tuple(origin.values[index] for index in (22, 23, 25, 29, 26, 21))
    status = _pairs((
        1, kind, *values, origin.values[0], origin.digest,
        ordinal if kind != 1 else None, digest if kind != 1 else None, fields[24],
    ))
    return identity, op_member, status


def _archive_oracle(
    raw: bytes, physical: _Checkpoint, previous_root: bytes, previous_receipt: bytes,
    origins: dict[bytes, _ObservedReceipt],
) -> tuple[bytes, bytes, tuple[str, ...]]:
    """从实际两段的每个原成员复算四根、三类索引 bytes、段根和 P15。

    Args:
        raw: 从原合成 final 文件读取的实际字节。
        physical: 从同一合成 SQLite 选出的全 15 列。
        previous_root: 前段原根，首段取全零。
        previous_receipt: 前段真正末个 raw Body 摘要。
        origins: 连续物理档上的同一次 BEGIN 字典。
    Returns:
        当前实际段根、尾回执 SHA 和全四域根。
    Raises:
        AssertionError: 原数组、索引、前驱、文件或 checkpoint 漂移。
    """
    reader = _ObservedCbor(raw)
    assert reader.head(5) == 12
    header_start = reader.offset
    header: list[_Scalar] = []
    for key in range(7):
        assert reader.head(0) == key
        header.append(reader.scalar())
    common = raw[header_start:reader.offset]
    assert reader.head(0) == 7 and reader.head(2) == 32
    stored_root = reader.take(32)
    segment, first, last, count = physical[:4]
    assert tuple(header) == (
        "HOST_STORE_RECEIPT_ARCHIVE_V1", segment.to_bytes(8, "big"), first.to_bytes(8, "big"), last.to_bytes(8, "big"),
        count.to_bytes(4, "big"), bytes.fromhex(physical[7]), previous_root,
    )
    assert first + count - 1 == last
    assert reader.head(0) == 8
    start = reader.offset
    assert reader.head(4) == count
    expected: tuple[list[bytes], list[bytes], list[bytes]] = ([], [], [])
    wrapper_sizes = 0
    for local in range(1, count + 1):
        member = _receipt(reader)
        assert member.values[:3] == (first + local - 1, segment, local)
        assert member.values[102] == previous_receipt
        previous_receipt = member.digest
        wrapper_sizes += member.size
        for group, candidate in zip(expected, _index_members(member, origins), strict=True):
            if candidate is not None:
                group.append(candidate)
    arrays = [raw[start:reader.offset]]
    counts = [count]
    member_sizes = 0
    for index, group in enumerate(expected, start=9):
        assert reader.head(0) == index
        sorted_members = sorted(group)
        assert len(set(sorted_members)) == len(group)
        size = sum(map(len, sorted_members))
        canonical = _head(4, len(group)) + b"".join(sorted_members)
        assert reader.take(len(canonical)) == canonical
        arrays.append(canonical)
        counts.append(len(group))
        member_sizes += size
    assert reader.offset == len(raw) and len(arrays) == _ARCHIVE_MEMBERS
    roots = tuple(sha256(domain + n.to_bytes(8, "big") + len(array).to_bytes(8, "big") + array).digest()
                  for domain, n, array in zip(_ARRAY_DOMAINS, counts, arrays, strict=True))
    commitments = b"".join(_head(0, key) + b"\x82" + _scalar(n) + _scalar(root)
                           for key, (n, root) in enumerate(zip(counts, roots, strict=True)))
    preimage = b"\xa8" + common + b"\x08\xa4" + commitments
    computed_root = sha256(_SEGMENT_DOMAIN + (8).to_bytes(8, "big") + len(preimage).to_bytes(8, "big") + preimage).digest()
    assert computed_root == stored_root
    assert physical[4:] == (
        wrapper_sizes, member_sizes, len(raw) - wrapper_sizes - member_sizes, roots[0].hex(),
        previous_root.hex(), previous_receipt.hex(), sha256(raw).hexdigest(), len(raw),
        "SEALED", physical[13], computed_root.hex(),
    )
    assert type(physical[13]) is int and 1 <= physical[13] <= 253_402_300_799_999_999
    return computed_root, previous_receipt, tuple(item.hex() for item in roots)


_FILE_ORACLE = """
import hashlib, json, os, sys
def physical(path, durable):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as file:
        names = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_nlink",
                 "st_size", "st_mtime_ns", "st_ctime_ns")
        before = [getattr(os.fstat(file.fileno()), name) for name in names]
        sha = hashlib.file_digest(file, "sha256").hexdigest()
        after = [getattr(os.fstat(file.fileno()), name) for name in names]
    if durable:
        assert before == after
    return {"metadata": after, "sha256": sha}
db = sys.argv[1]
print(json.dumps({"durable": {
    "main": physical(db, True), "wal": physical(db + "-wal", True),
    "archives": [physical(item, True) for item in sys.argv[2:]]},
    "volatile_shm": physical(db + "-shm", False)}))
"""
_HISTORY_READER = r"""
import sys
from time import monotonic_ns
def deny_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname"):
        raise AssertionError("network operation in local history reader")
sys.addaudithook(deny_network)
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
root = sys.argv[1]
with broker._hold_host_store_receipt_history_v1(root, deadline_monotonic_ns=monotonic_ns()+15000000000) as owner:
    results = tuple((item.source, item.ordinal) for item in owner.iter_verified_range(1, owner.writer.writer_epoch))
    assert len(results) == 12 and results[0] == ("SEALED", 1) and results[-1] == ("LIVE", 12)
    print("validated", flush=True)
    assert sys.stdin.readline() == "finish\n"
print("closed", flush=True)
"""
_SQLRows = tuple[tuple[_SQLScalar, ...], ...]


@dataclass(frozen=True, slots=True)
class _PhysicalReadback:
    """一次有真实源的持久文件与分开的易失 SHM 读回。"""

    durable: dict[str, dict[str, list[int] | str] | list[dict[str, list[int] | str]]]
    shm: dict[str, list[int] | str]


def _files(path: Path, archives: tuple[Path, ...]) -> _PhysicalReadback:
    """用不连接 SQLite 的独立进程只读 hash，保护真实 SQLite 锁。

    Args:
        path: 实际合成 main。
        archives: 已排序的原 final 文件和段锁。
    Returns:
        三个实际文件家族及单列 SHM 的读回。
    Raises:
        subprocess.SubprocessError: 实际文件探针失败。
    """
    process = subprocess.run(
        (sys.executable, "-I", "-S", "-B", "-c", _FILE_ORACLE, str(path), *(str(file) for file in archives)),
        capture_output=True, text=True, check=True, timeout=5,
    )
    parsed = json.loads(process.stdout)
    return _PhysicalReadback(parsed["durable"], parsed["volatile_shm"])


def _sqlite_rows(path: Path) -> dict[str, _SQLRows]:
    """在独立只读连接内比较全十表、目录和 SQLite 持久版本。

    Args:
        path: 实际合成主库。
    Returns:
        精确查询的每张表的原列值。
    Raises:
        AssertionError: 表集合漂移。
        sqlite3.Error: 无法读取原库。
    """
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", isolation_level=None, uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON").close()
        conn.execute("BEGIN").close()
        tables = tuple(str(row[0]) for row in conn.execute(
            "SELECT name FROM main.sqlite_schema WHERE type='table' ORDER BY name",
        ))
        assert set(tables) == _EXPECTED_TABLES
        contents = {
            table: tuple(cast(list[tuple[_SQLScalar, ...]], conn.execute(
                'SELECT * FROM main."' + table + '" ORDER BY 1',
            ).fetchall()))
            for table in tables
        }
        contents["sqlite_schema"] = tuple(cast(list[tuple[_SQLScalar, ...]], conn.execute(
            "SELECT type,name,tbl_name,rootpage,sql FROM main.sqlite_schema ORDER BY type,name",
        ).fetchall()))
        contents["user_version"] = tuple(cast(list[tuple[_SQLScalar, ...]], conn.execute(
            "PRAGMA main.user_version",
        ).fetchall()))
        assert conn.total_changes == 0
        conn.rollback()
    return contents


def test_host_store_v3_receipt_history_owner_archive_oracle_and_no_writes(
    native_first_admin: first_fixture._NativeFirstAdmin, golden: archive_fixture._Fixture,
    archive_golden: archive_fixture._ArchiveFixture, tmp_path: Path,
) -> None:
    """原生两档的独立索引 oracle 与真实只读期间的持久实物核对。"""
    history_fixture._s2_install_split_history(native_first_admin, golden, archive_golden)
    path = native_first_admin.inputs.maintenance.canonical_db_path
    directory = path.parent / "operation-receipts-v1"
    archives = tuple(sorted(directory.iterdir()))
    roots: list[tuple[str, ...]] = []
    origins: dict[bytes, _ObservedReceipt] = {}
    prev_root = prev_receipt = bytes(32)
    with history_fixture._keeper(path) as keeper:
        setup = _sqlite_rows(path)
        # 写回同一 SQLite 元数据版本仅用于构造正长度的合成 WAL；先于观察区间。
        keeper.execute("PRAGMA wal_autocheckpoint=0").close()
        keeper.execute("BEGIN IMMEDIATE").close()
        keeper.execute("PRAGMA main.user_version=3").close()
        keeper.commit()
        before_rows = _sqlite_rows(path)
        assert before_rows == setup
        assert path.with_name(path.name + "-wal").stat().st_size > 32
        assert len(before_rows["host_store_receipt_segments"]) == 2
        for index, raw_row in enumerate(before_rows["host_store_receipt_segments"], 1):
            checkpoint = cast(_Checkpoint, raw_row)
            assert checkpoint[0] == index
            file = directory / (checkpoint[14] + ".cbor")
            prev_root, prev_receipt, section_roots = _archive_oracle(
                file.read_bytes(), checkpoint, prev_root, prev_receipt, origins,
            )
            roots.append(section_roots)
        assert len(origins) == 1 and len(archives) == 4
        before = _files(path, archives)
        archive_names = tuple(item.name for item in archives)
        parent_names = tuple(sorted(item.name for item in path.parent.iterdir()))
        with subprocess.Popen(
            (sys.executable, "-B", "-c", _HISTORY_READER, str(native_first_admin.inputs.workspace)),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as reader:
            try:
                reply = history_fixture._line(reader)
                if not reply:
                    assert reader.stderr is not None
                    assert reader.wait(timeout=5) == 0, reader.stderr.read()
                assert reply == "validated"
                held_rows = _sqlite_rows(path)
                assert held_rows == before_rows
                held = _files(path, archives)
                assert held.durable == before.durable
                held_archive_names = tuple(sorted(item.name for item in directory.iterdir()))
                held_parent_names = tuple(sorted(item.name for item in path.parent.iterdir()))
                assert held_archive_names == archive_names and held_parent_names == parent_names
                assert reader.stdin is not None
                reader.stdin.write("finish\n")
                reader.stdin.flush()
                assert history_fixture._line(reader) == "closed"
                assert reader.wait(timeout=5) == 0
            finally:
                if reader.poll() is None:
                    reader.kill()
                    reader.wait(timeout=5)
        after = _files(path, archives)
        after_rows = _sqlite_rows(path)
        assert before_rows == after_rows
        assert before.durable == after.durable
        after_archive_names = tuple(sorted(item.name for item in directory.iterdir()))
        after_parent_names = tuple(sorted(item.name for item in path.parent.iterdir()))
        assert after_archive_names == archive_names and after_parent_names == parent_names
    evidence = {
        "archive_array_roots": roots,
        "checkpoint_count": len(before_rows["host_store_receipt_segments"]),
        "live106_count": len(before_rows["host_store_operation_receipts"]),
        "w19_count": len(before_rows["host_store_writer_state"]),
        "sqlite_table_counts": {table: len(before_rows[table]) for table in sorted(_EXPECTED_TABLES)},
        "sqlite_all_ten_tables_schema_and_version_exact_before_during_after": True,
        "archive_directory_entries_before_during_after": (archive_names, held_archive_names, after_archive_names),
        "database_parent_entries_before_during_after": (parent_names, held_parent_names, after_parent_names),
        "durable_files_before_during_after_exact": before.durable,
        "volatile_shm_before": before.shm,
        "volatile_shm_held": held.shm,
        "volatile_shm_after": after.shm,
        "postgres": "no PG connection or PG transaction observed or inspected by this local component test",
        "reader_python_network_events": "audit guard ran in the actual subprocess",
    }
    (tmp_path / "s3-independent-native-readback.json").write_text(
        json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8",
    )
