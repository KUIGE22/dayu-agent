"""用真实继任 SQLite 和独立字节测试首次取消回执的容量分支。"""

import sqlite3
import subprocess
import sys
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing
from dataclasses import astuple, replace
from hashlib import sha256
from inspect import Parameter, signature
from json import loads
from pathlib import Path
from struct import pack
from typing import TypeAlias, TypedDict, cast

import pytest

from dayu.host.host_store_schema import initialize_host_store_v3_staging, verify_host_store_v3_catalog
from dayu.host.host_store_v3_operation_contracts import HostStoreRunReadRequestV1, decode_host_store_run_read_response_v1
from dayu.packaging.host_store_v3 import receipt_archive as archive
from dayu.packaging.host_store_v3.runtime_broker_handlers import _read_run_v1

pytestmark = pytest.mark.unit
_F = Path(__file__).parents[1] / "fixtures/host_store_v3/operation_receipt_schema_v1.json"
_F_SHA = "f7be862287cb188f6e00fa765c94b27f60a39e4f456834b6ad5fbc2fbcbfc2e0"
_CODEC = archive.HostStoreReceiptArchiveSerializerV1
_Scalar = archive.HostStoreReceiptScalarV1
_Receipt = archive.HostStoreOperationReceiptV1
_ColumnValues = tuple[_Scalar | float, ...]
_Wire: TypeAlias = _Scalar | bool | Mapping[int, "_Wire"]
_OLD_CAP = 65_536
_RESULT_CAP = 33_688_579
_WRAPPER_CAP = 33_722_544
_REQUEST_CAP = 32_768
_MAX_I64 = (1 << 63) - 1
_ARCHIVE_CAP = 1_073_741_824
_ZERO = bytes(32)
_BOOT = b"b" * 16
_CONTEXT = b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0"
_STAMP = "2026-01-02T03:04:05.123456+00:00"
_CANCELED_TEXT = "2026-01-02T03:04:06.123456Z"
_CANCELED_US = 1_767_323_046_123_456
_SCOPE_ERROR = "^HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID$"
_CAP_ERROR = "^HOST_STORE_RECEIPT_ARCHIVE_INDEX_CAPACITY_INVALID$"
_RUN = (
    "run_id", "session_id", "service_type", "scene_name", "state", "created_at", "started_at", "completed_at",
    "error_summary", "cancel_requested_at", "cancel_requested_reason", "first_cancel_request_id",
    "cancel_request_lineage", "cancel_reason", "owner_pid", "owner_process_start_time", "owner_boot_id",
    "metadata_json", "row_version",
)


class _FixtureField(TypedDict):
    """已冻结 A0 fixture 的原物理字段定义。"""

    physical_column: str
    kind: str


class _FixtureVector(TypedDict):
    """已冻结 A0 fixture 的原标量跟 wrapper 字节。"""

    id: str
    fields: list[int | str | None]
    wrapper_hex: str


class _Fixture(TypedDict):
    """从固定摘要读取的原 fixtures。"""

    body_fields: list[_FixtureField]
    vectors: list[_FixtureVector]


def _fixture() -> _Fixture:
    """读取原样 A0 金样。

    Args:
        无。
    Returns:
        固定的物理列、标量和原 wrapper。
    Raises:
        AssertionError: 原 fixtures 已变动。
    """
    raw = _F.read_bytes()
    assert sha256(raw).hexdigest() == _F_SHA
    return cast(_Fixture, loads(raw))


def _vector(name: str) -> tuple[_Scalar, ...]:
    """取一个原 A0 模板并转换原精确标量。

    Args:
        name: 已发布金样 ID。
    Returns:
        原有序 Body 字段。
    Raises:
        StopIteration: 缺失原字段向量。
    """
    fixture = _fixture()
    selected = next(item for item in fixture["vectors"] if item["id"] == name)
    return tuple(
        bytes.fromhex(value) if type(value) is str and spec["kind"] in ("blob", "digest") else value
        for value, spec in zip(selected["fields"], fixture["body_fields"], strict=True)
    )


def _head(major: int, n: int) -> bytes:
    """测试独立编码最短 CBOR header。

    Args:
        major: 当前测试标量或 map 类型。
        n: 非负序号或长度。
    Returns:
        最短原字节。
    Raises:
        AssertionError: 超过 uint64。
    """
    if n < 24:
        return bytes(((major << 5) | n,))
    for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if n < (1 << (size * 8)):
            return bytes(((major << 5) | info,)) + n.to_bytes(size, "big")
    raise AssertionError


def _literal(value: _Wire) -> bytes:
    """独立渲染限定测试向量，不调用被测 serializer。

    Args:
        value: 原生标量或整数键 map。
    Returns:
        规范 CBOR 测试字节。
    Raises:
        AssertionError: 本向量有未声明形态。
    """
    if value is None:
        return b"\xf6"
    if type(value) is bool:
        return b"\xf5" if value else b"\xf4"
    if type(value) is int:
        return _head(0, value)
    if type(value) is bytes:
        return _head(2, len(value)) + value
    if type(value) is str:
        content = value.encode("utf-8")
        return _head(3, len(content)) + content
    assert isinstance(value, Mapping)
    return _head(5, len(value)) + b"".join(_head(0, key) + _literal(val) for key, val in sorted(value.items()))


def _cancel_fields(
    result: bytes,
    *,
    previous: _Receipt | None = None,
    local: int = 1,
    segment: int = 1,
    ordinal: int | None = None,
    request: bytes = b"cancel-bytes",
    maximum_ids: bool = False,
) -> tuple[_Scalar, ...]:
    """从原回执构造可审计合成字段，不分配 writer authority。

    Args:
        result: 独立结果向量或明确结构测试 payload。
        previous: 真正前一原 wrapper。
        local: 段内序号。
        segment: 段号。
        ordinal: 可选显式原生可表示序号，仅用于极值宽度。
        request: 原冻结 request bytes。
        maximum_ids: 使用结构允许的最大 ID。
    Returns:
        供独立哈希和物理语义实验的原标量。
    Raises:
        无。codec 独立校验。
    """
    base = list(_vector("run-cancel-applied"))
    seq = ordinal if ordinal is not None else 1 if previous is None else cast(int, previous.body.fields[0]) + 1
    prior = _ZERO if previous is None else bytes.fromhex(previous.receipt_sha256)
    run_id = "r" * 256 if maximum_ids else f"run-{seq}"
    request_id = "q" * 128 if maximum_ids else f"cancel-{seq}"
    base[:3] = [seq, segment, local]
    base[6:13] = [sha256(request).digest(), request, sha256(request_id.encode()).digest(), seq - 1, seq, b"p" * 32, b"q" * 32]
    base[14:16] = [sha256(result).digest(), result]
    prior_boot = bytes(16) if previous is None else previous.body.fields[100]
    base[95:103] = [run_id, request_id, request_id, seq, prior_boot, _BOOT, _CANCELED_US, prior]
    return tuple(base)


def _seal(fields: tuple[_Scalar, ...]) -> _Receipt:
    """利用实际 codec 严格封装给定的合成字段。

    Args:
        fields: 原103字段。
    Returns:
        实际 Body digest 和不可变 wrapper。
    Raises:
        archive.HostStoreOperationReceiptSchemaError: 原字段或扩容条件失败。
    """
    return _CODEC.seal(archive.HostStoreOperationReceiptBodyV1(fields))


def _independent_wrapper(fields: tuple[_Scalar, ...]) -> bytes:
    """独立复算 Body framing、digest 及 wrapper 原字节。

    Args:
        fields: 测试选中的103字段。
    Returns:
        规范 wrapper bytes。
    Raises:
        AssertionError: 独立字节形状不符。
    """
    body = _literal(dict(enumerate(fields)))
    digest = sha256(_CONTEXT + len(body).to_bytes(8, "big") + body).digest()
    return b"\xa2\x00" + body + b"\x01\x58\x20" + digest


def _complete_pair(meta_size: int, *, maximum: bool = False, long_request_id: bool = False) -> tuple[_ColumnValues, _ColumnValues]:
    """提供不裁剪的前后两条合法原 SQLite RUN 行。

    Args:
        meta_size: 准确 UTF-8 delivery JSON 长度。
        maximum: 同时提供所有最大公开字段。
        long_request_id: 在小向量中将 post 字节精确增加一个。
    Returns:
        只有首次取消五列不同的真实前后像。
    Raises:
        AssertionError: 原元数据大小误差。
    """
    prefix, suffix = '{"chat_key":"', '","filtered":false}'
    metadata = prefix + "m" * (meta_size - len(prefix) - len(suffix)) + suffix
    assert len(metadata) == meta_size
    base: _ColumnValues = (
        "r" * 256 if maximum else "run-fixture",
        "s" * 256 if maximum else "session-fixture",
        "y" * 256 if maximum else "service-fixture",
        "c" * 256 if maximum else "scene-fixture",
        "running", _STAMP, _STAMP, None,
        "e" * _OLD_CAP if maximum else None,
        None, None, None, "NONE", None, _MAX_I64 if maximum else 1, 2.0,
        "b" * 256 if maximum else "boot-fixture", metadata, _MAX_I64 - 1 if maximum else 7,
    )
    post = list(base)
    post[9:13] = [_CANCELED_TEXT, "user_cancelled", "q" * 128 if maximum else "q2" if long_request_id else "q", "V1"]
    post[18] = cast(int, base[18]) + 1
    return base, tuple(post)


def _public_fields(row: _ColumnValues) -> dict[int, _Scalar]:
    """将 test-local 实际 SQL 列映射到独立公开行编码。

    Args:
        row: 精确原19列。
    Returns:
        key15 原 REAL 位形，其余原字面不变。
    Raises:
        AssertionError: 原形状不是本测试预期的 19 列。
    """
    assert len(row) == 19 and type(row[15]) is float
    return cast(dict[int, _Scalar], {key: pack(">d", value) if type(value) is float else value for key, value in enumerate(row)})


def _result(before: _ColumnValues, after: _ColumnValues, version: int) -> bytes:
    """独立冻结全量首次回执结果。

    Args:
        before: 完整真实前像。
        after: 完整真实后像。
        version: 预期1或2。
    Returns:
        含两条19键原行的独立 CBOR。
    Raises:
        AssertionError: 输入有错误形状。
    """
    return _literal({0: version, 1: "FIRST_REQUEST_APPLIED", 2: True, 3: _public_fields(before), 4: _public_fields(after)})


def _physical(
    fields: tuple[_Scalar, ...], count: int, index_count: int, digest: str,
) -> dict[str, _Scalar]:
    """按原独立 fixture 把结构值映射回真实 SQLite 列。

    Args:
        fields: 原 Body 字段。
        count: wrapper 实测计数或待拒绝计数。
        index_count: 独立 index 实测计数。
        digest: 原 Body digest。
    Returns:
        精确原列顺序。
    Raises:
        KeyError: 缺失原固定物理列。
    """
    columns = {
        spec["physical_column"]: value.hex() if spec["kind"] == "digest" and type(value) is bytes else value
        for spec, value in zip(_fixture()["body_fields"], fields, strict=True)
    }
    columns.update(canonical_receipt_byte_count=count, canonical_archive_index_byte_count=index_count, receipt_sha256=digest)
    return {column: columns[column] for column in archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1}


def _insert_receipt(connection: sqlite3.Connection, row: dict[str, _Scalar]) -> None:
    """执行 fixture 独占的真实回执插入。

    Args:
        connection: 本测试自己的合成 SQLite。
        row: 按原物理列命名的完整投影。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原 CHECK、唯一性或事务失败。
    """
    columns = archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    sql = "INSERT INTO main.host_store_operation_receipts (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")"
    connection.execute(sql, tuple(row[name] for name in columns))


def _insert_public_run(connection: sqlite3.Connection, row: _ColumnValues) -> None:
    """将完整原 RUN 列写到隔离 SQLite 初始场景。

    Args:
        connection: 本测试自己的合成库。
        row: 原19列的真实前像。
    Returns:
        无。
    Raises:
        sqlite3.Error: 真实原表拒绝合成行。
    """
    connection.execute("INSERT INTO main.runs (" + ",".join(_RUN) + ") VALUES (" + ",".join("?" for _ in _RUN) + ")", row)


def _advance_public_run(connection: sqlite3.Connection, before: _ColumnValues, after: _ColumnValues) -> None:
    """用隔离 raw SQL witness 同一事务的预期五列 CAS。

    Args:
        connection: 当次持有 writer 的测试连接。
        before: 准确原前像。
        after: 准确原后像。
    Returns:
        无。
    Raises:
        AssertionError: 未命中预期同一行。
    """
    assert connection.execute(
        "UPDATE main.runs SET cancel_requested_at=?,cancel_requested_reason=?,first_cancel_request_id=?,"
        "cancel_request_lineage=?,row_version=? WHERE run_id=? AND state=? AND row_version=? AND cancel_request_lineage='NONE'",
        (*after[9:13], after[18], before[0], before[4], before[18]),
    ).rowcount == 1


def _prepare_db(path: Path) -> None:
    """从正常入口装配真实新目录及原 seed。

    Args:
        path: 只含合成内容的新库路径。
    Returns:
        无。
    Raises:
        sqlite3.Error: 原生创建失败。
    """
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(connection)
        connection.commit()


def _physical_read(connection: sqlite3.Connection) -> dict[str, _Scalar]:
    """以实际已选原物理列读回唯一 receipt。

    Args:
        connection: 独立实际读者。
    Returns:
        完整物理投影。
    Raises:
        AssertionError: 实际结果不是恰一条。
    """
    keys = archive.HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
    rows = connection.execute("SELECT " + ",".join(keys) + " FROM main.host_store_operation_receipts").fetchall()
    assert len(rows) == 1
    return dict(zip(keys, rows[0], strict=True))


def _full_commit_without_ack(path: Path) -> None:
    """合成子进程持有一段实际事务，提交后不给业务 ACK。

    Args:
        path: 当前测试的独占 SQLite。
    Returns:
        无。测试子进程退出是唯一过程边界。
    Raises:
        AssertionError: 原物理结果不精确。
    """
    before, after = _complete_pair(16_777_216, maximum=True)
    result = _result(before, after, 2)
    fields = list(_cancel_fields(result, maximum_ids=True))
    fields[98] = cast(int, after[18])
    wrapper = _seal(tuple(fields))
    raw = _CODEC.encode_receipt(wrapper)
    assert len(result) == _RESULT_CAP
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        verify_host_store_v3_catalog(connection)
        assert connection.execute("SELECT " + ",".join(_RUN) + " FROM main.runs").fetchone() == before
        _advance_public_run(connection, before, after)
        row = _physical(wrapper.body.fields, len(raw), _CODEC.measure_index_bytes(wrapper), wrapper.receipt_sha256)
        _insert_receipt(connection, row)
        connection.commit()


def test_actual_maximum_wal_commit_without_ack_has_exact_native_readback(tmp_path: Path) -> None:
    """实际新目录提交最大结果，分别从独立只读连接重建完整字节。

    Args:
        tmp_path: 独占合成 SQLite 及未对外的测试数据。
    Returns:
        无。
    Raises:
        AssertionError: c07 继任实际 COMMIT、DDL、内容或读回错误。
    """
    path = tmp_path / "expanded.sqlite"
    _prepare_db(path)
    before, after = _complete_pair(16_777_216, maximum=True)
    with closing(sqlite3.connect(path)) as staged:
        _insert_public_run(staged, before)
        staged.commit()
    leaf = Path(__file__).resolve()
    code = (
        f"import runpy, sys; from pathlib import Path; sys.path.insert(0, {str(leaf.parents[2])!r}); "
        f"runpy.run_path({str(leaf)!r})['_full_commit_without_ack'](Path(sys.argv[1]))"
    )
    child = subprocess.run((sys.executable, "-I", "-B", "-c", code, str(path)), capture_output=True, timeout=60, check=False)
    assert (child.returncode, child.stdout, child.stderr) == (0, b"", b"")
    result = _result(before, after, 2)
    assert (len(_literal(_public_fields(before))), len(_literal(_public_fields(after))), len(result)) == (
        16_844_190, 16_844_359, _RESULT_CAP,
    )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        verify_host_store_v3_catalog(reader)
        assert reader.execute("SELECT " + ",".join(_RUN) + " FROM main.runs").fetchall() == [after]
        receipt = _CODEC.read_physical_row(_physical_read(reader))
        assert receipt.body.fields[15] == result
        raw = _CODEC.encode_receipt(receipt)
        assert raw == _independent_wrapper(receipt.body.fields)
        assert _CODEC.decode_receipt(raw) == receipt
        readback = decode_host_store_run_read_response_v1(_read_run_v1(reader, HostStoreRunReadRequestV1(cast(str, before[0]))))
        assert _literal(dict(enumerate(astuple(readback.rows[0])))) == _literal(_public_fields(after))
        # 本用例只证明实际持久承载，seed writer 没有经运行授权晋升。
        assert reader.execute("SELECT writer_epoch FROM main.host_store_writer_state").fetchone() == (0,)


def _edge_result(size: int, version: int) -> bytes:
    """生成为给定边界独立求出的完整双行结果。

    Args:
        size: 真正完整结果的所需字节数。
        version: 选中的独立 result discriminator。
    Returns:
        该具体宽度的规范五键 raw。
    Raises:
        AssertionError: 预期边界不能实际达到。
    """
    initial_size = 32_000
    base = len(_result(*_complete_pair(initial_size), version))
    adjust, last_width = divmod(size - base, 2)
    response = _result(*_complete_pair(initial_size + adjust, long_request_id=bool(last_width)), version)
    assert len(response) == size
    return response


def _replace_fields(fields: tuple[_Scalar, ...], changes: Mapping[int, _Scalar]) -> tuple[_Scalar, ...]:
    """替换测试中明示的原标量，不偷偷重新解释其它字段。

    Args:
        fields: 原有序 Body 标量。
        changes: 明示需要变异的键。
    Returns:
        原深度的不可变 Body 形状。
    Raises:
        无。每条实际测试独立验证后果。
    """
    return tuple(changes.get(index, value) for index, value in enumerate(fields))


@pytest.mark.parametrize("size,version", ((_OLD_CAP, 1), (_OLD_CAP + 1, 2)))
def test_canonical_breakpoint_and_native_structural_counters(tmp_path: Path, size: int, version: int) -> None:
    """检查合格小和扩容结果的精确边界和正常 SQLite 计数。

    Args:
        tmp_path: 合成专有物理库。
        size: 边界任一侧的实际完整长度。
        version: 该侧唯一的 canonical result 版本。
    Returns:
        无。
    Raises:
        AssertionError: 测量、存储或原字节往返错误。
    """
    fields = _cancel_fields(_edge_result(size, version))
    receipt = _seal(fields)
    raw = _CODEC.encode_receipt(receipt)
    body = _CODEC.encode_body(receipt.body)
    assert raw == _independent_wrapper(fields) and len(raw) == len(body) + 37 and len(raw) < 131_072
    assert _CODEC.decode_body(body) == receipt.body and _CODEC.decode_receipt(raw) == receipt
    path = tmp_path / "boundary.sqlite"
    _prepare_db(path)
    with closing(sqlite3.connect(path)) as connection:
        _insert_receipt(connection, _physical(fields, len(raw), _CODEC.measure_index_bytes(receipt), receipt.receipt_sha256))
        assert _CODEC.read_physical_row(_physical_read(connection)) == receipt
        connection.rollback()


def test_maximum_wrapper_uses_exact_original_request_limit() -> None:
    """验证真实完整结果结合保留 request 上限时的精确 wrapper 长度。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 大包实际规范宽度不等于 frozen 上界。
    """
    result = _result(*_complete_pair(16_777_216, maximum=True), 2)
    fields = _cancel_fields(
        result, local=65_536, segment=_MAX_I64, ordinal=_MAX_I64, request=b"x" * _REQUEST_CAP, maximum_ids=True,
    )
    wrapper = _seal(fields)
    assert len(_CODEC.encode_receipt(wrapper)) == _WRAPPER_CAP
    too_long = b"x" * (_REQUEST_CAP + 1)
    with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_SCOPE_ERROR):
        _seal(_replace_fields(fields, {6: sha256(too_long).digest(), 7: too_long}))


@pytest.mark.parametrize("changes", ({3: "RUN_CREATE_V1"}, {4: 2}, {5: "ADMIN"}, {13: "IDEMPOTENT"}))
def test_wrong_scope_cannot_materialize_large_key15(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, changes: dict[int, _Scalar],
) -> None:
    """错误的 operation/version/class/result 在切片 result 之前拒绝。

    Args:
        monkeypatch: 对真实 bounded _Reader.take 的只读观察。
        tmp_path: 合成物理库。
        changes: 本用例改变的单一 scope 元素。
    Returns:
        无。
    Raises:
        AssertionError: 错误 scope 被解码、切片或落盘。
    """
    result = _edge_result(_OLD_CAP + 1, 2)
    fields = _replace_fields(_cancel_fields(result), changes)
    raw = _independent_wrapper(fields)
    take = archive._Reader.take

    def bounded(reader: archive._Reader, count: int) -> bytes:
        """确认错误前缀不会先分配整个结果。

        Args:
            reader: 当前真实读器。
            count: 当前尝试消费的字节数。
        Returns:
            合规部分的原样 bytes。
        Raises:
            AssertionError: 错误前缀已试图拷贝完整结果。
        """
        assert count <= _OLD_CAP
        return take(reader, count)

    monkeypatch.setattr(archive._Reader, "take", bounded)
    with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_SCOPE_ERROR):
        _CODEC.decode_receipt(raw)
    with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_SCOPE_ERROR):
        _seal(fields)
    path = tmp_path / "refused.sqlite"
    _prepare_db(path)
    with closing(sqlite3.connect(path)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="canonical_result_bytes"):
            _insert_receipt(connection, _physical(fields, len(raw), 1, raw[-32:].hex()))
        assert connection.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)


def test_prefix_result_digest_header_and_native_derived_bounds(tmp_path: Path) -> None:
    """固定版本、结果 cap 与扩展 wrapper 下界的负面证明。

    Args:
        tmp_path: 测试专有隔离 SQLite。
    Returns:
        无。
    Raises:
        AssertionError: 错误长度、prefix 或 digest 漏过任一实际检查。
    """
    result = _edge_result(_OLD_CAP + 1, 2)
    fields = _cancel_fields(result)
    raw = _CODEC.encode_receipt(_seal(fields))
    wrong_prefix = b"\xa5\x00\x01" + result[3:]
    hostile = _replace_fields(fields, {14: sha256(wrong_prefix).digest(), 15: wrong_prefix})
    too_large = b"\xa5\x00\x02" + bytes(_RESULT_CAP - 2)
    long_fields = _replace_fields(fields, {14: sha256(too_large).digest(), 15: too_large})
    for candidate in (hostile, long_fields, _replace_fields(fields, {14: b"z" * 32})):
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_SCOPE_ERROR):
            _seal(candidate)
    for corrupt in (
        _independent_wrapper(hostile), raw + b"\x00", raw[:2] + raw[2:-1],
        raw.replace(_head(2, len(result)) + result, b"\x5b" + (1 << 42).to_bytes(8, "big") + result, 1),
    ):
        with pytest.raises(archive.HostStoreOperationReceiptSchemaError, match=_SCOPE_ERROR):
            _CODEC.decode_receipt(corrupt)
    path = tmp_path / "bounds.sqlite"
    _prepare_db(path)
    with closing(sqlite3.connect(path)) as connection:
        for bad_fields in (hostile, long_fields):
            with pytest.raises(sqlite3.IntegrityError, match="canonical_result_bytes"):
                _insert_receipt(connection, _physical(bad_fields, len(raw), 1, raw[-32:].hex()))
        for count in (len(result), _WRAPPER_CAP + 1):
            with pytest.raises(sqlite3.IntegrityError, match="canonical_receipt_byte_count"):
                _insert_receipt(connection, _physical(fields, count, 1, raw[-32:].hex()))
        short = _cancel_fields(_edge_result(_OLD_CAP, 1))
        with pytest.raises(sqlite3.IntegrityError, match="canonical_receipt_byte_count"):
            _insert_receipt(connection, _physical(short, 131_073, 1, raw[-32:].hex()))
        assert connection.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)


def _prepare_after(
    receipt: _Receipt | None, *, local: int = 1, segment: int = 1,
) -> _Receipt:
    """建立 PREPARE 保留预算所需的原形精确后继。

    Args:
        receipt: 可选实际已算的前一回执。
        local: PREPARE 的准确段内序号。
        segment: 当前段 ID。
    Returns:
        含 exact prior hash/boot 的真实规范序列候选。
    Raises:
        archive.HostStoreOperationReceiptSchemaError: 物理合法性不成立。
    """
    ordinal = 1 if receipt is None else cast(int, receipt.body.fields[0]) + 1
    previous = _ZERO if receipt is None else bytes.fromhex(receipt.receipt_sha256)
    prior_boot = bytes(16) if receipt is None else receipt.body.fields[100]
    return _seal(_replace_fields(_vector("internal-rotate"), {
        0: ordinal, 1: segment, 2: local, 9: ordinal - 1, 10: ordinal, 99: prior_boot, 100: _BOOT, 102: previous,
    }))


def _state(receipts: tuple[_Receipt, ...], *, segment: int = 1) -> archive.HostStoreReceiptArchiveOpenStateV1:
    """读取测试具体前缀的实测汇总。

    Args:
        receipts: 实际顺序的本段原行。
        segment: 本段 ID。
    Returns:
        官方投影所需的 exact 原值。
    Raises:
        AssertionError: 空集不是本测试允许的 genesis。
    """
    assert receipts or segment == 1
    head = receipts[-1] if receipts else None
    indices = tuple(_CODEC.index_members(receipt) for receipt in receipts)
    return archive.HostStoreReceiptArchiveOpenStateV1(
        segment_id=segment, first_receipt_ordinal=cast(int, receipts[0].body.fields[0]) if receipts else 1,
        receipt_count=len(receipts), canonical_receipt_byte_count=sum(len(_CODEC.encode_receipt(item)) for item in receipts),
        canonical_archive_index_byte_count=sum(
            sum(len(part) for part in (item.identity, item.operation, item.status) if part is not None) for item in indices
        ),
        operation_member_count=sum(item.operation is not None for item in indices),
        status_member_count=sum(item.status is not None for item in indices),
        prior_receipt_sha256=head.receipt_sha256 if head is not None else _ZERO.hex(),
        prior_boot_id=cast(bytes, head.body.fields[100]) if head is not None else bytes(16),
    )


def _checkpoint(segment: archive.HostStoreReceiptArchiveSegmentV1) -> archive.HostStoreReceiptArchiveCheckpointV1:
    """准备实际 SEALED row 的 exact 投影供重读字节。

    Args:
        segment: 已渲染合成完整 archive。
    Returns:
        独立绑定当前段的 checkpoint 形状。
    Raises:
        无。调用方在 SQLite 约束下持久它。
    """
    measured = segment.byte_counts
    return archive.HostStoreReceiptArchiveCheckpointV1(
        segment_id=segment.segment_id, first_receipt_ordinal=segment.first_receipt_ordinal,
        last_receipt_ordinal=segment.last_receipt_ordinal, receipt_count=segment.receipt_count,
        canonical_receipt_byte_count=measured.receipt_member_bytes,
        canonical_archive_index_byte_count=measured.index_member_bytes,
        canonical_archive_envelope_byte_count=measured.envelope_bytes,
        receipt_array_root_sha256=segment.array_roots[0], prior_segment_sha256=segment.prior_segment_sha256,
        archived_head_receipt_sha256=segment.archived_head_receipt_sha256, archive_content_sha256=segment.archive_content_sha256,
        archive_byte_count=measured.archive_bytes, archive_state="SEALED", sealed_at_utc_us=_CANCELED_US,
        segment_sha256=segment.segment_sha256,
    )


def test_mixed_sealed_arrays_leave_original_golden_bytes_and_feed_next_open(tmp_path: Path) -> None:
    """真实 SQLite SEALED checkpoint 校验一小一大及跨段 PREPARE。

    Args:
        tmp_path: 合成数据库资源。
    Returns:
        无。
    Raises:
        AssertionError: 原字节、四数组、链或轮转计数失配。
    """
    original_hex = next(x["wrapper_hex"] for x in _fixture()["vectors"] if x["id"] == "run-create")
    old = _CODEC.decode_receipt(bytes.fromhex(original_hex))
    assert _CODEC.encode_receipt(old).hex() == original_hex
    maximum = _result(*_complete_pair(16_777_216, maximum=True), 2)
    assert len(maximum) == _RESULT_CAP
    new = _seal(_cancel_fields(maximum, previous=old, local=2, maximum_ids=True))
    segment = _CODEC.build_segment((old, new))
    checkpoint = _checkpoint(segment)
    assert segment.array_counts == (2, 2, 1, 0)
    assert segment.byte_counts.archive_bytes == sum(astuple(segment.byte_counts)[:3]) == len(segment.canonical_bytes)
    path = tmp_path / "mixed.sqlite"
    _prepare_db(path)
    keys = tuple(checkpoint.__dataclass_fields__)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "INSERT INTO main.host_store_receipt_segments (" + ",".join(keys) + ") VALUES (" + ",".join("?" for _ in keys) + ")",
            astuple(checkpoint),
        )
        assert tuple(connection.execute("SELECT " + ",".join(keys) + " FROM main.host_store_receipt_segments").fetchone()) == astuple(checkpoint)
    sealed = _CODEC.verify_segment(segment.canonical_bytes, checkpoint=checkpoint)
    assert sealed == segment and bytes.fromhex(original_hex) in sealed.canonical_bytes
    assert _independent_wrapper(new.body.fields) in sealed.canonical_bytes
    later = _seal(_cancel_fields(_edge_result(_OLD_CAP + 1, 2), previous=new, segment=2))
    prepare = _prepare_after(later, local=2, segment=2)
    next_open = _state((later,), segment=2)
    assert _CODEC.project_verified_open_capacity(next_open, (), (prepare,), prior=(sealed,), open_receipts=iter((later,))).actual_max_fit == 0


class _ExactOpenStream(Iterator[_Receipt]):
    """严格 witness，每次下拉需上一条只剩测试自己的单一引用。"""

    def __init__(self, sizes: tuple[int, ...]) -> None:
        """绑定本次实际流的每条精确合成结构宽度。

        Args:
            sizes: 每条实际拥有的 result 字节宽度。
        Returns:
            无。
        Raises:
            无。
        """
        self._sizes = iter(sizes)
        self.last: _Receipt | None = None
        self.count = 0

    def __next__(self) -> _Receipt:
        """生成下一 exact wrapper，不把已处理长对象存进前缀。

        Args:
            无。
        Returns:
            实际类型化的规范结构回执。
        Raises:
            AssertionError: 消费者在拉取下一项前仍持上一项。
            StopIteration: 精确耗尽此 witness。
        """
        if self.last is not None:
            # 属性本身与 getrefcount 临时参数各有一个引用。
            actual_references = sys.getrefcount(self.last)
            assert actual_references == 2
        size = next(self._sizes)
        self.count += 1
        payload = b"\xa5\x00\x02" + bytes(size - 3)
        self.last = _seal(_cancel_fields(payload, previous=self.last, local=self.count))
        return self.last


def _capacity_open_from_stream(stream: _ExactOpenStream) -> archive.HostStoreReceiptArchiveOpenStateV1:
    """从固定的一次性测试流独立测量 OPEN 三项计数和头。

    Args:
        stream: 真正逐条构造已限定 wrapper 的合成流。
    Returns:
        精确 writer 汇总 witness；不保留所有长 payload。
    Raises:
        AssertionError: 原结构资料不足。
    """
    r, i = 0, 0
    for item in stream:
        r += len(_CODEC.encode_receipt(item))
        i += _CODEC.measure_index_bytes(item)
        del item
    head = stream.last
    assert head is not None
    return archive.HostStoreReceiptArchiveOpenStateV1(
        segment_id=1, first_receipt_ordinal=1, receipt_count=stream.count, canonical_receipt_byte_count=r,
        canonical_archive_index_byte_count=i, operation_member_count=stream.count, status_member_count=0,
        prior_receipt_sha256=head.receipt_sha256, prior_boot_id=cast(bytes, head.body.fields[100]),
    )


def test_verified_open_is_distinct_even_when_the_extension_fits_old_aggregate() -> None:
    """命中 65537 B 分支时，旧数值上限内仍强制逐条见证。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 新旧入口混用、缺 witness 或错误头被接受。
    """
    item = _seal(_cancel_fields(_edge_result(_OLD_CAP + 1, 2)))
    state = _state((item,))
    assert state.canonical_receipt_byte_count < 131_072
    prepare = _prepare_after(item, local=2)
    weak = _CODEC.project_capacity(state, (), (prepare,))
    assert type(weak) is archive.HostStoreReceiptArchiveCapacityProjectionV1
    exact = _CODEC.project_verified_open_capacity(state, (), (prepare,), prior=(), open_receipts=iter((item,)))
    assert type(exact) is archive.HostStoreReceiptArchiveVerifiedCapacityProjectionV1
    assert exact.projected_totals == weak.projected_totals
    with pytest.raises(archive.HostStoreReceiptArchiveError, match=_CAP_ERROR):
        _CODEC.project_capacity(state, (), (prepare,), open_receipts=(item,))
    states: tuple[tuple[archive.HostStoreReceiptArchiveOpenStateV1, Iterable[_Receipt]], ...] = (
        (state, iter(())), (state, iter((item, item))), (state, cast(Iterable[_Receipt], None)),
        (replace(state, canonical_receipt_byte_count=state.canonical_receipt_byte_count - 1), iter((item,))),
        (replace(state, canonical_archive_index_byte_count=state.canonical_archive_index_byte_count + 1), iter((item,))),
        (replace(state, operation_member_count=0), iter((item,))),
    )
    for altered, witness in states:
        with pytest.raises(archive.HostStoreReceiptArchiveError, match=_CAP_ERROR):
            _CODEC.project_verified_open_capacity(altered, (), (prepare,), prior=(), open_receipts=witness)
    with pytest.raises(archive.HostStoreReceiptArchiveError, match="^HOST_STORE_RECEIPT_SEGMENT_CHAIN_INVALID$"):
        _CODEC.project_verified_open_capacity(
            replace(state, prior_receipt_sha256=(b"m" * 32).hex()), (), (prepare,), prior=(), open_receipts=iter((item,)),
        )


def test_true_genesis_always_consumes_explicit_empty_stream_and_reserves_prepare() -> None:
    """真正空段、扩容 candidate 和非空冒充分别经严格路径。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: genesis 或无 witness old 诊断误当 admission。
    """
    required = signature(_CODEC.project_verified_open_capacity).parameters
    assert all(required[key].default is Parameter.empty for key in ("prior", "open_receipts"))
    empty = _state(())
    regular = _seal(_cancel_fields(_edge_result(_OLD_CAP, 1)))
    regular_state = _state((regular,))
    assert _CODEC.project_verified_open_capacity(
        regular_state, (), (_prepare_after(regular, local=2),), prior=(), open_receipts=iter((regular,)),
    ).actual_max_fit == 0
    item = _seal(_cancel_fields(_edge_result(_OLD_CAP + 1, 2)))
    candidates = (archive.HostStoreReceiptArchiveCandidateV1(item),)
    prepares = (_prepare_after(None), _prepare_after(item, local=2))
    assert _CODEC.project_verified_open_capacity(empty, candidates, prepares, prior=(), open_receipts=iter(())).actual_max_fit == 1
    with pytest.raises(archive.HostStoreReceiptArchiveError, match=_CAP_ERROR):
        _CODEC.project_capacity(empty, candidates, prepares)
    with pytest.raises(archive.HostStoreReceiptArchiveError, match=_CAP_ERROR):
        _CODEC.project_verified_open_capacity(empty, candidates, prepares, prior=(), open_receipts=iter((item,)))


def test_verified_stream_near_gib_never_keeps_previous_wide_receipt() -> None:
    """实测真正大 wrapper 的前缀、精确 PREPARE 空间及旧引用释放。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 容量上限、完整头和逐条对象生命周期任一不成立。
    """
    count = 32
    draft = _ExactOpenStream((_OLD_CAP + 1,) * count)
    baseline = _capacity_open_from_stream(draft)
    prep = _prepare_after(draft.last, local=count + 1)
    overhead = (
        baseline.canonical_receipt_byte_count - (_OLD_CAP + 1) * count
        + baseline.canonical_archive_index_byte_count + len(_CODEC.encode_receipt(prep))
        + _CODEC.measure_index_bytes(prep) + _CODEC.outer_byte_count(count + 1, count, 0)
    )
    standard = 33_550_500
    exact_last = _ARCHIVE_CAP - overhead - standard * (count - 1)
    assert _OLD_CAP < exact_last - 1 < exact_last + 1 <= _RESULT_CAP
    for delta in (-1, 0, 1):
        sizes = (standard,) * (count - 1) + (exact_last + delta,)
        source = _ExactOpenStream(sizes)
        state = _capacity_open_from_stream(source)
        prepare = _prepare_after(source.last, local=count + 1)
        del source
        witness = _ExactOpenStream(sizes)
        result = _CODEC.project_verified_open_capacity(state, (), (prepare,), prior=(), open_receipts=witness)
        assert witness.count == count
        assert result.projected_totals == (_ARCHIVE_CAP + delta,)
        assert result.actual_max_fit == (0 if delta <= 0 else None)


class _InjectedCut(RuntimeError):
    """仅用于合成事务测试的提交前故障。"""


@pytest.mark.parametrize("step", (1, 2, 3))
def test_failure_after_each_structural_write_rolls_back_all_native_rows(tmp_path: Path, step: int) -> None:
    """在隔离真实 SQLite 执行三步存储 fault cut，全部回原字节。

    Args:
        tmp_path: 当前测试的独占原生库位置。
        step: 触发三种合成事务前切点之一。
    Returns:
        无。
    Raises:
        AssertionError: 真实 WAL 可见性、预计切断位置或回滚漂移。
    """
    path = tmp_path / "cut.sqlite"
    _prepare_db(path)
    before, after = _complete_pair(40_000)
    result = _result(before, after, 2)
    fields = _replace_fields(_cancel_fields(result), {95: cast(str, before[0]), 96: cast(str, after[11]),
                                                       97: cast(str, after[11]), 98: cast(int, after[18])})
    receipt = _seal(fields)
    row = _physical(fields, len(_CODEC.encode_receipt(receipt)), _CODEC.measure_index_bytes(receipt), receipt.receipt_sha256)
    with closing(sqlite3.connect(path)) as writer, closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as witness:
        writer.execute("PRAGMA synchronous=FULL")
        writer.execute("PRAGMA foreign_keys=ON")
        _insert_public_run(writer, before)
        writer.commit()
        initial = tuple(witness.iterdump())
        writer.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(_InjectedCut):
                _advance_public_run(writer, before, after)
                if step == 1:
                    raise _InjectedCut()
                _insert_receipt(writer, row)
                if step == 2:
                    raise _InjectedCut()
                # 这里仅测试物理约束和三步原子性，合成值绝不离开回滚事务。
                assert writer.execute(
                    "UPDATE main.host_store_writer_state SET writer_epoch=1,boot_id=?,last_committed_utc_us=?,"
                    "activation_manifest_sha256=?,defining_receipt_segment_id=1,defining_receipt_ordinal=1,"
                    "defining_receipt_sha256=?,active_segment_receipt_count=1,active_segment_canonical_byte_count=?,"
                    "active_segment_archive_index_byte_count=?,receipt_chain_head_sha256=? WHERE singleton_id=1 AND writer_epoch=0",
                    (_BOOT, _CANCELED_US, (b"m" * 32).hex(), receipt.receipt_sha256, row["canonical_receipt_byte_count"],
                     row["canonical_archive_index_byte_count"], receipt.receipt_sha256),
                ).rowcount == 1
                raise _InjectedCut()
            assert tuple(witness.iterdump()) == initial
        finally:
            writer.rollback()
        assert tuple(witness.iterdump()) == initial
