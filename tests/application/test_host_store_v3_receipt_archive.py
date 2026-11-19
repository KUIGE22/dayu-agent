"""用独立黄金与原 V3 DDL 复核回执编解码及物理读回。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from json import loads
from pathlib import Path
from typing import TypedDict

import pytest

from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.packaging.host_store_v3.receipt_archive import (
    HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1,
    HostStoreOperationReceiptBodyV1,
    HostStoreOperationReceiptSchemaError,
    HostStoreOperationReceiptV1,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptScalarV1,
)

pytestmark = pytest.mark.unit
_FIXTURE = Path(__file__).parents[1] / "fixtures" / "host_store_v3" / "operation_receipt_schema_v1"
_GOLDEN_COUNTS = {
    "lower-bound": (565, 602), "run-create": (580, 617),
    "admin-initialize": (598, 635), "internal-rotate": (622, 659),
}
_GOLDEN_IDENTITY_COUNTS = {"run-create": 129, "admin-initialize": 146}
_ERROR = "^HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID$"
_CODEC = HostStoreReceiptArchiveSerializerV1
_UTC_LIMIT = 253_402_300_799_999_999
_TOKEN_LIMIT = 253_404_892_799_999_999
_DERIVED_COLUMNS = ("canonical_receipt_byte_count", "canonical_archive_index_byte_count", "receipt_sha256")
_RECEIPT_DOMAIN = b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0"


class _Column(TypedDict):
    """独立 oracle 为每一个 wire 键固化的原物理列。"""

    key: int
    physical_column: str
    kind: str
    wire_spec: str


class _Vector(TypedDict):
    """独立编码器产出的一条完整回执与适用索引。"""

    id: str
    scope: str
    begin_id: str | None
    fields: list[int | str | None]
    body_hex: str
    wrapper_hex: str
    receipt_sha256: str
    identity_index_hex: str
    operation_index_hex: str | None
    status_index_hex: str | None
    canonical_receipt_byte_count: int
    canonical_archive_index_byte_count: int


class _IdentityDiagnostic(TypedDict):
    """原字段长度上限的独立身份索引诊断。"""

    bytes: int
    hex: str


class _Diagnostics(TypedDict):
    """不当作已注册业务操作的独立诊断。"""

    identity_index_field_bound: _IdentityDiagnostic


class _DerivedInt(int):
    """用于验证拒绝 int 子类型的合成输入。"""


class _DerivedStr(str):
    """用于验证拒绝 str 子类型的合成输入。"""


class _DerivedBytes(bytes):
    """用于验证拒绝 bytes 子类型的合成输入。"""


class _Fixture(TypedDict):
    """独立 JSON 字段权威和 CBOR companion 的摘要输入。"""

    schema_name: str
    schema_version: int
    design_sha256: str
    body_fields: list[_Column]
    vectors: list[_Vector]
    diagnostics: _Diagnostics


@pytest.fixture(scope="module")
def golden() -> _Fixture:
    """读取独立生成的 JSON 证明并验固定列宽与基本形状。

    Args:
        无。
    Returns:
        可按固定顺序用于双向验证的 fixture。
    Raises:
        AssertionError: fixture 缺失、重复或列数漂移。
    """
    loaded: _Fixture = loads(_FIXTURE.with_suffix(".json").read_bytes())
    names = [item["physical_column"] for item in loaded["body_fields"]]
    ids = [item["id"] for item in loaded["vectors"]]
    assert loaded["schema_version"] == 1 and len(loaded["design_sha256"]) == 64
    assert list(range(103)) == [item["key"] for item in loaded["body_fields"]]
    assert len(names) == len(set(names)) == 103 and not set(names).intersection(_DERIVED_COLUMNS)
    assert len(ids) == len(set(ids)) and ids[:4] == list(_GOLDEN_COUNTS)
    return loaded


def _raw(value: str | None) -> bytes | None:
    """将 fixture 原十六进制转为可空 bytes。

    Args:
        value: 独立 fixture 的编码原值。
    Returns:
        原字节或 None。
    Raises:
        ValueError: fixture 十六进制错误。
    """
    return bytes.fromhex(value) if value is not None else None


def _schema(golden: _Fixture, column: str) -> int:
    """由独立 schema 定位一个具名 Body 键。

    Args:
        golden: 已验 shape 的独立 fixture。
        column: 原物理列名。
    Returns:
        精确整数键。
    Raises:
        StopIteration: schema 丢列。
    """
    return next(item["key"] for item in golden["body_fields"] if item["physical_column"] == column)


def _field_values(golden: _Fixture, vector: _Vector) -> tuple[HostStoreReceiptScalarV1, ...]:
    """把测试文件的 blob/digest hex 还原为原始 wire 标量。

    Args:
        golden: 独立 Body 字段权威。
        vector: 待读取的合成原字段。
    Returns:
        规范定序的 103 个值。
    Raises:
        AssertionError 或 ValueError: fixture shape 或 hex 不合法。
    """
    values: list[HostStoreReceiptScalarV1] = []
    for spec, raw in zip(golden["body_fields"], vector["fields"], strict=True):
        if raw is not None and spec["kind"] in ("blob", "digest"):
            assert isinstance(raw, str)
            values.append(bytes.fromhex(raw))
        else:
            values.append(raw)
    return tuple(values)


def _decode_golden(vector: _Vector) -> HostStoreOperationReceiptV1:
    """从独立 wrapper 返回实际读回的回执。

    Args:
        vector: 独立合成完整向量。
    Returns:
        被生产解析器核验过的值。
    Raises:
        HostStoreOperationReceiptSchemaError: 生产解析拒绝原输入。
    """
    return _CODEC.decode_receipt(bytes.fromhex(vector["wrapper_hex"]))


def _typed_row(golden: _Fixture, vector: _Vector) -> dict[str, HostStoreReceiptScalarV1]:
    """直接由独立字段表构造原 SQLite 入参。

    Args:
        golden: 独立 Body 字段说明。
        vector: 测试数据及实际派生三列。
    Returns:
        冻结物理列顺序的 SQLite 值。
    Raises:
        AssertionError 或 ValueError: fixture 未给出正确字段。
    """
    values: dict[str, HostStoreReceiptScalarV1] = {
        "canonical_receipt_byte_count": vector["canonical_receipt_byte_count"],
        "canonical_archive_index_byte_count": vector["canonical_archive_index_byte_count"],
        "receipt_sha256": vector["receipt_sha256"],
    }
    for spec, raw in zip(golden["body_fields"], vector["fields"], strict=True):
        if raw is not None and spec["kind"] == "blob":
            assert isinstance(raw, str)
            values[spec["physical_column"]] = bytes.fromhex(raw)
        else:
            values[spec["physical_column"]] = raw
    return {column: values[column] for column in HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1}


def _test_head(major: int, value: int) -> bytes:
    """为完整 fixture 的外层索引组装独立短 CBOR 头。

    Args:
        major: fixture 使用的 CBOR 大类。
        value: 小固定键或 UTF-8/数组动态长度。
    Returns:
        测试所需要的 0..255 的最短 CBOR 头。
    Raises:
        AssertionError: fixture 范围变更。
    """
    assert 0 <= value < 256
    return bytes([(major << 5) + value]) if value < 24 else bytes([(major << 5) + 24, value])


def _test_text(value: str | None) -> bytes:
    """为独立 companion 元数据编码原字符串。

    Args:
        value: fixture 的 ID、scope 或原 BEGIN ID。
    Returns:
        精确 tstr 或 CBOR null。
    Raises:
        AssertionError: 值不在 fixture 文本范围。
    """
    if value is None:
        return b"\xf6"
    data = value.encode("utf-8")
    return _test_head(3, len(data)) + data


def test_receipt_independent_body_wrapper_and_all_index_member_bytes(golden: _Fixture) -> None:
    """跨编码器逐字复核 Body、wrapper、三索引与固定 CBOR companion。

    Args:
        golden: 独立合成原字节与完整 fixture 记录。
    Returns:
        无。
    Raises:
        AssertionError: 任一列、标量、字节、摘要、计量或索引失配。
    """
    inputs = {item["id"]: item for item in golden["vectors"]}
    sections: list[bytes] = []
    for vector in golden["vectors"]:
        case_id = vector["id"]
        if vector["scope"] == "lower_bound":
            shape = bytes.fromhex(vector["body_hex"])
            wrapper = bytes.fromhex(vector["wrapper_hex"])
            digest = sha256(_RECEIPT_DOMAIN + len(shape).to_bytes(8, "big") + shape).digest()
            assert wrapper == b"\xa2\x00" + shape + b"\x01\x58\x20" + digest
            assert digest.hex() == vector["receipt_sha256"] and (len(shape), len(wrapper)) == _GOLDEN_COUNTS[case_id]
            with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
                _CODEC.decode_receipt(wrapper)
            identity_index = bytes.fromhex(vector["identity_index_hex"])
            parts = (_test_text(case_id), _test_text(vector["scope"]), wrapper, identity_index, b"\xf6", b"\xf6", b"\xf6")
            sections.append(b"\xa7" + b"".join(bytes([index]) + part for index, part in enumerate(parts)))
            continue
        body = HostStoreOperationReceiptBodyV1(_field_values(golden, vector))
        body_bytes = _CODEC.encode_body(body)
        receipt = _CODEC.seal(body)
        wrapper = _CODEC.encode_receipt(receipt)
        begin_id = vector["begin_id"]
        begin = _decode_golden(inputs[begin_id]) if begin_id is not None else None
        indexes = _CODEC.index_members(receipt, begin=begin)
        assert body_bytes.hex() == vector["body_hex"], case_id
        assert _CODEC.decode_body(body_bytes) == body and _CODEC.decode_receipt(wrapper) == receipt, case_id
        assert wrapper.hex() == vector["wrapper_hex"] and receipt.receipt_sha256 == vector["receipt_sha256"], case_id
        assert indexes.identity.hex() == vector["identity_index_hex"], case_id
        assert indexes.operation == _raw(vector["operation_index_hex"]), case_id
        assert indexes.status == _raw(vector["status_index_hex"]), case_id
        assert len(wrapper) == vector["canonical_receipt_byte_count"] == len(body_bytes) + 37
        assert _CODEC.measure_index_bytes(receipt, begin=begin) == vector["canonical_archive_index_byte_count"], case_id
        assert _CODEC.read_physical_row(_typed_row(golden, vector), begin=begin) == receipt, case_id
        if case_id in _GOLDEN_COUNTS:
            assert (len(body_bytes), len(wrapper)) == _GOLDEN_COUNTS[case_id]
        if case_id in _GOLDEN_IDENTITY_COUNTS:
            assert len(indexes.identity) == _GOLDEN_IDENTITY_COUNTS[case_id]
        parts = (_test_text(case_id), _test_text(vector["scope"]), wrapper, indexes.identity,
                 indexes.operation or b"\xf6", indexes.status or b"\xf6", _test_text(begin_id))
        sections.append(b"\xa7" + b"".join(bytes([index]) + part for index, part in enumerate(parts)))
    companion = b"\xa2\x00\x01\x01" + _test_head(4, len(sections)) + b"".join(sections)
    assert companion == _FIXTURE.with_suffix(".cbor").read_bytes()
    field_bound = golden["diagnostics"]["identity_index_field_bound"]
    assert len(bytes.fromhex(field_bound["hex"])) == field_bound["bytes"] == 233


def test_receipt_physical_roundtrip_uses_unchanged_sqlite_catalog(golden: _Fixture, tmp_path: Path) -> None:
    """在临时 SQLite 的原生 DDL 按每个原分支读回完整物理投影。

    Args:
        golden: 独立合成的多个限定 operation 投影。
        tmp_path: 测试拥有的隔离目录。
    Returns:
        无。
    Raises:
        AssertionError 或 sqlite3.Error: 原物理顺序、约束或回读失配。
    """
    inputs = {vector["id"]: vector for vector in golden["vectors"]}
    with closing(sqlite3.connect(tmp_path / "receipt-fixture.db", isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(conn)
        conn.commit()
        actual_columns = tuple(row[1] for row in conn.execute("PRAGMA table_info(host_store_operation_receipts)"))
        assert actual_columns == HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
        statement = "INSERT INTO host_store_operation_receipts VALUES (" + ",".join("?" for _ in actual_columns) + ")"
        for vector in golden["vectors"]:
            if vector["scope"] in ("lower_bound", "prospective_diagnostic"):
                continue
            row = _typed_row(golden, vector)
            begin_id = vector["begin_id"]
            begin = _decode_golden(inputs[begin_id]) if begin_id is not None else None
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(statement, tuple(row.values()))
            returned = conn.execute("SELECT * FROM host_store_operation_receipts").fetchone()
            assert returned is not None
            actual: dict[str, HostStoreReceiptScalarV1] = dict(zip(actual_columns, returned, strict=True))
            assert actual == row
            assert _CODEC.read_physical_row(actual, begin=begin).receipt_sha256 == vector["receipt_sha256"]
            conn.rollback()
        assert conn.execute("SELECT count(*) FROM host_store_operation_receipts").fetchone() == (0,)
        assert conn.execute("SELECT writer_epoch FROM host_store_writer_state").fetchone() == (0,)


@pytest.mark.parametrize("change", (
    "extra-key", "missing-key", "duplicate-key", "reversed-distinct-keys", "non-minimal-key", "non-minimal-value",
    "indefinite-body", "bool", "negative", "bad-utf8", "huge-length", "tail", "digest", "wrapped-body",
))
def test_receipt_rejects_malformed_wire(golden: _Fixture, change: str) -> None:
    """对独立合法 ref 构造完整性相悖、长度带毒的 wire 值。

    Args:
        golden: 独立合成原回执。
        change: 本个测试实际修改的类型。
    Returns:
        无。
    Raises:
        AssertionError: 变造输入已被接受。
    """
    raw = bytes.fromhex(golden["vectors"][1]["wrapper_hex"])
    start = bytes.fromhex(golden["vectors"][1]["body_hex"])
    assert start[:6] == bytes.fromhex("b86700010101")
    assert start[9] == 0x6D and start[10:13] == b"RUN"
    prefix, suffix = raw[:2], raw[len(start) + 2:]
    mutations = {
        "extra-key": prefix + b"\xb8\x68" + start[2:] + b"\x18\x67\xf6" + suffix,
        "missing-key": prefix + b"\xb8\x66" + start[2:] + suffix,
        "duplicate-key": prefix + start[:4] + b"\x00" + start[5:] + suffix,
        "reversed-distinct-keys": prefix + start[:2] + start[4:6] + start[2:4] + start[6:] + suffix,
        "non-minimal-key": prefix + start[:2] + b"\x18\x00" + start[3:] + suffix,
        "non-minimal-value": prefix + start[:3] + b"\x18\x01" + start[4:] + suffix,
        "indefinite-body": prefix + b"\xbf" + start[2:] + b"\xff" + suffix,
        "bool": prefix + start[:3] + b"\xf5" + start[4:] + suffix,
        "negative": prefix + start[:3] + b"\x20" + start[4:] + suffix,
        "bad-utf8": prefix + start[:10] + b"\xff" + start[11:] + suffix,
        "huge-length": prefix + start[:3] + b"\x5b" + b"\xff" * 8 + start[4:] + suffix,
        "tail": raw + b"\x00",
        "digest": raw[:-1] + bytes([raw[-1] ^ 1]),
        "wrapped-body": prefix + b"\x59" + len(start).to_bytes(2, "big") + start + suffix,
    }
    assert mutations[change] != raw
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        _CODEC.decode_receipt(mutations[change])
    if change not in ("digest", "wrapped-body"):
        malformed_body = start + b"\x00" if change == "tail" else mutations[change][2:-len(suffix)]
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.decode_body(malformed_body)


@pytest.mark.parametrize(("column", "value"), (
    ("receipt_ordinal", True), ("receipt_ordinal", "1"), ("post_writer_epoch", 2),
    ("receipt_ordinal", _DerivedInt(1)), ("operation_id", _DerivedStr("RUN_CREATE_V1")),
    ("canonical_request_bytes", _DerivedBytes(b"q")),
    ("segment_receipt_ordinal", 65_537), ("committed_at_utc_us", _UTC_LIMIT + 1),
    ("operation_class", "READ"), ("operation_id", "\ud800"), ("operation_id", "é" * 49),
    ("canonical_request_bytes", b""), ("request_sha256", "f" * 64), ("request_sha256", b"0" * 31),
    ("cleanup_request_id", "extra"), ("cleanup_status_token_id", b"0" * 32),
    ("transform_bitmap_after", 0), ("run_cancel_first_request_id", "extra"),
))
def test_receipt_scalar_and_physical_branch_reject_before_seal(
    golden: _Fixture, column: str, value: HostStoreReceiptScalarV1,
) -> None:
    """闭合类型、enum、字节上界和跨分支后缀均在构造时拒绝。

    Args:
        golden: 独立合成原回执。
        column: 目标物理字段。
        value: 有意变造的 wire 标量。
    Returns:
        无。
    Raises:
        AssertionError: 变造值进入生产 Body。
    """
    values = list(_field_values(golden, golden["vectors"][1]))
    index = _schema(golden, column)
    assert type(value) is not type(values[index]) or value != values[index]
    values[index] = value
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        HostStoreOperationReceiptBodyV1(tuple(values))


def test_receipt_physical_derived_columns_and_trusted_manifest_are_exact(golden: _Fixture) -> None:
    """物理派生值、原 SQLite 类、列顺序和 post-M 均独立复核。

    Args:
        golden: 独立合成原回执。
    Returns:
        无。
    Raises:
        AssertionError: 任一错误派生或物理投影被接纳。
    """
    vector = golden["vectors"][1]
    row = _typed_row(golden, vector)
    manifest = row["post_activation_manifest_sha256"]
    assert isinstance(manifest, str)
    assert _CODEC.read_physical_row(row, expected_post_activation_sha256=manifest).receipt_sha256 == vector["receipt_sha256"]
    mutation: dict[str, HostStoreReceiptScalarV1] = {
        "canonical_archive_index_byte_count": vector["canonical_archive_index_byte_count"] + 1,
        "canonical_receipt_byte_count": str(vector["canonical_receipt_byte_count"]),
        "receipt_sha256": vector["receipt_sha256"].upper(),
        "post_activation_manifest_sha256": "0" * 64,
        "request_sha256": bytes.fromhex(vector["receipt_sha256"]),
        "canonical_result_bytes": "q",
    }
    for key, value in mutation.items():
        assert row[key] != value
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.read_physical_row(row | {key: value})
    incomplete = {key: value for key, value in row.items() if key != "receipt_sha256"}
    for invalid in ({**row, "unexpected": 1}, dict(reversed(tuple(row.items()))), incomplete):
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.read_physical_row(invalid)
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        _CODEC.read_physical_row(row, expected_post_activation_sha256="b" * 64)


def test_receipt_continuation_requires_same_begin_identity_and_retention_domain(golden: _Fixture) -> None:
    """续接全键从 exact BEGIN 获取，扩展 token clock 与普通 UTC 独立。

    Args:
        golden: 独立合成的 BEGIN 与多类续接。
    Returns:
        无。
    Raises:
        AssertionError: 变造 BEGIN 或错误时钟被接纳。
    """
    inputs = {vector["id"]: vector for vector in golden["vectors"]}
    continuations = [vector for vector in golden["vectors"] if vector["begin_id"] is not None]
    assert len(continuations) >= 3
    for vector in continuations:
        begin_id = vector["begin_id"]
        assert begin_id is not None
        current = _decode_golden(vector)
        begin = _decode_golden(inputs[begin_id])
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.index_members(current)
        prior_values = list(begin.body.fields)
        token_index = _schema(golden, "cleanup_status_token_id")
        prior_values[token_index] = sha256(b"swapped test-only token").digest()
        spliced_prior = _CODEC.seal(HostStoreOperationReceiptBodyV1(tuple(prior_values)))
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.index_members(current, begin=spliced_prior)
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.index_members(current, begin=current)
        ordinal = _schema(golden, "receipt_ordinal")
        current_order = current.body.fields[ordinal]
        assert type(current_order) is int
        prior_values[token_index] = begin.body.fields[token_index]
        late_order = min(current_order + 1, (1 << 63) - 1)
        prior_values[ordinal] = late_order
        prior_values[_schema(golden, "post_writer_epoch")] = late_order
        prior_values[_schema(golden, "pre_writer_epoch")] = late_order - 1
        late_begin = _CODEC.seal(HostStoreOperationReceiptBodyV1(tuple(prior_values)))
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.read_physical_row(_typed_row(golden, vector), begin=late_begin)
        assert _CODEC.measure_index_bytes(current, begin=begin) == vector["canonical_archive_index_byte_count"]
    expiry = _schema(golden, "cleanup_status_token_retention_expires_at_utc_us")
    complete = next(vector for vector in continuations if vector["fields"][expiry] is not None)
    fields = list(_field_values(golden, complete))
    fields[expiry] = _TOKEN_LIMIT
    actual = HostStoreOperationReceiptBodyV1(tuple(fields)).fields[expiry]
    assert isinstance(actual, int) and actual > _UTC_LIMIT
    fields[expiry] = _TOKEN_LIMIT + 1
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        HostStoreOperationReceiptBodyV1(tuple(fields))
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        replace(_decode_golden(golden["vectors"][1]), receipt_sha256="0" * 64)



def test_receipt_archive_version_and_failure_after_complete_are_native_branches(golden: _Fixture) -> None:
    """归档版本固定为1，失败或修复可保留原 COMPLETE 失败位点。

    Args:
        golden: 独立 fixture 中的现有 ARCHIVE、FAIL、REPAIR 和 BEGIN。
    Returns:
        无。
    Raises:
        AssertionError: 原生产边界或状态索引不正确。
    """
    indexes = {spec["physical_column"]: spec["key"] for spec in golden["body_fields"]}
    vectors = {vector["id"]: vector for vector in golden["vectors"]}
    stage = indexes["cleanup_stage"]
    archive = next(vector for vector in vectors.values() if vector["fields"][stage] == "ARCHIVE")
    fields = list(_field_values(golden, archive))
    fields[indexes["cleanup_archive_receipt_version"]] = 2
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        HostStoreOperationReceiptBodyV1(tuple(fields))
    for stage_name in ("FAIL_RECOVERABLE", "REPAIR_RESUME"):
        failed = next(vector for vector in vectors.values() if vector["fields"][stage] == stage_name)
        begin_id = failed["begin_id"]
        assert begin_id is not None
        fields = list(_field_values(golden, failed))
        fields[indexes["cleanup_failed_stage"]] = "COMPLETE"
        receipt = _CODEC.seal(HostStoreOperationReceiptBodyV1(tuple(fields)))
        status = _CODEC.index_members(receipt, begin=_decode_golden(vectors[begin_id])).status
        assert status is not None and b"COMPLETE" not in status
        assert _CODEC.decode_receipt(_CODEC.encode_receipt(receipt)) == receipt
