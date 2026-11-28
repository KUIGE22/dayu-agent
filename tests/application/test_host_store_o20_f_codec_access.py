"""原 Host 内部编解码入口的合成字节回归。"""

import pytest

from dayu.host.host_store_v3_operation_contracts import (
    HostStoreFirstSendIntentRequestV1,
    decode_host_store_first_send_intent_request_v1,
    decode_host_store_runtime_slot_reserve_request_v1,
    encode_host_store_first_send_intent_request_v1,
    first_send_request_wire_v1,
    runtime_slot_request_wire_v1,
    runtime_slot_result_wire_v1,
)

pytestmark = pytest.mark.unit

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

_NO_IO_SHA = bytes.fromhex("550afc08f5baf8f75f5322e5c6a4026e42fd7f3a6777a051121eb0af5fb1b786")
_NO_IO_TAIL = b"\x02nsynthetic-noio\x03l" + "合成准备".encode()
_FIRST_SEND = (
    b"\xa3\x00\x01\x01\x00\x02\xa9\x00\x01\x01" + _REQUEST[4:-len(_NO_IO_TAIL)]
    + b"\x02\x00\x03X " + b"p" * 32 + b"\x04X " + b"r" * 32
    + b"\x05\xf6\x06X " + b"a" * 32 + b"\x07\x04\x08X " + _NO_IO_SHA
)


def test_cross_module_codec_preserves_first_send_wire() -> None:
    """验证独立合成 SEND_INTENT 向量及原摘要。"""
    request = decode_host_store_first_send_intent_request_v1(_FIRST_SEND)
    assert type(request) is HostStoreFirstSendIntentRequestV1
    assert request.no_io_receipt_sha256 == _NO_IO_SHA
    assert encode_host_store_first_send_intent_request_v1(request) == _FIRST_SEND
    raw, digest, semantic = first_send_request_wire_v1(request)
    assert raw == _FIRST_SEND
    assert digest.hex() == "be75e8b8842b14d99f5d386edca941a3a2f8f8bb8cd6a54179cbedeebada16ee"
    assert semantic.hex() == "e591941927f69b7bd08fe5d2e1ce33bd3f8823df9e30f015c29578483d35c596"


def test_cross_module_codec_preserves_no_io_wire() -> None:
    """验证原 NO_IO 请求和提交结果的规范字节。"""
    request = decode_host_store_runtime_slot_reserve_request_v1(_REQUEST)
    assert runtime_slot_request_wire_v1(request)[0] == _REQUEST
    assert runtime_slot_result_wire_v1(request, 1_700_000_001_000_000)[0] == _RESULT


@pytest.mark.parametrize("raw", (_FIRST_SEND[:-1], _FIRST_SEND + b"\x00"))
def test_cross_module_decoder_rejects_incomplete_or_trailing_wire(raw: bytes) -> None:
    """检查截断和末尾附加字节拒绝。"""
    with pytest.raises(ValueError, match="^HOST_STORE_FIRST_SEND_INTENT_REQUEST_INVALID$"):
        decode_host_store_first_send_intent_request_v1(raw)
