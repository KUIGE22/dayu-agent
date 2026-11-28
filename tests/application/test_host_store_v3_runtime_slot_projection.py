"""校验 NO_IO 的独立 literal CBOR、物理组根、A0 和 writer 向量。"""

from dataclasses import replace
from hashlib import sha256
from typing import cast
from uuid import UUID

import pytest

from dayu.host import host_store_v3_operation_contracts as contract
from dayu.packaging.host_store_v3 import receipt_archive as a0
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.process_liveness import OwnerIdentity

pytestmark = pytest.mark.unit
_BOOT = b"a" * 16
_RUN = "run_" + "38" * 16
_SINK = "a3997526df7c596f9551c0fc1a7d8c8e1a10af9980f074f33c8c4a233a550ca4"
_NOW = 1_700_000_001_000_000
_REQUEST = bytes.fromhex(
    "a4000101ad00500000000000000000000000000000002901500000000000000000000000000000002a02500000000000000000000000000000002b"
    "03782472756e5f333833383338333833383338333833383338333833383338333833383338333804500000000000000000000000000000002c0550"
    "0000000000000000000000000000002d0601071b00060a24182d823f081b00060a24182d843509000a5820a3997526df7c596f9551c0fc1a7d8c8e1"
    "a10af9980f074f33c8c4a233a550ca40b5820abababababababababababababababababababababababababababababababab0c5820cdcdcdcdcd"
    "cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd026e73796e7468657469632d6e6f696f036ce59088e68890e58786e5a487"
)
_RESULT = bytes.fromhex(
    "a7000101782472756e5f3338333833383338333833383338333833383338333833383338333833383338025820a3997526df7c596f9551c0fc1a"
    "7d8c8e1a10af9980f074f33c8c4a233a550ca403000400051b00060a24182d824006781b52554e54494d455f534c4f545f52455345525645445f4e4"
    "f5f494f"
)


def _request(scene: str | None = "合成准备") -> contract.HostStoreRuntimeSlotReserveRequestV1:
    """按手工固定的 neutral13 输入构造投影请求。

    Args:
        scene: 非 ASCII 原值或合法 null。
    Returns:
        完整原本地请求。
    Raises:
        ValueError: 独立测试原值不符合中立合同。
    """
    return contract.HostStoreRuntimeSlotReserveRequestV1(
        authority=(
            UUID(int=41), UUID(int=42), UUID(int=43), _RUN, UUID(int=44), UUID(int=45), 1, _NOW - 1, _NOW + 501,
            0, _SINK, "ab" * 32, "cd" * 32,
        ), service_type="synthetic-noio", scene_name=scene,
    )


def _prepare(request: contract.HostStoreRuntimeSlotReserveRequestV1, now: int) -> broker._HostStoreRuntimeSlotProjectionV1:
    """以固定可信值形状验证纯投影，测试值无外部授权。

    Args:
        request: 原 NO_IO 请求。
        now: 固定测试 owner UTC 微秒。
    Returns:
        被测生产投影。
    Raises:
        ValueError: 测试时钟或 writer 的类型失配。
    """
    writer = contract.WriterRecordV1(
        1, 3, _BOOT, 1_700_000_000_000_000, 100, b"t" * 32, b"m" * 32, 0, 1, 1, b"d" * 32,
        1, 1, 3, 1000, 150, b"h" * 32, bytes(32), "OPEN",
    )
    return broker._prepare_host_store_runtime_slot_reserve_v1(
        request, OwnerIdentity(198, 423.125, str(UUID(bytes=_BOOT))), writer,
        broker.HostStoreClockSampleV1(_BOOT, now, 101), chain_boot_ids=frozenset({_BOOT}),
    )


def test_no_io_exact_independent_domains_and_original_a0_wrapper() -> None:
    """逐字对比由独立 CBOR 计算冻结的原字节和所有摘要。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一字段、长度、分域或相邻事实漂移。
    """
    request = _request()
    assert contract.encode_host_store_runtime_slot_reserve_request_v1(request) == _REQUEST
    assert contract.decode_host_store_runtime_slot_reserve_request_v1(_REQUEST) == request
    projection = _prepare(request, _NOW)
    fields = projection.receipt.body.fields
    assert fields[0:6] == (4, 1, 4, "OUTCOME_RUNTIME_SLOT_RESERVE_V1", 1, "MUTATION")
    assert fields[7] == _REQUEST and fields[15] == _RESULT
    expected = {
        6: "16d6340fef99175346d66255c1abc8db1a6ffe4da754b1b3ad87da5c1a74807c",
        8: "f10f3564169ef9d5fe8c0ddb1afad2bc1b36ff13e8f5125802ce5f5cf965d6d3",
        11: "c8e0e239a5ffad29129863f2f909fab93072b4b79a7786b326d9299c281aaa51",
        12: "c88dbf7aac07d82ee5599bccb7ff2188037767e78b5245683a77f8e35f290ff1",
        14: "5256668354fc592e10c853dbe0b5faa509e2f718e18633e76190cea2801e9167",
    }
    assert {key: cast(bytes, fields[key]).hex() for key in expected} == expected
    assert projection.receipt.receipt_sha256 == "550afc08f5baf8f75f5322e5c6a4026e42fd7f3a6777a051121eb0af5fb1b786"
    wrapper = a0.HostStoreReceiptArchiveSerializerV1.encode_receipt(projection.receipt)
    assert (len(wrapper), sha256(wrapper).hexdigest()) == (
        1059, "27437512a0f862630663c8c3fb296ba7b7daefef878d09e335d60342f495f3e9",
    )
    assert a0.HostStoreReceiptArchiveSerializerV1.decode_receipt(wrapper) == projection.receipt
    assert projection.after.last_transaction_sha256.hex() == "2ba17d65337e5724fe3e77e8a9c30ef980fbb561dee94c25c55eaa568bd02567"
    run, escrow = broker._runtime_slot_no_io_rows_v1(request, projection.owner, _NOW)
    assert (run[5], run[15], run[19], escrow[7], escrow[22:]) == (
        "2023-11-14T22:13:21+00:00", 423.125, "PREPARATION", _NOW + 501, (_NOW, _NOW),
    )


def test_no_io_null_scene_issuance_and_subsecond_roundtrip() -> None:
    """验证 null 与原 authority issuance，以及秒以下物理创建时钟。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 请求、域隔离或实际物理时钟不符。
    """
    request = _request(None)
    raw = _REQUEST[:-13] + b"\xf6"
    assert contract.encode_host_store_runtime_slot_reserve_request_v1(request) == raw
    assert contract.decode_host_store_runtime_slot_reserve_request_v1(raw) == request
    first = _prepare(request, _NOW)
    second = _prepare(request, _NOW + 1)
    run, escrow = broker._runtime_slot_no_io_rows_v1(request, second.owner, _NOW + 1)
    assert run[5] == "2023-11-14T22:13:21.000001+00:00" and escrow[22:] == (_NOW + 1, _NOW + 1)
    assert first.receipt.body.fields[12] != second.receipt.body.fields[12]
    authority = request.authority
    modified = replace(request, authority=(*authority[:7], authority[7] - 1, *authority[8:]))
    assert contract.encode_host_store_runtime_slot_reserve_request_v1(modified) != raw
    assert _prepare(modified, _NOW).receipt.body.fields[8] == first.receipt.body.fields[8]


@pytest.mark.parametrize("raw", (
    _REQUEST + b"\x00", _REQUEST[:-1], b"\xa5" + _REQUEST[1:] + b"\x04\xf6",
    _REQUEST[:1] + b"\x01" + _REQUEST[2:], _REQUEST[:2] + b"\xf5" + _REQUEST[3:],
    _REQUEST[:2] + b"\x18\x01" + _REQUEST[3:], _REQUEST[:5] + b"\x01" + _REQUEST[6:],
    _REQUEST[:-13] + b"\xf6\x00", _REQUEST[:-13] + b"\x66cafe\xcc\x81",
))
def test_no_io_strict_request_decoder_rejects_noncanonical(raw: bytes) -> None:
    """拒绝扩展、重键、伪数字、未规范文本及尾随。

    Args:
        raw: 对独立字面序列的一项变异。
    Returns:
        无。
    Raises:
        AssertionError: 非规范表示被用作原请求。
    """
    with pytest.raises(ValueError, match="^HOST_STORE_RUNTIME_SLOT_REQUEST_INVALID$"):
        contract.decode_host_store_runtime_slot_reserve_request_v1(raw)
