"""用独立黄金与原 V3 DDL 复核回执、归档段和物理投影。"""

import sqlite3
import sys
from collections.abc import Iterator, Mapping
from contextlib import closing
from dataclasses import astuple, fields, replace
from hashlib import file_digest, sha256
from json import loads
from pathlib import Path
from typing import TypedDict

import pytest

from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.packaging.host_store_v3 import receipt_archive
from dayu.packaging.host_store_v3.receipt_archive import (
    HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1,
    HostStoreOperationReceiptBodyV1,
    HostStoreOperationReceiptSchemaError,
    HostStoreOperationReceiptV1,
    HostStoreReceiptArchiveCandidateV1,
    HostStoreReceiptArchiveCheckpointV1,
    HostStoreReceiptArchiveError,
    HostStoreReceiptArchiveOpenStateV1,
    HostStoreReceiptArchiveSegmentV1,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptArchiveWriterBootLineageV1,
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
    """为完整 fixture 的外层索引组装独立最短 CBOR 头。

    Args:
        major: fixture 使用的 CBOR 大类。
        value: 小固定键或 UTF-8/数组动态长度。
    Returns:
        测试所需要的 0..65536 的最短 CBOR 头。
    Raises:
        AssertionError: fixture 范围变更。
    """
    assert 0 <= value <= 65_536
    if value < 24:
        return bytes([(major << 5) + value])
    marker, width = (24, 1) if value < 256 else (25, 2) if value < 65_536 else (26, 4)
    return bytes([(major << 5) + marker]) + value.to_bytes(width, "big")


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
        independent_row = _typed_row(golden, vector)
        assert _CODEC.project_physical_row(receipt, begin=begin) == tuple(independent_row.values()), case_id
        assert _CODEC.read_physical_row(independent_row, begin=begin) == receipt, case_id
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
            physical = _CODEC.project_physical_row(_decode_golden(vector), begin=begin)
            assert physical == tuple(row.values())
            conn.execute(statement, physical)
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
        for supplied_begin in (None, spliced_prior):
            with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
                _CODEC.project_physical_row(current, begin=supplied_begin)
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


_ARCHIVE_FIXTURE = _FIXTURE.with_name("archive_arrays_and_roots_v3")
_ARCHIVE_ROOT_ERROR = "^HOST_STORE_RECEIPT_ARCHIVE_ARRAY_ROOT_INVALID$"
_ARCHIVE_INDEX_ERROR = "^HOST_STORE_ARCHIVE_INDEX_ENCODING_INVALID$"
_ARCHIVE_CAPACITY_ERROR = "^HOST_STORE_RECEIPT_ARCHIVE_INDEX_CAPACITY_INVALID$"
_ARCHIVE_CHAIN_ERROR = "^HOST_STORE_RECEIPT_SEGMENT_CHAIN_INVALID$"
_ARCHIVE_LINEAGE_ERROR = "^HOST_CLEAR_RECOVERY_TOKEN_ARCHIVE_LINEAGE_INVALID$"
_ARCHIVE_DOMAINS = (
    b"DAYU_HOST_STORE_ARCHIVE_RECEIPTS_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_IDENTITY_INDEX_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_OPERATION_READBACK_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_STATUS_TOKEN_ARRAY_ROOT_V1\0",
)
_ARCHIVE_SEGMENT_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_SEGMENT_ROOT_V1\0"


class _ArchiveCase(TypedDict):
    """独立原段、索引、核验列及历史前段。"""

    id: str
    scope: str
    raw_archive_hex: str | None
    array_counts: list[int]
    array_roots: list[str]
    segment_preimage_hex: str
    segment_sha256: str
    archive_content_sha256: str | None
    byte_counts: list[int]
    segment_id: int
    first_receipt_ordinal: int
    last_receipt_ordinal: int
    prior_segment_sha256: str
    archived_head_receipt_sha256: str | None
    prior_id: str | None
    wrappers_hex: list[str]
    member_maps_hex: list[list[str]]
    invalid_empty_outer_hex: str | None


class _ArchiveHeader(TypedDict):
    """重复合成成员的边界大小与独立域摘要。"""

    count: int
    header_hex: str
    outer_bytes_all_counts: int
    repeated_member_root_diagnostic: list[str]


class _CapacityState(TypedDict):
    """独立合成 OPEN 读回，不持有全量历史字节。"""

    index_bytes: int
    receipt_bytes: int
    count: int
    first_receipt_ordinal: int
    head_boot_id: str
    head_receipt_sha256: str
    last_receipt_ordinal: int
    oi: int
    segment_id: int
    ti: int


class _CapacityLimit(TypedDict):
    """一个同前序不同实测汇总的容量边界。"""

    actual_max_fit: int
    frozen_current_candidate_state: _CapacityState
    k0_total: int
    k1_total: int


class _CapacityReceipt(TypedDict):
    """容量测试消费独立生成的真正 A0 回执与索引。"""

    index_bytes: int
    receipt_bytes: int
    archive_index_hex: str
    oi: int
    receipt_ordinal: int
    ti: int
    wrapper_hex: str


class _ArchiveCapacity(TypedDict):
    """释放容量和终点接缝的闭合诊断组。"""

    current_states: list[_CapacityLimit]
    exact_prepare_at_count_seam: _CapacityReceipt
    exact_prepare_at_k0: _CapacityReceipt
    exact_prepare_at_k1: _CapacityReceipt
    ordinary_candidate: _CapacityReceipt


class _ArchiveFixture(TypedDict):
    """规范 JSON 包含 CBOR 运输镜像和独立边界诊断。"""

    schema_name: str
    schema_version: int
    cases: list[_ArchiveCase]
    header_diagnostics: list[_ArchiveHeader]
    capacity_diagnostics: _ArchiveCapacity


@pytest.fixture(scope="module")
def archive_golden() -> _ArchiveFixture:
    """从独立黄金读取归档合同。

    Args:
        无。
    Returns:
        已按标识稳定排序的原字节和容量向量。
    Raises:
        AssertionError: 版本、名称或排序漂移。
    """
    loaded: _ArchiveFixture = loads(_ARCHIVE_FIXTURE.with_suffix(".json").read_bytes())
    keys = [case["id"] for case in loaded["cases"]]
    assert (loaded["schema_name"], loaded["schema_version"]) == ("archive_arrays_and_roots_v3", 3)
    assert keys == sorted(set(keys))
    return loaded


def _archive_case(archive_golden: _ArchiveFixture, name: str) -> _ArchiveCase:
    """按独立向量名称确定测试输入。

    Args:
        archive_golden: 已核验 fixture 列表。
        name: 固定测试名称。
    Returns:
        目标向量。
    Raises:
        StopIteration: 独立 fixture 缺少目标。
    """
    return next(case for case in archive_golden["cases"] if case["id"] == name)


def _checkpoint(case: _ArchiveCase, *, sealed_at: int = 1) -> HostStoreReceiptArchiveCheckpointV1:
    """只从独立预期构造完整 SEALED 投影。

    Args:
        case: 独立归档事实。
        sealed_at: 合成物理核验时间。
    Returns:
        不依赖产出对象的预期核验列。
    Raises:
        AssertionError: 空结构没有物理核验列。
    """
    content, head = case["archive_content_sha256"], case["archived_head_receipt_sha256"]
    assert content is not None and head is not None
    receipt_bytes, index_bytes, envelope, total = case["byte_counts"]
    return HostStoreReceiptArchiveCheckpointV1(
        segment_id=case["segment_id"], first_receipt_ordinal=case["first_receipt_ordinal"],
        last_receipt_ordinal=case["last_receipt_ordinal"], receipt_count=case["array_counts"][0],
        canonical_receipt_byte_count=receipt_bytes, canonical_archive_index_byte_count=index_bytes,
        canonical_archive_envelope_byte_count=envelope, receipt_array_root_sha256=case["array_roots"][0],
        prior_segment_sha256=case["prior_segment_sha256"], archived_head_receipt_sha256=head,
        archive_content_sha256=content, archive_byte_count=total,
        archive_state="SEALED", sealed_at_utc_us=sealed_at, segment_sha256=case["segment_sha256"],
    )


def _archive_raw(case: _ArchiveCase) -> bytes:
    """取独立可落盘结构的规范字节。

    Args:
        case: 合成向量。
    Returns:
        canonical outer bytes。
    Raises:
        AssertionError: 向量为非可落盘的结构诊断。
    """
    raw = _raw(case["raw_archive_hex"])
    assert raw is not None
    return raw


def _archive_receipts(case: _ArchiveCase) -> tuple[HostStoreOperationReceiptV1, ...]:
    """用 A0 校验每条独立生成的原回执。

    Args:
        case: 包含独立 wrapper bytes 的归档。
    Returns:
        完整原顺序的 typed receipts。
    Raises:
        HostStoreOperationReceiptSchemaError: 回执字节非法。
    """
    return tuple(_CODEC.decode_receipt(bytes.fromhex(part)) for part in case["wrappers_hex"])


def _archive_companion_member(case: _ArchiveCase) -> bytes:
    """从 JSON 规范值独立构造 CBOR transport 容器的一项。

    Args:
        case: 包括结构诊断的固定字段。
    Returns:
        独立 fixture 的协议镜像。
    Raises:
        AssertionError 或 ValueError: 长度或十六进制错误。
    """
    encoded = bytearray(b"\xa9\x00" + _test_text(case["id"]) + b"\x01" + _test_text(case["scope"]))
    for key, raw in (
        (2, case["raw_archive_hex"]),
        (3, None),
        (4, None),
        (5, case["segment_preimage_hex"]),
        (6, case["segment_sha256"]),
        (7, case["archive_content_sha256"]),
        (8, None),
    ):
        encoded.append(key)
        if key in (3, 8):
            values = case["array_counts"] if key == 3 else case["byte_counts"]
            encoded.extend(_test_head(4, len(values)))
            for val in values:
                if val <= 65_536:
                    encoded.extend(_test_head(0, val))
                else:
                    encoded.extend(b"\x1a" + val.to_bytes(4, "big"))
        elif key == 4:
            encoded.extend(b"\x84")
            for digest in case["array_roots"]:
                encoded.extend(b"\x58\x20" + bytes.fromhex(digest))
        elif raw is None:
            encoded.extend(b"\xf6")
        else:
            part = bytes.fromhex(raw)
            encoded.extend(_test_head(2, len(part)) + part)
    return bytes(encoded)


def _archive_array_hash(domain: bytes, count: int, prefix: bytes, members: tuple[bytes, ...]) -> str:
    """独立计算固定归档域的完整前像摘要。

    Args:
        domain: 已含 NUL 的固定域。
        count: 归档头承诺的成员计数。
        prefix: 原 definite array 头或段 map 的空前缀。
        members: 原规范成员字节。
    Returns:
        小写 SHA-256 文本。
    Raises:
        OverflowError: 计数不符合固定 u64。
    """
    size = len(prefix) + sum(map(len, members))
    digest = sha256(domain + count.to_bytes(8, "big") + size.to_bytes(8, "big") + prefix)
    for item in members:
        digest.update(item)
    return digest.hexdigest()


def test_archive_fixture_transport_and_all_framing_domains(archive_golden: _ArchiveFixture) -> None:
    """从独立 JSON 复算 CBOR 镜像并逐域核对段根前像。

    Args:
        archive_golden: 独立黄金包。
    Returns:
        无。
    Raises:
        AssertionError: 任一 member、域、段键或镜像不吻合。
    """
    cases = archive_golden["cases"]
    reconstructed = b"\xa2\x00\x03\x01" + _test_head(4, len(cases))
    reconstructed += b"".join(_archive_companion_member(case) for case in cases)
    observed = _ARCHIVE_FIXTURE.with_suffix(".cbor").read_bytes()
    assert sha256(observed).hexdigest() == "0c6757f477a44fab9ed30831f77b0bf034f3c540c5eb764de1cbe6d28bc373b7"
    assert reconstructed == observed
    assert _archive_case(archive_golden, "run-create")["byte_counts"] == [617, 129, 182, 928]
    assert _archive_case(archive_golden, "clear-begin-history")["byte_counts"][3] == 1598
    for case in cases:
        arrays = [case["wrappers_hex"], *case["member_maps_hex"]]
        for i, (domain, array) in enumerate(zip(_ARCHIVE_DOMAINS, arrays, strict=True)):
            count = case["array_counts"][i]
            assert count == len(array)
            members = tuple(bytes.fromhex(item) for item in array)
            assert _archive_array_hash(domain, count, _test_head(4, count), members) == case["array_roots"][i]
        preimage = bytes.fromhex(case["segment_preimage_hex"])
        assert _archive_array_hash(_ARCHIVE_SEGMENT_DOMAIN, 8, b"", (preimage,)) == case["segment_sha256"]
        if case["raw_archive_hex"] is not None:
            raw = _archive_raw(case)
            assert sha256(raw).hexdigest() == case["archive_content_sha256"]
            assert len(raw) == sum(case["byte_counts"][:3]) == case["byte_counts"][3]


def test_archive_build_and_verified_readback_from_independent_segments(archive_golden: _ArchiveFixture) -> None:
    """实际 build/verify 逐字往返并核对完整跨段来源。

    Args:
        archive_golden: 包括原 BEGIN 和跨两段续接的独立字节。
    Returns:
        无。
    Raises:
        AssertionError: 任一候选的段、计数、根或历史身份漂移。
    """
    verified: dict[str, tuple[HostStoreReceiptArchiveSegmentV1, ...]] = {}
    for case in archive_golden["cases"]:
        if case["raw_archive_hex"] is None or case["prior_id"] is not None:
            continue
        verified[case["id"]] = (_assert_archive_case(case),)
    for name in ("split-status-segment", "split-repair-segment-clock-reset"):
        case = _archive_case(archive_golden, name)
        prior_id = case["prior_id"]
        assert prior_id is not None
        prior = verified[prior_id]
        old = tuple(span.canonical_bytes for span in prior)
        verified[name] = (*prior, _assert_archive_case(case, prior=prior))
        assert old == tuple(span.canonical_bytes for span in prior)
    assert len(verified) == len(archive_golden["cases"]) - 1


def _assert_archive_case(
    case: _ArchiveCase, *, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> HostStoreReceiptArchiveSegmentV1:
    """核对从独立事实预测的当前段结果和真实纯读回。

    Args:
        case: 完整截取的合成独立段。
        prior: 已经逐段核验的完整前缀。
    Returns:
        可供下一段复核的已匹配快照。
    Raises:
        AssertionError: 生产渲染或重读结果未匹配。
    """
    source = _archive_raw(case)
    expected = _checkpoint(case)
    built = _CODEC.build_segment(_archive_receipts(case), prior=prior)
    verified = _CODEC.verify_segment(source, checkpoint=expected, prior=prior)
    assert built == verified
    assert built.canonical_bytes == source
    assert verified.canonical_bytes is source
    assert (
        verified.segment_id, verified.first_receipt_ordinal, verified.last_receipt_ordinal, verified.receipt_count,
    ) == (case["segment_id"], case["first_receipt_ordinal"], case["last_receipt_ordinal"], case["array_counts"][0])
    assert verified.array_counts == tuple(case["array_counts"])
    assert verified.array_roots == tuple(case["array_roots"])
    assert (
        verified.prior_segment_sha256, verified.segment_sha256, verified.archived_head_receipt_sha256,
        verified.archive_content_sha256,
    ) == (
        case["prior_segment_sha256"], case["segment_sha256"], case["archived_head_receipt_sha256"],
        case["archive_content_sha256"],
    )
    byte_counts = verified.byte_counts
    assert [
        byte_counts.receipt_member_bytes, byte_counts.index_member_bytes, byte_counts.envelope_bytes,
        byte_counts.archive_bytes,
    ] == case["byte_counts"]
    return verified


def test_archive_headers_and_empty_shape_capacity(archive_golden: _ArchiveFixture) -> None:
    """覆盖 10 个精确 CBOR 头、四域和 182..198 外层接缝。

    Args:
        archive_golden: 独立紧凑数组生成描述。
    Returns:
        无。
    Raises:
        AssertionError: 数组头、域、带宽或最大计数漂移。
    """
    seed = _archive_case(archive_golden, "clear-begin-history")
    inputs = [seed["wrappers_hex"][0], *(array[0] for array in seed["member_maps_hex"])]
    assert [item["count"] for item in archive_golden["header_diagnostics"]] == [
        0, 1, 2, 3, 23, 24, 255, 256, 65_535, 65_536,
    ]
    for boundary in archive_golden["header_diagnostics"]:
        count = boundary["count"]
        header = bytes.fromhex(boundary["header_hex"])
        assert _test_head(4, count) == header
        assert _CODEC.outer_byte_count(count, count, count) == boundary["outer_bytes_all_counts"]
        roots = [
            _archive_array_hash(domain, count, header, (bytes.fromhex(member),) * count)
            for domain, member in zip(_ARCHIVE_DOMAINS, inputs, strict=True)
        ]
        assert roots == boundary["repeated_member_root_diagnostic"]
    assert _CODEC.outer_byte_count(65_536, 256, 23) == 192
    for invalid in ((-1, 0, 0), (65_537, 0, 0), (1, 2, 1), (2, 1, 2), (True, 0, 0)):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
            _CODEC.outer_byte_count(*invalid)


def test_archive_rejects_empty_structure_and_wrong_raw_types(archive_golden: _ArchiveFixture) -> None:
    """空结构可度量，物理段 build/verify 必须持有真实 wrapper。

    Args:
        archive_golden: 独立空诊断及普通段。
    Returns:
        无。
    Raises:
        AssertionError: 空物理段或错误长度、类型被接纳。
    """
    empty = _archive_case(archive_golden, "empty-structure")
    checkpoint = _checkpoint(_archive_case(archive_golden, "run-create"))
    raw = _raw(empty["invalid_empty_outer_hex"])
    assert raw is not None and len(raw) == 182
    with pytest.raises(HostStoreReceiptArchiveError):
        _CODEC.build_segment(())
    for malformed in (raw[:-1], raw, raw + b"\x00" * 17, _DerivedBytes(raw)):
        with pytest.raises(HostStoreReceiptArchiveError):
            _CODEC.verify_segment(malformed, checkpoint=checkpoint)


def test_archive_requires_original_earlier_sealed_prefix(archive_golden: _ArchiveFixture) -> None:
    """区分候选段、已核 SEALED 段、缺档和另一条同编号的真实链。

    Args:
        archive_golden: 有重叠编号但不同 receipt roots 的独立段。
    Returns:
        无。
    Raises:
        AssertionError: 非完整真前缀被采信。
    """
    start = _archive_case(archive_golden, "clear-begin-history")
    second = _archive_case(archive_golden, "split-status-segment")
    third = _archive_case(archive_golden, "split-repair-segment-clock-reset")
    candidate = _CODEC.build_segment(_archive_receipts(start))
    sealed = _assert_archive_case(start)
    different = _assert_archive_case(_archive_case(archive_golden, "run-create"))
    next_sealed = _assert_archive_case(second, prior=(sealed,))
    for bad in ((), (candidate,), (different,), (sealed, sealed)):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.build_segment(_archive_receipts(second), prior=bad)
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.verify_segment(_archive_raw(second), checkpoint=_checkpoint(second), prior=bad)
    for bad in ((next_sealed,), (next_sealed, sealed), (different, next_sealed)):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.verify_segment(_archive_raw(third), checkpoint=_checkpoint(third), prior=bad)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.build_segment(_archive_receipts(second), prior=(replace(sealed, canonical_bytes=b"wrong source"),))


def _amend_receipt(receipt: HostStoreOperationReceiptV1, edits: Mapping[int, HostStoreReceiptScalarV1]) -> HostStoreOperationReceiptV1:
    """为负向测试编辑指定 Body 键并合法重封 wrapper。

    Args:
        receipt: 已通过 A0 的合成回执。
        edits: 待变造的明确 wire 键和值。
    Returns:
        重封后可单独解码的 A0 候选。
    Raises:
        HostStoreOperationReceiptSchemaError: 变造突破 A0 基线。
    """
    values = list(receipt.body.fields)
    for key, value in edits.items():
        values[key] = value
    return _CODEC.seal(HostStoreOperationReceiptBodyV1(tuple(values)))


def test_archive_rejects_well_formed_but_mismatched_chain_and_begin(archive_golden: _ArchiveFixture) -> None:
    """可独立解码的 wrapper 仍须满足连续位置和完整 BEGIN 身份。

    Args:
        archive_golden: 同段 BEGIN 与真实续接。
    Returns:
        无。
    Raises:
        AssertionError: 伪造位置、前驱摘要、boot 或 token 未被阻断。
    """
    begin, continuation = _archive_receipts(_archive_case(archive_golden, "same-segment-fail"))
    for edits in ({0: 3, 9: 2, 10: 3}, {1: 2}, {2: 1}, {99: b"x" * 16}, {102: b"x" * 32}):
        staged = _amend_receipt(continuation, edits)
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.build_segment((begin, staged))
    identity_edits: dict[int, HostStoreReceiptScalarV1] = {
        21: "foreign-request", 22: b"x" * 32, 23: b"x" * 32, 25: "foreign-session", 26: 12, 29: 3,
    }
    for key, value in identity_edits.items():
        mismatched = _amend_receipt(continuation, {key: value})
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
            _CODEC.build_segment((begin, mismatched))
    unrelated = _archive_receipts(_archive_case(archive_golden, "external-cli-applied"))[0]
    mismatched = _amend_receipt(continuation, {102: bytes.fromhex(unrelated.receipt_sha256)})
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
        _CODEC.build_segment((unrelated, mismatched))


def test_archive_checkpoint_all_columns_and_clock_boundaries(archive_golden: _ArchiveFixture) -> None:
    """独立 SEALED 物理列逐列失配失败，核验时钟仅做域检查。

    Args:
        archive_golden: 完整普通段与稳定核验投影。
    Returns:
        无。
    Raises:
        AssertionError: 任一投影被忽略或有效时钟影响原归档。
    """
    case = _archive_case(archive_golden, "clear-begin-history")
    raw = _archive_raw(case)
    expected = _checkpoint(case)
    assert _CODEC.verify_segment(raw, checkpoint=expected) == _CODEC.verify_segment(
        raw, checkpoint=_checkpoint(case, sealed_at=_UTC_LIMIT),
    )
    for changed in (
        replace(expected, segment_id=2),
        replace(expected, first_receipt_ordinal=2),
        replace(expected, last_receipt_ordinal=2),
        replace(expected, receipt_count=2),
        replace(expected, canonical_receipt_byte_count=expected.canonical_receipt_byte_count + 1),
        replace(expected, canonical_archive_index_byte_count=expected.canonical_archive_index_byte_count + 1),
        replace(expected, canonical_archive_envelope_byte_count=181),
        replace(expected, canonical_archive_envelope_byte_count=199),
        replace(expected, receipt_array_root_sha256="a" * 64),
        replace(expected, prior_segment_sha256="a" * 64),
        replace(expected, archived_head_receipt_sha256="a" * 64),
        replace(expected, archive_content_sha256="a" * 64),
        replace(expected, archive_byte_count=expected.archive_byte_count + 1),
        replace(expected, archive_state="OPEN"),
        replace(expected, sealed_at_utc_us=0),
        replace(expected, sealed_at_utc_us=True),
        replace(expected, sealed_at_utc_us=_UTC_LIMIT + 1),
        replace(expected, segment_sha256="a" * 64),
        replace(expected, prior_segment_sha256=_DerivedStr(expected.prior_segment_sha256)),
        replace(expected, archived_head_receipt_sha256=_DerivedStr(expected.archived_head_receipt_sha256)),
        replace(expected, archive_content_sha256=_DerivedStr(expected.archive_content_sha256)),
        replace(expected, receipt_array_root_sha256=_DerivedStr(expected.receipt_array_root_sha256)),
        replace(expected, segment_sha256=_DerivedStr(expected.segment_sha256)),
    ):
        with pytest.raises(HostStoreReceiptArchiveError):
            _CODEC.verify_segment(raw, checkpoint=changed)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
        _CODEC.verify_segment(
            raw,
            checkpoint=replace(
                expected, canonical_receipt_byte_count=expected.canonical_receipt_byte_count + 1,
                canonical_archive_index_byte_count=expected.canonical_archive_index_byte_count - 1,
            ),
        )


def _raw_checkpoint(case: _ArchiveCase, branch: bytes) -> HostStoreReceiptArchiveCheckpointV1:
    """给畸变 raw 匹配 transport 摘要以确实到达结构校验。

    Args:
        case: 独立的原合法段。
        branch: 待检验的合成 raw。
    Returns:
        除原 canonical 成员度量外，与测试传输对应的物理投影。
    Raises:
        AssertionError: fixture 缺失原段核验值。
    """
    return replace(_checkpoint(case), archive_content_sha256=sha256(branch).hexdigest())


def test_archive_rejects_noncanonical_outer_and_alternate_root_preimages(archive_golden: _ArchiveFixture) -> None:
    """对合法回执字节仅变造外层类型、头、固定宽度和根域。

    Args:
        archive_golden: 带两个回执的独立规范段。
    Returns:
        无。
    Raises:
        AssertionError: 变宽、域互换、自含段根或额外字节被接纳。
    """
    case = _archive_case(archive_golden, "same-segment-fail")
    raw = _archive_raw(case)
    receipts_root, index_root = map(bytes.fromhex, case["array_roots"][:2])
    segment_root = bytes.fromhex(case["segment_sha256"])
    preimage = bytes.fromhex(case["segment_preimage_hex"])
    assert preimage[0] == 0xA8 and preimage.rfind(b"\x08\xa4") > 0
    pin = preimage.rfind(b"\x08\xa4")
    feedback = b"\xa9" + preimage[1:pin] + b"\x07\x58\x20" + segment_root + preimage[pin:]
    feedback_hash = bytes.fromhex(_archive_array_hash(_ARCHIVE_SEGMENT_DOMAIN, 9, b"", (feedback,)))
    receipt_array = b"\x82" + b"".join(map(bytes.fromhex, case["wrappers_hex"]))
    wrong_measure = sha256(
        _ARCHIVE_DOMAINS[0] + (2).to_bytes(8, "big") + (len(receipt_array) - 1).to_bytes(8, "big") + receipt_array,
    ).digest()
    first = bytes.fromhex(case["wrappers_hex"][0])
    assert b"\x08\x82" + first in raw
    for malformed in (
        b"\xb8\x0c" + raw[1:],
        b"\xbf" + raw[1:] + b"\xff",
        raw[:1] + b"\x18\x00" + raw[2:],
        raw.replace(b"\x01\x48" + (1).to_bytes(8, "big"), b"\x01\x47" + (1).to_bytes(7, "big"), 1),
        raw.replace(b"\x08\x82" + first, b"\x08\x98\x02" + first, 1),
        raw.replace(receipts_root, index_root, 1),
        raw.replace(receipts_root, wrong_measure, 1),
        raw.replace(segment_root, feedback_hash, 1),
        raw + b"\x00",
    ):
        assert malformed != raw
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_ROOT_ERROR):
            _CODEC.verify_segment(malformed, checkpoint=_raw_checkpoint(case, malformed))
    mixed_wrapper = raw.replace(first, _test_head(2, len(first)) + first, 1)
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        _CODEC.verify_segment(mixed_wrapper, checkpoint=_raw_checkpoint(case, mixed_wrapper))
    malformed_receipt = raw.replace(first, b"\xa3" + first[1:], 1)
    with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
        _CODEC.verify_segment(malformed_receipt, checkpoint=_raw_checkpoint(case, malformed_receipt))


@pytest.mark.parametrize("family", [0, 1, 2])
def test_archive_exact_members_by_all_index_families(archive_golden: _ArchiveFixture, family: int) -> None:
    """每家索引拒绝 reorder、重复与缺失，保留完整摘要映射。

    Args:
        archive_golden: 四类 status 全部适用的多成员段。
        family: 三家索引定位。
    Returns:
        无。
    Raises:
        AssertionError: 变造索引被索引校验接纳。
    """
    case = _archive_case(archive_golden, "same-segment-all-statuses")
    raw = _archive_raw(case)
    members = [bytes.fromhex(item) for item in case["member_maps_hex"][family]]
    assert len(members) == 4 == len(set(members))
    header = bytes((9 + family,)) + _test_head(4, len(members))
    original = header + b"".join(members)
    assert original in raw
    for substitute in (
        header + b"".join(reversed(members)),
        header + b"".join([members[0], *members[:-1]]),
        bytes((9 + family,)) + _test_head(4, len(members) - 1) + b"".join(members[:-1]),
    ):
        altered = raw.replace(original, substitute, 1)
        assert altered != raw
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_INDEX_ERROR):
            _CODEC.verify_segment(altered, checkpoint=_raw_checkpoint(case, altered))


def test_archive_rejects_duplicate_business_keys_even_with_distinct_wrapper_hashes(
    archive_golden: _ArchiveFixture,
) -> None:
    """重复业务身份即使有不同 ordinal、请求与完整回执摘要也失败。

    Args:
        archive_golden: 原普通、CLEAR、EXTERNAL 与 RUN_CANCEL 段。
    Returns:
        无。
    Raises:
        AssertionError: 任一索引语义唯一性约束缺失。
    """
    fixtures = (
        ("run-create", {6: b"x" * 32}),
        ("clear-begin-history", {8: b"x" * 32, 22: b"x" * 32}),
        ("external-cli-applied", {8: b"x" * 32}),
        ("run-cancel-no-row", {8: b"x" * 32}),
    )
    for name, edits in fixtures:
        first = _archive_receipts(_archive_case(archive_golden, name))[0]
        second = _amend_receipt(first, {
            0: 2, 2: 2, 9: 1, 10: 2, 99: first.body.fields[100], 102: bytes.fromhex(first.receipt_sha256), **edits,
        })
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_INDEX_ERROR):
            _CODEC.build_segment((first, second))


def _capacity_receipt(vector: _CapacityReceipt) -> HostStoreOperationReceiptV1:
    """核对独立容量样本的真实 wrapper 和完整唯一索引。

    Args:
        vector: 独立 OPEN 邻接或 PREPARE 向量。
    Returns:
        可供容量 owner 重新度量的 typed receipt。
    Raises:
        AssertionError: 真实 A0 测量与独立样本漂移。
    """
    raw = bytes.fromhex(vector["wrapper_hex"])
    receipt = _CODEC.decode_receipt(raw)
    members = _CODEC.index_members(receipt)
    assert len(raw) == vector["receipt_bytes"] and len(members.identity) == vector["index_bytes"]
    assert members.identity.hex() == vector["archive_index_hex"]
    assert members.operation is None and members.status is None
    return receipt


def _open_capacity_state(state: _CapacityState) -> HostStoreReceiptArchiveOpenStateV1:
    """从独立合成汇总恢复精确 OPEN 计数和上一真实时间代身份。

    Args:
        state: 含已绑定候选前驱的历史状态。
    Returns:
        typed OPEN 容量投影输入。
    Raises:
        AssertionError: OPEN 末尾与计数不一致。
    """
    assert state["first_receipt_ordinal"] + state["count"] - 1 == state["last_receipt_ordinal"]
    return HostStoreReceiptArchiveOpenStateV1(
        segment_id=state["segment_id"], first_receipt_ordinal=state["first_receipt_ordinal"],
        receipt_count=state["count"], canonical_receipt_byte_count=state["receipt_bytes"], canonical_archive_index_byte_count=state["index_bytes"],
        operation_member_count=state["oi"], status_member_count=state["ti"],
        prior_receipt_sha256=state["head_receipt_sha256"], prior_boot_id=bytes.fromhex(state["head_boot_id"]),
    )


def test_archive_projected_capacity_exact_gibibyte_boundaries_and_nonmonotone_prefix(
    archive_golden: _ArchiveFixture,
) -> None:
    """仅以真实候选度量 cap −1/等于/+1，逐前缀扫描不同 PREPARE。

    Args:
        archive_golden: 对每条真实 A0 生成独立度量的合成状态。
    Returns:
        无。
    Raises:
        AssertionError: 前缀留位、容量或不可收尾的区分错误。
    """
    diagnostics = archive_golden["capacity_diagnostics"]
    receipt = _capacity_receipt(diagnostics["ordinary_candidate"])
    prepare_zero = _capacity_receipt(diagnostics["exact_prepare_at_k0"])
    prepare_one = _capacity_receipt(diagnostics["exact_prepare_at_k1"])
    candidates = (HostStoreReceiptArchiveCandidateV1(receipt),)
    for i, boundary in enumerate(diagnostics["current_states"]):
        state = _open_capacity_state(boundary["frozen_current_candidate_state"])
        result = _CODEC.project_capacity(state, candidates, (prepare_zero, prepare_one))
        assert result.projected_totals == (boundary["k0_total"], boundary["k1_total"])
        assert result.projected_totals[1] == (1 << 30) + i - 1
        assert result.actual_max_fit == boundary["actual_max_fit"]
    middle = _open_capacity_state(diagnostics["current_states"][1]["frozen_current_candidate_state"])
    larger_prepare = _amend_receipt(prepare_zero, {15: b"x" * 2_048})
    result = _CODEC.project_capacity(middle, candidates, (larger_prepare, prepare_one))
    assert result.projected_totals[0] > 1 << 30 == result.projected_totals[1]
    assert result.actual_max_fit == 1
    unfinishable = _CODEC.project_capacity(middle, (), (larger_prepare,))
    assert unfinishable.actual_max_fit is None
    assert unfinishable.projected_totals[0] == result.projected_totals[0]


def test_archive_reserved_prepare_is_exact_and_respects_last_local_slot(archive_golden: _ArchiveFixture) -> None:
    """65535 只为精确的 65536 局部 PREPARE 留位。

    Args:
        archive_golden: 独立 PREPARE 局部 65536 与早期受理候选。
    Returns:
        无。
    Raises:
        AssertionError: 假 PREPARE、错位置或已满前缀被允许。
    """
    diagnostics = archive_golden["capacity_diagnostics"]
    terminal = _capacity_receipt(diagnostics["exact_prepare_at_count_seam"])
    prior, boot = terminal.body.fields[102], terminal.body.fields[99]
    assert isinstance(prior, bytes) and isinstance(boot, bytes)
    state = HostStoreReceiptArchiveOpenStateV1(
        segment_id=1, first_receipt_ordinal=1, receipt_count=65_535, canonical_receipt_byte_count=65_535 * 617,
        canonical_archive_index_byte_count=65_535 * 129, operation_member_count=0, status_member_count=0,
        prior_receipt_sha256=prior.hex(), prior_boot_id=boot,
    )
    projected = _CODEC.project_capacity(state, (), (terminal,))
    row = diagnostics["exact_prepare_at_count_seam"]
    expect = 65_535 * (617 + 129) + 190 + row["index_bytes"] + row["receipt_bytes"]
    assert projected.projected_totals == (expect,) and projected.actual_max_fit == 0
    prior_vector = diagnostics["exact_prepare_at_k0"]
    wrong_ordinal = _capacity_receipt(prior_vector)
    wrong_digest = _amend_receipt(terminal, {102: b"x" * 32})
    wrong_op = _amend_receipt(terminal, {3: "INTERNAL_FINALIZE_RECEIPT_SEGMENT_ROTATION_V1", 13: "ROTATION_FINALIZED"})
    for invalid in ((), (wrong_ordinal,), (wrong_digest,), (wrong_op,), (terminal, terminal)):
        with pytest.raises(HostStoreReceiptArchiveError):
            _CODEC.project_capacity(state, (), invalid)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
        _CODEC.project_capacity(replace(state, receipt_count=65_536), (), (terminal,))


def test_archive_complete_status_retains_exact_original_extended_clock(archive_golden: _ArchiveFixture) -> None:
    """只变造状态索引的 COMPLETE retention，原 wrapper 与时刻保留。

    Args:
        archive_golden: 包含最大扩展 retention 的独立状态向量。
    Returns:
        无。
    Raises:
        AssertionError: retention 不再是来自原回执的逐字证据。
    """
    case = _archive_case(archive_golden, "same-segment-all-statuses")
    raw = _archive_raw(case)
    expected_suffix = b"\x0c\x1b" + _TOKEN_LIMIT.to_bytes(8, "big")
    complete = next(member for member in map(bytes.fromhex, case["member_maps_hex"][2])
                    if member.endswith(expected_suffix))
    assert raw.count(complete) == 1
    tampered = raw.replace(complete, complete[:-1] + bytes((complete[-1] - 1,)), 1)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_INDEX_ERROR):
        _CODEC.verify_segment(tampered, checkpoint=_raw_checkpoint(case, tampered))


def test_archive_fail_1098_fee_is_measured_and_physical_drift_rejected(golden: _Fixture) -> None:
    """原 FAIL 三索引合计 1098，1097/1099 读回一律拒绝。

    Args:
        golden: A0 独立完整 FAIL 与原 BEGIN。
    Returns:
        无。
    Raises:
        AssertionError: 最大现有 fixture 漂移，或错误物理计数被接纳。
    """
    vectors = {vector["id"]: vector for vector in golden["vectors"]}
    target = vectors["clear-failed-recoverable-1098"]
    begin = _decode_golden(vectors["clear-begin-large"])
    fail = _decode_golden(target)
    measured = _CODEC.measure_index_bytes(fail, begin=begin)
    assert measured == target["canonical_archive_index_byte_count"] == 1_098
    row = _typed_row(golden, target)
    assert _CODEC.read_physical_row(row, begin=begin) == fail
    for changed in (1_097, 1_099):
        with pytest.raises(HostStoreOperationReceiptSchemaError, match=_ERROR):
            _CODEC.read_physical_row({**row, "canonical_archive_index_byte_count": changed}, begin=begin)


def test_archive_capacity_next_segment_first_local_position_after_prepare(archive_golden: _ArchiveFixture) -> None:
    """段用完 65536 个位置后，下一段预留使用本地 1 与前序摘要。

    Args:
        archive_golden: 原 PREPARE65000 后段位与真正尾行。
    Returns:
        无。
    Raises:
        AssertionError: 下一段继续旧的本地位置，或忽略精确全局前驱。
    """
    boundary = _capacity_receipt(archive_golden["capacity_diagnostics"]["exact_prepare_at_count_seam"])
    boot = boundary.body.fields[100]
    assert isinstance(boot, bytes)
    state = HostStoreReceiptArchiveOpenStateV1(
        segment_id=2, first_receipt_ordinal=65_537, receipt_count=0, canonical_receipt_byte_count=0,
        canonical_archive_index_byte_count=0, operation_member_count=0, status_member_count=0,
        prior_receipt_sha256=boundary.receipt_sha256, prior_boot_id=boot,
    )
    prepare = _amend_receipt(boundary, {
        0: 65_537, 1: 2, 2: 1, 9: 65_536, 10: 65_537, 99: boot, 102: bytes.fromhex(boundary.receipt_sha256),
    })
    projected = _CODEC.project_capacity(state, (), (prepare,))
    expected = len(_CODEC.encode_receipt(prepare)) + _CODEC.measure_index_bytes(prepare) + 182
    assert projected.projected_totals == (expected,) and projected.actual_max_fit == 0
    previous_local = _amend_receipt(prepare, {2: 65_536})
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.project_capacity(state, (), (previous_local,))


def _capacity_prefix_prepares(
    archive_golden: _ArchiveFixture, state: HostStoreReceiptArchiveOpenStateV1,
    additions: tuple[HostStoreOperationReceiptV1, ...],
) -> tuple[HostStoreOperationReceiptV1, ...]:
    """用独立 INTERNAL 模板生成各假设前缀的精确相邻 PREPARE。

    Args:
        archive_golden: 独立完整 A0 PREPARE 的 fixture。
        state: 明确起始位置、OPEN 计数和前驱锚点。
        additions: 已知顺序的合成普通候选。
    Returns:
        从 k=0 起每条真实类型的候选 PREPARE。
    Raises:
        AssertionError: 模板数据或候选 boot 漂移。
    """
    template = _archive_receipts(_archive_case(archive_golden, "internal-rotate"))[0]
    prior_sha, prior_boot = bytes.fromhex(state.prior_receipt_sha256), state.prior_boot_id
    prepares: list[HostStoreOperationReceiptV1] = []
    for prefix in range(len(additions) + 1):
        if prefix:
            previous = additions[prefix - 1]
            prior_sha = bytes.fromhex(previous.receipt_sha256)
            post_boot = previous.body.fields[100]
            assert type(post_boot) is bytes
            prior_boot = post_boot
        local = state.receipt_count + prefix + 1
        ordinal = state.first_receipt_ordinal + local - 1
        prepares.append(_amend_receipt(template, {
            0: ordinal, 1: state.segment_id, 2: local, 9: ordinal - 1, 10: ordinal, 99: prior_boot, 102: prior_sha,
        }))
    return tuple(prepares)


def test_archive_capacity_binds_begin_to_current_candidates_and_exact_open_prefix(archive_golden: _ArchiveFixture) -> None:
    """续接的 BEGIN 只能来自本次候选前缀或匹配实际 OPEN 历史。

    Args:
        archive_golden: 合成独立同段 BEGIN/FAIL 和逐段度量。
    Returns:
        无。
    Raises:
        AssertionError: 无来源、不同 BEGIN 或 OPEN 快照错误未被区分。
    """
    case = _archive_case(archive_golden, "same-segment-fail")
    begin_source = _archive_case(archive_golden, "clear-begin-history")
    begin, continuation = _archive_receipts(case)
    genesis = HostStoreReceiptArchiveOpenStateV1(
        segment_id=1, first_receipt_ordinal=1, receipt_count=0, canonical_receipt_byte_count=0,
        canonical_archive_index_byte_count=0, operation_member_count=0, status_member_count=0,
        prior_receipt_sha256="0" * 64, prior_boot_id=bytes(16),
    )
    pending_begin = HostStoreReceiptArchiveCandidateV1(begin)
    pending_fail = HostStoreReceiptArchiveCandidateV1(continuation)
    all_prepares = _capacity_prefix_prepares(archive_golden, genesis, (begin, continuation))
    staged = _CODEC.project_capacity(genesis, (pending_begin, pending_fail), all_prepares)
    expected = case["byte_counts"][3] + len(_CODEC.encode_receipt(all_prepares[2])) + _CODEC.measure_index_bytes(all_prepares[2])
    assert staged.actual_max_fit == 2 and staged.projected_totals[-1] == expected

    begin_boot = begin.body.fields[100]
    assert type(begin_boot) is bytes
    open_state = replace(
        genesis, receipt_count=1, canonical_receipt_byte_count=begin_source["byte_counts"][0],
        canonical_archive_index_byte_count=begin_source["byte_counts"][1],
        operation_member_count=1, status_member_count=1,
        prior_receipt_sha256=begin.receipt_sha256, prior_boot_id=begin_boot,
    )
    prepares = _capacity_prefix_prepares(archive_golden, open_state, (continuation,))
    from_open = _CODEC.project_capacity(open_state, (pending_fail,), prepares, open_receipts=(begin,))
    assert from_open.actual_max_fit == 1
    assert from_open.projected_totals == staged.projected_totals[1:]
    hinted = HostStoreReceiptArchiveCandidateV1(continuation, begin)
    assert _CODEC.project_capacity(open_state, (hinted,), prepares, open_receipts=(begin,)) == from_open

    # 同一完整 token tuple 的可独立解码对象仍不能替代实际 OPEN 证据。
    assert _CODEC.index_members(continuation, begin=begin).status is not None
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
        _CODEC.project_capacity(open_state, (hinted,), prepares)
    alternate_begin = _amend_receipt(begin, {101: 1_700_000_000_000_002})
    assert _CODEC.index_members(continuation, begin=alternate_begin).status is not None
    forged_hint = HostStoreReceiptArchiveCandidateV1(continuation, alternate_begin)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
        _CODEC.project_capacity(open_state, (forged_hint,), prepares, open_receipts=(begin,))
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.project_capacity(open_state, (pending_fail,), prepares, open_receipts=(alternate_begin,))
    wrong_counts = replace(open_state, canonical_archive_index_byte_count=open_state.canonical_archive_index_byte_count + 1)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
        _CODEC.project_capacity(wrong_counts, (pending_fail,), prepares, open_receipts=(begin,))


def test_archive_capacity_requires_the_actual_verified_sealed_prefix(archive_golden: _ArchiveFixture) -> None:
    """跨段续接可读已核本链 BEGIN，未核或另一条真链不得代替。

    Args:
        archive_golden: 包含两段精确历史与另一条 genesis。
    Returns:
        无。
    Raises:
        AssertionError: 候选缺档、无 sealed 核验或不同父链接被采信。
    """
    source = _archive_case(archive_golden, "clear-begin-history")
    child = _archive_case(archive_golden, "split-status-segment")
    begin = _archive_receipts(source)[0]
    continuation = _archive_receipts(child)[0]
    chain = (_assert_archive_case(source),)
    boot = begin.body.fields[100]
    assert type(boot) is bytes
    state = HostStoreReceiptArchiveOpenStateV1(
        segment_id=2, first_receipt_ordinal=2, receipt_count=0, canonical_receipt_byte_count=0,
        canonical_archive_index_byte_count=0, operation_member_count=0, status_member_count=0,
        prior_receipt_sha256=begin.receipt_sha256, prior_boot_id=boot,
    )
    prepares = _capacity_prefix_prepares(archive_golden, state, (continuation,))
    candidate = (HostStoreReceiptArchiveCandidateV1(continuation),)
    historical = _CODEC.project_capacity(state, candidate, prepares, prior=chain, open_receipts=())
    actual_total = child["byte_counts"][3] + len(_CODEC.encode_receipt(prepares[1])) + _CODEC.measure_index_bytes(prepares[1])
    assert historical.actual_max_fit == 1 and historical.projected_totals[-1] == actual_total
    same_assertion = (HostStoreReceiptArchiveCandidateV1(continuation, begin),)
    assert _CODEC.project_capacity(state, same_assertion, prepares, prior=chain, open_receipts=()) == historical

    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
        _CODEC.project_capacity(state, same_assertion, prepares)
    unverified = _CODEC.build_segment((begin,))
    different = _assert_archive_case(_archive_case(archive_golden, "run-create"))
    for wrong_prior in ((unverified,), (different,), (*chain, *chain)):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.project_capacity(state, candidate, prepares, prior=wrong_prior, open_receipts=())


_BOOT_A, _BOOT_B, _BOOT_C, _BOOT_ZERO = b"a" * 16, b"b" * 16, b"c" * 16, bytes(16)
_BOOT_ERROR = "^HOST_STORE_BOOT_IDENTITY_INVALID$"
_CLOCK_ERROR = "^HOST_STORE_CLOCK_BACKWARD$"
_ZERO_HEAD = bytes(32).hex()


def _lineage_receipt(
    template: HostStoreOperationReceiptV1, previous: HostStoreOperationReceiptV1 | None, *,
    ordinal: int, segment: int, local: int, boot: bytes, utc_us: int,
) -> HostStoreOperationReceiptV1:
    """重建具有独立相邻锚点和真实 A0 hash 的合成 receipt。

    Args:
        template: 对应操作的独立 A0 原向量。
        previous: 精确前驱或 genesis。
        ordinal: 全局序号及 post epoch。
        segment: 当前真实段号。
        local: 本段局部位置。
        boot: 合成 post boot。
        utc_us: 合成原 key101 UTC。
    Returns:
        合法单条 wrapper，历史顺序需另证。
    Raises:
        HostStoreOperationReceiptSchemaError: 合成编辑不满足 A0。
    """
    prior_boot = previous.body.fields[100] if previous is not None else _BOOT_ZERO
    prior_hash = bytes.fromhex(previous.receipt_sha256) if previous is not None else bytes(32)
    return _amend_receipt(template, {
        0: ordinal, 1: segment, 2: local, 8: sha256(ordinal.to_bytes(8, "big")).digest(),
        9: ordinal - 1, 10: ordinal, 99: prior_boot, 100: boot, 101: utc_us, 102: prior_hash,
    })


def _seal_history(
    receipts: tuple[HostStoreOperationReceiptV1, ...], prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> HostStoreReceiptArchiveSegmentV1:
    """用真实 canonical archive、物理列形状及重读生成 SEALED 证据。

    Args:
        receipts: 合成但实际相邻的本段回执。
        prior: 已核以前各段。
    Returns:
        由 verify_segment 产生的真实证据。
    Raises:
        HostStoreReceiptArchiveError: 物理投影与字节失配。
    """
    segment = _CODEC.build_segment(receipts, prior=prior)
    return _CODEC.verify_segment(segment.canonical_bytes, checkpoint=_history_checkpoint(segment), prior=prior)


def _history_checkpoint(segment: HostStoreReceiptArchiveSegmentV1) -> HostStoreReceiptArchiveCheckpointV1:
    """按 SQLite 冻结列名投影合成 SEALED 的实际归档事实。

    Args:
        segment: 已从实际包装计算出原归档字节的段。
    Returns:
        真实列形状的合成检查点。
    Raises:
        无。
    """
    counts = segment.byte_counts
    return HostStoreReceiptArchiveCheckpointV1(
        segment_id=segment.segment_id, first_receipt_ordinal=segment.first_receipt_ordinal,
        last_receipt_ordinal=segment.last_receipt_ordinal, receipt_count=segment.receipt_count,
        canonical_receipt_byte_count=counts.receipt_member_bytes, canonical_archive_index_byte_count=counts.index_member_bytes,
        canonical_archive_envelope_byte_count=counts.envelope_bytes, receipt_array_root_sha256=segment.array_roots[0],
        prior_segment_sha256=segment.prior_segment_sha256, archived_head_receipt_sha256=segment.archived_head_receipt_sha256,
        archive_content_sha256=segment.archive_content_sha256, archive_byte_count=counts.archive_bytes,
        archive_state="SEALED", sealed_at_utc_us=1, segment_sha256=segment.segment_sha256,
    )


def _lineage_state(
    segment: int, first: int, previous: HostStoreOperationReceiptV1 | None,
    receipts: tuple[HostStoreOperationReceiptV1, ...],
) -> HostStoreReceiptArchiveOpenStateV1:
    """从真实合成普通回执推导严格 OPEN 的原计数。

    Args:
        segment: 当前段号。
        first: 本段第一全局序号。
        previous: 已封前段最后一条或 genesis。
        receipts: 原有序当前段普通回执。
    Returns:
        当前全部计数与头。
    Raises:
        AssertionError: 用例错误地传入清理回执或错误 boot。
    """
    head = receipts[-1] if receipts else previous
    members = tuple(_CODEC.index_members(receipt) for receipt in receipts)
    assert all(item.status is None for item in members)
    boot = head.body.fields[100] if head is not None else _BOOT_ZERO
    assert isinstance(boot, bytes)
    return HostStoreReceiptArchiveOpenStateV1(
        segment_id=segment, first_receipt_ordinal=first, receipt_count=len(receipts),
        canonical_receipt_byte_count=sum(len(_CODEC.encode_receipt(receipt)) for receipt in receipts),
        canonical_archive_index_byte_count=sum(_CODEC.measure_index_bytes(receipt) for receipt in receipts),
        operation_member_count=sum(item.operation is not None for item in members), status_member_count=0,
        prior_receipt_sha256=head.receipt_sha256 if head is not None else _ZERO_HEAD, prior_boot_id=boot,
    )


@pytest.mark.parametrize(("layout", "boots", "utc", "expected"), (
    ((2,), (_BOOT_A, _BOOT_A), (10, 10), None),
    ((1, 1, 1), (_BOOT_A, _BOOT_B, _BOOT_C), (10, 10, 11), None),
    ((3,), (_BOOT_A, _BOOT_B, _BOOT_A), (10, 11, 12), _BOOT_ERROR),
    ((4,), (_BOOT_A, _BOOT_B, _BOOT_A, _BOOT_C), (10, 11, 12, 9), _CLOCK_ERROR),
    ((4, 0), (_BOOT_A, _BOOT_B, _BOOT_A, _BOOT_C), (10, 11, 12, 9), _CLOCK_ERROR),
    ((3, 0), (_BOOT_A, _BOOT_B, _BOOT_A), (10, 11, 12), _BOOT_ERROR),
    ((2, 1, 0), (_BOOT_A, _BOOT_B, _BOOT_A), (10, 11, 12), _BOOT_ERROR),
    ((2, 1), (_BOOT_A, _BOOT_B, _BOOT_A), (10, 11, 12), _BOOT_ERROR),
    ((2, 1), (_BOOT_C, _BOOT_B, _BOOT_A), (10, 11, 12), None),
    ((2, 0), (_BOOT_A, _BOOT_A), (10, 9), _CLOCK_ERROR),
    ((1, 1, 0), (_BOOT_A, _BOOT_B), (10, 9), _CLOCK_ERROR),
    ((1, 1), (_BOOT_A, _BOOT_B), (10, 9), _CLOCK_ERROR),
    ((2,), (_BOOT_A, _BOOT_A), (10, 9), _CLOCK_ERROR),
    ((1,), (_BOOT_ZERO,), (10,), _BOOT_ERROR),
    ((1, 0), (_BOOT_ZERO,), (10,), _BOOT_ERROR),
))
def test_writer_boot_lineage_exact_order_for_sealed_and_open(
    golden: _Fixture, layout: tuple[int, ...], boots: tuple[bytes, ...], utc: tuple[int, ...], expected: str | None,
) -> None:
    """让真实链先通过原结构，再核段内和段间 UTC 与退休 boot。

    Args:
        golden: 独立原 RUN_CREATE wrapper。
        layout: SEALED 各段长度及最终 OPEN 长度。
        boots: 真实合成回执保存的 post boot。
        utc: 真实合成回执保存的 UTC。
        expected: 进入严格历史后的固定错误。
    Returns:
        无。
    Raises:
        AssertionError: 历史判定或实际投影有误。
    """
    template = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "run-create"))
    chronology = iter(zip(boots, utc, strict=True))
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = ()
    ordinal = 1
    previous: HostStoreOperationReceiptV1 | None = None
    before_segment: HostStoreOperationReceiptV1 | None = None
    current: list[HostStoreOperationReceiptV1] = []
    first = 1
    for segment, count in enumerate(layout, 1):
        before_segment = previous
        current = []
        first = ordinal
        for local in range(1, count + 1):
            boot, value = next(chronology)
            previous = _lineage_receipt(
                template, previous, ordinal=ordinal, segment=segment, local=local, boot=boot, utc_us=value,
            )
            current.append(previous)
            ordinal += 1
        if segment < len(layout):
            prior += (_seal_history(tuple(current), prior),)
    assert next(chronology, None) is None and previous is not None
    state = _lineage_state(len(layout), first, before_segment, tuple(current))
    if expected is not None:
        with pytest.raises(HostStoreReceiptArchiveError, match=expected):
            _CODEC.verify_writer_boot_lineage(state, prior=prior, open_receipts=iter(current), writer_last_committed_utc_us=utc[-1])
        return
    actual = _CODEC.verify_writer_boot_lineage(state, prior=prior, open_receipts=iter(current), writer_last_committed_utc_us=utc[-1])
    assert actual == HostStoreReceiptArchiveWriterBootLineageV1(
        len(boots), bytes.fromhex(previous.receipt_sha256), boots[-1], utc[-1], frozenset(boots),
    )


def test_writer_lineage_preserves_the_older_structural_clock_reset_golden(archive_golden: _ArchiveFixture) -> None:
    """保留原独立字节及结构接受，在严格历史入口拒绝原 UTC 回退。

    Args:
        archive_golden: 现有未经修改的独立段。
    Returns:
        无。
    Raises:
        AssertionError: 结构旧合同或历史新合同漂移。
    """
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = ()
    for name in ("clear-begin-history", "split-status-segment", "split-repair-segment-clock-reset"):
        prior += (_assert_archive_case(_archive_case(archive_golden, name), prior=prior),)
    last = _archive_receipts(_archive_case(archive_golden, "split-repair-segment-clock-reset"))[0]
    state = _lineage_state(4, 4, last, ())
    with pytest.raises(HostStoreReceiptArchiveError, match=_CLOCK_ERROR):
        _CODEC.verify_writer_boot_lineage(state, prior=prior, open_receipts=(), writer_last_committed_utc_us=1)


class _OneShotBootReceipts:
    """检测当前回执严格路径是否在容量计算中再次读取同一源。"""

    def __init__(self, source: tuple[HostStoreOperationReceiptV1, ...]) -> None:
        """记录一次性的实际源。

        Args:
            source: 原顺序回执。
        Returns:
            无。
        Raises:
            无。
        """
        self.source = source
        self.iterations = 0
        self.rows = 0

    def __iter__(self) -> Iterator[HostStoreOperationReceiptV1]:
        """只在唯一一次迭代中交出回执。

        Args:
            无。
        Returns:
            逐条流。
        Raises:
            AssertionError: 重复遍历。
        """
        self.iterations += 1
        assert self.iterations == 1
        for receipt in self.source:
            self.rows += 1
            yield receipt


def test_writer_boot_and_capacity_share_only_one_open_scan(golden: _Fixture, archive_golden: _ArchiveFixture) -> None:
    """用一个真实 OPEN prefix 算两项，并阻止候选改变持久历史。

    Args:
        golden: 独立普通模板。
        archive_golden: 独立 PREPARE 模板。
    Returns:
        无。
    Raises:
        AssertionError: 容量变更、拟写 boot 混入历史或游标二次扫描。
    """
    template = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "run-create"))
    first = _lineage_receipt(template, None, ordinal=1, segment=1, local=1, boot=_BOOT_A, utc_us=10)
    prior = (_seal_history((first,), ()),)
    second = _lineage_receipt(template, first, ordinal=2, segment=2, local=1, boot=_BOOT_B, utc_us=12)
    third = _lineage_receipt(template, second, ordinal=3, segment=2, local=2, boot=_BOOT_C, utc_us=13)
    state = _lineage_state(2, 2, first, (second,))
    candidates = (HostStoreReceiptArchiveCandidateV1(third),)
    prepares = _capacity_prefix_prepares(archive_golden, state, (third,))
    one_shot = _OneShotBootReceipts((second,))
    combined = _CODEC.project_verified_writer_open_capacity(
        state, candidates, prepares, prior=prior, open_receipts=one_shot, writer_last_committed_utc_us=12,
    )
    individual = _CODEC.project_verified_open_capacity(state, candidates, prepares, prior=prior, open_receipts=(second,))
    assert (one_shot.iterations, one_shot.rows) == (1, 1)
    assert combined.capacity == individual
    assert combined.lineage == HostStoreReceiptArchiveWriterBootLineageV1(
        2, bytes.fromhex(second.receipt_sha256), _BOOT_B, 12, frozenset((_BOOT_A, _BOOT_B)),
    )
    for boot, utc, error in ((_BOOT_A, 9, _CLOCK_ERROR), (_BOOT_ZERO, 12, _BOOT_ERROR)):
        bad = _lineage_receipt(template, first, ordinal=2, segment=2, local=1, boot=boot, utc_us=utc)
        bad_state = _lineage_state(2, 2, first, (bad,))
        with pytest.raises(HostStoreReceiptArchiveError, match=error):
            _CODEC.project_verified_writer_open_capacity(
                bad_state, (), _capacity_prefix_prepares(archive_golden, bad_state, ()), prior=prior,
                open_receipts=iter((bad,)), writer_last_committed_utc_us=utc,
            )


def _native_receipt_values(
    receipt: HostStoreOperationReceiptV1, columns: tuple[_Column, ...], wrapper_bytes: int, index_bytes: int,
) -> tuple[HostStoreReceiptScalarV1, ...]:
    """给原 SQLite Table 提供实际 A0 typed row 和派生列。

    Args:
        receipt: 已封的合成原回执。
        columns: 独立冻结 wire 列序。
        wrapper_bytes: 实测 wrapper 长度。
        index_bytes: 实测索引总长。
    Returns:
        独立 body 列之后接派生列的 SQLite 绑定元组。
    Raises:
        ValueError: 独立列与 receipt 宽度不同。
    """
    values = tuple(
        value.hex() if column["kind"] == "digest" and isinstance(value, bytes) else value
        for column, value in zip(columns, receipt.body.fields, strict=True)
    )
    return (*values, wrapper_bytes, index_bytes, receipt.receipt_sha256)


def _native_history_cursor(connection: sqlite3.Connection) -> Iterator[HostStoreOperationReceiptV1]:
    """在既有只读 snapshot 中用原表和原 codec 流式读回。

    Args:
        connection: 已开启只读事务的独立连接。
    Returns:
        原序号排序的真实逐行回执迭代器。
    Raises:
        sqlite3.Error 或 HostStoreOperationReceiptSchemaError: 物理异常。
    """
    for values in connection.execute("SELECT * FROM host_store_operation_receipts ORDER BY receipt_ordinal"):
        yield _CODEC.read_physical_row(dict(zip(HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, values, strict=True)))


def _populate_rotating_history(
    connection: sqlite3.Connection, golden: _Fixture,
) -> tuple[bytes, HostStoreReceiptArchiveWriterBootLineageV1]:
    """用原 V3 DDL 物理写满合成的 ROTATING 历史，末条为原 PREPARE。

    Args:
        connection: 独占合成 SQLite 临时库的连接。
        golden: 原 ADMIN、普通与 INTERNAL 独立回执。
    Returns:
        第一段的实际归档和最终 native 核验应得到的完整历史。
    Raises:
        sqlite3.Error 或 HostStoreOperationReceiptSchemaError: 测试事实不满足原库。
    """
    templates = {
        vector["id"]: _decode_golden(vector) for vector in golden["vectors"]
        if vector["id"] in {"admin-initialize", "run-create", "internal-rotate"}
    }
    connection.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(connection)
    columns = tuple(golden["body_fields"])
    insert_columns = (*tuple(col["physical_column"] for col in columns), *_DERIVED_COLUMNS)
    statement = (
        "INSERT INTO host_store_operation_receipts (" + ",".join(insert_columns) + ") VALUES ("
        + ",".join("?" for _ in insert_columns) + ")"
    )
    defining = _lineage_receipt(
        templates["admin-initialize"], None, ordinal=1, segment=1, local=1, boot=_BOOT_A, utc_us=1,
    )
    first_prepare = _lineage_receipt(
        templates["internal-rotate"], defining, ordinal=2, segment=1, local=2, boot=_BOOT_A, utc_us=2,
    )
    sealed = _CODEC.build_segment((defining, first_prepare))
    connection.execute(
        "INSERT INTO host_store_receipt_segments VALUES (" + ",".join(("?",) * 15) + ")",
        astuple(_history_checkpoint(sealed)),
    )

    previous = first_prepare
    wrapper_bytes, index_bytes = 0, 0
    count = 65_536
    for local in range(1, count + 1):
        ordinal = local + 2
        template = templates["internal-rotate"] if local == count else templates["run-create"]
        boot = _BOOT_A if local <= count // 2 else _BOOT_B
        previous = _lineage_receipt(template, previous, ordinal=ordinal, segment=2, local=local, boot=boot, utc_us=ordinal)
        wrapper_size, index_size = len(_CODEC.encode_receipt(previous)), _CODEC.measure_index_bytes(previous)
        wrapper_bytes += wrapper_size
        index_bytes += index_size
        connection.execute(statement, _native_receipt_values(previous, columns, wrapper_size, index_size))
    last = count + 2
    connection.execute(
        """UPDATE host_store_writer_state
           SET writer_epoch=?, boot_id=?, last_committed_utc_us=?, last_clock_monotonic_us=?,
               activation_manifest_sha256=?, defining_receipt_segment_id=1, defining_receipt_ordinal=1,
               defining_receipt_sha256=?, active_segment_id=2, active_segment_first_receipt_ordinal=3,
               active_segment_receipt_count=?, active_segment_canonical_byte_count=?, active_segment_archive_index_byte_count=?,
               receipt_chain_head_sha256=?, receipt_archive_root_sha256=?, receipt_rotation_state='ROTATING'
           WHERE singleton_id=1""",
        (last, _BOOT_B, last, last, "1" * 64, defining.receipt_sha256, count, wrapper_bytes, index_bytes,
         previous.receipt_sha256, sealed.segment_sha256),
    )
    connection.commit()
    return sealed.canonical_bytes, HostStoreReceiptArchiveWriterBootLineageV1(
        last, bytes.fromhex(previous.receipt_sha256), _BOOT_B, last, frozenset((_BOOT_A, _BOOT_B)),
    )


def test_writer_boot_lineage_reads_full_rotating_sqlite_snapshot(golden: _Fixture, tmp_path: Path) -> None:
    """只读实际 65,536 条满段，原容量入口仍拒新增 PREPARE。

    Args:
        golden: 精确回执原模板。
        tmp_path: 完全隔离的本地合成数据库路径。
    Returns:
        无。
    Raises:
        AssertionError: 满段、单快照、只读或未来容量边界不成立。
    """
    path = tmp_path / "writer-lineage.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA synchronous=FULL")
        writer.execute("PRAGMA foreign_keys=ON")
        assert writer.execute("PRAGMA synchronous").fetchone() == (2,)
        assert writer.execute("PRAGMA foreign_keys").fetchone() == (1,)
        archive_bytes, expected = _populate_rotating_history(writer, golden)
    with path.open("rb") as native_file:
        before = file_digest(native_file, "sha256").digest()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)) as reader:
        reader.execute("PRAGMA query_only=ON")
        reader.execute("PRAGMA foreign_keys=ON")
        reader.execute("BEGIN")
        raw_checkpoint = reader.execute("SELECT * FROM host_store_receipt_segments").fetchone()
        assert raw_checkpoint is not None
        names = tuple(column.name for column in fields(HostStoreReceiptArchiveCheckpointV1))
        checkpoint = HostStoreReceiptArchiveCheckpointV1(**dict(zip(names, raw_checkpoint, strict=True)))
        prior = (_CODEC.verify_segment(archive_bytes, checkpoint=checkpoint),)
        snapshot = reader.execute(
            """SELECT writer_epoch, last_committed_utc_us, boot_id, receipt_chain_head_sha256, active_segment_id,
                      active_segment_first_receipt_ordinal, active_segment_receipt_count,
                      active_segment_canonical_byte_count, active_segment_archive_index_byte_count, receipt_rotation_state,
                      receipt_archive_root_sha256
               FROM host_store_writer_state WHERE singleton_id=1"""
        ).fetchone()
        assert snapshot is not None and snapshot[0] == 65_538 and snapshot[9] == "ROTATING"
        assert snapshot[10] == prior[0].segment_sha256
        assert reader.execute("SELECT count(*) FROM host_store_operation_receipts").fetchone() == (65_536,)
        assert reader.execute(
            "SELECT receipt_ordinal, operation_id FROM host_store_operation_receipts ORDER BY receipt_ordinal DESC LIMIT 1"
        ).fetchone() == (65_538, "INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1")
        state = HostStoreReceiptArchiveOpenStateV1(
            segment_id=snapshot[4], first_receipt_ordinal=snapshot[5], receipt_count=snapshot[6],
            canonical_receipt_byte_count=snapshot[7], canonical_archive_index_byte_count=snapshot[8],
            operation_member_count=0, status_member_count=0, prior_receipt_sha256=snapshot[3], prior_boot_id=snapshot[2],
        )
        assert _CODEC.verify_writer_boot_lineage(
            state, prior=prior, open_receipts=_native_history_cursor(reader), writer_last_committed_utc_us=snapshot[1],
        ) == expected
        stream = _OneShotBootReceipts(())
        prepare = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "internal-rotate"))
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
            _CODEC.project_verified_open_capacity(state, (), (prepare,), prior=prior, open_receipts=stream)
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
            _CODEC.project_verified_writer_open_capacity(
                state, (), (prepare,), prior=prior, open_receipts=stream, writer_last_committed_utc_us=snapshot[1],
            )
        assert stream.iterations == 0
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CAPACITY_ERROR):
            _CODEC.verify_writer_boot_lineage(
                replace(state, receipt_count=65_537), prior=(), open_receipts=(),
                writer_last_committed_utc_us=snapshot[1],
            )
        reader.rollback()
    with path.open("rb") as native_file:
        assert file_digest(native_file, "sha256").digest() == before


def test_writer_boot_lineage_rejects_incomplete_or_mismatched_evidence(golden: _Fixture) -> None:
    """真实历史、末头和所有完全同快照物理断言必须匹配。

    Args:
        golden: 独立原普通回执。
    Returns:
        无。
    Raises:
        AssertionError: 缺失证据、错误序号或不正确的头被接受。
    """
    genesis = _lineage_state(1, 1, None, ())
    stream = _OneShotBootReceipts(())
    assert _CODEC.verify_writer_boot_lineage(
        genesis, prior=(), open_receipts=stream, writer_last_committed_utc_us=0,
    ) == HostStoreReceiptArchiveWriterBootLineageV1(0, bytes(32), bytes(16), 0, frozenset())
    assert (stream.iterations, stream.rows) == (1, 0)
    for invalid_utc in (True, -1, 1, _UTC_LIMIT + 1):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.verify_writer_boot_lineage(genesis, prior=(), open_receipts=(), writer_last_committed_utc_us=invalid_utc)

    template = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "run-create"))
    first = _lineage_receipt(template, None, ordinal=1, segment=1, local=1, boot=_BOOT_A, utc_us=10)
    second = _lineage_receipt(template, first, ordinal=2, segment=1, local=2, boot=_BOOT_B, utc_us=12)
    state = _lineage_state(1, 1, None, (first, second))
    for past, current, error in (
        (genesis, (first,), _ARCHIVE_CAPACITY_ERROR),
        (state, (), _ARCHIVE_CAPACITY_ERROR),
        (state, (first,), _ARCHIVE_CAPACITY_ERROR),
        (state, (first, second, second), _ARCHIVE_CAPACITY_ERROR),
        (state, (second, first), _ARCHIVE_CHAIN_ERROR),
        (replace(state, first_receipt_ordinal=2), (first, second), _ARCHIVE_CHAIN_ERROR),
        (replace(state, prior_receipt_sha256=_ZERO_HEAD), (first, second), _ARCHIVE_CHAIN_ERROR),
        (replace(state, prior_boot_id=_BOOT_C), (first, second), _ARCHIVE_CHAIN_ERROR),
        (replace(state, canonical_receipt_byte_count=state.canonical_receipt_byte_count + 1), (first, second), _ARCHIVE_CAPACITY_ERROR),
    ):
        with pytest.raises(HostStoreReceiptArchiveError, match=error):
            _CODEC.verify_writer_boot_lineage(past, prior=(), open_receipts=iter(current), writer_last_committed_utc_us=12)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.verify_writer_boot_lineage(state, prior=(), open_receipts=(first, second), writer_last_committed_utc_us=11)

    verified = _seal_history((first, second), ())
    unverified = _CODEC.build_segment((first, second))
    third = _lineage_receipt(template, second, ordinal=3, segment=2, local=1, boot=_BOOT_C, utc_us=13)
    state = _lineage_state(2, 3, second, (third,))
    for invalid_prior in ((), (unverified,), (verified, verified)):
        with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
            _CODEC.verify_writer_boot_lineage(
                state, prior=invalid_prior, open_receipts=(third,), writer_last_committed_utc_us=13,
            )


def test_writer_boot_lineage_last_signed_ordinal_is_history_only(golden: _Fixture) -> None:
    """实测相邻 int64 终点，无实证巨大前缀时公开入口仍应拒绝。

    Args:
        golden: 独立普通模板，重封后满足原 A0。
    Returns:
        无。
    Raises:
        AssertionError: 已存终位与还可增长的容量混淆。
    """
    terminal = 9_223_372_036_854_775_807
    template = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "run-create"))
    previous = _lineage_receipt(
        template, None, ordinal=terminal - 1, segment=9, local=1, boot=_BOOT_A, utc_us=99,
    )
    last = _lineage_receipt(
        template, previous, ordinal=terminal, segment=10, local=1, boot=_BOOT_A, utc_us=100,
    )
    state = _lineage_state(10, terminal, previous, (last,))
    earlier = receipt_archive._ChainHead(terminal - 1, bytes.fromhex(previous.receipt_sha256), _BOOT_A)
    end = receipt_archive._open_archive_head(state, verified_open=True, require_prepare_slot=False)
    assert end == receipt_archive._advance_head(earlier, last, 10, 1)
    assert end.ordinal == terminal
    beyond_terminal = replace(
        state, receipt_count=2, canonical_receipt_byte_count=2_000, canonical_archive_index_byte_count=500,
    )
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        receipt_archive._open_archive_head(beyond_terminal, verified_open=True, require_prepare_slot=False)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.verify_writer_boot_lineage(state, prior=(), open_receipts=(last,), writer_last_committed_utc_us=100)
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_CHAIN_ERROR):
        _CODEC.project_verified_writer_open_capacity(
            state, (), (), prior=(), open_receipts=(last,), writer_last_committed_utc_us=100,
        )


class _WideReceiptStream(Iterator[HostStoreOperationReceiptV1]):
    """合成宽回执的真实单遍 source，探测上一条 wrapper 的保留。"""

    def __init__(self, encoded: bytes) -> None:
        """只缓存原字节，每次下探独立复核对象存活。

        Args:
            encoded: 宽回执原字节。
        Returns:
            无。
        Raises:
            无。
        """
        self.encoded = encoded
        self.previous: HostStoreOperationReceiptV1 | None = None
        self.pulls = 0

    def __iter__(self) -> "_WideReceiptStream":
        """复用真实源游标。

        Args:
            无。
        Returns:
            此迭代器。
        Raises:
            无。
        """
        return self

    def __next__(self) -> HostStoreOperationReceiptV1:
        """交出宽回执或检查上次回执是否释放。

        Args:
            无。
        Returns:
            唯一一条解码后的宽回执。
        Raises:
            AssertionError: 上次引用仍被保留。
            StopIteration: 确认回执释放后结束迭代。
        """
        if self.pulls:
            # 仅此 probe 的成员和 getrefcount 自身允许持有上一条回执。
            refs = sys.getrefcount(self.previous)
            assert refs == 2
            self.previous = None
            self.pulls += 1
            raise StopIteration
        self.previous = _CODEC.decode_receipt(self.encoded)
        self.pulls += 1
        return self.previous


def test_writer_boot_and_capacity_release_wide_receipt_before_pulling_next(
    golden: _Fixture, archive_golden: _ArchiveFixture,
) -> None:
    """用已支持的宽 APPLIED wrapper 对拍并验证迭代期间的生命周期。

    Args:
        golden: 独立 RUN_CANCEL 已应用分支。
        archive_golden: 独立 PREPARE 模板。
    Returns:
        无。
    Raises:
        AssertionError: 联合校验保留了上一条宽回执或改变原容量结果。
    """
    template = _decode_golden(next(vector for vector in golden["vectors"] if vector["id"] == "run-cancel-applied"))
    result = b"\xa5\x00\x02" + bytes(65_534)
    wide = _amend_receipt(template, {15: result, 14: sha256(result).digest(), 100: _BOOT_A, 101: 10})
    state = _lineage_state(1, 1, None, (wide,))
    prepares = _capacity_prefix_prepares(archive_golden, state, ())
    stream = _WideReceiptStream(_CODEC.encode_receipt(wide))
    joint = _CODEC.project_verified_writer_open_capacity(
        state, (), prepares, prior=(), open_receipts=stream, writer_last_committed_utc_us=10,
    )
    assert stream.pulls == 2
    assert joint.lineage == HostStoreReceiptArchiveWriterBootLineageV1(
        1, bytes.fromhex(wide.receipt_sha256), _BOOT_A, 10, frozenset((_BOOT_A,)),
    )
    assert joint.capacity == _CODEC.project_verified_open_capacity(state, (), prepares, prior=(), open_receipts=(wide,))


def test_writer_boot_lineage_requires_exact_real_begin_for_live_continuation(archive_golden: _ArchiveFixture) -> None:
    """验证实际 SEALED BEGIN 绑定，普通 UTC 和头不能替代清理来源。

    Args:
        archive_golden: 实际 BEGIN、状态续接与其独立计数。
    Returns:
        无。
    Raises:
        AssertionError: 续接缺原链仍成功，或合法前驱不能重读。
    """
    begin_case = _archive_case(archive_golden, "clear-begin-history")
    continuation_case = _archive_case(archive_golden, "split-status-segment")
    begin = _archive_receipts(begin_case)[0]
    continuation = _archive_receipts(continuation_case)[0]
    prior = (_assert_archive_case(begin_case),)
    boot = continuation.body.fields[100]
    utc_us = continuation.body.fields[101]
    assert type(boot) is bytes and type(utc_us) is int
    state = HostStoreReceiptArchiveOpenStateV1(
        segment_id=2, first_receipt_ordinal=2, receipt_count=1,
        canonical_receipt_byte_count=len(_CODEC.encode_receipt(continuation)),
        canonical_archive_index_byte_count=_CODEC.measure_index_bytes(continuation, begin=begin),
        operation_member_count=1, status_member_count=1,
        prior_receipt_sha256=continuation.receipt_sha256, prior_boot_id=boot,
    )
    assert _CODEC.verify_writer_boot_lineage(
        state, prior=prior, open_receipts=(continuation,), writer_last_committed_utc_us=utc_us,
    ) == HostStoreReceiptArchiveWriterBootLineageV1(
        2, bytes.fromhex(continuation.receipt_sha256), boot, utc_us, frozenset((boot,)),
    )
    orphan = _lineage_receipt(continuation, None, ordinal=1, segment=1, local=1, boot=boot, utc_us=utc_us)
    orphan_state = replace(
        state, segment_id=1, first_receipt_ordinal=1,
        canonical_receipt_byte_count=len(_CODEC.encode_receipt(orphan)), prior_receipt_sha256=orphan.receipt_sha256,
    )
    with pytest.raises(HostStoreReceiptArchiveError, match=_ARCHIVE_LINEAGE_ERROR):
        _CODEC.verify_writer_boot_lineage(
            orphan_state, prior=(), open_receipts=(orphan,), writer_last_committed_utc_us=utc_us,
        )


def test_forward_physical_projection_keeps_extended_original_blob(
    golden: _Fixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """在实际扩容上限证明投影保留原字节对象，并避免重建大 wrapper。

    Args:
        golden: 已独立冻结的原 RUN_CANCEL APPLIED 小结果。
        monkeypatch: 阻止本次投影误调用完整 wrapper 序列化。
    Returns:
        无。
    Raises:
        AssertionError: 规范宽度、派生值、摘要 TEXT 或 payload 与原值不一致。
    """
    vector = next(item for item in golden["vectors"] if item["id"] == "run-cancel-applied")
    template = _decode_golden(vector)
    original_result = template.body.fields[15]
    assert type(original_result) is bytes
    maximum_result = 33_688_579
    extended = b"\xa5\x00\x02" + bytes(maximum_result - 3)
    receipt = _amend_receipt(template, {14: sha256(extended).digest(), 15: extended})

    def forbid_wrapper(_receipt: HostStoreOperationReceiptV1) -> bytes:
        """在扩容物理投影时阻止完整规范 wrapper 的分配。"""
        raise AssertionError("physical row must measure without encoding a wrapper")

    monkeypatch.setattr(_CODEC, "encode_receipt", forbid_wrapper)
    physical = _CODEC.project_physical_row(receipt)
    # 该最大值正好使用 major-2 + u32 头，原小值仍使用独立旧 oracle。
    expanded_width = 1 + len(maximum_result.to_bytes(4, "big")) + maximum_result
    original_width = len(_test_head(2, len(original_result))) + len(original_result)
    delta = expanded_width - original_width
    row = dict(zip(HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1, physical, strict=True))
    assert len(physical) == 106
    assert row["canonical_request_bytes"] is receipt.body.fields[7]
    assert row["canonical_result_bytes"] is extended
    assert row["result_sha256"] == sha256(extended).hexdigest()
    assert row["canonical_receipt_byte_count"] == vector["canonical_receipt_byte_count"] + delta
    assert row["canonical_archive_index_byte_count"] == vector["canonical_archive_index_byte_count"]
    assert row["receipt_sha256"] == receipt.receipt_sha256
    assert _CODEC.read_physical_row(row) == receipt
