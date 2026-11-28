"""合成 O20 F 整包回归。"""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from dayu.contracts.agent_execution import (
    ProviderObservationAuthorityV1,
    encode_receipt_entry_v1,
    encode_run_provider_receipt_v1,
    hash_run_provider_receipt_v1,
    parse_receipt_entry_v1,
)
from dayu.host.host_store_v3_operation_contracts import (
    decode_host_store_first_send_intent_request_v1,
    decode_host_store_runtime_slot_reserve_request_v1,
    first_send_request_wire_v1,
    runtime_slot_request_wire_v1,
    runtime_slot_result_wire_v1,
)
from dayu.packaging.host_store_v3.receipt_archive import (
    HostStoreOperationReceiptBodyV1,
    HostStoreOperationReceiptV1,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptScalarV1,
)
from dayu.services.internal.o20_canonical_f_decoder import (
    CanonicalFCandidateDecodeError,
    CanonicalFErrorCode,
    decode_canonical_f_candidate_v1,
)

pytestmark = pytest.mark.unit

_GOLDEN = Path(__file__).parents[1] / "fixtures/o20/canonical-f-v1.bin"
_NO_IO_START = 844
_A0_HEADER_SIZE = 176
_FINAL_DEFINER_SEGMENT_OFFSET = 29 + 112 + 181 + 1 + 2 * 81
_FINAL_DEFINER_HASH_OFFSET = _FINAL_DEFINER_SEGMENT_OFFSET + 16


def _golden() -> bytes:
    return _GOLDEN.read_bytes()


def _blob(raw: bytes) -> bytes:
    return len(raw).to_bytes(4, "big") + raw


def _receipt_at(raw: bytes, offset: int) -> tuple[HostStoreOperationReceiptV1, int]:
    start = offset + _A0_HEADER_SIZE
    end = start + 4 + int.from_bytes(raw[start:start + 4], "big")
    return HostStoreReceiptArchiveSerializerV1.decode_receipt(raw[start + 4:end]), end


def _bytes_field(receipt: HostStoreOperationReceiptV1, key: int) -> bytes:
    value = receipt.body.fields[key]
    assert type(value) is bytes
    return value


def _seal(
    receipt: HostStoreOperationReceiptV1, updates: dict[int, HostStoreReceiptScalarV1],
) -> HostStoreOperationReceiptV1:
    fields = tuple(updates.get(index, value) for index, value in enumerate(receipt.body.fields))
    return HostStoreReceiptArchiveSerializerV1.seal(HostStoreOperationReceiptBodyV1(fields))


def _a0(receipt: HostStoreOperationReceiptV1, ordinal: int) -> bytes:
    return (
        ordinal.to_bytes(8, "big") * 2 + bytes.fromhex(receipt.receipt_sha256)
        + b"".join(_bytes_field(receipt, key) for key in (6, 14, 12, 16))
        + _blob(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt))
    )


def _time_vector(no_io_utc: int, send_utc: int) -> bytes:
    """用原 codecs 重封两条回执，令仅时间关系因参数而异。"""
    raw = _golden()
    old_no_io, _ = _receipt_at(raw, _NO_IO_START)
    no_io_req = decode_host_store_runtime_slot_reserve_request_v1(_bytes_field(old_no_io, 7))
    old_authority = no_io_req.authority
    authority = (*old_authority[:7], 200, 300, *old_authority[9:])
    return _rebuild_authority_vector(raw, authority, no_io_utc, send_utc)


def _rebuild_authority_vector(
    raw: bytes, authority: ProviderObservationAuthorityV1, no_io_utc: int, send_utc: int,
) -> bytes:
    """在同一测试向量内重封实际 NO_IO/SEND 包装及首叶。"""
    old_no_io, send_start = _receipt_at(raw, _NO_IO_START)
    old_send, _ = _receipt_at(raw, send_start)
    no_io_req = replace(
        decode_host_store_runtime_slot_reserve_request_v1(_bytes_field(old_no_io, 7)),
        authority=authority,
    )
    no_io_raw, no_io_request_hash, no_io_key = runtime_slot_request_wire_v1(no_io_req)
    no_io_result, no_io_result_hash = runtime_slot_result_wire_v1(no_io_req, no_io_utc)
    no_io = _seal(old_no_io, {
        6: no_io_request_hash, 7: no_io_raw, 8: no_io_key, 14: no_io_result_hash,
        15: no_io_result, 101: no_io_utc,
        102: raw[_FINAL_DEFINER_HASH_OFFSET:_FINAL_DEFINER_HASH_OFFSET + 32],
    })
    no_io_hash = bytes.fromhex(no_io.receipt_sha256)
    send_req = replace(
        decode_host_store_first_send_intent_request_v1(_bytes_field(old_send, 7)),
        authority=authority,
        no_io_receipt_sha256=no_io_hash,
    )
    send_raw, send_request_hash, send_key = first_send_request_wire_v1(send_req)
    old_entry = parse_receipt_entry_v1(_bytes_field(old_send, 15))
    leaf = replace(old_entry.receipt, run_id=authority[3], occurred_at_utc_us=send_utc)
    leaf_hash = hash_run_provider_receipt_v1(leaf)
    send_entry = replace(old_entry, receipt=leaf, receipt_sha256=leaf_hash)
    send_result = encode_receipt_entry_v1(send_entry)
    operation = b"OUTCOME_PROVIDER_RECEIPT_APPEND_V1"
    result_hash = sha256(
        b"DAYU_HOST_STORE_CANONICAL_RESULT_V1\0" + _blob(operation) + b"\0\0\0\1" + _blob(send_result)
    ).digest()
    send = _seal(old_send, {
        6: send_request_hash, 7: send_raw, 8: send_key, 14: result_hash, 15: send_result,
        101: send_utc, 102: no_io_hash,
    })

    run_bytes = authority[3].encode("utf-8")
    authority_wire = (
        b"".join(value.bytes for value in authority[:3])
        + len(run_bytes).to_bytes(2, "big") + run_bytes
        + authority[4].bytes + authority[5].bytes
        + b"".join(value.to_bytes(8, "big") for value in authority[6:10])
        + b"".join(bytes.fromhex(value) for value in authority[10:])
    )
    definition_end = 29 + 112 + 181 + 244
    prefix = raw[:definition_end] + authority_wire + raw[_NO_IO_START - 32:_NO_IO_START]
    return (
        prefix + _a0(no_io, 4) + _a0(send, 5)
        + _blob(encode_run_provider_receipt_v1(leaf)) + bytes.fromhex(leaf_hash)
    )


def test_full_golden_projection() -> None:
    """逐字段核对原字节和候选投影。"""
    raw = _golden()
    candidate = decode_canonical_f_candidate_v1(raw)
    assert candidate.raw_bytes is raw
    assert candidate.transport_bytes_sha256 == sha256(raw).hexdigest()
    p = candidate.stable_host_projection
    assert p.writer_binding_sha256 == "873567732f1739d6a6fc6b06cb8be68a4f2af514d8ea648553c0de3e8dae7c30"
    assert p.operation_receipt_ordinal == p.writer_epoch == 5
    assert p.operation_receipt_sha256 == "5252cb5d8b6c6961b5b5c71d347521ed6f9f9a62e19b46bcf7b8a26ebeb9a729"
    assert p.request_sha256 == "be75e8b8842b14d99f5d386edca941a3a2f8f8bb8cd6a54179cbedeebada16ee"
    assert p.result_sha256 == "743f36ec7457821f7e795196f81ee2b0ee59223a1cd713744be075deb3d5439d"
    assert p.post_root_sha256 == "01c1c9aac3e764fbbf9b1245b1518ee7d1b73bcc51727bbdeab560dc0e902020"
    assert p.request_ordinal == p.lifecycle_ordinal == 0
    assert p.provider_request_fingerprint == "70" * 32
    assert p.send_intent_receipt_bytes == raw[-866:-32]
    assert p.send_intent_receipt_sha256 == "1b113a923dc81ce2d0c29de0c117fe691f68de7c27136a9002113297278702bb"


def test_truncated_at_every_offset() -> None:
    """每处截断都拒绝，并报告界内偏移。"""
    raw = _golden()
    for offset in range(len(raw)):
        with pytest.raises(CanonicalFCandidateDecodeError) as error:
            decode_canonical_f_candidate_v1(raw[:offset])
        assert 0 <= error.value.offset <= offset


@pytest.mark.parametrize(
    ("no_io_utc", "send_utc", "block"),
    [(199, 201, "no_io"), (200, 300, "send"), (201, 200, "send")],
)
def test_canonical_archive_rejects_invalid_time(no_io_utc: int, send_utc: int, block: str) -> None:
    """完整重封的回执仍须符合原时间顺序。"""
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(_time_vector(no_io_utc, send_utc))
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.RELATION, block)


def test_canonical_archive_accepts_issued_equality() -> None:
    """NO_IO 等于发行时间有效。"""
    candidate = decode_canonical_f_candidate_v1(_time_vector(200, 201))
    assert candidate.no_io.receipt.body.fields[101] == candidate.authority[7] == 200
    assert candidate.send.receipt.body.fields[101] == 201


def test_interleaved_archive_is_not_treated_as_adjacent() -> None:
    """中间有回执时，保留原 SEND 前驱而非要求直连 NO_IO。"""
    raw = _golden()
    _, send_start = _receipt_at(raw, _NO_IO_START)
    send, leaf_start = _receipt_at(raw, send_start)
    changed = _seal(send, {
        0: 6, 2: 6, 9: 5, 10: 6, 11: b"R" * 32, 102: b"H" * 32,
    })
    candidate = decode_canonical_f_candidate_v1(raw[:send_start] + _a0(changed, 6) + raw[leaf_start:])
    assert candidate.send.ordinal == 6
    assert _bytes_field(candidate.send.receipt, 102) == b"H" * 32


@pytest.mark.parametrize(("field", "byte", "code", "block"), [
    (0, 0, CanonicalFErrorCode.DOMAIN, "envelope"),
    (29 + 64 + 3, 0, CanonicalFErrorCode.FIELD, "route"),
    (29 + 112 + 181 - 1, 2, CanonicalFErrorCode.FIELD, "scope"),
    (29 + 112 + 181, 2, CanonicalFErrorCode.DEFINITION, "definition"),
    (_NO_IO_START + _A0_HEADER_SIZE, 255, CanonicalFErrorCode.FIELD, "no_io"),
    (_NO_IO_START + _A0_HEADER_SIZE + 4, 255, CanonicalFErrorCode.A0_SCHEMA, "no_io"),
    (_NO_IO_START + 16, 255, CanonicalFErrorCode.A0_RELATION, "no_io"),
    (-1, 255, CanonicalFErrorCode.LEAF, "leaf"),
])
def test_corrupt_wire(field: int, byte: int, code: CanonicalFErrorCode, block: str) -> None:
    """验证原始块的错误分类。"""
    raw = bytearray(_golden())
    assert raw[field] != byte
    raw[field] = byte
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(bytes(raw))
    assert (error.value.code, error.value.block) == (code, block)


def test_trailing_and_over_budget() -> None:
    """区分整包上界和尾随字节。"""
    raw = _golden()
    with pytest.raises(CanonicalFCandidateDecodeError) as trailing:
        decode_canonical_f_candidate_v1(raw + b"\0")
    assert trailing.value.code is CanonicalFErrorCode.TRAILING
    with pytest.raises(CanonicalFCandidateDecodeError) as oversized:
        decode_canonical_f_candidate_v1(bytes(271_797))
    assert oversized.value.code is CanonicalFErrorCode.CAP


@pytest.mark.parametrize(("start", "end", "replacement", "code", "block"), [
    (29, 45, bytes(16), CanonicalFErrorCode.FIELD, "route"),
    (371, 372, b"\xff", CanonicalFErrorCode.DEFINITION, "definition"),
    (615, 616, b"\xff", CanonicalFErrorCode.AUTHORITY, "authority"),
    (616, 617, b"x", CanonicalFErrorCode.AUTHORITY, "authority"),
    (371, 372, b"\x02", CanonicalFErrorCode.RELATION, "definition"),
])
def test_route_definition_and_authority(
    start: int, end: int, replacement: bytes, code: CanonicalFErrorCode, block: str,
) -> None:
    """拒绝零路由 UUID、非法定义或错误 authority 字节。"""
    raw = _golden()
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(raw[:start] + replacement + raw[end:])
    assert (error.value.code, error.value.block) == (code, block)


def test_no_io_cannot_return_to_segment_before_definition() -> None:
    """显式错排最后定义坐标，候选即使保留合法原 NO_IO 也须拒绝。"""
    raw = _golden()
    original = decode_canonical_f_candidate_v1(raw)
    no_io_segment = original.no_io.receipt.body.fields[1]
    assert type(no_io_segment) is int
    third_segment_offset = _FINAL_DEFINER_SEGMENT_OFFSET
    changed = (
        raw[:third_segment_offset]
        + (no_io_segment + 1).to_bytes(8, "big")
        + raw[third_segment_offset + 8:]
    )
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(changed)
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.RELATION, "no_io")


def test_adjacent_no_io_requires_last_definition_hash() -> None:
    """相邻时，定义短定位的归档摘要必须等于 NO_IO 原前驱。"""
    raw = _golden()
    offset = _FINAL_DEFINER_HASH_OFFSET
    changed = raw[:offset] + b"X" * 32 + raw[offset + 32:]
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(changed)
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.RELATION, "no_io")


def test_same_segment_requires_consistent_ordinal_distance() -> None:
    """原 codec 重封的 SEND 不能在同段内跳过额外位置。"""
    raw = _golden()
    no_io, start = _receipt_at(raw, _NO_IO_START)
    send, end = _receipt_at(raw, start)
    previous_local = no_io.body.fields[2]
    assert type(previous_local) is int
    assert no_io.body.fields[1] == send.body.fields[1]
    changed = _seal(send, {2: previous_local + 2})
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(raw[:start] + _a0(changed, 5) + raw[end:])
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.RELATION, "send")


def test_adjacent_archive_requires_matching_pre_root() -> None:
    """回执自身格式合法时，也要核对紧邻前驱。"""
    raw = _golden()
    _, start = _receipt_at(raw, _NO_IO_START)
    receipt, end = _receipt_at(raw, start)
    changed = _seal(receipt, {11: b"R" * 32})
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(raw[:start] + _a0(changed, 5) + raw[end:])
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.RELATION, "send")


def test_leaf_requires_canonical_bytes() -> None:
    """物理叶存在无法解析的内容时拒绝。"""
    raw = _golden()
    damaged = raw[:-866] + b"\xff" + raw[-865:]
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(damaged)
    assert (error.value.code, error.value.block) == (CanonicalFErrorCode.LEAF, "leaf")


@pytest.mark.parametrize(("block", "updates", "code"), [
    ("no_io", {7: b"x"}, CanonicalFErrorCode.REQUEST),
    ("no_io", {8: b"k" * 32}, CanonicalFErrorCode.REQUEST),
    ("no_io", {14: b"r" * 32}, CanonicalFErrorCode.RESULT),
    ("send", {7: b"x"}, CanonicalFErrorCode.REQUEST),
    ("send", {8: b"k" * 32}, CanonicalFErrorCode.REQUEST),
    ("send", {14: b"r" * 32}, CanonicalFErrorCode.RESULT),
])
def test_receipt_wrapper_does_not_replace_original_codec_checks(
    block: str, updates: dict[int, HostStoreReceiptScalarV1], code: CanonicalFErrorCode,
) -> None:
    """重封 wrapper 不能替代请求和结果的原契约。"""
    raw = _golden()
    no_io, send_start = _receipt_at(raw, _NO_IO_START)
    send, leaf_start = _receipt_at(raw, send_start)
    if block == "no_io":
        candidate = raw[:_NO_IO_START] + _a0(_seal(no_io, updates), 4) + raw[send_start:]
    else:
        candidate = raw[:send_start] + _a0(_seal(send, updates), 5) + raw[leaf_start:]
    with pytest.raises(CanonicalFCandidateDecodeError) as error:
        decode_canonical_f_candidate_v1(candidate)
    assert (error.value.code, error.value.block) == (code, block)
