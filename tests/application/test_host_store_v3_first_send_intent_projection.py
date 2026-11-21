"""独立钉住首叶 phase0、原 provider JSON 和完整物理域摘要。"""

from dataclasses import replace
from hashlib import sha256
from struct import pack
from typing import cast

import pytest

from dayu.contracts.agent_execution import (
    encode_receipt_entry_v1,
    encode_run_provider_receipt_v1,
    parse_receipt_entry_v1,
    parse_run_provider_receipt_v1,
)
from dayu.host import host_store_v3_operation_contracts as contract
from dayu.packaging.host_store_v3 import receipt_archive as a0
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from tests.application import test_host_store_v3_runtime_slot_projection as no_io

pytestmark = pytest.mark.unit
_NO_IO_SHA = bytes.fromhex("550afc08f5baf8f75f5322e5c6a4026e42fd7f3a6777a051121eb0af5fb1b786")
_NO_IO_TAIL = b"\x02\x6esynthetic-noio\x03\x6c" + "合成准备".encode()
_PREFIX = b"\xa3\x00\x01\x01\x00\x02\xa9\x00\x01\x01" + no_io._REQUEST[4:-len(_NO_IO_TAIL)]
_REQUEST = (
    _PREFIX + b"\x02\x00\x03\x58\x20" + b"p" * 32 + b"\x04\x58\x20" + b"r" * 32
    + b"\x05\xf6\x06\x58\x20" + b"a" * 32 + b"\x07\x04\x08\x58\x20" + _NO_IO_SHA
)
_PHYSICAL_LEAF_SHA = "1b113a923dc81ce2d0c29de0c117fe691f68de7c27136a9002113297278702bb"
_OPERATION_SHA = "221df85c716b8846503232300e2a22cd34e5f2c1ee1326d96d90730f97922351"
_USAGE = (
    b'{"cache_creation_input_tokens":null,"cached_read_input_tokens":null,"input_tokens":null,"kind":"NOT_OBSERVED",'
    b'"ordinary_output_tokens":null,"output_tokens":null,"reasoning_tokens":null,"schema_version":1,'
    b'"total_tokens":null,"uncached_input_tokens":null}'
)


def _request() -> contract._HostStoreFirstSendIntentRequestV1:
    """构成合成逻辑请求及原独立 NO_IO 回执定位。

    Returns:
        首叶 phase0 请求。
    Raises:
        ValueError: 测试身份不符合原合同。
    """
    return contract._HostStoreFirstSendIntentRequestV1(
        authority=no_io._request().authority, provider_request_fingerprint=b"p" * 32, route_sha256=b"r" * 32,
        model_sha256=None, account_sha256=b"a" * 32, no_io_receipt_ordinal=4, no_io_receipt_sha256=_NO_IO_SHA,
    )


def test_first_send_independent_request_leaf_entry_roots_and_transaction_wire() -> None:
    """核对独立标准库生成的 wire 及各自域摘要。

    Returns:
        无。
    Raises:
        AssertionError: 规范字节、原 provider digest 或完整物理前后像漂移。
    """
    request, source = _request(), no_io._request()
    assert no_io._REQUEST.endswith(_NO_IO_TAIL)
    assert contract._decode_host_store_first_send_intent_request_v1(_REQUEST) == request
    raw, digest, semantic = contract._first_send_request_wire_v1(request)
    assert raw == _REQUEST and len(raw) == 415
    assert digest.hex() == "be75e8b8842b14d99f5d386edca941a3a2f8f8bb8cd6a54179cbedeebada16ee"
    assert semantic.hex() == "e591941927f69b7bd08fe5d2e1ce33bd3f8823df9e30f015c29578483d35c596"
    no_io_projection = no_io._prepare(source, no_io._NOW)
    assert no_io_projection.receipt.receipt_sha256 == _NO_IO_SHA.hex()
    now = no_io._NOW + 1
    entry = broker._first_send_provider_entry_v1(request, now)
    assert entry.receipt.usage_observation_bytes == _USAGE
    assert entry.receipt.usage_observation_sha256 == "8a61f42f70ccbbf41042954bfff359436a50b6002655b4c27b0e74bc4976264f"
    assert (entry.receipt.request_ordinal, entry.lifecycle_ordinal, entry.receipt.provider_request_id) == (0, 0, None)
    assert entry.provider_operation_identity_sha256 == _OPERATION_SHA and entry.receipt_sha256 == _PHYSICAL_LEAF_SHA
    leaf_raw, entry_raw = encode_run_provider_receipt_v1(entry.receipt), encode_receipt_entry_v1(entry)
    assert parse_run_provider_receipt_v1(leaf_raw) == entry.receipt and parse_receipt_entry_v1(entry_raw) == entry
    assert (len(leaf_raw), sha256(leaf_raw).hexdigest()) == (
        834, "7bbcd06239d0e9f45b2e09afda653edf2cf2bfb0519ab812c0578c898c98dcda",
    )
    assert (len(entry_raw), sha256(entry_raw).hexdigest()) == (
        1196, "d326f550c3752a77a5648e2783aae9bf124e73279d3258ce5acad36f9b1d1377",
    )
    rows = broker._runtime_slot_no_io_rows_v1(source, no_io_projection.owner, no_io._NOW)
    leaf = broker._first_send_physical_leaf_v1(rows[1], entry)
    after_rows = (rows[0], broker._first_send_escrow_after_v1(rows[1], now))
    assert (len(rows[0]), len(rows[1]), len(leaf)) == (20, 24, 21)
    assert leaf[:12] == rows[1][:12] and leaf[18] == leaf_raw and leaf[19] == _PHYSICAL_LEAF_SHA
    wire, result = broker._first_send_payload_v1(request, rows, after_rows, leaf, entry)
    assert (result[0].hex(), result[1].hex(), result[3].hex()) == (
        "ce160966f31de4fa25e5f5225c57b7d95e436249a85790589ffc947eae5ec559",
        "01c1c9aac3e764fbbf9b1245b1518ee7d1b73bcc51727bbdeab560dc0e902020",
        "743f36ec7457821f7e795196f81ee2b0ee59223a1cd713744be075deb3d5439d",
    )
    append = broker._first_send_build_append_v1(
        no_io_projection.after, broker.HostStoreClockSampleV1(no_io._BOOT, now, 102), wire, result,
    )
    fields = append.receipt.body.fields
    assert fields[:6] == (5, 1, 5, "OUTCOME_PROVIDER_RECEIPT_APPEND_V1", 1, "MUTATION")
    assert fields[6:9] == wire and fields[11:16] == result
    assert fields[16] == no_io_projection.after.activation_manifest_sha256
    assert a0.HostStoreReceiptArchiveSerializerV1.decode_receipt(
        a0.HostStoreReceiptArchiveSerializerV1.encode_receipt(append.receipt),
    ) == append.receipt
    tx = b"\xa3\x00\x01\x01\x58\x20" + bytes.fromhex(append.receipt.receipt_sha256) + b"\x02\x18\x66"
    assert append.after.last_transaction_sha256 == sha256(
        b"DAYU_HOST_SEND_INTENT_TRANSACTION_V1\0" + pack(">Q", len(tx)) + tx,
    ).digest()
    assert append.after.writer_epoch == no_io_projection.after.writer_epoch + 1


@pytest.mark.parametrize("raw", (
    _REQUEST + b"\x00", _REQUEST[:-1], b"\xa4" + _REQUEST[1:] + b"\x03\xf6",
    _REQUEST[:4] + b"\x01" + _REQUEST[5:], _REQUEST[:4] + b"\xf4" + _REQUEST[5:],
    _REQUEST[:4] + b"\x18\x00" + _REQUEST[5:], _REQUEST[:5] + b"\x01" + _REQUEST[6:],
    _REQUEST[:6] + b"\xaa" + _REQUEST[7:] + b"\x09\x00",
    _PREFIX + b"\x02\x01" + _REQUEST[len(_PREFIX) + 2:],
    _PREFIX + b"\x02\xf4" + _REQUEST[len(_PREFIX) + 2:],
    _REQUEST.replace(b"\x05\xf6", b"\x05\xf5"), _REQUEST.replace(b"\x07\x04", b"\x07\x00"),
    _REQUEST.replace(b"\x07\x04", b"\x07\x1b\x80\x00\x00\x00\x00\x00\x00\x00"),
    _REQUEST.replace(b"\x04\x58\x20", b"\x04\x59\x00\x20"),
))
def test_first_send_phase_zero_decoder_refuses_noncanonical_or_wrong_shape(raw: bytes) -> None:
    """拒绝其它 phase、位宽、次序、额外键与伪整数等变体。

    Args:
        raw: 单独变异的候选 wire。
    Returns:
        无。
    Raises:
        AssertionError: 候选没有被拒绝。
    """
    with pytest.raises(ValueError, match=contract._FIRST_SEND_INVALID):
        contract._decode_host_store_first_send_intent_request_v1(raw)


def test_first_send_distinct_optional_digest_facts_and_stable_semantic_key() -> None:
    """保留各自 nullable 摘要及相同 run/0/0 的精确冲突槽。

    Returns:
        无。
    Raises:
        AssertionError: 不同请求事实未改变真实请求字节或本应稳定的键发生改变。
    """
    original = _request()
    alternate = replace(
        original, route_sha256=None, model_sha256=bytes(32), account_sha256=None,
        provider_request_fingerprint=bytes(32),
    )
    current, initial = contract._first_send_request_wire_v1(alternate), contract._first_send_request_wire_v1(original)
    assert current[:2] != initial[:2] and current[2] == initial[2]
    assert contract._decode_host_store_first_send_intent_request_v1(current[0]) == alternate
    leaf = broker._first_send_provider_entry_v1(alternate, no_io._NOW + 1).receipt
    assert (leaf.route_sha256, leaf.model_sha256, leaf.account_sha256) == (None, "00" * 32, None)


def test_first_send_leaf_physical_projection_enforces_8192_byte_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证物理投影在收到超界原始叶时关闭。

    Args:
        monkeypatch: 仅为边界测试替换编码器输出。
    Returns:
        无。
    Raises:
        AssertionError: 超界物理叶仍被投影。
    """
    source = no_io._request()
    no_io_projection = no_io._prepare(source, no_io._NOW)
    _, escrow = broker._runtime_slot_no_io_rows_v1(source, no_io_projection.owner, no_io._NOW)
    entry = broker._first_send_provider_entry_v1(_request(), no_io._NOW + 1)
    monkeypatch.setattr(broker, "encode_run_provider_receipt_v1", lambda _value: bytes(8193))
    with pytest.raises(broker._HostStoreOpenAppendError):
        broker._first_send_physical_leaf_v1(escrow, entry)


def test_first_send_real_column_type_matters_for_business_root() -> None:
    """验证 runs owner REAL 与整数等值时仍须以原 binary64 进行物理投影。

    Returns:
        无。
    Raises:
        AssertionError: 伪物理类型获得相同的业务根。
    """
    source = no_io._request()
    projection = no_io._prepare(source, no_io._NOW)
    run, escrow = broker._runtime_slot_no_io_rows_v1(source, projection.owner, no_io._NOW)
    bad = (*run[:15], int(cast(float, run[15])), *run[16:])
    with pytest.raises(broker._HostStoreOpenAppendError):
        broker._first_send_business_root_v1((bad, escrow), None)
