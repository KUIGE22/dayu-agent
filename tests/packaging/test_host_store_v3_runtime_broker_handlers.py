"""复核 ordinal 1 不可变前像及独立父端连接状态，不接触真实事务。"""

import copy
import os
import pickle
import socket
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import FrozenInstanceError, astuple, dataclass, fields, replace
from hashlib import sha256
from struct import Struct
from typing import Literal, cast

import pytest

from dayu.contracts.host_store_v3_cutover_first_frame import HostStoreCutoverChallengeV1
from dayu.contracts.official_launcher_evidence import HostStoreQuiescenceCancellationV1
from dayu.host import host_store_v3_cutover_protocol as outer
from dayu.host.host_store_v3_operation_contracts import (
    HostStoreAdminInitializeRequestV1,
    HostStoreAdminInitializedResultV1,
    _host_store_admin_initialize_semantic_key_v1,
    encode_host_store_admin_initialize_request_v1,
    encode_host_store_admin_initialized_result_v1,
)
from dayu.packaging.host_store_v3 import runtime_broker_handlers as broker
from tests.application import test_host_store_v3_cutover_protocol as outer_fixture

pytestmark = pytest.mark.unit

_INVALID = "^HOST_STORE_ADMIN_CONNECTION_CAPABILITY_INVALID$"
_SEQUENCE = "^HOST_STORE_CUTOVER_EXECUTION_SEQUENCE_INVALID$"
_I64_MAX = (1 << 63) - 1
_ZERO = bytes(32)
_EXECUTION = b"\x11" * 16
_BOOT = b"\x22" * 16
_CONNECTION = b"\x33" * 16
_BUILD = b"\x44" * 32
_INIT_M = b"\x55" * 32
_POST_TRANSFORM_M = b"\x56" * 32
_SCOPE = b"\x60" * 32
_PREPARED = b"\x61" * 32
_P = b"\x62" * 32
_NONCE = sha256(b"\x88" * 32).digest()
_ISSUED = 1_000_001
_EXPIRES = 301_000_001
_REQUEST_HASH = b"\x66" * 32
_OLD_RECEIPT = b"\xa1" * 32
_OLD_CAPABILITY = b"\xa2" * 32
_OLD_NONCE = b"\xa3" * 32
_TRANSFORM_RECEIPT = b"\xb1" * 32
_TRANSFORM_RESULT = b"\xb2" * 32
_Scalar = int | bytes | str | bool
_RECORD_FIELDS = (
    "schema", "cutover_execution_id", "broker_boot_id", "endpoint_generation", "connection_id",
    "authenticated_peer_class", "unit_label", "unit_build_sha256", "admin_sequence_ordinal", "operation_id",
    "purpose_code", "capability_code", "prior_stage_result_sha256", "prior_receipt_ordinal", "prior_receipt_sha256",
    "prior_transform_bitmap", "expected_post_transform_bitmap", "pre_static_activation_sha256", "post_static_activation_sha256",
    "canonical_request_sha256", "capability_id", "capability_sha256", "nonce_sha256", "issued_monotonic_us",
    "expires_monotonic_us", "consumed",
)


def _head(major: int, value: int) -> bytes:
    """独立复核确定性 CBOR 头，不调用产品 codec。

    Args:
        major: 大类。
        value: 无符号头值。
    Returns:
        最短头字节。
    Raises:
        AssertionError: 超出合成向量范围。
    """
    if value < 24:
        return bytes((major * 32 + value,))
    for code, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if value < 256 ** width:
            return bytes((major * 32 + code,)) + value.to_bytes(width, "big")
    raise AssertionError("fixture CBOR integer overflow")


def _scalar(value: _Scalar) -> bytes:
    """以独立规则编码规范标量。

    Args:
        value: 合成向量的 UTF-8、bstr、uint 或 false。
    Returns:
        确定性原字节。
    Raises:
        AssertionError: 向量值超出测例。
    """
    if type(value) is bool:
        return bytes((0xF5 if value else 0xF4,))
    if type(value) is int:
        return _head(0, value)
    if isinstance(value, str):
        raw = value.encode("ascii")
        return _head(3, len(raw)) + raw
    assert isinstance(value, bytes)
    return _head(2, len(value)) + value


def _frame_digest(domain: bytes, raw: bytes) -> bytes:
    """独立计算域和长度散列。

    Args:
        domain: 不带 NUL 的固定域。
        raw: 正在核对的原字节。
    Returns:
        32字节摘要。
    Raises:
        无。
    """
    return sha256(domain + bytes(1) + len(raw).to_bytes(8, "big") + raw).digest()


def _seal(record: broker.HostStoreAdminOneShotCapabilityV2) -> broker.HostStoreAdminOneShotCapabilityV2:
    """由独立散列构造合成待核记录，不调用产品能力函数。

    Args:
        record: 各原字段尚未附自身摘要。
    Returns:
        具有真正自排除散列的合成 record。
    Raises:
        AssertionError: 测例字段不合独立预像编码。
    """
    values = cast(tuple[_Scalar, ...], astuple(record))
    raw = _head(5, 25) + b"".join(_scalar(key) + _scalar(value) for key, value in enumerate(values) if key != 21)
    return replace(record, capability_sha256=_frame_digest(b"DAYU_HOST_STORE_ADMIN_CAPABILITY_BODY_V2", raw))


def _seed_record() -> broker.HostStoreAdminOneShotCapabilityV2:
    """提供不含真实权限的 freeze 向量。

    Args:
        无。
    Returns:
        带独立生成摘要的 ordinal 1 首办合成记录。
    Raises:
        AssertionError: 合成向量形状漂移。
    """
    return _seal(broker.HostStoreAdminOneShotCapabilityV2(
        schema=2, cutover_execution_id=_EXECUTION, broker_boot_id=_BOOT, endpoint_generation=7, connection_id=_CONNECTION,
        authenticated_peer_class="CUTOVER_ADMIN", unit_label="CUTOVER_ADMIN_CLIENT", unit_build_sha256=_BUILD,
        admin_sequence_ordinal=1, operation_id="ADMIN_INITIALIZE_OR_VERIFY_V3", purpose_code="HOST_STORE_INITIALIZE",
        capability_code="ADMIN_INITIALIZE", prior_stage_result_sha256=_ZERO, prior_receipt_ordinal=0, prior_receipt_sha256=_ZERO,
        prior_transform_bitmap=0, expected_post_transform_bitmap=0, pre_static_activation_sha256=_INIT_M,
        post_static_activation_sha256=_INIT_M, canonical_request_sha256=_REQUEST_HASH, capability_id=b"\x77" * 16,
        capability_sha256=_ZERO, nonce_sha256=_NONCE, issued_monotonic_us=_ISSUED, expires_monotonic_us=_EXPIRES, consumed=False,
    ))


@pytest.mark.parametrize(("largest", "sizes", "naked", "capability_sha", "record_sha", "semantic"), (
    (False, (457, 492),
     ("9fda3b9935047f3ba2ba6d1a4ab269372e0196740ed50e95d404380958b15894",
      "94548c391a750361397d3c8d40b742455aede4242bc8a4e36d86a8b104a3184c"),
     "783c3ee2f49d29788b47774ef5ebe515c51013dca98fd83480dae7a8256497c5",
     "2d88718f8a128886cf402f78315af8d5c27226754ed7e6280f4df0602cc2c89c",
     "d24252784718a689ceac14f4ad18dc55e1459cc5258e68cbbe8b686140bb1c21"),
    (True, (481, 516),
     ("c80c220d8961722251deb10c8ac750512b56cc28d9b1461f202affbf72cd81f4",
      "cf2e11a95ceb544d96b2df2e6decbec5e7668a118620e7ca063467e5f8e0518e"),
     "4c862496970ff55705d793a5525dd7a1a640827b065764602c2e63513e49a04c",
     "646237271dee96403f8f4699d7b5bcc3f149cee31a1be5bafc184fc91700e92b",
     "642a35923392ea8b7af3049858306dee2d423cdaab43696df2965c1e3c4449bc"),
))
def test_admin_capability_exact_original_and_max_width_goldens(
    largest: bool, sizes: tuple[int, int], naked: tuple[str, str], capability_sha: str, record_sha: str, semantic: str,
) -> None:
    """对拍独立 seed/max 向量，区分三个摘要域和 key21 自排除。

    Args:
        largest: 是否采用可达最大重启宽度。
        sizes: 无 key21 和有 key21 的独立宽度。
        naked: 两个原字节的无域测试摘要。
        capability_sha: 独立 key21 值。
        record_sha: 独立完整 record hash。
        semantic: 独立 semantic 结果。
    Returns:
        无。
    Raises:
        AssertionError: 原字节、哈希、固定键序或不可变性漂移。
    """
    record = _seed_record()
    if largest:
        record = _seal(replace(
            record, endpoint_generation=_I64_MAX, prior_receipt_ordinal=_I64_MAX, expires_monotonic_us=_I64_MAX,
            issued_monotonic_us=_I64_MAX - 1, prior_stage_result_sha256=b"\x99" * 32, prior_receipt_sha256=b"\xaa" * 32,
            prior_transform_bitmap=3, expected_post_transform_bitmap=3,
        ))
    assert tuple(item.name for item in fields(record)) == _RECORD_FIELDS
    with pytest.raises(FrozenInstanceError):
        setattr(record, "consumed", True)
    body = broker._encode_host_store_admin_capability_body_v2(record)
    full = broker._encode_host_store_admin_capability_record_v2(record)
    assert (len(body), len(full)) == sizes and body[:2] == b"\xb8\x19" and full[:2] == b"\xb8\x1a"
    assert body[-3:] == full[-3:] == b"\x18\x19\xf4"
    assert (sha256(body).hexdigest(), sha256(full).hexdigest()) == naked
    assert record.capability_sha256.hex() == capability_sha
    assert broker._host_store_admin_capability_record_sha256_v2(record).hex() == record_sha
    assert broker._host_store_admin_one_shot_semantic_key_v2(record).hex() == semantic
    assert record.nonce_sha256.hex() == "e8b72e0b71c772f8398f58104fb04c243c67ec46014cb06c22329c49b03d4c86"
    assert broker._encode_host_store_admin_capability_body_v2(replace(record, capability_sha256=_ZERO)) == body
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        broker._encode_host_store_admin_capability_record_v2(replace(record, capability_sha256=_ZERO))


class _DerivedInt(int):
    """敌对透明的整数子类。"""


class _DerivedBytes(bytes):
    """敌对透明的 bytes 子类。"""


class _DerivedStr(str):
    """敌对透明的文本子类。"""


@pytest.mark.parametrize(("field_name", "value"), (
    ("schema", 1), ("cutover_execution_id", bytes(16)), ("broker_boot_id", b"x"), ("endpoint_generation", True),
    ("connection_id", _DerivedBytes(_CONNECTION)), ("authenticated_peer_class", "ORDINARY"),
    ("unit_label", _DerivedStr("CUTOVER_ADMIN_CLIENT")), ("unit_build_sha256", bytes(32)), ("admin_sequence_ordinal", True),
    ("admin_sequence_ordinal", 2), ("operation_id", "INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1"),
    ("purpose_code", "HOST_STORE_REWRITE_CONCURRENCY"), ("capability_code", "ADMIN_TRANSFORM"),
    ("prior_stage_result_sha256", b"\x91" * 32), ("prior_receipt_ordinal", _I64_MAX + 1),
    ("prior_receipt_sha256", b"\xb1" * 32), ("prior_transform_bitmap", 1), ("expected_post_transform_bitmap", 4),
    ("pre_static_activation_sha256", b"\x49" * 32), ("post_static_activation_sha256", _DerivedBytes(_INIT_M)),
    ("canonical_request_sha256", b"x"), ("capability_id", bytes(16)), ("capability_sha256", b"x"),
    ("nonce_sha256", bytes(32)), ("issued_monotonic_us", _DerivedInt(_ISSUED)), ("expires_monotonic_us", _ISSUED),
    ("expires_monotonic_us", _EXPIRES + 1), ("consumed", 0), ("consumed", True),
))
def test_admin_capability_rejects_nonliteral_fields(field_name: str, value: _Scalar) -> None:
    """逐字段拒绝错语义、类型和值域，连 unsigned encoder 也不能通过。

    Args:
        field_name: 待变动的原字段。
        value: 任意单字段的敌对输入。
    Returns:
        无。
    Raises:
        AssertionError: 有坏字段通过了原能力前像核验。
    """
    invalid = replace(_seed_record(), **{field_name: value})
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        broker._encode_host_store_admin_capability_body_v2(invalid)


@dataclass(frozen=True, slots=True)
class _Case:
    """合成业务输入、独立连接预期与原持久结果。"""

    record: broker.HostStoreAdminOneShotCapabilityV2
    expected: broker._CutoverAdminOrdinal1ExpectedV2
    request: HostStoreAdminInitializeRequestV1
    raw: bytes
    initialized: HostStoreAdminInitializedResultV1


def _case(action: Literal[1, 2], *, after_transform: bool = False, prepared_sha: bytes = _PREPARED) -> _Case:
    """组合真实 B1a codec 与合成父端前驱。

    Args:
        action: FIRST 或 VERIFY。
        after_transform: 使用已执行变换的独立当前 defining。
        prepared_sha: 独立已接受 PREPARED 的内层字段摘要。
    Returns:
        完整独立两侧的测试材料。
    Raises:
        AssertionError: 独立向量失配。
    """
    request = HostStoreAdminInitializeRequestV1(_EXECUTION, action, _SCOPE, prepared_sha, _P)
    raw = encode_host_store_admin_initialize_request_v1(request)
    request_sha = sha256(raw).digest()
    record = _seal(replace(_seed_record(), canonical_request_sha256=request_sha))
    initialized = HostStoreAdminInitializedResultV1(
        _EXECUTION, _P, b"\x71" * 32, _INIT_M, b"\x72" * 32, b"\x73" * 32,
        broker._host_store_admin_capability_record_sha256_v2(record) if action == 1 else _OLD_CAPABILITY,
        _NONCE if action == 1 else _OLD_NONCE, prepared_sha,
    )
    result_sha = sha256(encode_host_store_admin_initialized_result_v1(initialized)).digest()
    current_ordinal = 3 if after_transform else 1
    current_receipt = _TRANSFORM_RECEIPT if after_transform else _OLD_RECEIPT
    current_result = _TRANSFORM_RESULT if after_transform else result_sha
    current_m = _POST_TRANSFORM_M if after_transform else _INIT_M
    current_bitmap = 3 if after_transform else 0
    if action == 2:
        record = _seal(replace(
            record, prior_stage_result_sha256=current_result, prior_receipt_ordinal=current_ordinal,
            prior_receipt_sha256=current_receipt, prior_transform_bitmap=current_bitmap,
            expected_post_transform_bitmap=current_bitmap, pre_static_activation_sha256=current_m,
            post_static_activation_sha256=current_m,
        ))
    expected = broker._CutoverAdminOrdinal1ExpectedV2(
        cutover_execution_id=_EXECUTION, broker_boot_id=_BOOT, endpoint_generation=7, connection_id=_CONNECTION,
        unit_build_sha256=_BUILD, prior_stage_result_sha256=_ZERO if action == 1 else current_result,
        prior_receipt_ordinal=0 if action == 1 else current_ordinal, prior_receipt_sha256=_ZERO if action == 1 else current_receipt,
        prior_transform_bitmap=current_bitmap, expected_post_transform_bitmap=current_bitmap,
        pre_static_activation_sha256=current_m, post_static_activation_sha256=current_m, canonical_request_sha256=request_sha,
        defining_receipt_segment_id=0 if action == 1 else (2 if after_transform else 1),
        connection=broker._CutoverAdminConnectionIdentityV2(), established_scope_sha256=_SCOPE,
        accepted_prepared_record_sha256=prepared_sha, original_predecessor_root=_P,
        original_receipt_sha256=None if action == 1 else _OLD_RECEIPT, original_result_sha256=None if action == 1 else result_sha,
    )
    return _Case(record, expected, request, raw, initialized)


def _admit(case: _Case) -> broker._CutoverAdminOrdinal1ConnectionStateV2:
    """使用两个同值且独立拥有的合成业务字节完成本地绑定。

    Args:
        case: 真实 B1a 预像与独立父端预期。
    Returns:
        ISSUED 守卫。
    Raises:
        broker._CutoverAdminGuardError: 测例形状不符。
    """
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    state.admit_record(case.record, case.expected, case.expected.connection, case.raw, memoryview(case.raw).tobytes(), _ISSUED)
    return state


def _association(case: _Case, raw: bytes) -> broker._CutoverAdminOrdinal1CommitAssociationV2:
    """固定 FIRST 合成事务结果关联，无真实 SQLite 调用。

    Args:
        case: 首次能力、规范请求与 M。
        raw: 待据实散列的原结果。
    Returns:
        预提交关联投影。
    Raises:
        broker._CutoverAdminGuardError: 测例能力形状不符。
    """
    return broker._CutoverAdminOrdinal1CommitAssociationV2(
        capability_record_sha256=broker._host_store_admin_capability_record_sha256_v2(case.record),
        semantic_key_sha256=broker._host_store_admin_one_shot_semantic_key_v2(case.record),
        canonical_request_sha256=sha256(case.raw).digest(), canonical_result_sha256=sha256(raw).digest(),
        post_transform_bitmap=0, post_static_activation_sha256=_INIT_M, defining_receipt_segment_id=1,
        defining_receipt_ordinal=1, defining_receipt_sha256=_OLD_RECEIPT,
    )


def _readback(case: _Case) -> broker._CutoverAdminOrdinal1AlreadyAppliedReadbackV2:
    """根据两个独立时间位置的合成事实构造只读结算材料。

    Args:
        case: 当前连接期待及已保留的原历史。
    Returns:
        ALREADY_APPLIED_READBACK 内部投影。
    Raises:
        AssertionError: 误用在无原历史的 FIRST 测例。
    """
    expected = case.expected
    assert expected.original_receipt_sha256 is not None and expected.original_result_sha256 is not None
    return broker._CutoverAdminOrdinal1AlreadyAppliedReadbackV2(
        code="ALREADY_APPLIED_READBACK", current_capability_record_sha256=broker._host_store_admin_capability_record_sha256_v2(case.record),
        current_request_sha256=expected.canonical_request_sha256, current_defining_segment_id=expected.defining_receipt_segment_id,
        current_defining_ordinal=expected.prior_receipt_ordinal, current_defining_receipt_sha256=expected.prior_receipt_sha256,
        current_defining_result_sha256=expected.prior_stage_result_sha256, current_transform_bitmap=expected.prior_transform_bitmap,
        current_static_activation_sha256=expected.post_static_activation_sha256,
        original_receipt_segment_id=1, original_receipt_ordinal=1, original_receipt_sha256=expected.original_receipt_sha256,
        original_result_sha256=expected.original_result_sha256,
    )


@pytest.mark.parametrize(("key", "value"), (
    ("cutover_execution_id", b"o" * 16), ("broker_boot_id", b"p" * 16), ("endpoint_generation", 6),
    ("connection_id", b"q" * 16), ("unit_build_sha256", b"r" * 32),
    ("prior_stage_result_sha256", b"s" * 32), ("prior_receipt_ordinal", 4), ("prior_receipt_sha256", b"t" * 32),
    ("prior_transform_bitmap", 2), ("expected_post_transform_bitmap", 2), ("pre_static_activation_sha256", b"u" * 32),
    ("post_static_activation_sha256", b"u" * 32), ("canonical_request_sha256", b"v" * 32),
))
def test_admit_rejects_reframed_same_shape_from_other_context(key: str, value: _Scalar) -> None:
    """重签合成内容仍需要匹配当前连接独立期待和真实阶段。

    Args:
        key: 敌对记录要替换的动态字段。
        value: 可单独编码而来自其它上下文的值。
    Returns:
        无。
    Raises:
        AssertionError: 跨上下文错误推进了真实阶段。
    """
    case = _case(2, after_transform=True)
    overrides: dict[str, _Scalar] = {key: value}
    if key in ("prior_transform_bitmap", "expected_post_transform_bitmap"):
        overrides.update(prior_transform_bitmap=value, expected_post_transform_bitmap=value)
    if key in ("pre_static_activation_sha256", "post_static_activation_sha256"):
        overrides.update(pre_static_activation_sha256=value, post_static_activation_sha256=value)
    wrong = _seal(replace(case.record, **overrides))
    broker._encode_host_store_admin_capability_record_v2(wrong)
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        state.admit_record(wrong, case.expected, case.expected.connection, case.raw, case.raw, _ISSUED)
    assert state.phase == "AWAITING"


def test_admit_keeps_expected_request_and_echo_independent() -> None:
    """两个精确业务字节都必须独立匹配原 action、身份和父端前驱。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 共同变造、错序或一侧坏输入预先推进状态。
    """
    case = _case(1)
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    for parent, received in (
        (case.raw[:-1], case.raw), (case.raw, case.raw + bytes(1)),
        (_DerivedBytes(case.raw), case.raw), (case.raw, bytes((0xA6,)) + case.raw[1:]),
        (case.raw, encode_host_store_admin_initialize_request_v1(replace(case.request, action=2))),
    ):
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.admit_record(case.record, case.expected, case.expected.connection, parent, received, _ISSUED)
        assert state.phase == "AWAITING"
    for edited in (
        replace(case.request, action=2), replace(case.request, established_scope_sha256=b"z" * 32),
        replace(case.request, original_predecessor_root=b"y" * 32),
    ):
        reencoded = encode_host_store_admin_initialize_request_v1(edited)
        common_hash = sha256(reencoded).digest()
        spoofed_record = _seal(replace(case.record, canonical_request_sha256=common_hash))
        spoofed_expected = replace(case.expected, canonical_request_sha256=common_hash)
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.admit_record(spoofed_record, spoofed_expected, case.expected.connection, reencoded, reencoded, _ISSUED)
        assert state.phase == "AWAITING"
    for connection, now in (
        (broker._CutoverAdminConnectionIdentityV2(), _ISSUED),
        (case.expected.connection, _ISSUED - 1), (case.expected.connection, _EXPIRES),
        (case.expected.connection, _DerivedInt(_ISSUED)),
    ):
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.admit_record(case.record, case.expected, connection, case.raw, case.raw, now)
        assert state.phase == "AWAITING"
    state.admit_record(case.record, case.expected, case.expected.connection, case.raw, case.raw, _EXPIRES - 1)
    assert state.phase == "ISSUED"


def test_first_admin_reserves_once_and_only_keeps_typed_association() -> None:
    """核对一次调用、原 pre-COMMIT association 和绝无 ACK/后继通路。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 在途重复派发、无关联结算或旧 payload 被返回。
    """
    case = _case(1)
    connection = case.expected.connection
    state = _admit(case)
    raw_result = encode_host_store_admin_initialized_result_v1(case.initialized)
    association = _association(case, raw_result)
    original_digest = broker._host_store_admin_capability_record_sha256_v2(case.record)
    assert association.semantic_key_sha256 == _host_store_admin_initialize_semantic_key_v1(case.request, original_digest, _NONCE)
    for candidate, token, raw, now in (
        (replace(case.record), connection, case.raw, _ISSUED),
        (case.record, broker._CutoverAdminConnectionIdentityV2(), case.raw, _ISSUED),
        (case.record, connection, case.raw[:-1], _ISSUED), (case.record, connection, case.raw, _EXPIRES),
    ):
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.reserve(candidate, token, raw, now)
        assert state.phase == "ISSUED"
    assert state.reserve(case.record, connection, case.raw, _ISSUED) == "DISPATCH_ONCE"
    assert state.reserve(case.record, connection, case.raw, _ISSUED) == "IN_FLIGHT"
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_committed(association, raw_result, connection)
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        state.associate_commit(association, connection, _EXPIRES)
    for bad in (
        replace(association, capability_record_sha256=_OLD_CAPABILITY), replace(association, semantic_key_sha256=_NONCE),
        replace(association, canonical_request_sha256=_REQUEST_HASH), replace(association, post_transform_bitmap=False),
        replace(association, post_static_activation_sha256=_POST_TRANSFORM_M), replace(association, defining_receipt_segment_id=2),
        replace(association, defining_receipt_ordinal=2), replace(association, defining_receipt_sha256=_ZERO),
    ):
        with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
            state.associate_commit(bad, connection, _ISSUED)
        assert state.phase == "IN_FLIGHT"
    state.associate_commit(association, connection, _EXPIRES - 1)
    assert state.reserve(case.record, connection, case.raw, _EXPIRES - 1) == "IN_FLIGHT"
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.associate_commit(association, connection, _EXPIRES - 1)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_committed(replace(association, defining_receipt_sha256=_TRANSFORM_RECEIPT), raw_result, connection)
    for original in (raw_result + bytes(1), raw_result[:4] + b"X" + raw_result[5:], _DerivedBytes(raw_result)):
        with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
            state.complete_committed(association, original, connection)
    assert state.phase == "COMMIT_ASSOCIATED" and state.settlement is None
    # 确定已提交以后只结算证据，不在此时重取时钟或返 payload。
    assert state.complete_committed(association, raw_result, connection) is None
    assert state.phase == "SETTLED" and state.settlement is association
    assert state._binding is None and state._commit is None and not case.record.consumed
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.reserve(case.record, connection, case.raw, _ISSUED)
    assert broker._host_store_admin_capability_record_sha256_v2(case.record) == original_digest


@pytest.mark.parametrize("field", (
    "cutover_execution_id", "original_predecessor_root", "post_activation_manifest_sha256",
    "original_capability_record_sha256", "original_nonce_sha256", "prepared_record_sha256",
))
def test_first_settlement_rejects_self_consistent_wrong_result_bytes(field: str) -> None:
    """即使坏结果和裸 SHA 一致，也要和真正原租据及业务锚点匹配。

    Args:
        field: 准备变造的业务字段。
    Returns:
        无。
    Raises:
        AssertionError: 不一致结果被结算。
    """
    case = _case(1)
    connection = case.expected.connection
    state = _admit(case)
    assert state.reserve(case.record, connection, case.raw, _ISSUED) == "DISPATCH_ONCE"
    width = 16 if field == "cutover_execution_id" else 32
    result = replace(case.initialized, **{field: b"x" * width})
    raw = encode_host_store_admin_initialized_result_v1(result)
    association = _association(case, raw)
    state.associate_commit(association, connection, _ISSUED)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_committed(association, raw, connection)
    assert state.phase == "COMMIT_ASSOCIATED" and state.settlement is None


def test_prepared_digest_rejects_actual_outer_wrapper_hash_for_both_payloads() -> None:
    """实际外层 codec 的 self-hash 独立于同一完整文件字节散列。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 两处换成同一完整文件 SHA-256 后仍被放行。
    """
    original = outer_fixture._preparation(outer_fixture._request())
    wire = outer.encode_host_store_cutover_outer_record_v2(original)
    readback = outer.decode_host_store_cutover_outer_record_v2(wire)
    assert type(readback) is outer.HostStoreCutoverOuterPreparationV2
    correct, wrong = bytes.fromhex(readback.preparation_sha256), sha256(wire).digest()
    assert correct != wrong
    case = _case(1, prepared_sha=correct)
    forged_request = encode_host_store_admin_initialize_request_v1(replace(case.request, accepted_prepared_record_sha256=wrong))
    forged_result = encode_host_store_admin_initialized_result_v1(replace(case.initialized, prepared_record_sha256=wrong))
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    forged_hash = sha256(forged_request).digest()
    forged_record = _seal(replace(case.record, canonical_request_sha256=forged_hash))
    expected = replace(case.expected, canonical_request_sha256=forged_hash)
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        state.admit_record(forged_record, expected, expected.connection, forged_request, forged_request, _ISSUED)
    assert state.phase == "AWAITING"
    state = _admit(case)
    assert state.reserve(case.record, case.expected.connection, case.raw, _ISSUED) == "DISPATCH_ONCE"
    association = _association(case, forged_result)
    state.associate_commit(association, case.expected.connection, _ISSUED)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_committed(association, forged_result, case.expected.connection)
    assert state.settlement is None


@pytest.mark.parametrize("after_transform", (False, True))
def test_verify_has_live_window_and_distinct_historical_readback(after_transform: bool) -> None:
    """VERIFY 仅接收 typed 历史证据，原初始化不可作为 ACK。

    Args:
        after_transform: 当前 defining 是否已经推进至原独立变换回执。
    Returns:
        无。
    Raises:
        AssertionError: 越过窗口、发错误历史或旧 payload 被缓存。
    """
    case = _case(2, after_transform=after_transform)
    connection = case.expected.connection
    state = _admit(case)
    assert state.reserve(case.record, connection, case.raw, _ISSUED) == "DISPATCH_ONCE"
    readback = _readback(case)
    raw = encode_host_store_admin_initialized_result_v1(case.initialized)
    assert readback.current_capability_record_sha256 != case.initialized.original_capability_record_sha256
    assert case.record.nonce_sha256 != case.initialized.original_nonce_sha256
    if after_transform:
        assert readback.current_defining_receipt_sha256 != readback.original_receipt_sha256
        assert readback.current_static_activation_sha256 != case.initialized.post_activation_manifest_sha256
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.associate_commit(_association(case, raw), connection, _ISSUED)
    for now in (_ISSUED - 1, _EXPIRES, _DerivedInt(_ISSUED)):
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.complete_verified_readback(readback, raw, connection, now)
        assert state.phase == "IN_FLIGHT" and state.settlement is None
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        state.complete_verified_readback(readback, raw, broker._CutoverAdminConnectionIdentityV2(), _ISSUED)
    for forged in (
        cast(broker._CutoverAdminOrdinal1AlreadyAppliedReadbackV2, raw),
        replace(readback, code=cast(Literal["ALREADY_APPLIED_READBACK"], "INITIALIZED")),
        replace(readback, current_capability_record_sha256=_OLD_CAPABILITY),
        replace(readback, current_request_sha256=_REQUEST_HASH), replace(readback, current_defining_segment_id=True),
        replace(readback, current_defining_ordinal=_I64_MAX), replace(readback, current_defining_receipt_sha256=_REQUEST_HASH),
        replace(readback, current_defining_result_sha256=_REQUEST_HASH), replace(readback, current_transform_bitmap=4),
        replace(readback, current_static_activation_sha256=_REQUEST_HASH), replace(readback, original_receipt_segment_id=2),
        replace(readback, original_receipt_ordinal=2), replace(readback, original_receipt_sha256=_REQUEST_HASH),
        replace(readback, original_result_sha256=_REQUEST_HASH),
    ):
        with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
            state.complete_verified_readback(forged, raw, connection, _ISSUED)
        assert state.phase == "IN_FLIGHT" and state.settlement is None
    if after_transform:
        with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
            state.complete_verified_readback(
                replace(readback, original_receipt_sha256=readback.current_defining_receipt_sha256), raw, connection, _ISSUED,
            )
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_verified_readback(
            readback, encode_host_store_admin_initialized_result_v1(replace(
                case.initialized, original_capability_record_sha256=readback.current_capability_record_sha256,
                original_nonce_sha256=case.record.nonce_sha256,
            )), connection, _ISSUED,
        )
    assert state.complete_verified_readback(readback, raw, connection, _EXPIRES - 1) is None
    assert state.phase == "SETTLED" and state.settlement is readback and state._binding is None
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.reserve(case.record, connection, case.raw, _EXPIRES - 1)


def test_verify_same_defining_scope_requires_original_bitmap_and_m() -> None:
    """当前 defining 仍为初始化收据时，只允许真正同一个 M 和 mask0。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原 ordinal 1 将新 bitmap 或 M 当作原结果。
    """
    case = _case(2)
    connection = case.expected.connection
    state = broker._CutoverAdminOrdinal1ConnectionStateV2()
    record = _seal(replace(case.record, prior_transform_bitmap=1, expected_post_transform_bitmap=1))
    expected = replace(case.expected, prior_transform_bitmap=1, expected_post_transform_bitmap=1)
    with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
        state.admit_record(record, expected, connection, case.raw, case.raw, _ISSUED)
    assert state.phase == "AWAITING"

    record = _seal(replace(case.record, pre_static_activation_sha256=_POST_TRANSFORM_M, post_static_activation_sha256=_POST_TRANSFORM_M))
    expected = replace(case.expected, pre_static_activation_sha256=_POST_TRANSFORM_M, post_static_activation_sha256=_POST_TRANSFORM_M)
    changed = replace(case, record=record, expected=expected)
    state = _admit(changed)
    assert state.reserve(record, connection, changed.raw, _ISSUED) == "DISPATCH_ONCE"
    raw = encode_host_store_admin_initialized_result_v1(changed.initialized)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_verified_readback(_readback(changed), raw, connection, _ISSUED)
    assert state.phase == "IN_FLIGHT" and state.settlement is None


def test_invalid_context_modes_do_not_reach_issued() -> None:
    """一般 2-bit record 形状不能成为 CURRENT_FIVE 首办许可。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 以不受支持的实际 mask 或历史上下文准入。
    """
    first = _case(1)
    record = _seal(replace(first.record, expected_post_transform_bitmap=2, post_static_activation_sha256=_POST_TRANSFORM_M))
    expected = replace(first.expected, expected_post_transform_bitmap=2, post_static_activation_sha256=_POST_TRANSFORM_M)
    broker._encode_host_store_admin_capability_record_v2(record)
    case = _case(2, after_transform=True)
    for fixture, projection in (
        (replace(first, record=record), expected),
        (first, replace(first.expected, defining_receipt_segment_id=True)),
        (case, replace(case.expected, original_result_sha256=None)),
        (case, replace(case.expected, original_receipt_sha256=case.expected.prior_receipt_sha256)),
        (case, replace(case.expected, endpoint_generation=_DerivedInt(7))),
    ):
        state = broker._CutoverAdminOrdinal1ConnectionStateV2()
        with pytest.raises(broker._CutoverAdminGuardError, match=_INVALID):
            state.admit_record(fixture.record, projection, projection.connection, fixture.raw, fixture.raw, _ISSUED)
        assert state.phase == "AWAITING" and state.settlement is None


@pytest.mark.parametrize("unknown", (False, True))
def test_disconnect_and_commit_unknown_stop_the_attempt(unknown: bool) -> None:
    """撤销旧连接，且未知 COMMIT 永不走本地成功或再次 dispatch。

    Args:
        unknown: 选 COMMIT_UNKNOWN 或模拟已知未提交后的断开。
    Returns:
        无。
    Raises:
        AssertionError: 终止的旧 attempt 仍可结算、派发、复制或续接。
    """
    case = _case(1)
    connection = case.expected.connection
    state = _admit(case)
    assert state.reserve(case.record, connection, case.raw, _ISSUED) == "DISPATCH_ONCE"
    raw = encode_host_store_admin_initialized_result_v1(case.initialized)
    association = _association(case, raw)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.mark_commit_unknown(connection)
    if unknown:
        state.associate_commit(association, connection, _ISSUED)
        state.mark_commit_unknown(connection)
        assert state.phase == "UNKNOWN" and state._commit is association
    else:
        state.invalidate()
        assert state.phase == "INVALIDATED" and state._commit is None
    for copier in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
            copier(state)
    assert state.settlement is None and state._binding is None
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.reserve(case.record, connection, case.raw, _ISSUED)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.complete_committed(association, raw, connection)
    next_case = _case(2, after_transform=True)
    with pytest.raises(broker._CutoverAdminGuardError, match=_SEQUENCE):
        state.admit_record(next_case.record, next_case.expected, next_case.expected.connection, next_case.raw, next_case.raw, _ISSUED)
    new_state = _admit(next_case)
    assert new_state.reserve(next_case.record, next_case.expected.connection, next_case.raw, _ISSUED) == "DISPATCH_ONCE"
    assert new_state.settlement is None
    state.invalidate()
    assert state.phase == "INVALIDATED" and state._commit is None


_FIRST_FRAME_INVALID = "^HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID$"
_FIRST_FRAME_EPOCH = "44" * 32


@dataclass(slots=True)
class _FirstFrameClock:
    """可逐次检查当前父绝对时钟边界的合成读数。"""

    now: int = 10
    epoch: str = _FIRST_FRAME_EPOCH

    def monotonic_epoch_identity_sha256(self) -> str:
        """读取当前合成代，无输入和异常。"""
        return self.epoch

    def now_monotonic_ns(self) -> int:
        """读取当前合成时钟，无输入和异常。"""
        return self.now

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """此 guard 不可另起等待；请求时抛 AssertionError。"""
        raise AssertionError("no additional wait")


@dataclass(slots=True)
class _FirstFrameCancel:
    """只测试无副作用的取消或控制异常。"""

    cancelled: bool = False

    def raise_if_cancelled(self) -> None:
        """未取消无返回，取消抛固定 RuntimeError。"""
        if self.cancelled:
            raise RuntimeError("synthetic cancellation")


def test_cutover_parent_uses_one_clock_and_never_extends_deadline() -> None:
    """按同一绝对期限拒时钟回退、换代、精确到期和取消。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 原结束条件被新的读数延长。
    """
    clock = _FirstFrameClock()
    cancellation = _FirstFrameCancel()
    controls = broker._CutoverFirstFrameControlsV1(20, _FIRST_FRAME_EPOCH, clock, cancellation)
    assert controls.remaining_ns() == 10
    for reading, epoch, cancelled in ((9, _FIRST_FRAME_EPOCH, False), (20, _FIRST_FRAME_EPOCH, False),
                                       (11, "55" * 32, False), (11, _FIRST_FRAME_EPOCH, True)):
        clock.now, clock.epoch, cancellation.cancelled = reading, epoch, cancelled
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            controls.remaining_ns()
    clock.now, clock.epoch, cancellation.cancelled = 19, _FIRST_FRAME_EPOCH, False
    assert controls.remaining_ns() == 1


def test_cutover_first_frame_foreign_platform_closes_both_before_nonce(monkeypatch: pytest.MonkeyPatch) -> None:
    """外平台不得生成挑战或留下已交该阶段的套接字。

    Args:
        monkeypatch: 仅限定平台与随机源的负路径。
    Returns:
        无。
    Raises:
        AssertionError: 未在原平台检查时拒绝。
    """
    def reject_nonce(_amount: int) -> bytes:
        """调用即失败，原平台还未证实。"""
        raise AssertionError("nonce before native profile")

    server, child = socket.socketpair()
    with ExitStack() as cleanup:
        cleanup.callback(server.close)
        cleanup.callback(child.close)
        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(os, "urandom", reject_nonce)
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            broker._queue_cutover_first_challenge_v1(
                server, child, cutover_execution_id=_EXECUTION, deadline_monotonic_ns=20,
                expected_monotonic_epoch_identity_sha256=_FIRST_FRAME_EPOCH,
                clock=_FirstFrameClock(), cancellation=_FirstFrameCancel(),
            )
        assert server.fileno() == child.fileno() == -1


@pytest.mark.skipif(sys.platform != "linux", reason="requires genuine Linux SCM_RIGHTS and CLOEXEC")
def test_cutover_first_frame_closes_all_actual_rights_under_dual_truncation(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实原包同时触发 TRUNC/CTRUNC，逐个见证已交 CPython 的 FD 关闭。

    Args:
        monkeypatch: 在一条真实原生 recvmsg 返回后记录其实际数字槽。
    Returns:
        无。
    Raises:
        AssertionError: 没有到达实际双截断，或已交付的 fd 未清理。
    """
    received: list[int] = []
    flags_seen: list[int] = []
    receiver = socket.socket.recvmsg
    integer = Struct("=i")

    def track(
        endpoint: socket.socket, data_capacity: int, control_capacity: int, flags: int,
    ) -> tuple[bytes, list[tuple[int, int, bytes]], int, str | bytes | None]:
        """记录内核实际交付的有限项，立即交回生产归责代码。"""
        data, control, received_flags, address = receiver(endpoint, data_capacity, control_capacity, flags)
        flags_seen.append(received_flags)
        received.extend(
            fd for level, kind, raw in control if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS)
            for (fd,) in integer.iter_unpack(raw)
        )
        assert all(not os.get_inheritable(fd) for fd in received)
        return data, control, received_flags, address

    with broker._open_cutover_private_socket_pair_v1() as (server, child), broker._open_cutover_first_stdio_v1() as stdio:
        server.setsockopt(socket.SOL_SOCKET, broker._CUTOVER_PASSCRED, 1)
        rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, integer.pack(stdio.fd) * 8)]
        assert child.sendmsg((b"z" * 116,), rights) == 116
        monkeypatch.setattr(socket.socket, "recvmsg", track)
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            broker._cutover_receive_first_frame(server)
        assert len(flags_seen) == 1 and flags_seen[0] & socket.MSG_TRUNC and flags_seen[0] & socket.MSG_CTRUNC
        assert len(received) == 2 and len(set(received)) == 2
        for fd in received:
            with pytest.raises(OSError) as closed:
                os.fstat(fd)
            assert closed.value.errno == 9
        assert os.fstat(stdio.fd).st_ino == stdio.identity[1]


def test_cutover_pending_requires_local_mint_and_consumes_even_on_failed_observation() -> None:
    """普通事实无法重建待确认对象，失败与重放也不恢复其原资格。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 公开可写状态、重建或失败后的再次消费被接受。
    """
    with ExitStack() as cleanup:
        server, child = socket.socketpair()
        cleanup.callback(server.close)
        cleanup.callback(child.close)
        # 此处只验证单次消费，不模拟 Linux 请求验证成功。
        clock = _FirstFrameClock(now=20)
        controls = broker._CutoverFirstFrameControlsV1(20, _FIRST_FRAME_EPOCH, clock, _FirstFrameCancel())
        facts = broker._CutoverFirstChallengeFactsV1(
            server, child, (1, 2, 3), (1, 4, 3), child.fileno(), controls,
            HostStoreCutoverChallengeV1(_EXECUTION, _NONCE), os.getpid(),
        )
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            broker._CutoverFirstChallengePendingV1(broker._CutoverFirstChallengeMintV1(), facts)
        with pytest.raises(FrozenInstanceError):
            setattr(facts, "child_fd", 100)
        pending = broker._CutoverFirstChallengePendingV1(broker._CUTOVER_FIRST_CHALLENGE_MINT, facts)
        for reset in ("used", "server", "challenge"):
            with pytest.raises(AttributeError):
                setattr(pending, reset, False)
        for copier in (copy.copy, copy.deepcopy, pickle.dumps):
            with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
                copier(pending)
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            broker._observe_cutover_first_frame_v1(
                pending, cast(subprocess.Popen[bytes], None), stdio=broker._CutoverFirstStdioV1(-1, (0, 0, 0)),
                expected_child_file_sha256=_ZERO, expected_executable_sha256=_ZERO,
                expected_executable_dev_inode=(0, 0), expected_uid=1, expected_gid=1,
            )
        assert server.fileno() == child.fileno() == -1
        with pytest.raises(AttributeError):
            setattr(pending, "used", False)
        with pytest.raises(broker._CutoverPrivateSocketPlatformError, match=_FIRST_FRAME_INVALID):
            pending._consume()
