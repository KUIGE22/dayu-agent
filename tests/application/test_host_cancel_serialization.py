"""HostCancel 唯一生产字节所有者、固定容量和真实测试签名。"""

from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import tracemalloc

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey
import pytest

from dayu.contracts import host_cancel_serialization as serialization
from dayu.contracts.host_cancel_serialization import (
    HostCancelActiveMemberV1,
    HostCancelCborError,
    HostCancelCborSerializerV1,
    HostCancelClosedSessionSnapshotBodyV1,
    HostCancelClosedSessionSnapshotV1,
    HostCancelSessionResultV1,
    HostCancelTerminalProofV1,
)
from dayu.contracts.run import RunState

_CODEC = HostCancelCborSerializerV1
_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "host_cancel_cbor"
_U64 = (1 << 64) - 1
_SNAPSHOT = "HOST_CANCEL_CBOR_SNAPSHOT_SCHEMA_DRIFT"
_OUTCOME = "HOST_CANCEL_OUTCOME_CONTRACT_DRIFT"
_CAPACITY = "SESSION_CANCEL_CBOR_CAPACITY_ORACLE_INVALID"
_MEMBER = "SESSION_CANCEL_MEMBER_UNIVERSE_INVALID"
_FIXTURE = "HOST_CANCEL_CBOR_FIXTURE_DRIFT"
_DOMAIN = b"HostCancelClosedSessionSnapshotV1\x00"
_CAPACITY_ROWS = (
    (154, 64731, 45432, 7548, "389d7f6e6cf374a6dc2d07858ea97dccbde85978970ebbe903bed761c7752a0b"),
    (155, 65075, 45727, 7597, "a1433723e8a06b6edb82366a8dcbd7cde7cc71e6ad1b5dc87ec57ecf342e3c6d"),
    (156, 65419, 46022, 7646, "cf746661bdfc74d3226d8dbbf6416eefb2bdc60ddd4ad56ea1474bd3565f75c8"),
)
_SNAPSHOT_SHA = "bdf9c7c9b3a0d152976429096bb12f10a7581e3eccbae9d8d5970ce80b993ccd"
_TEST_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
_PUBLIC_KEY = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
_RFC_SIGNATURE = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555"
    "fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
)
_PROJECT_SIGNATURE = bytes.fromhex(
    "a566ca024dac8887711746405bdda1801d67f3537fd8939357004c7f264c92fd2b0"
    "d7c19b784b89053cc760bdb49fb3487eaee321ba76a3ad772bde615c6ae0d",
)
_PREIMAGE_SHA = "9a00d8eccd05ebf641e3dbdc7ff63a3a3c4744d18a00914fb550a520a7825aeb"
_SIGNED_SHA = "7c50e27174dbd30a03577864c15ca1d05df7128d552ba55afac0e95c73e49035"


def _snapshot_body() -> HostCancelClosedSessionSnapshotBodyV1:
    """按冻结文字构造独立 typed 快照结构夹具，不定义编码规则。

    Returns:
        全部原最大形状字段，保留指定的合成占位根。
    Raises:
        无。
    """
    return HostCancelClosedSessionSnapshotBodyV1(
        state="closed", source="wechat", created_at="9999-12-31T23:59:59.999999+00:00",
        scene_name="x" * 256, session_id="s" * 256, turn_count=1_000_000, signer_key_id="k" * 64,
        clear_generation=_U64, close_barrier_id=b"b" * 16, last_activity_at="9999-12-31T23:59:59.999999+00:00",
        signer_algorithm=1, archive_generation=_U64, sampling_peer_class=3, sampling_receipt_id="q" * 128,
        session_incarnation=_U64, last_question_preview="l" * 192, sampling_build_sha256=b"d" * 32,
        first_question_preview="f" * 192, sampling_receipt_sha256=b"q" * 32, sampling_recovery_fence=_U64,
        snapshot_schema_version=1, sampling_receipt_version=_U64, sampling_recovery_lease_id=b"z" * 16,
        archive_manifest_root_sha256=b"a" * 32, archive_readback_receipt_cbor=b"y" * 212,
        execution_delivery_context_cbor=b"c" * 8192, execution_delivery_context_sha256=b"e" * 32,
    )


def _cancelled_bitmap(count: int) -> bytes:
    """构造原最大结果全部成员属 CANCELLED 的位图内容。

    Args:
        count: 成员实际个数。
    Returns:
        固定前缀和 20 octet，余位全零。
    Raises:
        OverflowError: 位数超出固定宽度。
    """
    bits = ((1 << count) - 1) << (160 - count)
    return bytes((count % 8 or 8,)) + bits.to_bytes(20, "big")


def _result(count: int, *, snapshot: bytes | None = None) -> HostCancelSessionResultV1:
    """按冻结文字构造最大结果输入及指定的内嵌快照。

    Args:
        count: 实际原成员数。
        snapshot: 可替换的完整原快照。
    Returns:
        输入 DTO，摘要来自实际完整快照字节。
    Raises:
        HostCancelCborError: 默认快照无法规范编码。
    """
    if snapshot is None:
        snapshot = _CODEC.encode_snapshot(HostCancelClosedSessionSnapshotV1(_snapshot_body(), b"g" * 64))
    members = tuple(HostCancelActiveMemberV1(RunState.QUEUED, f"{index:03d}-" + "r" * 252, _U64)
                    for index in range(count))
    proofs = tuple(
        HostCancelTerminalProofV1((index + 1).to_bytes(2, "big"), RunState.CANCELLED, _U64, bytes((index,)) * 32, 2)
        for index in range(count)
    )
    return HostCancelSessionResultV1(
        schema_name="HostCancelSessionResultV1", schema_version=1, result_kind=1, session_id="s" * 256,
        session_incarnation=_U64, clear_generation=_U64, authority_sha256=b"h" * 32, close_barrier_id=b"b" * 16,
        member_count=count, members=members, member_root=b"m" * 32, terminal_proofs=proofs,
        cancelled_bitmap=_cancelled_bitmap(count), already_terminal_bitmap=bytes((count % 8 or 8,)) + bytes(20),
        terminal_root=b"t" * 32, close_prepare_receipt_ordinal=_U64, close_prepare_receipt_sha256=b"p" * 32,
        snapshot_locator="p" * 512, snapshot_sha256=sha256(snapshot).digest(), snapshot_cbor=snapshot,
        close_finalize_receipt_ordinal=_U64, close_finalize_receipt_sha256=b"f" * 32, pending_deleted_count=_U64,
        pending_root=b"u" * 32, outbox_deleted_count=_U64, outbox_root=b"v" * 32, replay_root=b"w" * 32,
        complete_receipt_ordinal=_U64, complete_receipt_sha256=b"c" * 32, post_writer_epoch=_U64, post_root=b"r" * 32,
    )


def _replace_once(raw: bytes, old: bytes, new: bytes) -> bytes:
    """以一个完全确认的针实现原字节级对抗变更。

    Args:
        raw: 已核有效的 CBOR。
        old: 必须只出现一次的原字节。
        new: 反例新字节。
    Returns:
        修改一次后的测试输入。
    Raises:
        AssertionError: 针不唯一。
    """
    assert raw.count(old) == 1
    return raw.replace(old, new, 1)


@pytest.mark.parametrize(("n", "size", "member_bytes", "proof_bytes", "digest"), _CAPACITY_ROWS)
def test_fixed_capacity_round_trip(n: int, size: int, member_bytes: int, proof_bytes: int, digest: str) -> None:
    """每一容量样本由生产类从有类型字面值独立重建到相同 SHA。

    Args:
        n: 原实际成员数量。
        size: 规范结果字节数。
        member_bytes: 原成员数组完整字节数。
        proof_bytes: 原证明数组完整字节数。
        digest: 原完整结果 SHA-256。
    Returns:
        无。
    Raises:
        AssertionError: 固定字节、身份或计数漂移。
    """
    fixed = (_FIXTURES / f"result_n{n}.cbor").read_bytes()
    written = _result(n)
    assert len(fixed) == size and sha256(fixed).hexdigest() == digest
    assert _CODEC.encode_result(written) == fixed
    assert _CODEC.decode_result(fixed) == written
    assert _CODEC.encode_result(_CODEC.decode_result(fixed)) == fixed
    assert len(_CODEC.encode_members(written.members)) == member_bytes
    assert len(_CODEC.encode_members(written.members[:1])) - 1 == 295
    assert {len(_CODEC.encode_terminal_proof(item)) for item in written.terminal_proofs} == {49}
    assert 2 + sum(len(_CODEC.encode_terminal_proof(item)) for item in written.terminal_proofs) == proof_bytes
    assert len(written.cancelled_bitmap) + len(written.already_terminal_bitmap) + 2 == 44
    assert size - member_bytes - proof_bytes - 44 == 11707
    assert written.snapshot_cbor == (_FIXTURES / "snapshot.cbor").read_bytes()


def test_fixture_oracle_accepts_only_exact_order_and_identity() -> None:
    """容量 owner 只接受三份固定原字节的准确顺序。

    Returns:
        无。
    Raises:
        AssertionError: 夹具漂移未阻止或诊断不准确。
    """
    n154 = (_FIXTURES / "result_n154.cbor").read_bytes()
    n155 = (_FIXTURES / "result_n155.cbor").read_bytes()
    n156 = (_FIXTURES / "result_n156.cbor").read_bytes()
    _CODEC.verify_capacity_fixtures((n154, n155, n156))
    for invalid in ((n155, n154, n156), (n154, b"", n156), (n154, n155, n156[:-1] + b"x")):
        with pytest.raises(HostCancelCborError, match=f"^{_FIXTURE}$"):
            _CODEC.verify_capacity_fixtures(invalid)


@pytest.mark.parametrize(
    ("state", "code"), ((RunState.CREATED, 1), (RunState.QUEUED, 2), (RunState.RUNNING, 3)),
)
def test_exact_active_wire_table(state: RunState, code: int) -> None:
    """三种活动状态映射到显式线整数。

    Args:
        state: 原 Run 活动态。
        code: 对应规范整数。
    Returns:
        无。
    Raises:
        AssertionError: 状态数值、UTF-8 原值或扁平结构漂移。
    """
    member = HostCancelActiveMemberV1(state, "中" * 85 + "x", _U64)
    raw = _CODEC.encode_members((member,))
    assert raw.startswith(b"\x81\xa3\x65state" + bytes((code,)))
    assert _CODEC.decode_members(raw) == (member,)


@pytest.mark.parametrize(
    ("state", "code"),
    ((RunState.SUCCEEDED, 7), (RunState.FAILED, 8), (RunState.CANCELLED, 9), (RunState.UNSETTLED, 10)),
)
def test_exact_terminal_wire_table(state: RunState, code: int) -> None:
    """已有终态可以使用全部明定 terminal wire code。

    Args:
        state: 原 Run 终态。
        code: 对应规范整数。
    Returns:
        无。
    Raises:
        AssertionError: 终态数值或版本不保持。
    """
    item = HostCancelTerminalProofV1(b"\0\x01", state, _U64, bytes(32), 1)
    raw = _CODEC.encode_terminal_proof(item)
    assert raw[:5] == b"\x85\x42\0\x01" + bytes((code,))
    assert _CODEC.decode_terminal_proof(raw) == item


def test_members_and_terminal_proofs_fail_closed() -> None:
    """隔离反例验证数值、UTF-8、闭合类型、排序、proof 和 EOF。

    Returns:
        无。
    Raises:
        AssertionError: 非规范成员或 proof 被接受。
    """
    high = HostCancelActiveMemberV1(RunState.CREATED, "é", _U64)
    low = HostCancelActiveMemberV1(RunState.RUNNING, "e\u0301", 0)
    raw = _CODEC.encode_members((low, high))
    assert _CODEC.decode_members(raw) == (low, high)
    for members in ((high, low), (high, high), (low._replace(run_id="中" * 86),),
                    (high._replace(run_version=True),), (high._replace(run_version=-1),),
                    (high._replace(run_version=_U64 + 1),), (low._replace(state=RunState.SUCCEEDED),)):
        with pytest.raises(HostCancelCborError, match=f"^{_MEMBER}$"):
            _CODEC.encode_members(members)
    for malformed in (b"", b"\x9f\xff", b"\x98\x00", raw + b"\0",
                      _replace_once(raw, b"\x62\xc3\xa9", b"\x62\xff\xa9"),
                      _replace_once(raw, b"\x65state\x03", b"\x65state\x04")):
        with pytest.raises(HostCancelCborError, match=f"^{_MEMBER}$"):
            _CODEC.decode_members(malformed)
    item = _result(1).terminal_proofs[0]
    proof = _CODEC.encode_terminal_proof(item)
    for malformed in (proof + b"\xf6", b"\x9f" + proof[1:] + b"\xff",
                      b"\x85\x42\x00\x00" + proof[4:], proof[:-1] + b"\xf5",
                      proof[:4] + b"\x07" + proof[5:], proof[:4] + b"\x0b" + proof[5:]):
        with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
            _CODEC.decode_terminal_proof(malformed)
    for invalid in (item._replace(terminal_state=RunState.FAILED), item._replace(disposition=0),
                    item._replace(terminal_state=RunState.CREATED), item._replace(terminal_receipt_sha256=b"short")):
        with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
            _CODEC.encode_terminal_proof(invalid)


def test_snapshot_nullable_fields_and_fixed_key_order() -> None:
    """核物理键序、三项独立 null 与原始严格 UTF-8 保持。

    Returns:
        无。
    Raises:
        AssertionError: 快照固定表或签名前像改变。
    """
    fixture = (_FIXTURES / "snapshot.cbor").read_bytes()
    exact = HostCancelClosedSessionSnapshotV1(_snapshot_body(), b"g" * 64)
    assert len(fixture) == 10434 and sha256(fixture).hexdigest() == _SNAPSHOT_SHA
    assert _CODEC.encode_snapshot(exact) == fixture and _CODEC.decode_snapshot(fixture) == exact
    assert fixture.startswith(b"\xb8\x1c\x65state\x66closed\x66source\x66wechat\x69signature\x58\x40")
    for scene, first, last in ((None, "first", "last"), ("场", None, "last"), ("场", "first", None)):
        alternate = exact._replace(body=exact.body._replace(
            scene_name=scene, first_question_preview=first, last_question_preview=last,
            sampling_recovery_fence=None, sampling_recovery_lease_id=None,
        ))
        assert _CODEC.decode_snapshot(_CODEC.encode_snapshot(alternate)) == alternate


def test_snapshot_rejects_missing_wrong_and_hidden_fields() -> None:
    """重复、错序、外部权限键及非原编码不能用重新哈希掩盖。

    Returns:
        无。
    Raises:
        AssertionError: 结构非法输入未拒绝。
    """
    fixed = (_FIXTURES / "snapshot.cbor").read_bytes()
    prefix = b"\x65state\x66closed\x66source\x66wechat"
    alternatives = (
        b"", b"\xb8\x1b" + fixed[2:], b"\xb8\x1d" + fixed[2:] + b"\x67locator\x61x",
        b"\xb8\x1d" + fixed[2:] + b"\x73advance_authority_v\x01",
        b"\xb8\x1d" + fixed[2:] + b"\x70trust_generation\x01",
        _replace_once(fixed, prefix, b"\x66source\x66wechat\x65state\x66closed"),
        _replace_once(fixed, prefix, b"\x65state\x66closed\x65state\x66wechat"),
        _replace_once(fixed, b"\x66source\x66wechat", b"\x66source\x78\x06wechat"),
        _replace_once(fixed, b"\x66source\x66wechat", b"\x66source\x66\xffechat"),
        _replace_once(fixed, b"\x66source\x66wechat", b"\x66source\xc0\x66wechat"),
        _replace_once(fixed, b"\x66source\x66wechat", b"\x66source\x7f\x66wechat\xff"),
        _replace_once(fixed, b"\x66source\x66wechat", b"\x66source\xf9\x00\x00"),
        _replace_once(fixed, b"\x6aturn_count\x1a\x00\x0f\x42\x40", b"\x6aturn_count\x20"),
        _replace_once(fixed, b"\x6aturn_count\x1a\x00\x0f\x42\x40", b"\x6aturn_count\xf5"),
        fixed + b"\xf6",
    )
    for bad in alternatives:
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.decode_snapshot(bad)

    original = _snapshot_body()
    for body in (original._replace(sampling_recovery_lease_id=None), original._replace(sampling_recovery_fence=None),
                 original._replace(sampling_recovery_fence=0), original._replace(signer_key_id="x" * 63),
                 original._replace(execution_delivery_context_cbor=b"x" * 8193),
                 original._replace(archive_readback_receipt_cbor=b"x" * 213),
                 original._replace(turn_count=1_000_001), original._replace(signer_algorithm=2),
                 original._replace(snapshot_schema_version=False), original._replace(session_incarnation=_U64 + 1),
                 original._replace(source="é" * 33), original._replace(source=""), original._replace(state="active")):
        signed = HostCancelClosedSessionSnapshotV1(body, b"g" * 64)
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.encode_snapshot(signed)
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.snapshot_signature_preimage(body)


def test_result_zero_and_mixed_bitmaps_are_exact() -> None:
    """零槽和八位跨界维持原互斥覆盖，已有 CANCELLED 为合法终态。

    Returns:
        无。
    Raises:
        AssertionError: 位图约定或终态槽身份改变。
    """
    empty = _result(0)
    assert empty.cancelled_bitmap == empty.already_terminal_bitmap == b"\x08" + bytes(20)
    assert _CODEC.decode_result(_CODEC.encode_result(empty)) == empty
    value = _result(9)
    proofs = (*value.terminal_proofs[:1], value.terminal_proofs[1]._replace(disposition=1),
              *value.terminal_proofs[2:8], value.terminal_proofs[8]._replace(disposition=1))
    mixed = value._replace(terminal_proofs=proofs, cancelled_bitmap=b"\x01\xbf\x00" + bytes(18),
                           already_terminal_bitmap=b"\x01\x40\x80" + bytes(18))
    assert _CODEC.decode_result(_CODEC.encode_result(mixed)) == mixed
    for wrong in (mixed._replace(already_terminal_bitmap=b"\x01\xc0\x80" + bytes(18)),
                  mixed._replace(cancelled_bitmap=b"\x01\xbe\x00" + bytes(18)),
                  mixed._replace(cancelled_bitmap=b"\x01\xbf\x01" + bytes(18)),
                  mixed._replace(cancelled_bitmap=b"\x08\xbf\x00" + bytes(18)),
                  mixed._replace(terminal_proofs=(proofs[1], proofs[0], *proofs[2:])),
                  mixed._replace(terminal_proofs=proofs[:-1]), mixed._replace(member_count=8)):
        with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
            _CODEC.encode_result(wrong)


def test_full_result_rejects_raw_shape_and_embedded_snapshot_splice() -> None:
    """验证外层 31 项诊断和重新哈希的内层身份错配。

    Returns:
        无。
    Raises:
        AssertionError: invalid raw 或独立错快照被接受。
    """
    value = _result(1)
    raw = _CODEC.encode_result(value)
    for malformed in (b"", b"\x98\x1e" + raw[2:], b"\x98\x20" + raw[2:] + b"\xf6",
                      b"\x99\0\x1f" + raw[2:], raw + b"\xf6", b"\x9f" + raw[2:] + b"\xff"):
        with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
            _CODEC.decode_result(malformed)
    for invalid in (value._replace(schema_name="Other"), value._replace(result_kind=2),
                    value._replace(schema_version=True), value._replace(snapshot_locator="x" * 513),
                    value._replace(close_prepare_receipt_ordinal=0), value._replace(post_writer_epoch=0)):
        with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
            _CODEC.encode_result(invalid)
    with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
        _CODEC.encode_result(value._replace(snapshot_sha256=b"X" * 32))
    original = _snapshot_body()
    for changed in (original._replace(session_id="x" * 256), original._replace(session_incarnation=1),
                    original._replace(clear_generation=1), original._replace(close_barrier_id=b"x" * 16)):
        new = _CODEC.encode_snapshot(HostCancelClosedSessionSnapshotV1(changed, b"g" * 64))
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.encode_result(value._replace(snapshot_cbor=new, snapshot_sha256=sha256(new).digest()))
    with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
        inner = value.snapshot_cbor + b"\xf6"
        _CODEC.encode_result(value._replace(snapshot_cbor=inner, snapshot_sha256=sha256(inner).digest()))


def test_capacity_count_precedes_traversal_on_short_and_maximum_wires() -> None:
    """分别隔离 n157 数量和真实宽度阈值。

    Returns:
        无。
    Raises:
        AssertionError: n157 不受固定拒绝约束。
    """
    with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
        _CODEC.encode_result(_result(157))
    with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
        _CODEC.decode_members(b"\x98\x9d")
    short = _CODEC.encode_result(_result(0))
    prefix = b"\x50" + b"b" * 16
    for short_oversize in (
        _replace_once(short, prefix + b"\x00\x80", prefix + b"\x18\x9d\x80"),
        _replace_once(short, prefix + b"\x00\x80", prefix + b"\x00\x98\x9d"),
        _replace_once(short, b"\x58\x20" + b"m" * 32 + b"\x80", b"\x58\x20" + b"m" * 32 + b"\x98\x9d"),
    ):
        assert len(short_oversize) < 65536
        with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
            _CODEC.decode_result(short_oversize)

    largest = _result(156)
    raw = _CODEC.encode_result(largest)
    members = _CODEC.encode_members(largest.members)
    member = _CODEC.encode_members((HostCancelActiveMemberV1(RunState.QUEUED, "156-" + "r" * 252, _U64),))[1:]
    assert len(member) == 295
    maximum = _replace_once(raw, b"\x18\x9c" + members, b"\x18\x9d\x98\x9d" + members[2:] + member)
    proof_start = b"\x58\x20" + largest.member_root
    maximum = _replace_once(maximum, proof_start + b"\x98\x9c", proof_start + b"\x98\x9d")
    last = _CODEC.encode_terminal_proof(largest.terminal_proofs[-1])
    extra = last[:3] + b"\x9d" + last[4:-33] + b"\x9c" * 32 + b"\x02"
    assert len(extra) == 49
    maximum = _replace_once(maximum, last, last + extra)
    assert len(maximum) == 65763
    with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
        _CODEC.decode_result(maximum)


def test_exact_result_byte_boundary() -> None:
    """以合法结构到达 65536，并以同形态 65537 只触发容量错误。

    Returns:
        无。
    Raises:
        AssertionError: 总字节界限不是 65536。
    """
    body = _snapshot_body()._replace(created_at="x" * 64, last_activity_at="y" * 64, sampling_peer_class=255)
    snapshot = _CODEC.encode_snapshot(HostCancelClosedSessionSnapshotV1(body._replace(source="s" * 57), b"g" * 64))
    over = _CODEC.encode_snapshot(HostCancelClosedSessionSnapshotV1(body._replace(source="s" * 58), b"g" * 64))
    exact = _result(156, snapshot=snapshot)
    accepted = _CODEC.encode_result(exact)
    assert len(accepted) == 65536
    assert _CODEC.decode_result(accepted) == exact
    oversized = exact._replace(snapshot_cbor=over, snapshot_sha256=sha256(over).digest())
    with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
        _CODEC.encode_result(oversized)
    oversized_raw = _replace_once(
        accepted, exact.snapshot_sha256 + b"\x59" + len(snapshot).to_bytes(2, "big") + snapshot,
        oversized.snapshot_sha256 + b"\x59" + len(over).to_bytes(2, "big") + over,
    )
    assert len(oversized_raw) == 65537
    with pytest.raises(HostCancelCborError, match=f"^{_CAPACITY}$"):
        _CODEC.decode_result(oversized_raw)


def test_fixed_real_ed25519_signature_and_preimage() -> None:
    """真实 PyNaCl 验证 RFC 向量、原域前像与明确篡改失败。

    Returns:
        无。
    Raises:
        AssertionError: 签名、原域或独立固定向量漂移。
    """
    signer = SigningKey(_TEST_SEED)
    verifier = VerifyKey(_PUBLIC_KEY)
    assert bytes(signer.verify_key) == _PUBLIC_KEY
    assert signer.sign(b"").signature == _RFC_SIGNATURE
    assert verifier.verify(b"", _RFC_SIGNATURE) == b""

    vector: dict[str, str] = json.loads((_FIXTURES / "signature_v1.json").read_text(encoding="utf-8"))
    assert set(vector) == {
        "preimage_base64", "preimage_sha256", "public_key_hex", "signature_hex",
        "signed_snapshot_base64", "signed_snapshot_sha256",
    }
    body = _snapshot_body()._replace(signer_key_id=sha256(_PUBLIC_KEY).hexdigest())
    preimage = _CODEC.snapshot_signature_preimage(body)
    assert preimage == b64decode(vector["preimage_base64"], validate=True)
    assert preimage.startswith(_DOMAIN + b"\xb8\x1b\x65state\x66closed")
    assert len(preimage) == 10392 and sha256(preimage).hexdigest() == _PREIMAGE_SHA == vector["preimage_sha256"]
    assert bytes.fromhex(vector["public_key_hex"]) == _PUBLIC_KEY
    signed_raw = b64decode(vector["signed_snapshot_base64"], validate=True)
    assert len(signed_raw) == 10434 and sha256(signed_raw).hexdigest() == _SIGNED_SHA == vector["signed_snapshot_sha256"]
    signed = _CODEC.decode_snapshot(signed_raw)
    assert signed.body == body and _CODEC.encode_snapshot(signed) == signed_raw
    assert signer.sign(preimage).signature == signed.signature == _PROJECT_SIGNATURE == bytes.fromhex(vector["signature_hex"])
    assert verifier.verify(_CODEC.snapshot_signature_preimage(signed.body), signed.signature) == preimage

    wrong_domain = b"x" + preimage[1:]
    wrong_field = _replace_once(preimage, b"\x66source\x66wechat", b"\x66source\x66wechaT")
    wrong_omission = _replace_once(preimage, b"\x65state\x66closed", b"")
    for message, signature in (
        (wrong_domain, signed.signature), (wrong_field, signed.signature), (wrong_omission, signed.signature),
        (preimage, signed.signature[:-1] + bytes((signed.signature[-1] ^ 1,))),
        (preimage[:-1] + bytes((preimage[-1] ^ 1,)), signed.signature),
    ):
        with pytest.raises(BadSignatureError):
            verifier.verify(message, signature)
    with pytest.raises(BadSignatureError):
        SigningKey(bytes(32)).verify_key.verify(preimage, signed.signature)



def test_oversized_shared_member_text_fails_without_copy_amplification() -> None:
    """拒绝共享超宽 run_id 时不复制每个成员的无效文本。

    Returns:
        无。
    Raises:
        AssertionError: 固定拒绝不符，或成员路径产生过量临时分配。
    """
    oversized = "z" * 65536
    members = tuple(HostCancelActiveMemberV1(RunState.RUNNING, oversized, version) for version in range(64))
    tracemalloc.start()
    try:
        baseline = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        with pytest.raises(HostCancelCborError, match=f"^{_MEMBER}$"):
            _CODEC.encode_members(members)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak - baseline < 64 * 1024


def test_variable_fields_are_bounded_before_encoding_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """超宽文本和 BLOB 在分配线字段前按其确切诊断停止。

    Args:
        monkeypatch: 观察真实编码器的原 CBOR 头调用。
    Returns:
        无。
    Raises:
        AssertionError: 超宽值进入编码、诊断错误或领证结果变化。
    """
    body = _snapshot_body()
    result = _result(1)
    oversized_text = "z" * 2048
    oversized_blob = b"x" * 16384
    original_head = serialization._head

    def checked_head(major: int, number: int) -> bytes:
        """拒绝实际观察到的未限界文本或 BLOB 进入头编码。

        Args:
            major: 原格式类型。
            number: 原编码器计划发出的字节数或其它参数。
        Returns:
            保留正常头编码结果。
        Raises:
            AssertionError: 原超宽值到达发出线字段的边界。
        """
        assert (major, number) not in ((3, len(oversized_text)), (2, len(oversized_blob)))
        return original_head(major, number)

    monkeypatch.setattr(serialization, "_head", checked_head)
    for malformed in (
        body._replace(source=oversized_text),
        body._replace(execution_delivery_context_cbor=oversized_blob),
        body._replace(sampling_build_sha256=oversized_blob),
        HostCancelClosedSessionSnapshotBodyV1._make((*body[:5], oversized_text, *body[6:])),
    ):
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.encode_snapshot(HostCancelClosedSessionSnapshotV1(malformed, b"g" * 64))
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.snapshot_signature_preimage(malformed)
    for malformed_result, expected in (
        (result._replace(snapshot_locator=oversized_text), _OUTCOME),
        (result._replace(terminal_root=oversized_blob), _OUTCOME),
        (result._replace(snapshot_sha256=oversized_blob), _SNAPSHOT),
        (result._replace(snapshot_cbor=oversized_blob), _SNAPSHOT),
    ):
        with pytest.raises(HostCancelCborError, match=f"^{expected}$"):
            _CODEC.encode_result(malformed_result)
    with pytest.raises(HostCancelCborError, match=f"^{_OUTCOME}$"):
        _CODEC.encode_terminal_proof(result.terminal_proofs[0]._replace(terminal_receipt_sha256=oversized_blob))
    assert _CODEC.decode_result(_CODEC.encode_result(result)) == result


def test_inner_snapshot_bool_has_the_same_fixed_error_in_both_directions() -> None:
    """分别对快照原字节和摘要验证类型诊断一致。

    Returns:
        无。
    Raises:
        AssertionError: 布尔被接受，或内嵌诊断误报为结果诊断。
    """
    original = _result(1)
    raw = _CODEC.encode_result(original)
    for position, encoded in (
        (18, b"\x58\x20" + original.snapshot_sha256),
        (19, b"\x59" + len(original.snapshot_cbor).to_bytes(2, "big") + original.snapshot_cbor),
    ):
        typed_malformed = HostCancelSessionResultV1._make((*original[:position], True, *original[position + 1:]))
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.encode_result(typed_malformed)
        with pytest.raises(HostCancelCborError, match=f"^{_SNAPSHOT}$"):
            _CODEC.decode_result(_replace_once(raw, encoded, b"\xf5"))
