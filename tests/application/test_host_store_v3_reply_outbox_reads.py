"""出站回复只读 wire 的合成字面量与独立字节验证。"""

from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256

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
