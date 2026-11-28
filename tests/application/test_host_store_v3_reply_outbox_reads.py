"""出站回复契约字面量及真实 SQLite 只读快照的合成验收。"""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic_ns, sleep

import pytest

from dayu.host.host_store_v3_operation_contracts import (
    DeliveryContextV1,
    HostStoreOperationReadError,
    HostStoreReplyOutboxListRequestV1,
    HostStoreReplyOutboxListResponseV1,
    HostStoreReplyOutboxReadByIdRequestV1,
    HostStoreReplyOutboxReadByKeyRequestV1,
    HostStoreReplyOutboxReadResponseV1,
    ReplyOutboxReadRowV1,
    decode_host_store_reply_outbox_list_request_v1,
    decode_host_store_reply_outbox_list_response_v1,
    decode_host_store_reply_outbox_read_request_v1,
    decode_host_store_reply_outbox_read_response_v1,
    encode_host_store_reply_outbox_list_request_v1,
    encode_host_store_reply_outbox_list_response_v1,
    encode_host_store_reply_outbox_read_request_v1,
    encode_host_store_reply_outbox_read_response_v1,
)

from dayu.host import host_store_v3_operation_contracts as contract
from dayu.host.host_store import HostStore
from dayu.host.reply_outbox_store import SQLiteReplyOutboxStore
from dayu.packaging.host_store_v3 import _receipt_history_files as receipt_files
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from dayu.workspace_paths import build_host_store_default_path
from tests.application import test_host_store_v3_admin_transforms as admin
from tests.application import test_host_store_v3_first_admin_preimage as first_admin
from tests.application import test_host_store_v3_receipt_history_owner as history
from tests.application import test_host_store_v3_run_observation as run_fixture
from tests.application import test_host_store_v3_schema_fence as generation

pytestmark = pytest.mark.unit

_READ_ID = bytes.fromhex("a30001017145584143545f44454c49564552595f4944026a64656c69766572795f31")
_READ_RAW_ID = bytes.fromhex("a30001017145584143545f44454c49564552595f4944026420696420")
_READ_KEY = bytes.fromhex("a30001017245584143545f44454c49564552595f4b455902624b31")
_LIST = bytes.fromhex(
    "a50001017546494c54455245445f5245504c595f4f5554424f580262733103657363656e65047070656e64696e675f64656c6976657279"
)
_EMPTY = bytes.fromhex(
    "a600010100028003582013bdf8b165eb3cafc162fecf2d51c9cbbf421813129fce4a7de208b5be6a8338"
    "04000558200000000000000000000000000000000000000000000000000000000000000000"
)
_ONE = bytes.fromhex(
    "a6000101010281ac006a64656c69766572795f3101624b310262733103657363656e65046472756e310566e7ad94e5a48d"
    "067070656e64696e675f64656c6976657279070008f60974323032362d31312d32325430303a30303a30305a0a7432303236"
    "2d31312d32325430303a30303a30305a0ba8006377656201696368616e6e656c2d3102f603f604f605f606f607f4035820"
    "3332215cba6db1579691334535cb903c5ab17bb6fd79901f8078ac71eb62a0c40401055820"
    "2222222222222222222222222222222222222222222222222222222222222222"
)
_TIME = "2026-11-22T00:00:00Z"
_ZERO = bytes(32)
_HEAD = bytes.fromhex("22" * 32)
_ROW = ReplyOutboxReadRowV1(
    "delivery_1", "K1", "s1", "scene", "run1", "答复", "pending_delivery", 0, None, _TIME, _TIME,
    DeliveryContextV1("web", "channel-1", filtered=False),
)

_Scalar = str | int | bool | bytes | None


def _head(major: int, value: int) -> bytes:
    """按独立的标准库 oracle 构造最短 CBOR 容器头或整数。

    Args:
        major: CBOR 大类。
        value: 无符号实参或容器长度。
    Returns:
        最短头字节。
    Raises:
        ValueError: 实参超出 oracle 的 uint64 域。
    """
    first = major << 5
    if value < 24:
        return bytes((first + value,))
    for width_code, width in enumerate((1, 2, 4, 8), 24):
        if value.bit_length() <= 8 * width:
            return bytes((first + width_code,)) + value.to_bytes(width, "big")
    raise ValueError("整数超出测试 oracle 的 uint64 域")


def _atom(value: _Scalar) -> bytes:
    """独立编码测试输入中使用的基本标量。

    Args:
        value: 原测试标量。
    Returns:
        规范标量字节。
    Raises:
        ValueError: 输入超出 oracle 标量域。
    """
    if value is None:
        return b"\xf6"
    if isinstance(value, bool):
        return b"\xf5" if value else b"\xf4"
    if isinstance(value, int):
        return _head(0, value) if value >= 0 else _head(1, ~value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    return _head(2, len(value)) + value


def _map(values: tuple[_Scalar, ...]) -> bytes:
    """从字面标量组成顺序整数键 map。

    Args:
        values: 固定键序对应的标量。
    Returns:
        规范 map 字节。
    Raises:
        ValueError: 有标量超出 oracle 输入域。
    """
    return _head(5, len(values)) + b"".join(_atom(key) + _atom(value) for key, value in enumerate(values))


def _row_bytes(
    row: ReplyOutboxReadRowV1 = _ROW, *, mutation: tuple[int, bytes] | None = None,
) -> bytes:
    """按冻结字段顺序建公开行，允许替换一个原字段编码以制造独立反例。

    Args:
        row: 实际测试行。
        mutation: 可选的被替换键和值编码。
    Returns:
        测试行的实际线字节。
    Raises:
        IndexError: 变异键不在测试行中。
    """
    metadata = row.metadata
    members = [_atom(value) for value in (
        row.delivery_id, row.delivery_key, row.session_id, row.scene_name, row.source_run_id,
        row.reply_content, row.state, row.delivery_attempt_count, row.last_error_message, row.created_at, row.updated_at,
    )]
    members.append(_map((
        metadata.delivery_channel, metadata.delivery_target, metadata.delivery_thread_id, metadata.delivery_group_id,
        metadata.interactive_key, metadata.chat_key, metadata.wechat_runtime_identity, metadata.filtered,
    )))
    if mutation is not None:
        index, encoded = mutation
        members[index] = encoded
    return b"\xac" + b"".join(_atom(key) + value for key, value in enumerate(members))


def _packet(
    rows: tuple[bytes, ...], *, epoch: _Scalar = 1, head: bytes = _HEAD,
    root_override: bytes | None = None, declared_count: _Scalar = None,
) -> tuple[bytes, bytes]:
    """以独立字节和标准库哈希构成完整数组、根及 writer 后缀。

    Args:
        rows: 实际数组元素编码。
        epoch: 观察 epoch 的测试值。
        head: 观察 head 的原字节。
        root_override: 可选的根变异。
        declared_count: 可选的计数变异。
    Returns:
        完整包及采用的根。
    Raises:
        ValueError: 变异字段超出 oracle 输入域。
    """
    count = len(rows)
    array = _head(4, count) + b"".join(rows)
    digest = sha256(b"DAYU_HOST_STORE_REPLY_OUTBOX_PUBLIC_ROWS_V1\x00")
    digest.update(count.to_bytes(8, "big"))
    digest.update(len(array).to_bytes(8, "big"))
    digest.update(array)
    root = digest.digest() if root_override is None else root_override
    return (
        b"\xa6\x00\x01\x01" + _atom(count if declared_count is None else declared_count) + b"\x02" + array
        + b"\x03" + _atom(root) + b"\x04" + _atom(epoch) + b"\x05" + _atom(head),
        root,
    )


_WireValue = (bytes | HostStoreReplyOutboxReadByIdRequestV1 | HostStoreReplyOutboxReadByKeyRequestV1
              | HostStoreReplyOutboxListRequestV1 | HostStoreReplyOutboxReadResponseV1
              | HostStoreReplyOutboxListResponseV1)


def _reject(code: str, invoke: Callable[[], _WireValue]) -> None:
    """核对真实拒绝类别。

    Args:
        code: 预期错误分类。
        invoke: 触发真实编码或解码的调用。
    Returns:
        无。
    Raises:
        AssertionError: 实际分类不同。
    """
    with pytest.raises(HostStoreOperationReadError) as error:
        invoke()
    assert error.value.code == code


def test_wire_frozen_request_vectors() -> None:
    """原四个请求字面量、独立编码及双向接口完全一致。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    for tag, literal, expected in (
        ("EXACT_DELIVERY_ID", _READ_ID, HostStoreReplyOutboxReadByIdRequestV1("delivery_1")),
        ("EXACT_DELIVERY_ID", _READ_RAW_ID, HostStoreReplyOutboxReadByIdRequestV1(" id ")),
        ("EXACT_DELIVERY_KEY", _READ_KEY, HostStoreReplyOutboxReadByKeyRequestV1("K1")),
    ):
        value = expected.delivery_id if isinstance(expected, HostStoreReplyOutboxReadByIdRequestV1) else expected.delivery_key
        assert _map((1, tag, value)) == literal
        assert encode_host_store_reply_outbox_read_request_v1(expected) == literal
        assert decode_host_store_reply_outbox_read_request_v1(literal) == expected
    expected_list = HostStoreReplyOutboxListRequestV1("s1", "scene", "pending_delivery")
    assert _map((1, "FILTERED_REPLY_OUTBOX", "s1", "scene", "pending_delivery")) == _LIST
    assert encode_host_store_reply_outbox_list_request_v1(expected_list) == _LIST
    assert decode_host_store_reply_outbox_list_request_v1(_LIST) == expected_list


def test_wire_frozen_response_vectors() -> None:
    """用原空包与单行 79/217 字节冻结根和 typed 同构。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    for literal, expected_length, rows, epoch, head in (
        (_EMPTY, 79, (), 0, _ZERO),
        (_ONE, 217, (_ROW,), 1, _HEAD),
    ):
        raw, root = _packet(tuple(_row_bytes(row) for row in rows), epoch=epoch, head=head)
        assert len(literal) == expected_length
        assert raw == literal
        expected_read = HostStoreReplyOutboxReadResponseV1(rows, root, epoch, head)
        expected_list = HostStoreReplyOutboxListResponseV1(rows, root, epoch, head)
        assert expected_read.count == expected_list.count == len(rows)
        assert decode_host_store_reply_outbox_read_response_v1(literal) == expected_read
        assert decode_host_store_reply_outbox_list_response_v1(literal) == expected_list
        assert encode_host_store_reply_outbox_read_response_v1(expected_read) == literal
        assert encode_host_store_reply_outbox_list_response_v1(expected_list) == literal


@pytest.mark.parametrize("value", ("id", " id ", " ", "é" * 128, "e\u0301"))
def test_wire_read_id_preserves_raw_utf8(value: str) -> None:
    """原合法 ID 不修剪、不规范化；UTF-8 上界按字节。

    Args:
        value: 本次原 ID 测试值。
    Returns:
        无。
    Raises:
        AssertionError: ID 规则未被保留。
    """
    request = HostStoreReplyOutboxReadByIdRequestV1(value)
    raw = _map((1, "EXACT_DELIVERY_ID", value))
    assert encode_host_store_reply_outbox_read_request_v1(request) == raw
    assert decode_host_store_reply_outbox_read_request_v1(raw) == request


@pytest.mark.parametrize("value", ("", "a\x00b", "é" * 129))
def test_wire_read_id_rejects_invalid_identifier(value: str) -> None:
    """空、NUL 及越界 ID 在两端均拒绝。

    Args:
        value: 本次原 ID 测试值。
    Returns:
        无。
    Raises:
        AssertionError: ID 规则未被保留。
    """
    _reject("INVALID_REQUEST", lambda: decode_host_store_reply_outbox_read_request_v1(_map((1, "EXACT_DELIVERY_ID", value))))
    _reject("INVALID_REQUEST", lambda: encode_host_store_reply_outbox_read_request_v1(
        HostStoreReplyOutboxReadByIdRequestV1(value),
    ))


@pytest.mark.parametrize("filters", (
    (None, None, None),
    ("é" * 128, None, None),
    (None, "scene", None),
    (None, None, "pending_delivery"),
    (None, None, "delivery_in_progress"),
    (None, None, "delivered"),
    (None, None, "failed_retryable"),
    (None, None, "failed_terminal"),
))
def test_wire_list_filters_are_independent(filters: tuple[str | None, str | None, str | None]) -> None:
    """独立 null 与五个精确 state 可按原值回读。

    Args:
        filters: 本次三个独立筛选的原值。
    Returns:
        无。
    Raises:
        AssertionError: 一个筛选值规范字节或读回不同。
    """
    request = HostStoreReplyOutboxListRequestV1(*filters)
    raw = _map((1, "FILTERED_REPLY_OUTBOX", *filters))
    assert encode_host_store_reply_outbox_list_request_v1(request) == raw
    assert decode_host_store_reply_outbox_list_request_v1(raw) == request


@pytest.mark.parametrize("raw", (
    _map((True, "EXACT_DELIVERY_ID", "id")),
    _map((-1, "EXACT_DELIVERY_ID", "id")),
    _map((1, "EXACT_DELIVERY_KEY", " id ")),
    _map((1, "EXACT_DELIVERY_KEY", "é" * 129)),
    _map((1, "ID", "id")),
    _map((1, "EXACT_DELIVERY_ID", True)),
    _map((1, "EXACT_DELIVERY_ID", b"id")),
    _READ_ID[:2] + b"\x18\x01" + _READ_ID[3:],
    _READ_ID[:23] + b"\x61\xff",
    b"\xbf" + _READ_ID[1:] + b"\xff",
    b"\xc0" + _READ_ID,
    _READ_ID + b"\xf6",
    _READ_ID[:22] + b"\x01" + _READ_ID[23:],
    _READ_ID[:22] + b"\x03" + _READ_ID[23:],
    _READ_ID[:1] + b"\xf4" + _READ_ID[2:],
    _READ_ID + bytes(2048 - len(_READ_ID)),
    _READ_ID + bytes(2049 - len(_READ_ID)),
    _LIST,
))
def test_wire_rejects_malformed_read_request(raw: bytes) -> None:
    """拒绝越界、非最短、带标签、坏键及多余数据。

    Args:
        raw: 独立构造的原畸形输入。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝分类发生变化。
    """
    _reject("INVALID_REQUEST", lambda: decode_host_store_reply_outbox_read_request_v1(raw))


@pytest.mark.parametrize("raw", (
    _READ_ID,
    _map((1, "FILTERED_REPLY_OUTBOX", None, None)),
    _map((1, "FILTERED_REPLY_OUTBOX", None, None, None, None)),
    _map((1, "FILTERED_REPLY_OUTBOX", "s1 ", None, None)),
    _map((1, "FILTERED_REPLY_OUTBOX", None, "é" * 129, None)),
    _map((1, "FILTERED_REPLY_OUTBOX", None, None, "PENDING_DELIVERY")),
    _map((1, "FILTERED_REPLY_OUTBOX", None, None, False)),
))
def test_wire_rejects_malformed_list_request(raw: bytes) -> None:
    """LIST 的字段数、筛选标量和枚举为闭集合。

    Args:
        raw: 独立构造的原畸形输入。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝分类发生变化。
    """
    _reject("INVALID_REQUEST", lambda: decode_host_store_reply_outbox_list_request_v1(raw))


def test_wire_request_encoders_reject_wrong_direct_inputs() -> None:
    """直接构造 DTO 的非法值或错误子类型也拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    _reject("INVALID_REQUEST", lambda: encode_host_store_reply_outbox_read_request_v1(
        HostStoreReplyOutboxReadByKeyRequestV1(" id "),
    ))
    _reject("INVALID_REQUEST", lambda: encode_host_store_reply_outbox_list_request_v1(
        HostStoreReplyOutboxListRequestV1(state="unknown"),
    ))

    class ReadSubclass(HostStoreReplyOutboxReadByIdRequestV1):
        """用于验证选择名义类型闭合。"""

    _reject("INVALID_REQUEST", lambda: encode_host_store_reply_outbox_read_request_v1(ReadSubclass("id")))


@pytest.mark.parametrize(("state", "attempts", "error"), (
    ("pending_delivery", 0, None),
    ("delivery_in_progress", 1, None),
    ("delivered", 2**63 - 1, None),
    ("failed_retryable", 1, " detail "),
    ("failed_terminal", 3, "错" * 21_845 + "!"),
))
def test_wire_safe_row_preserves_state_values(state: str, attempts: int, error: str | None) -> None:
    """全部状态、原错误字面值与合法最大计数可回读，无交付 lease。

    Args:
        state: 合法原状态。
        attempts: 该状态允许的原计数。
        error: 活动状态允许的错误值。
    Returns:
        无。
    Raises:
        AssertionError: 原公开行字节或字段发生变化。
    """
    metadata = DeliveryContextV1("web", "target", "thread", "group", "interactive", "chat", "wechat", True)
    row = replace(
        _ROW, delivery_id=" ", state=state, delivery_attempt_count=attempts, last_error_message=error,
        created_at="2026-11-22T01:00:00+01:00", updated_at="2026-11-22T00:30:00Z", metadata=metadata,
    )
    raw, root = _packet((_row_bytes(row),), epoch=2**63 - 1)
    decoded = decode_host_store_reply_outbox_read_response_v1(raw)
    assert decoded == HostStoreReplyOutboxReadResponseV1((row,), root, 2**63 - 1, _HEAD)
    assert encode_host_store_reply_outbox_read_response_v1(decoded) == raw

    absent = replace(row, metadata=DeliveryContextV1())
    missing_context, _ = _packet((_row_bytes(absent),))
    assert decode_host_store_reply_outbox_read_response_v1(missing_context).rows == (absent,)


@pytest.mark.parametrize(("state", "error", "valid_attempts"), (
    ("pending_delivery", None, 0),
    ("delivery_in_progress", None, 1),
    ("delivered", None, 1),
    ("failed_retryable", "synthetic retry", 1),
    ("failed_terminal", "synthetic failure", 1),
))
def test_wire_attempts_zero_iff_pending(state: str, error: str | None, valid_attempts: int) -> None:
    """单读和列表的两种方向都校验状态与次数的等价关系。

    Args:
        state: 五个固定业务状态之一。
        error: 在该状态下合法的错误文本或缺席。
        valid_attempts: 在该状态下合法的次数。
    Returns:
        无。
    Raises:
        AssertionError: 真实编解码结果或固定拒绝分类不同。
    """
    row = replace(_ROW, state=state, last_error_message=error, delivery_attempt_count=valid_attempts)
    good_raw, good_root = _packet((_row_bytes(row),))
    good_read = HostStoreReplyOutboxReadResponseV1((row,), good_root, 1, _HEAD)
    good_list = HostStoreReplyOutboxListResponseV1((row,), good_root, 1, _HEAD)
    assert decode_host_store_reply_outbox_read_response_v1(good_raw) == good_read
    assert decode_host_store_reply_outbox_list_response_v1(good_raw) == good_list
    assert encode_host_store_reply_outbox_read_response_v1(good_read) == good_raw
    assert encode_host_store_reply_outbox_list_response_v1(good_list) == good_raw

    invalid = replace(row, delivery_attempt_count=1 - valid_attempts)
    bad_raw, bad_root = _packet((_row_bytes(invalid),))
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(bad_raw))
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_list_response_v1(bad_raw))
    _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_read_response_v1(
        HostStoreReplyOutboxReadResponseV1((invalid,), bad_root, 1, _HEAD),
    ))
    _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_list_response_v1(
        HostStoreReplyOutboxListResponseV1((invalid,), bad_root, 1, _HEAD),
    ))


@pytest.mark.parametrize("row", (
    replace(_ROW, delivery_id=""),
    replace(_ROW, delivery_key="K1 "),
    replace(_ROW, session_id=" "),
    replace(_ROW, scene_name="需要\x00"),
    replace(_ROW, source_run_id="é" * 129),
    replace(_ROW, reply_content=" "),
    replace(_ROW, reply_content=" padded "),
    replace(_ROW, state="failed"),
    replace(_ROW, delivery_attempt_count=True),
    replace(_ROW, delivery_attempt_count=1),
    replace(_ROW, state="delivered", delivery_attempt_count=-1),
    replace(_ROW, state="delivered", delivery_attempt_count=2**63),
    replace(_ROW, state="failed_retryable"),
    replace(_ROW, state="failed_terminal", last_error_message=" "),
    replace(_ROW, state="failed_terminal", last_error_message="é" * 32_769),
    replace(_ROW, last_error_message="stale"),
    replace(_ROW, created_at="2026-11-22T00:00:00"),
    replace(_ROW, updated_at="2026-11-21T23:59:59Z"),
    replace(_ROW, updated_at="２０２６-11-22T00:00:00Z"),
    replace(_ROW, updated_at="2026-11-31T00:00:00Z"),
    replace(_ROW, metadata=DeliveryContextV1(" web ", None)),
))
def test_wire_rejects_invalid_safe_row(row: ReplyOutboxReadRowV1) -> None:
    """即使独立按坏行重算根，原值、关系及类型的漂移也拒绝。

    Args:
        row: 一个包含非法字段的原公开行。
    Returns:
        无。
    Raises:
        AssertionError: 任一方向漏拒绝。
    """
    raw, root = _packet((_row_bytes(row),))
    response = HostStoreReplyOutboxReadResponseV1((row,), root, 1, _HEAD)
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(raw))
    _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_read_response_v1(response))


@pytest.mark.parametrize("mutation", (
    (0, b"\x61\xff"),
    (1, b"\xf6"),
    (5, b"\xd8\x18\x61a"),
    (7, b"\x18\x00"),
    (8, b"\xf4"),
    (11, b"\xf6"),
    (11, _map(("web", "channel-1", None, None, None, None, None, 0))),
    (11, _map(("web", "channel-1", None, None, None, None, None, False, "lease"))),
    (11, b"\xa8\x00\xa0\x01\x69channel-1\x02\xf6\x03\xf6\x04\xf6\x05\xf6\x06\xf6\x07\xf4"),
    (11, b"\xa8\x00\x63web\x00\x69channel-1\x02\xf6\x03\xf6\x04\xf6\x05\xf6\x06\xf6\x07\xf4"),
))
def test_wire_rejects_noncanonical_nested_rows(mutation: tuple[int, bytes]) -> None:
    """重新封根的非规范行、类型和交付上下文仍拒绝。

    Args:
        mutation: 需要替换的固定键及原畸形值编码。
    Returns:
        无。
    Raises:
        AssertionError: 重新封根后的畸形行未拒绝。
    """
    raw, _ = _packet((_row_bytes(mutation=mutation),))
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(raw))


def test_wire_rejects_extra_lease_field() -> None:
    """第十三字段不得进入独立重算根的 wire。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    row = b"\xad" + _row_bytes()[1:] + _atom(12) + _atom("synthetic-lease")
    raw, _ = _packet((row,))
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(raw))


def test_wire_two_time_keys_and_raw_ids_preserve_order() -> None:
    """验证前两排序键，完整保留三种 SQLite 编码可能产生的相同时间顺序。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    late = "2026-11-22T04:00:00Z"
    early = "2026-11-22T03:00:00Z"
    rows = (
        replace(_ROW, delivery_id="id", created_at=early, updated_at=late),
        replace(_ROW, delivery_id=" id ", updated_at=late),
        *(replace(_ROW, delivery_id=value) for value in (" ", "𐀀", "", "A", "Ā", "é", "e\u0301")),
    )
    raw, root = _packet(tuple(_row_bytes(row) for row in rows))
    observation = HostStoreReplyOutboxListResponseV1(rows, root, 1, _HEAD)
    assert decode_host_store_reply_outbox_list_response_v1(raw) == observation
    assert encode_host_store_reply_outbox_list_response_v1(observation) == raw

    for bad_rows in ((rows[-1], rows[1]), (rows[1], rows[0]), (rows[0], replace(rows[0], delivery_key="other"))):
        bad, bad_root = _packet(tuple(_row_bytes(row) for row in bad_rows))
        _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_list_response_v1(bad))
        _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_list_response_v1(
            HostStoreReplyOutboxListResponseV1(bad_rows, bad_root, 1, _HEAD),
        ))


@pytest.mark.parametrize("raw", (
    _packet((_row_bytes(),), epoch=True)[0],
    _packet((_row_bytes(),), epoch=-1)[0],
    _packet((_row_bytes(),), epoch=2**63)[0],
    _packet((_row_bytes(),), epoch=0)[0],
    _packet((_row_bytes(),), head=bytes(31))[0],
    _packet((_row_bytes(),), root_override=bytes(31))[0],
    _packet((_row_bytes(),), root_override=_ZERO)[0],
    _packet((_row_bytes(),), declared_count=True)[0],
    _packet((_row_bytes(),), declared_count=0)[0],
    _packet((_row_bytes(),), declared_count=-1)[0],
    b"\xa6\x00\xf5" + _ONE[3:],
    _ONE + b"\x00",
    b"\xa7" + _ONE[1:] + b"\x06\xf6",
))
def test_wire_rejects_invalid_response_envelope(raw: bytes) -> None:
    """根、计数、writer 观察及整数/容器形状均闭合。

    Args:
        raw: 独立构造的原畸形输入。
    Returns:
        无。
    Raises:
        AssertionError: 拒绝分类发生变化。
    """
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_list_response_v1(raw))


def test_wire_read_reports_only_zero_or_one_row() -> None:
    """同一合法两行列表不能作为 READ 包交付。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    rows = (_ROW, replace(_ROW, delivery_id="other"))
    raw, root = _packet(tuple(_row_bytes(row) for row in rows))
    assert decode_host_store_reply_outbox_list_response_v1(raw).rows == rows
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(raw))
    _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_read_response_v1(
        HostStoreReplyOutboxReadResponseV1(rows, root, 1, _HEAD),
    ))


def test_wire_response_encoders_reject_wrong_claimed_root_and_writer() -> None:
    """公开 encoder 自行复算声称的根，核原 writer 约束。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    observation = decode_host_store_reply_outbox_list_response_v1(_ONE)
    for bad in (
        replace(observation, rows_root_sha256=_ZERO),
        replace(observation, rows_root_sha256=bytes(31)),
        replace(observation, observed_writer_epoch=0),
        replace(observation, observed_writer_epoch=True),
    ):
        _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_list_response_v1(bad))


def test_wire_list_count_exact_capacity() -> None:
    """实际 4,096 行完整封包可交付，实际第 4,097 行拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    rows = tuple(replace(_ROW, delivery_id=f"delivery-{index}", delivery_key=f"key-{index}") for index in range(4097))
    encoded = tuple(_row_bytes(row) for row in rows)
    raw, root = _packet(encoded[:4096])
    observation = HostStoreReplyOutboxListResponseV1(rows[:4096], root, 1, _HEAD)
    assert decode_host_store_reply_outbox_list_response_v1(raw) == observation
    assert encode_host_store_reply_outbox_list_response_v1(observation) == raw
    overflow, overflow_root = _packet(encoded)
    _reject("INTERNAL_INTEGRITY", lambda: decode_host_store_reply_outbox_list_response_v1(overflow))
    _reject("INTERNAL_INTEGRITY", lambda: encode_host_store_reply_outbox_list_response_v1(
        HostStoreReplyOutboxListResponseV1(rows, overflow_root, 1, _HEAD),
    ))


@pytest.mark.parametrize("delta", (-1, 0, 1))
def test_wire_complete_frame_capacity(delta: int) -> None:
    """独立构造整体 64 MiB 边界，包括尾部根和 writer 观察。

    Args:
        delta: 完整包相对于硬上限的字节差。
    Returns:
        无。
    Raises:
        AssertionError: 独立长度不同或有界编解码规则不符。
    """
    target = (1 << 26) + delta
    single = 1 << 24
    empty = tuple(replace(_ROW, delivery_id=f"id{index}", reply_content="") for index in range(4))
    base, _ = _packet(tuple(_row_bytes(row) for row in empty))
    overhead = len(base) + 4 * (len(_head(3, single)) - len(_head(3, 0)))
    last = target - overhead - 3 * single
    assert 65535 < last < single
    full_text = "a" * single
    rows = tuple(replace(row, reply_content=full_text) for row in empty[:3]) + (
        replace(empty[3], reply_content="b" * last),
    )
    raw, root = _packet(tuple(_row_bytes(row) for row in rows))
    assert len(raw) == target
    observation = HostStoreReplyOutboxListResponseV1(rows, root, 1, _HEAD)
    if delta <= 0:
        assert decode_host_store_reply_outbox_list_response_v1(raw) == observation
        assert encode_host_store_reply_outbox_list_response_v1(observation) == raw
    else:
        _reject("INTERNAL_INTEGRITY", lambda: decode_host_store_reply_outbox_list_response_v1(raw))
        _reject("INTERNAL_INTEGRITY", lambda: encode_host_store_reply_outbox_list_response_v1(observation))


def test_wire_individual_content_limit_is_utf8_bytes() -> None:
    """单字段多字节 UTF-8 超界与完整包限额分别判定。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 本函数核验的合同不符。
    """
    accepted = replace(_ROW, reply_content="答" * 5_592_405 + "!")
    raw, root = _packet((_row_bytes(accepted),))
    observation = HostStoreReplyOutboxReadResponseV1((accepted,), root, 1, _HEAD)
    assert decode_host_store_reply_outbox_read_response_v1(raw) == observation
    assert encode_host_store_reply_outbox_read_response_v1(observation) == raw
    rejected = replace(accepted, reply_content=accepted.reply_content + "x")
    bad, bad_root = _packet((_row_bytes(rejected),))
    _reject("SCHEMA_DRIFT", lambda: decode_host_store_reply_outbox_read_response_v1(bad))
    _reject("SCHEMA_DRIFT", lambda: encode_host_store_reply_outbox_read_response_v1(
        HostStoreReplyOutboxReadResponseV1((rejected,), bad_root, 1, _HEAD),
    ))


workspace = generation.workspace
_startup_authority = generation._startup_authority
native_first_admin = history.native_first_admin
native_workspace = history.native_workspace
legacy = history.legacy
legacy_base = history.legacy_base
legacy_mode = history.legacy_mode
golden = history.golden
_NATIVE_LIMIT_NS = 20_000_000_000
_NATIVE_ENCODINGS = ("UTF-8", "UTF-16le", "UTF-16be")
_NATIVE_LEASE_A = "synthetic-outbox-lease-A:70570700f903b6df"
_NATIVE_LEASE_B = "synthetic-outbox-lease-B:a53d067c77c5faff"
_NATIVE_ROW_SQL = "INSERT INTO main.reply_outbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
_NATIVE_SORT_REFERENCE = (
    "SELECT delivery_id FROM reply_outbox ORDER BY updated_at COLLATE BINARY DESC,created_at COLLATE BINARY DESC,"
    "delivery_id COLLATE BINARY ASC"
)
_NATIVE_MIDDLE = "2026-11-22T01:30:00Z"
_NATIVE_LATE = "2026-11-22T02:00:00Z"
_NATIVE_REPLACE_PAYLOAD = """
from pathlib import Path
import sys
path = Path(sys.argv[1])
old, new = map(bytes.fromhex, sys.argv[2:])
assert len(old) == len(new)
assert not any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm"))
data = path.read_bytes()
assert data.count(old) == 1
path.write_bytes(data.replace(old, new))
"""


@contextmanager
def _native_outbox_stage(root: Path, encoding: str = "UTF-8") -> Iterator[tuple[Path, sqlite3.Connection]]:
    """新建真实 staging SQLite，先建立 generation，再留下 WAL keeper。

    Args:
        root: 本测试专属的实际工作区。
        encoding: SQLite 原生测试编码。
    Yields:
        DB 原路径和当前仅供夹具写入的真实 keeper。
    Raises:
        sqlite3.Error: 真实数据库构建失败。
    """
    path = build_host_store_default_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(run_fixture._create_stage(path, encoding=encoding)):
        pass
    generation._publish(root)
    with history._keeper(path) as keeper:
        yield path, keeper


def _native_insert(
    conn: sqlite3.Connection, row: ReplyOutboxReadRowV1, *,
    lease: str | None = None, metadata_json: str | None = None,
) -> None:
    """把独立测试实体直接写入真实 13 列 SQLite 合成夹具。

    Args:
        conn: 测试持有的写连接。
        row: 测试期望的公开行。
        lease: 仅夹具保存的旧真实凭证文本。
        metadata_json: 可选显式 JSON 变体。
    Returns:
        无。
    Raises:
        sqlite3.Error: 实际写入失败。
    """
    if metadata_json is None:
        metadata_json = json.dumps({
            key: value for key, value in (
                ("delivery_channel", row.metadata.delivery_channel), ("delivery_target", row.metadata.delivery_target),
                ("delivery_thread_id", row.metadata.delivery_thread_id), ("delivery_group_id", row.metadata.delivery_group_id),
                ("interactive_key", row.metadata.interactive_key), ("chat_key", row.metadata.chat_key),
                ("wechat_runtime_identity", row.metadata.wechat_runtime_identity), ("filtered", row.metadata.filtered),
            ) if value is not None
        })
    conn.execute(_NATIVE_ROW_SQL, (
        row.delivery_id, row.delivery_key, row.session_id, row.scene_name, row.source_run_id,
        row.reply_content, row.state, row.delivery_attempt_count, row.last_error_message,
        row.created_at, row.updated_at, metadata_json, lease,
    ))


def _native_read(
    root: Path, request: HostStoreReplyOutboxReadByIdRequestV1 | HostStoreReplyOutboxReadByKeyRequestV1,
    *, deadline: int | None = None,
) -> bytes:
    """经实际固定 READ 入口操作本地工作区。

    Args:
        root: 合成工作区。
        request: 只读选择。
        deadline: 可指定同一单调时钟的界。
    Returns:
        真实 SQLite 读根退出后的完整结果。
    Raises:
        ValueError: 物理根、请求或读取失败。
    """
    return broker._observe_host_store_reply_outbox_read_v1(
        str(root), encode_host_store_reply_outbox_read_request_v1(request),
        deadline_monotonic_ns=monotonic_ns() + _NATIVE_LIMIT_NS if deadline is None else deadline,
    )


def _native_list(
    root: Path, request: HostStoreReplyOutboxListRequestV1 = HostStoreReplyOutboxListRequestV1(),
    *, deadline: int | None = None,
) -> bytes:
    """经实际固定 LIST 入口操作本地工作区。

    Args:
        root: 合成工作区。
        request: 只读筛选。
        deadline: 可指定同一单调时钟的界。
    Returns:
        真实 SQLite 读根退出后的有序结果。
    Raises:
        ValueError: 物理根、请求或读取失败。
    """
    return broker._observe_host_store_reply_outbox_list_v1(
        str(root), encode_host_store_reply_outbox_list_request_v1(request),
        deadline_monotonic_ns=monotonic_ns() + _NATIVE_LIMIT_NS if deadline is None else deadline,
    )


@pytest.mark.parametrize("encoding", _NATIVE_ENCODINGS)
def test_native_outbox_exact_id_filters_states_and_binary_order(workspace: Path, encoding: str) -> None:
    """从三种真实库编码观察同一时期的五态、筛选及原 BINARY 排序。

    Args:
        workspace: 合成隔离工作区。
        encoding: 实际 SQLite 文件编码。
    Returns:
        无。
    Raises:
        AssertionError: 行、排序、上下文、筛选、空结果或原 ID 丢失。
    """
    context = DeliveryContextV1("web", "target", "thread", "group", "interactive", "chat", "wechat", False)
    rows = (
        replace(_ROW, delivery_id="id", delivery_key="by-id", reply_content="普通 ID", created_at=_NATIVE_MIDDLE,
                updated_at=_NATIVE_LATE, metadata=context),
        replace(_ROW, delivery_id=" id ", delivery_key="id", reply_content="有空格 ID", updated_at=_NATIVE_LATE,
                scene_name="alternate", state="delivery_in_progress", delivery_attempt_count=1),
        replace(_ROW, delivery_id=" ", delivery_key="spaces", reply_content="纯空格 ID", session_id="elsewhere",
                state="delivered", delivery_attempt_count=2),
        replace(_ROW, delivery_id="retry", delivery_key="retry-key", state="failed_retryable", delivery_attempt_count=1,
                last_error_message=" synthetic retry ", metadata=DeliveryContextV1()),
        replace(_ROW, delivery_id="fail", delivery_key="fail-key", state="failed_terminal", delivery_attempt_count=3,
                last_error_message="synthetic terminal"),
        *(replace(_ROW, delivery_id=identifier, delivery_key=f"key-{index}")
          for index, identifier in enumerate(("𐀀", "", "Ā", "A"))),
    )
    with _native_outbox_stage(workspace, encoding) as (_, keeper):
        assert keeper.execute("PRAGMA main.encoding").fetchone() == (encoding,)
        for item in rows:
            _native_insert(keeper, item, lease=_NATIVE_LEASE_A if item.state in (
                "delivery_in_progress", "delivered", "failed_terminal",
            ) else None)
        ordered_ids = tuple(row[0] for row in keeper.execute(_NATIVE_SORT_REFERENCE))
        order = tuple(next(row for row in rows if row.delivery_id == key) for key in ordered_ids)
        assert ordered_ids[:2] == ("id", " id ")
        for request in (
            HostStoreReplyOutboxListRequestV1(),
            HostStoreReplyOutboxListRequestV1(session_id="s1"),
            HostStoreReplyOutboxListRequestV1(scene_name="scene"),
            HostStoreReplyOutboxListRequestV1(state="failed_retryable"),
            HostStoreReplyOutboxListRequestV1("s1", "scene", "pending_delivery"),
            HostStoreReplyOutboxListRequestV1("not-found", "scene", "failed_terminal"),
        ):
            matching = tuple(row for row in order if (
                request.session_id in (None, row.session_id) and request.scene_name in (None, row.scene_name)
                and request.state in (None, row.state)
            ))
            expected, _ = _packet(tuple(_row_bytes(row) for row in matching), epoch=0, head=_ZERO)
            assert _native_list(workspace, request) == expected
        observed = decode_host_store_reply_outbox_list_response_v1(_native_list(workspace))
        for row in observed.rows:
            exact = decode_host_store_reply_outbox_read_response_v1(
                _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(row.delivery_id)),
            )
            assert exact.rows == (row,)
        assert decode_host_store_reply_outbox_read_response_v1(
            _native_read(workspace, HostStoreReplyOutboxReadByKeyRequestV1("id")),
        ).rows == (rows[1],)
        assert _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1("missing")) == _EMPTY
        assert _native_read(workspace, HostStoreReplyOutboxReadByKeyRequestV1("missing")) == _EMPTY
        # 原目录约束独立保证 ID 和 key 各自唯一；同文本跨两列仍可分别命中。
        with pytest.raises(sqlite3.IntegrityError):
            _native_insert(keeper, replace(rows[0], delivery_key="different-key"))
        with pytest.raises(sqlite3.IntegrityError):
            _native_insert(keeper, replace(rows[0], delivery_id="different-id"))


def test_native_outbox_distinct_workspace_and_old_id_normalization(workspace: Path) -> None:
    """两个真实工作区同 ID/key 得到各自回复，旧调用入口仍 trim。

    Args:
        workspace: 合成父工作区。
    Returns:
        无。
    Raises:
        AssertionError: 实物路由混入别处或旧接口没有保留原义。
    """
    left, right = workspace / "left", workspace / "right"
    with _native_outbox_stage(left) as (_, writer_left), _native_outbox_stage(right) as (_, writer_right):
        one = replace(_ROW, delivery_id="id", reply_content="左侧")
        two = replace(one, reply_content="右侧")
        _native_insert(writer_left, one)
        _native_insert(writer_right, two)
        for root, row in ((left, one), (right, two)):
            for request in (HostStoreReplyOutboxReadByIdRequestV1("id"), HostStoreReplyOutboxReadByKeyRequestV1("K1")):
                assert decode_host_store_reply_outbox_read_response_v1(_native_read(root, request)).rows == (row,)
            assert decode_host_store_reply_outbox_list_response_v1(_native_list(root)).rows == (row,)

    legacy_path = workspace / "legacy-outbox.sqlite"
    with closing(HostStore(legacy_path)) as old:
        old.initialize_schema()
        _native_insert(old.get_connection(), one)
        _native_insert(old.get_connection(), replace(one, delivery_id=" id ", delivery_key="other", reply_content="原空格"))
        existing = SQLiteReplyOutboxStore(old).get_reply(" id ")
        assert existing is not None and existing.delivery_id == "id" and existing.reply_content == one.reply_content


@pytest.mark.parametrize(("encoding", "invalid_text"), (
    ("UTF-8", bytes.fromhex("ff")), ("UTF-16le", bytes.fromhex("00dc")), ("UTF-16be", bytes.fromhex("dc00")),
))
def test_native_outbox_invalid_original_text_rejects_selected_not_unselected(
    workspace: Path, encoding: str, invalid_text: bytes,
) -> None:
    """严格拒绝三种编码的实际坏 TEXT，只按真实筛选决定集合。

    Args:
        workspace: 合成实际工作区。
        encoding: 实际 SQLite 编码。
        invalid_text: 对应该编码的坏原字节。
    Returns:
        无。
    Raises:
        AssertionError: 定界转码吞掉坏值或筛选跳过坏实体。
    """
    literal = "raw-outbox-text-marker"
    raw = literal.encode(encoding)
    expected_bad = invalid_text + raw[len(invalid_text):]
    with _native_outbox_stage(workspace, encoding) as (path, keeper):
        _native_insert(keeper, _ROW)
        _native_insert(keeper, replace(
            _ROW, delivery_id="bad", delivery_key="bad-key", scene_name="bad-scene", reply_content=literal,
        ))
    # SQLite 的 CAST 会重编码。对完全关闭的合成夹具等宽替换页内 payload，保留目录及存储类。
    subprocess.run((
        sys.executable, "-I", "-S", "-B", "-c", _NATIVE_REPLACE_PAYLOAD, str(path), raw.hex(), expected_bad.hex(),
    ), check=True, capture_output=True, timeout=10)
    with history._keeper(path) as keeper:
        observed = keeper.execute(
            "SELECT typeof(reply_content),CAST(reply_content AS BLOB) FROM reply_outbox WHERE delivery_id='bad'",
        ).fetchone()
        assert observed == ("text", expected_bad)
        assert decode_host_store_reply_outbox_list_response_v1(
            _native_list(workspace, HostStoreReplyOutboxListRequestV1(scene_name="scene")),
        ).rows == (_ROW,)
        _reject("SCHEMA_DRIFT", lambda: _native_list(workspace))
        _reject("SCHEMA_DRIFT", lambda: _native_read(workspace, HostStoreReplyOutboxReadByKeyRequestV1("bad-key")))


@pytest.mark.parametrize("mutation", (
    "lease_id=x'17'", "lease_id='unexpected'", "state='delivered',delivery_attempt_count=1",
    "state='delivered',lease_id='fixture',delivery_attempt_count=0",
    "delivery_attempt_count=1", "delivery_attempt_count=1.5", "delivery_attempt_count=x'01'",
    "state='failed_retryable',delivery_attempt_count=1", "state='failed_retryable',delivery_attempt_count=1,last_error_message=' '",
    "last_error_message='unexpected'", "state='unknown'", "updated_at='bad-time'", "updated_at=x'3132'",
    "updated_at='2026-11-21T00:00:00Z'", "updated_at=printf('%070d',1)",
    """metadata_json='{"filtered":0}'""", """metadata_json='{"delivery_channel":null}'""",
    """metadata_json='{"delivery_channel":"one","delivery_channel":"two"}'""",
    """metadata_json='{"delivery_channel":{}}'""", """metadata_json='{"extra":"value"}'""",
    "delivery_id=printf('%0300d',1)",
))
def test_native_outbox_does_not_hide_invalid_selected_rows(workspace: Path, mutation: str) -> None:
    """固定 catalog 下的坏物理状态不会产生列表前缀或悄然消失。

    Args:
        workspace: 合成实际工作区。
        mutation: 受控的该测试业务坏值。
    Returns:
        无。
    Raises:
        AssertionError: 在选中集合仍含坏实体时返回成功。
    """
    with _native_outbox_stage(workspace) as (path, keeper):
        _native_insert(keeper, _ROW)
        _native_insert(keeper, replace(_ROW, delivery_id="bad", delivery_key="bad-key", session_id="bad-session"))
        keeper.execute("PRAGMA ignore_check_constraints=ON")
        try:
            keeper.execute("UPDATE reply_outbox SET " + mutation + " WHERE delivery_key='bad-key'")
        finally:
            keeper.execute("PRAGMA ignore_check_constraints=OFF")
        _reject("SCHEMA_DRIFT", lambda: _native_read(workspace, HostStoreReplyOutboxReadByKeyRequestV1("bad-key")))
        _reject("SCHEMA_DRIFT", lambda: _native_list(workspace))
        assert decode_host_store_reply_outbox_list_response_v1(
            _native_list(workspace, HostStoreReplyOutboxListRequestV1(session_id="s1")),
        ).rows == (_ROW,)
        assert history._exclusive(path)


_NATIVE_READBACK = """
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json, sqlite3, sys
db = Path(sys.argv[1])
result = {"dirnames": repr(sorted(path.name for path in db.parent.iterdir()))}
for label, path in (
    ("main", db), ("wal", db.with_name(db.name + "-wal")), ("shm", db.with_name(db.name + "-shm")),
    ("generation", db.parent / ".host_store_schema_generation.lock"),
):
    report = path.stat()
    result[label + "_identity"] = repr((report.st_dev, report.st_ino, report.st_mode))
    with path.open("rb") as file:
        result[label + "_sha256"] = sha256(file.read()).hexdigest()
with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, isolation_level=None)) as ro:
    ro.execute("PRAGMA query_only=ON")
    ro.execute("BEGIN")
    names = ro.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name").fetchall()
    for (name,) in names:
        assert name.isascii() and name.replace("_","").isalnum()
        rows = list(ro.execute('SELECT * FROM "' + name + '"'))
        result["table:" + name] = sha256(repr(rows).encode()).hexdigest()
print(json.dumps(result))
"""
_NATIVE_WRITE_ACTIONS = frozenset((
    sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_TEMP_INDEX,
    sqlite3.SQLITE_CREATE_TEMP_TABLE, sqlite3.SQLITE_CREATE_TEMP_TRIGGER, sqlite3.SQLITE_CREATE_TEMP_VIEW,
    sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_CREATE_VIEW, sqlite3.SQLITE_CREATE_VTABLE,
    sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_TEMP_INDEX,
    sqlite3.SQLITE_DROP_TEMP_TABLE, sqlite3.SQLITE_DROP_TEMP_TRIGGER, sqlite3.SQLITE_DROP_TEMP_VIEW,
    sqlite3.SQLITE_DROP_TRIGGER, sqlite3.SQLITE_DROP_VIEW, sqlite3.SQLITE_DROP_VTABLE,
    sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_REINDEX, sqlite3.SQLITE_ANALYZE,
))


def _native_readback(path: Path) -> tuple[dict[str, str], str]:
    """让另一个进程读取各表摘要与源实际文件，避免当前进程关闭原始 SQLite FD。

    Args:
        path: 本次合成物理 DB。
    Returns:
        持久表、实际文件和目录快照，以及分列的易变 SHM 内容摘要。
    Raises:
        subprocess.SubprocessError: 独立读回进程失败。
    """
    observed = subprocess.run((
        sys.executable, "-I", "-S", "-B", "-c", _NATIVE_READBACK, str(path),
    ), check=True, capture_output=True, text=True, timeout=10)
    result: dict[str, str] = json.loads(observed.stdout)
    return result, result.pop("shm_sha256")


def test_native_outbox_authorizer_scope_readback_and_public_lease_boundary(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """真实读根前中后物理和表均稳定，替换 lease 不影响公开字节。

    Args:
        workspace: 合成实际工作区。
        monkeypatch: 在实际只读连接附加原生 authorizer 和观察切点。
        caplog: 捕获组件的实际日志。
    Returns:
        无。
    Raises:
        AssertionError: 读根发出写入、泄漏凭据或可观测数据改变。
    """
    trace: list[str] = []
    write_events: list[int] = []
    during: list[tuple[dict[str, str], str]] = []
    real_connect = sqlite3.connect
    real_lists = broker._list_reply_outbox_v1
    real_reads = broker._read_reply_outbox_v1

    def authorize(action: int, arg1: str | None, arg2: str | None, schema: str | None, trigger: str | None) -> int:
        """记录并拒绝在已读快照中发出的所有 DML 与 DDL。

        Args:
            action: 原生 SQLite 调用类别。
            arg1: 第一可选 SQLite 标识。
            arg2: 第二可选 SQLite 标识。
            schema: 可选数据库名。
            trigger: 可选触发器名。
        Returns:
            原生授权常量。
        Raises:
            无。
        """
        if action in _NATIVE_WRITE_ACTIONS:
            write_events.append(action)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def audited(path: str, *, uri: bool, timeout: float, isolation_level: None) -> sqlite3.Connection:
        """先打开真实只读连接，再由测试观察 SQL 原类别。

        Args:
            path: 原 SQLite URI。
            uri: 使用原 URI。
            timeout: 原零等待参数。
            isolation_level: 原显式事务模式。
        Returns:
            本来会由真实快照建立的原只读连接。
        Raises:
            sqlite3.Error: 真实连接无法建立。
        """
        assert path.endswith("?mode=ro") and uri and timeout == 0
        result = real_connect(path, uri=uri, timeout=timeout, isolation_level=isolation_level)
        result.set_authorizer(authorize)
        result.set_trace_callback(trace.append)
        return result

    with _native_outbox_stage(workspace) as (path, keeper):
        row = replace(_ROW, state="delivered", delivery_attempt_count=1)
        _native_insert(keeper, row, lease=_NATIVE_LEASE_A)

        def inspect_held(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> None:
            """读根仍持有 generation 时，从另外进程观察持久表和文件。

            Args:
                held: 实际本次只读源。
            Returns:
                无。
            Raises:
                AssertionError: 当前未持真实共享栅栏。
            """
            assert held._connection.in_transaction and not history._exclusive(path)
            during.append(_native_readback(path))

        def list_and_check(
            held: broker._HeldHostStoreReceiptHistorySnapshotV1, request: HostStoreReplyOutboxListRequestV1,
        ) -> bytes:
            """调用实际 LIST，再在仍保持原读根时检查只读事实。

            Args:
                held: 本次真实只读源。
                request: 原筛选。
            Returns:
                原完整编码。
            Raises:
                ValueError: 原组件或物理检查失败。
            """
            raw = real_lists(held, request)
            inspect_held(held)
            return raw

        def read_and_check(
            held: broker._HeldHostStoreReceiptHistorySnapshotV1,
            request: HostStoreReplyOutboxReadByIdRequestV1 | HostStoreReplyOutboxReadByKeyRequestV1,
        ) -> bytes:
            """调用实际 READ，再在仍保持原读根时检查只读事实。

            Args:
                held: 本次真实只读源。
                request: 原 ID 或 key。
            Returns:
                原完整编码。
            Raises:
                ValueError: 原组件或物理检查失败。
            """
            raw = real_reads(held, request)
            inspect_held(held)
            return raw

        before, _ = _native_readback(path)
        assert sum(name.startswith("table:") for name in before) == 10
        with monkeypatch.context() as cut:
            cut.setattr(sqlite3, "connect", audited)
            cut.setattr(broker, "_list_reply_outbox_v1", list_and_check)
            cut.setattr(broker, "_read_reply_outbox_v1", read_and_check)
            first_list = _native_list(workspace)
            first_read = _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(row.delivery_id))
        after, _ = _native_readback(path)
        assert len(during) == 2 and all(snapshot == before for snapshot, _ in during) and after == before
        assert history._exclusive(path) and write_events == []

        selection = [stmt for stmt in trace if "FROM main.reply_outbox" in stmt]
        order = next(stmt for stmt in selection if "ORDER BY" in stmt)
        assert "reply_content" not in order and "metadata_json" not in order and "lease_id" not in order
        assert order.startswith("SELECT rowid FROM main.reply_outbox")
        for stmt in selection:
            assert "lease_id" not in stmt.replace("typeof(lease_id)", "")
        witnesses = [stmt for stmt in selection if "typeof(lease_id)" in stmt]
        assert len(witnesses) == 2
        assert all(stmt.startswith("SELECT rowid, typeof(delivery_id)") and "CAST(" not in stmt for stmt in witnesses)
        fields = [stmt for stmt in selection if stmt.startswith("SELECT CAST(")]
        assert len(fields) == 23  # 十项公开非空实体字段分别读两次，排序预检另核三项。
        assert all(stmt.count("CAST(") == 1 and "typeof(" not in stmt and ", " not in stmt for stmt in fields)
        # 另一个原游标活跃时，SQLite trace 可记录未展开绑定的语句。
        assert all(stmt.partition(" FROM ")[2] in (
            "main.reply_outbox WHERE rowid=?", "main.reply_outbox WHERE rowid=1",
        ) for stmt in fields)
        assert any(stmt.endswith("WHERE rowid=1") for stmt in fields)
        assert selection.index(order) > selection.index(fields[2])

        keeper.execute("UPDATE reply_outbox SET lease_id=?", (_NATIVE_LEASE_B,))
        assert _native_list(workspace) == first_list
        assert _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(row.delivery_id)) == first_read
        for sentinel in (_NATIVE_LEASE_A, _NATIVE_LEASE_B):
            assert sentinel not in "\n".join(trace) and sentinel not in caplog.text
            assert sentinel.encode() not in first_read and sentinel.encode() not in first_list


def test_native_outbox_w19_and_rows_are_one_wal_snapshot(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """独立连接原子发布合成 W19 及新回复，已取得快照不混搭。

    Args:
        workspace: 合成实际工作区。
        monkeypatch: 仅标记真实读根开始后的实际写入切点。
    Returns:
        无。
    Raises:
        AssertionError: 同次回读混合了旧 W19 与新实体或反之。
    """
    old_row = _ROW
    new_row = replace(_ROW, reply_content="更新之后")
    old_head, new_head = bytes.fromhex("11" * 32), _HEAD
    real_begin = broker._begin_receipt_history_v1
    with _native_outbox_stage(workspace) as (path, keeper):
        keeper.execute("BEGIN IMMEDIATE")
        try:
            run_fixture._set_writer_fixture(keeper, 1, old_head.hex())
            _native_insert(keeper, old_row)
            keeper.commit()
        except sqlite3.Error:
            keeper.rollback()
            raise

        def begin_and_interleave(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> None:
            """实际原快照取得 W19 后，由第二个 SQLite 连接真实提交。

            Args:
                held: 本次已经进入的真实原物理范围。
            Returns:
                无。
            Raises:
                sqlite3.Error: 合成变更无法原子提交。
            """
            real_begin(held)
            assert held.writer.writer_epoch == 1 and held.writer.receipt_chain_head_sha256 == old_head
            with closing(sqlite3.connect(path, isolation_level=None)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                run_fixture._set_writer_fixture(writer, 2, new_head.hex())
                writer.execute("UPDATE reply_outbox SET reply_content=?", (new_row.reply_content,))
                writer.commit()

        with monkeypatch.context() as cut:
            cut.setattr(broker, "_begin_receipt_history_v1", begin_and_interleave)
            assert _native_list(workspace) == _packet((_row_bytes(old_row),), head=old_head)[0]
        expected, _ = _packet((_row_bytes(new_row),), epoch=2, head=new_head)
        assert _native_list(workspace) == expected


def test_native_outbox_rotating_after_actual_first_prepare(native_first_admin: first_admin._NativeFirstAdmin) -> None:
    """真实首段 PREPARE 提交后仍可观察本地 outbox 和同一次 W19。

    Args:
        native_first_admin: 真实原 first admin 的合成专有工作区。
    Returns:
        无。
    Raises:
        AssertionError: ROTATING 本地观察与实际提交状态不同。
    """
    owner, identity = admin._parent(native_first_admin)
    admin._step(owner, identity, 1)
    root = native_first_admin.inputs.workspace
    path = native_first_admin.inputs.maintenance.canonical_db_path
    with history._keeper(path) as keeper:
        first_admin._begin_admin_fixture(keeper)
        before = first_admin._writer(keeper)
        (initialized,) = first_admin._load_rotation_rows(keeper, before.activation_manifest_sha256)
        actual = broker._persist_host_store_first_segment_rotation_prepare_v1(
            keeper, first_admin._rotation_sample(before), expected_initialization=initialized,
        )
        keeper.commit()
        state = first_admin._writer(keeper)
        assert state.receipt_rotation_state == "ROTATING"
        previous = history._s2_history_contents(keeper)
        ids = tuple(row[0] for row in keeper.execute(_NATIVE_SORT_REFERENCE))
        observed = decode_host_store_reply_outbox_list_response_v1(_native_list(root))
        assert tuple(row.delivery_id for row in observed.rows) == ids
        assert (observed.observed_writer_epoch, observed.observed_writer_root_sha256) == (
            state.writer_epoch, state.receipt_chain_head_sha256,
        )
        raw = _native_read(root, HostStoreReplyOutboxReadByIdRequestV1("missing"))
        assert raw == _packet((), epoch=state.writer_epoch, head=state.receipt_chain_head_sha256)[0]
        assert first_admin._load_rotation_rows(keeper, before.activation_manifest_sha256) == (initialized, actual)
        assert history._s2_history_contents(keeper) == previous


def test_native_outbox_invalid_request_opens_no_sqlite(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """两个实际组件固定选 decoder，坏请求不触及 SQLite。

    Args:
        workspace: 合成测试根，无任何需要打开的业务 DB。
        monkeypatch: 记录意外 SQLite 连接尝试。
    Returns:
        无。
    Raises:
        AssertionError: 错 op、超长或坏请求启动了 SQLite。
    """
    calls: list[str] = []

    def unexpected(path: str, *, uri: bool, timeout: float, isolation_level: None) -> sqlite3.Connection:
        """如果错误请求进入 SQLite，记录连接企图。

        Args:
            path: 意外的 SQLite URI。
            uri: URI 模式。
            timeout: 原连接超时。
            isolation_level: 原事务模式。
        Returns:
            无正常返回。
        Raises:
            AssertionError: 意外进入 SQLite。
        """
        calls.append(path)
        raise AssertionError("invalid request opened SQLite")

    monkeypatch.setattr(sqlite3, "connect", unexpected)
    for entry, raw in (
        (broker._observe_host_store_reply_outbox_read_v1, _LIST),
        (broker._observe_host_store_reply_outbox_list_v1, _READ_RAW_ID),
        (broker._observe_host_store_reply_outbox_read_v1, _READ_ID + bytes(2048)),
        (broker._observe_host_store_reply_outbox_list_v1, b""),
    ):
        _reject("INVALID_REQUEST", lambda: entry(str(workspace), raw, deadline_monotonic_ns=monotonic_ns() + _NATIVE_LIMIT_NS))
    assert calls == []


def test_native_outbox_missing_sidecars_prevent_sqlite(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实 WAL/SHM 缺席在打开 SQL 前拒绝。

    Args:
        workspace: 合成工作区。
        monkeypatch: 若越过文件检查则记录意外连接。
    Returns:
        无。
    Raises:
        AssertionError: 文件条件失效后仍打开 SQLite。
    """
    with _native_outbox_stage(workspace) as (path, _):
        pass
    assert not any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm"))

    def refused() -> None:
        """只要进入 SQLite 即说明物理先决条件失效。

        Args:
            无。
        Returns:
            无正常返回。
        Raises:
            AssertionError: 意外尝试连接 SQLite。
        """
        raise AssertionError("missing sidecar opened SQLite")

    monkeypatch.setattr(sqlite3, "connect", refused)
    with pytest.raises(receipt_files._HostStoreReceiptHistoryIntegrityError):
        _native_list(workspace)
    assert history._exclusive(path)


_NATIVE_GENERATION_HOLD = """
import fcntl, os, sys
from pathlib import Path
lock = Path(sys.argv[1]).parent / ".host_store_schema_generation.lock"
fd = os.open(lock, os.O_RDWR | os.O_NOFOLLOW)
fcntl.flock(fd, fcntl.LOCK_EX)
print("held", flush=True)
sys.stdin.readline()
os.close(fd)
"""


def test_native_outbox_real_generation_lock_denies_busy(workspace: Path) -> None:
    """另一个进程持实际独占栅栏，两个入口期限内均拒绝。

    Args:
        workspace: 合成工作区。
    Returns:
        无。
    Raises:
        AssertionError: 独占锁下暴露实体或锁未释放。
    """
    with _native_outbox_stage(workspace) as (path, keeper):
        _native_insert(keeper, _ROW)
        with history._child(_NATIVE_GENERATION_HOLD, path) as blocker:
            assert history._line(blocker) == "held"
            with pytest.raises(receipt_files._HostStoreReceiptHistoryBusyError) as error:
                _native_list(workspace, deadline=monotonic_ns() + 250_000_000)
            assert error.value.reason in ("LOCK_CONTENDED", "DEADLINE")
        assert history._exclusive(path)
        assert decode_host_store_reply_outbox_list_response_v1(_native_list(workspace)).rows == (_ROW,)


@pytest.mark.parametrize("failure", ("deadline", "sidecar_drift"))
@pytest.mark.parametrize("domain_error", (False, True))
def test_native_outbox_actual_exit_fault_has_priority(
    workspace: Path, failure: str, domain_error: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实物理退出晚到或文件漂移时均不交付成功或掩盖错误。

    Args:
        workspace: 合成实际工作区。
        failure: 在原物理退出的真实测试故障。
        domain_error: 退出前业务体是否已经识别出合法分类。
        monkeypatch: 设置原 inspector 生命周期的确定性故障切点。
    Returns:
        无。
    Raises:
        AssertionError: 原退出错误被业务结果或分类覆盖。
    """
    actual_finish = receipt_files._ReceiptHistoryInspectorV1.finish
    completed: list[bool] = []
    with _native_outbox_stage(workspace) as (path, keeper):
        _native_insert(keeper, _ROW)
        if domain_error:
            keeper.execute("UPDATE reply_outbox SET metadata_json='{\"filtered\":null}'")
        deadline = monotonic_ns() + 1_000_000_000
        wal = path.with_name(path.name + "-wal")
        moved = path.with_name("outbox-wal-drift-fixture")

        def finish(inspector: receipt_files._ReceiptHistoryInspectorV1) -> None:
            """在实际关闭 SQLite 之后移动 fixture WAL 或等待跨过原截止。

            Args:
                inspector: 原已启动子进程的实际 inspector。
            Returns:
                无。
            Raises:
                ValueError: 原真实文件检查失败。
            """
            completed.append(True)
            if failure == "sidecar_drift":
                wal.rename(moved)
                actual_finish(inspector)
            else:
                actual_finish(inspector)
                assert inspector._proc.returncode == 0 and monotonic_ns() < deadline
                sleep(max((deadline - monotonic_ns()) / 1_000_000_000, 0) + 0.02)

        with monkeypatch.context() as cut:
            cut.setattr(receipt_files._ReceiptHistoryInspectorV1, "finish", finish)
            if failure == "sidecar_drift":
                try:
                    with pytest.raises(receipt_files._HostStoreReceiptHistoryIntegrityError):
                        _native_list(workspace, deadline=deadline)
                    assert moved.is_file() and not wal.exists()
                finally:
                    if moved.exists():
                        moved.rename(wal)
            else:
                with pytest.raises(receipt_files._HostStoreReceiptHistoryBusyError) as error:
                    _native_list(workspace, deadline=deadline)
                assert error.value.reason == "DEADLINE"
        assert completed == [True] and history._exclusive(path)
        if domain_error:
            _reject("SCHEMA_DRIFT", lambda: _native_list(workspace))
        else:
            assert decode_host_store_reply_outbox_list_response_v1(_native_list(workspace)).rows == (_ROW,)


@pytest.mark.parametrize(("encoding", "overrun_native"), (("UTF-8", True), ("UTF-16le", False), ("UTF-16be", False)))
def test_native_outbox_text_width_is_checked_at_physical_and_wire_boundaries(
    workspace: Path, encoding: str, overrun_native: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """证明超宽字段不会作为无界 BLOB 物化，合法 native 宽也严格复测 UTF-8。

    Args:
        workspace: 合成 DB 根。
        encoding: 实际 SQLite 编码。
        overrun_native: 该数据是否首先超过原 SQLite 物化边界。
        monkeypatch: 观察实际 SQL 驱动交还的列形状。
    Returns:
        无。
    Raises:
        AssertionError: 宽度限制漏掉，或 SQLite 将越限 payload 交给 Python。
    """
    maximum = 1 << 24
    too_wide = "a" * (maximum + 1) if overrun_native else "答" * (maximum // 3 + 1)
    real_read = broker._read_physical_texts
    sightings: list[int] = []

    def observe(
        row: broker._PhysicalRow, columns: tuple[broker._TextColumn, ...], native_encoding: broker._NativeEncoding,
        *, nullable_indexes: frozenset[int], native_caps: dict[str, int] | None = None,
    ) -> tuple[str | None, ...]:
        """检查实际受限 SQLite SELECT 交付的原字节，再调用原严格投影。

        Args:
            row: 当前单列的真实存储类型、原宽度与 bytes。
            columns: 此次测试会检查公开正文的固定列。
            native_encoding: 原生库编码。
            nullable_indexes: 原读取的可空位置。
            native_caps: 独立的原生尺寸限制。
        Returns:
            原物理 TEXT 严格解码的结果。
        Raises:
            HostStoreOperationReadError: 原值不满足 UTF-8 宽度。
        """
        if columns == (("reply_content", maximum),):
            storage, width, raw = row
            assert storage == "text" and type(width) is int and type(raw) is bytes
            assert not overrun_native and width == 2 * len(too_wide) == len(raw)
            sightings.append(width)
        return real_read(row, columns, native_encoding, nullable_indexes=nullable_indexes, native_caps=native_caps)

    with _native_outbox_stage(workspace, encoding) as (_, keeper):
        _native_insert(keeper, replace(_ROW, reply_content=too_wide))
        monkeypatch.setattr(broker, "_read_physical_texts", observe)
        _reject("SCHEMA_DRIFT", lambda: _native_list(workspace))
        _reject("SCHEMA_DRIFT", lambda: _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(_ROW.delivery_id)))
        assert len(sightings) == (0 if overrun_native else 2)


def test_native_outbox_actual_list_count_capacity(workspace: Path) -> None:
    """真实 SQL 4,096 精确成功，4,097 拒绝而不交付列表前缀。

    Args:
        workspace: 合成局部工作区。
    Returns:
        无。
    Raises:
        AssertionError: 容量、根或选择结果失配。
    """
    rows = tuple(replace(_ROW, delivery_id=f"id{index:05}", delivery_key=f"key{index:05}") for index in range(4097))
    with _native_outbox_stage(workspace) as (path, keeper):
        keeper.execute("BEGIN IMMEDIATE")
        for row in rows[:-1]:
            _native_insert(keeper, row)
        keeper.commit()
        expected = _packet(tuple(_row_bytes(row) for row in rows[:-1]), epoch=0, head=_ZERO)[0]
        assert _native_list(workspace, deadline=monotonic_ns() + 60_000_000_000) == expected
        _native_insert(keeper, rows[-1])
        _reject("INTERNAL_INTEGRITY", lambda: _native_list(workspace))
        assert history._exclusive(path)


@pytest.mark.parametrize("delta", (-1, 0, 1))
def test_native_outbox_actual_full_response_capacity(workspace: Path, delta: int) -> None:
    """从四条实际大实体读回完整 64 MiB 界及超界无部分响应。

    Args:
        workspace: 合成局部工作区。
        delta: 相对于含 footer 的完整包硬上限的字节差。
    Returns:
        无。
    Raises:
        AssertionError: 整包预算、重算根、读取顺序或独占清理不成立。
    """
    size = (1 << 26) + delta
    per_text = 1 << 24
    bases = tuple(replace(_ROW, delivery_id=f"cap{index}", delivery_key=f"capacity-key{index}", reply_content="")
                  for index in range(4))
    empty_shape = _packet(tuple(_row_bytes(row) for row in bases), epoch=0, head=_ZERO)[0]
    overhead = len(empty_shape) + 4 * (len(_head(3, per_text)) - len(_head(3, 0)))
    final = size - overhead - per_text * 3
    assert 65535 < final < per_text
    payloads = ("a" * per_text, "b" * per_text, "c" * per_text, "d" * final)
    rows = tuple(replace(row, reply_content=payload) for row, payload in zip(bases, payloads, strict=True))
    expected = _packet(tuple(_row_bytes(row) for row in rows), epoch=0, head=_ZERO)[0]
    assert len(expected) == size
    with _native_outbox_stage(workspace) as (path, keeper):
        keeper.execute("BEGIN IMMEDIATE")
        for row in reversed(rows):
            _native_insert(keeper, row)
        keeper.commit()
        assert keeper.execute("SELECT count(*) FROM reply_outbox").fetchone() == (4,)
        if delta > 0:
            _reject("INTERNAL_INTEGRITY", lambda: _native_list(workspace))
        else:
            assert _native_list(workspace) == expected
        assert history._exclusive(path)


def test_registration_outbox_members_reach_the_fixed_components(workspace: Path) -> None:
    """将候选目录中的两项与真实只读入口及各自的独立原包核对。

    Args:
        workspace: 私有合成工作区。
    Returns:
        无。
    Raises:
        AssertionError: 固定组件未交付完整公开字节或目录成员失配。
    """
    operation_ids = ("REPLY_OUTBOX_READ_V1", "REPLY_OUTBOX_LIST_V1")
    assert tuple(operation for operation in contract._COMPILED_READ_IDS if operation in operation_ids) == operation_ids
    assert not set(operation_ids).intersection(contract.missing_host_store_v3_operation_ids_v1())
    row = replace(_ROW, delivery_id=" id ", state="delivered", delivery_attempt_count=1)
    expected = _packet((_row_bytes(row),), epoch=0, head=_ZERO)[0]
    with _native_outbox_stage(workspace) as (path, keeper):
        _native_insert(keeper, row, lease=_NATIVE_LEASE_A)
        read_raw = _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(" id "))
        list_raw = _native_list(workspace, HostStoreReplyOutboxListRequestV1(state="delivered"))
        assert read_raw == list_raw == expected
        assert _NATIVE_LEASE_A.encode() not in read_raw and history._exclusive(path)


@pytest.mark.parametrize("encoding", _NATIVE_ENCODINGS)
def test_native_outbox_signed_rowid_keeps_exact_time_cap_and_raw_text(workspace: Path, encoding: str) -> None:
    """三种编码从真实完整 signed rowid 回读原值，时间字段支持 native 精确上界。

    Args:
        workspace: 合成物理工作区。
        encoding: SQLite 实际编码。
    Returns:
        无。
    Raises:
        AssertionError: rowid 或原 TEXT 字节边界悄然变更。
    """
    stamp = "2026-11-22T00:00:00.123456+00:00"
    signs = (-(1 << 63), 0, (1 << 63) - 1)
    assert len(stamp.encode()) == 32
    rows = tuple(
        replace(_ROW, delivery_id=identifier, delivery_key=f"signed-{index}", created_at=stamp, updated_at=stamp,
                reply_content="正文\x00𐀀")
        for index, identifier in enumerate(("𐀀", "", " id "))
    )
    with _native_outbox_stage(workspace, encoding) as (_, keeper):
        for rowid, row in zip(signs, rows, strict=True):
            _native_insert(keeper, row)
            keeper.execute("UPDATE reply_outbox SET rowid=? WHERE delivery_key=?", (rowid, row.delivery_key))
        assert tuple(row[0] for row in keeper.execute("SELECT rowid FROM reply_outbox ORDER BY rowid")) == signs
        for record in rows:
            expected = _packet((_row_bytes(record),), epoch=0, head=_ZERO)[0]
            assert _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(record.delivery_id)) == expected
        chosen = tuple(row[0] for row in keeper.execute(_NATIVE_SORT_REFERENCE))
        wanted = tuple(next(row for row in rows if row.delivery_id == key) for key in chosen)
        assert _native_list(workspace) == _packet(tuple(_row_bytes(row) for row in wanted), epoch=0, head=_ZERO)[0]


def test_native_outbox_two_width_limits_do_not_apply_to_whole_row(workspace: Path) -> None:
    """同一行的两个真实 16 MiB 合法列可共存，小列保留自己的宽度。

    Args:
        workspace: 合成物理工作区。
    Returns:
        无。
    Raises:
        AssertionError: 某字段的原生限额误拒同一行的合法邻列。
    """
    cap = 1 << 24
    body = "x" * cap
    metadata_json = "{}" + " " * (cap - 2)
    row = replace(_ROW, reply_content=body, metadata=DeliveryContextV1())
    expected = _packet((_row_bytes(row),), epoch=0, head=_ZERO)[0]
    with _native_outbox_stage(workspace) as (_, keeper):
        _native_insert(keeper, row, metadata_json=metadata_json)
        assert keeper.execute(
            "SELECT length(CAST(reply_content AS BLOB)), length(CAST(metadata_json AS BLOB)) FROM reply_outbox",
        ).fetchone() == (cap, cap)
        assert _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(row.delivery_id)) == expected
        assert _native_list(workspace) == expected


@pytest.mark.parametrize("sort_column", ("delivery_id", "created_at", "updated_at"))
def test_native_outbox_overwide_sort_keys_never_enter_sqlite_sort(
    workspace: Path, sort_column: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """只有原选择集的三项窄键全部核实后才运行真实原生 ORDER BY。

    Args:
        workspace: 合成物理工作区。
        sort_column: 超过本列 native cap 的真实排序字段。
        monkeypatch: 在原连接附加 native SQLite trace。
    Returns:
        无。
    Raises:
        AssertionError: 已选超宽键仍进入排序，或排除行改变结果。
    """
    actual_connect = sqlite3.connect
    trace: list[str] = []

    def audited(path: str, *, uri: bool, timeout: float, isolation_level: None) -> sqlite3.Connection:
        """在真实 RO 连接上观测将被执行的原语句。

        Args:
            path: 本入口的实际 SQLite URI。
            uri: 实际 URI 标记。
            timeout: 原 SQLite 等待设置。
            isolation_level: 原显式事务设置。
        Returns:
            仍由实际 S1 生命周期管理的真实连接。
        Raises:
            sqlite3.Error: 原 native 连接失败。
        """
        conn = actual_connect(path, uri=uri, timeout=timeout, isolation_level=isolation_level)
        conn.set_trace_callback(trace.append)
        return conn

    with _native_outbox_stage(workspace) as (_, keeper):
        _native_insert(keeper, _ROW)
        bad = replace(_ROW, delivery_id="oversized", delivery_key="bad-key", session_id="excluded")
        _native_insert(keeper, bad)
        cap = 256 if sort_column == "delivery_id" else 32
        keeper.execute(f"UPDATE reply_outbox SET {sort_column}=? WHERE delivery_key=?", ("9" * (cap + 1), "bad-key"))
        monkeypatch.setattr(sqlite3, "connect", audited)
        _reject("SCHEMA_DRIFT", lambda: _native_list(workspace))
        emitted = [stmt for stmt in trace if "FROM main.reply_outbox" in stmt]
        assert not any("ORDER BY" in stmt for stmt in emitted)
        assert any(stmt.startswith(f"SELECT CAST({sort_column} AS BLOB)") for stmt in emitted)
        trace.clear()
        request = HostStoreReplyOutboxListRequestV1(session_id="s1")
        assert decode_host_store_reply_outbox_list_response_v1(_native_list(workspace, request)).rows == (_ROW,)
        emitted = [stmt for stmt in trace if "FROM main.reply_outbox" in stmt]
        assert any("ORDER BY" in stmt for stmt in emitted)


class _NativeOutboxLimitFaultConnection(sqlite3.Connection):
    """在真实 SQLite 连接的限额恢复点模拟一次物理恢复失败。"""

    fail_restore_from: int | None = None
    failed_restore = False

    def setlimit(self, category: int, limit: int, /) -> int:
        """只阻止受测恢复动作，其余动作调用原生 SQLite。

        Args:
            category: 原 SQLite 限额类别。
            limit: 本次实际申请的上限。
        Returns:
            修改前的实际限制。
        Raises:
            sqlite3.Error: 原 SQLite 操作失败。
        """
        previous = self.getlimit(category)
        if category == sqlite3.SQLITE_LIMIT_LENGTH and self.fail_restore_from == previous and limit > previous:
            self.failed_restore = True
            return previous
        return super().setlimit(category, limit)


@pytest.mark.parametrize("scenario", ("selected_width", "environment", "sqlite_auth", "restore"))
def test_native_outbox_scoped_limit_restores_or_keeps_physical_error_priority(
    workspace: Path, scenario: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实范围与其他原生故障优先，确认单字段读取前后原限额。

    Args:
        workspace: 合成物理工作区。
        scenario: 读出宽度错误、环境限额、其他 SQLite 错误或恢复失败。
        monkeypatch: 在原 SQLite 读根装配受控原生测试条件。
    Returns:
        无。
    Raises:
        AssertionError: 限额被错误提升、恢复错误变业务诊断，或读失败后仍持锁。
    """
    category = sqlite3.SQLITE_LIMIT_LENGTH
    content_cap = 1 << 24
    environment_limit = 4096
    real_connect = sqlite3.connect
    real_begins = broker._begin_receipt_history_v1
    real_close = broker._history_close_sqlite_v1
    baseline: list[int] = []
    at_cleanup: list[int] = []
    opened: list[_NativeOutboxLimitFaultConnection] = []

    def audited(path: str, *, uri: bool, timeout: float, isolation_level: None) -> sqlite3.Connection:
        """构造真正的 SQLite 只读连接，用于实际恢复检查。

        Args:
            path: 原真只读连接 URI。
            uri: 实际 URI 模式。
            timeout: 原零等待。
            isolation_level: 原显式事务模式。
        Returns:
            真实 SQLite 连接。
        Raises:
            sqlite3.Error: 原生连接本身失败。
        """
        conn = real_connect(path, uri=uri, timeout=timeout, isolation_level=isolation_level,
                            factory=_NativeOutboxLimitFaultConnection)
        opened.append(conn)
        return conn

    def begin(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> None:
        """先建立原生产快照，再布置已确认的异常来源。

        Args:
            held: 当前原物理只读快照。
        Returns:
            无。
        Raises:
            sqlite3.Error: 原 SQLite 快照失败。
        """
        real_begins(held)
        conn = opened[-1]
        if scenario == "environment":
            conn.setlimit(category, environment_limit)
        baseline.append(conn.getlimit(category))
        if scenario == "restore":
            conn.fail_restore_from = content_cap
        elif scenario == "sqlite_auth":
            def authorize(action: int, table: str | None, _field: str | None,
                          _database: str | None, _trigger: str | None) -> int:
                """仅在真实低限额 SELECT 时让 SQLite 自身报授权错误。

                Args:
                    action: SQLite 原生动作。
                    table: 原表名。
                    _field: 原列名。
                    _database: 原数据库名。
                    _trigger: 原触发器名。
                Returns:
                    原 authorizer 判定。
                Raises:
                    无。
                """
                if action == sqlite3.SQLITE_READ and table == "reply_outbox" and conn.getlimit(category) < baseline[-1]:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorize)

    def close(held: broker._HeldHostStoreReceiptHistorySnapshotV1) -> bool:
        """记录原 owner 收尾前的真实连接限额。

        Args:
            held: 正在正常清理的原 SQLite 读根。
        Returns:
            真实 S1 的清理证明结果。
        Raises:
            无。原 owner 统一分类清理失败。
        """
        at_cleanup.append(held._connection.getlimit(category))
        return real_close(held)

    with _native_outbox_stage(workspace) as (path, keeper):
        if scenario in ("selected_width", "restore"):
            content = "x" * (content_cap + 1)
        elif scenario == "environment":
            content = "x" * (environment_limit + 1)
        else:
            content = "normal"
        _native_insert(keeper, replace(_ROW, reply_content=content))
        with monkeypatch.context() as cut:
            cut.setattr(sqlite3, "connect", audited)
            cut.setattr(broker, "_begin_receipt_history_v1", begin)
            cut.setattr(broker, "_history_close_sqlite_v1", close)
            if scenario == "selected_width":
                _reject("SCHEMA_DRIFT", lambda: _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(_ROW.delivery_id)))
            else:
                with pytest.raises(receipt_files._HostStoreReceiptHistoryIntegrityError):
                    _native_read(workspace, HostStoreReplyOutboxReadByIdRequestV1(_ROW.delivery_id))
        assert len(baseline) == len(at_cleanup) == len(opened) == 1
        assert history._exclusive(path)
        if scenario == "restore":
            assert opened[0].failed_restore and at_cleanup == [content_cap]
        else:
            assert not opened[0].failed_restore and at_cleanup == baseline
