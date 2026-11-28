"""验证 Host V3 纯取消业务合同及回执比对的原字节。"""

from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from pathlib import Path
import sqlite3
from typing import cast

import pytest

from dayu.host import host_store_v3_operation_contracts as c
from dayu.host.host_store_schema import initialize_host_store_v3_staging
from dayu.packaging.host_store_v3 import receipt_archive as a, runtime_broker_handlers as h


_STAMP = "2026-01-02T03:04:05.100+08:00"
_CANCEL = "2026-01-01T19:04:06.100000Z"
_CLOCK = (datetime.fromisoformat(_CANCEL) - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(microseconds=1)
_BUILD = bytes(range(32))
_REQ = c.HostStoreRunCancelRequestV1("run_size_probe", "running", 7, "a22-synthetic-cancel", "user_cancelled")
_REQ_HEX = (
    "a60001016e72756e5f73697a655f70726f6265026772756e6e696e67030704746132322d73796e7468657469632d63616e63656c"
    "056e757365725f63616e63656c6c6564"
)
_CONFLICT = "^IDENTITY_CONFLICT$"
_REPLAY_ERROR = "^RUN_CANCEL_FIRST_REQUEST_IDENTITY_INVALID$"
_SHAPE = "^SCHEMA_DRIFT$"
_INVALID = "^INVALID_REQUEST$"
_BEGIN = Path(__file__).resolve().parents[1] / "fixtures/host_store_v3/operation_receipt_schema_v1.json"


def _metadata(width: int) -> str:
    """构造有指定原宽度的合成 JSON。

    Args:
        width: 包括空格、键与引号的总 UTF-8 字节数。
    Returns:
        未规范化的原 JSON。
    Raises:
        AssertionError: 宽度不足。
    """
    prefix, suffix = '{ "chat_key" : "', '", "filtered": false }'
    assert width > len(prefix) + len(suffix)
    return prefix + "m" * (width - len(prefix) - len(suffix)) + suffix


def _before(width: int = 288) -> c.RunRecordV1:
    """构造合成的普通活跃原行。

    Args:
        width: metadata 原字节宽度。
    Returns:
        原 offset 时间、subnormal REAL 位型和完整列。
    Raises:
        AssertionError: metadata 无法表示。
    """
    return c.RunRecordV1(
        _REQ.run_id, None, "prompt", None, "running", _STAMP, _STAMP, None, None, None, None, None, "NONE",
        None, 42, bytes.fromhex("0000000000000001"), None, _metadata(width), 7,
    )


def _plan(
    row: c.RunRecordV1, req: c.HostStoreRunCancelRequestV1 = _REQ, clock: int = _CLOCK,
) -> c._RunCancelFirstPlanV1:
    """调用真实纯候选及首次结果规划。

    Args:
        row: 选中的合成前像。
        req: 原 typed 申请。
        clock: 已选定、不访问系统时钟的微秒。
    Returns:
        精确业务规划。
    Raises:
        AssertionError 或 HostStoreOperationReadError: 不可形成首办。
    """
    candidate = c._classify_sessionless_run_cancel_v1(req, row, "ORDINARY")
    assert isinstance(candidate, c._RunCancelFirstCandidateV1)
    return c._plan_run_cancel_first_v1(candidate, clock, _BUILD)


def test_request_and_context_independent_goldens() -> None:
    """核对 client bytes、附录及两种独立身份。"""
    raw = c.encode_host_store_run_cancel_request_v1(_REQ)
    assert raw.hex() == _REQ_HEX
    assert c.decode_host_store_run_cancel_request_v1(raw) == _REQ
    context = c._encode_run_cancel_request_context(_REQ, _BUILD)
    assert (len(context), sha256(context).hexdigest()) == (
        149, "22fd7b944b7f16085e2fd326e05ed6cd2970693a17e2fdf708efa3bc84d1d469",
    )
    assert c._decode_run_cancel_request_context(context) == (_REQ, _BUILD)
    semantic = c._run_cancel_semantic_key(_REQ)
    assert semantic.hex() == "71e3217dbd46dbb7d2940b8f407fb1b3b9ab614b517aa7f155b373c93af96ebd"
    assert c._run_cancel_semantic_key(replace(_REQ, first_cancel_reason="timeout", expected_row_version=1)) == semantic
    for modified in (
        c._encode_run_cancel_request_context(_REQ, bytes(32)),
        c._encode_run_cancel_request_context(replace(_REQ, first_cancel_reason="timeout"), _BUILD),
        c._encode_run_cancel_request_context(replace(_REQ, expected_row_version=1), _BUILD),
    ):
        assert sha256(modified).digest() != sha256(context).digest()
    assert c._run_cancel_semantic_key(replace(_REQ, request_id="new")) != semantic
    assert c._run_cancel_semantic_key(replace(_REQ, run_id="new")) != semantic


@pytest.mark.parametrize("bad", (
    b"", b"\xa6\x00\xf5", b"\xa6\x00\x18\x01", b"\xa6\x01\x01", b"\xa7\x00\x01",
    bytes.fromhex(_REQ_HEX) + b"\x00", bytes.fromhex(_REQ_HEX)[:5] + b"\xff" + bytes.fromhex(_REQ_HEX)[6:],
    bytes.fromhex(_REQ_HEX).replace(b"\x03\x07", b"\x03\xf5"), b"x" * 2049,
))
def test_request_rejects_noncanonical_bytes(bad: bytes) -> None:
    """坏形状不能经 client decoder 获得请求。"""
    with pytest.raises(c.HostStoreOperationReadError, match=_INVALID):
        c.decode_host_store_run_cancel_request_v1(bad)


@pytest.mark.parametrize("invalid", (
    replace(_REQ, run_id=""), replace(_REQ, run_id="nul\x00"), replace(_REQ, request_id="一" * 43),
    replace(_REQ, expected_row_version=True), replace(_REQ, expected_row_version=1 << 63),
    replace(_REQ, expected_state="outcome_pending_commit"), replace(_REQ, first_cancel_reason="other"),
))
def test_client_rejects_invalid_typed_fields(invalid: c.HostStoreRunCancelRequestV1) -> None:
    """精确类型、枚举与 wire 界即使绕过 decode 也要成立。"""
    with pytest.raises(c.HostStoreOperationReadError, match=_INVALID):
        c.encode_host_store_run_cancel_request_v1(invalid)


def test_typed_subclasses_utf8_boundary_and_context_mutations() -> None:
    """UTF8 双字和上下文定宽不能借子类或篡改附录绕过。"""
    text_type = type("SyntheticText", (str,), {})
    bytes_type = type("SyntheticBytes", (bytes,), {})
    integer_type = type("SyntheticInteger", (int,), {})
    boundary = replace(_REQ, request_id="é" * 64)
    assert c.decode_host_store_run_cancel_request_v1(c.encode_host_store_run_cancel_request_v1(boundary)) == boundary
    for bad in (replace(_REQ, run_id=text_type("synthetic")), replace(_REQ, expected_row_version=integer_type(7))):
        with pytest.raises(c.HostStoreOperationReadError, match=_INVALID):
            c.encode_host_store_run_cancel_request_v1(bad)
    raw = c._encode_run_cancel_request_context(_REQ, _BUILD)
    for bad_frame in (
        raw[:-1] + b"!", raw.replace(b"HOST_RUNTIME", b"HOST_CHANGED"), raw + b"x", bytes_type(raw),
        raw.replace(b"\x07\x58\x20", b"\x07\x58\x1f"),
    ):
        with pytest.raises(c.HostStoreOperationReadError, match=_INVALID):
            c._decode_run_cancel_request_context(bad_frame)
    with pytest.raises(c.HostStoreOperationReadError, match=_INVALID):
        c._encode_run_cancel_request_context(_REQ, b"x" * 31)


@pytest.mark.parametrize("state", ("created", "queued", "running"))
def test_fresh_active_row_and_exact_compare(state: str) -> None:
    """三活跃态只按本 state/version 首次成案。"""
    before = replace(_before(), state=state, started_at=_STAMP if state == "running" else None)
    request = replace(_REQ, expected_state=state)
    plan = _plan(before, request)
    assert plan.result.after == replace(
        before, row_version=8, cancel_request_lineage="V1", first_cancel_request_id=request.request_id,
        cancel_requested_at=_CANCEL, cancel_requested_reason="user_cancelled",
    )
    assert plan.result.before == before and plan.result_sha256 == sha256(plan.canonical_result_bytes).digest()
    assert plan.post_business_root_sha256 != plan.pre_business_root_sha256
    for mismatch in (replace(request, expected_state="succeeded"), replace(request, expected_row_version=6)):
        with pytest.raises(c.HostStoreRunCancelIdentityError, match=_CONFLICT):
            c._classify_sessionless_run_cancel_v1(mismatch, before, "ORDINARY")


def test_scope_and_live_lineage_priority() -> None:
    """纯判定区分现有谱系，以同一个内部结果遮蔽受保护行。"""
    row = _before()
    absent = c._classify_sessionless_run_cancel_v1(_REQ, None, None)
    assert absent.kind == "UNAVAILABLE"
    assert c._classify_sessionless_run_cancel_v1(_REQ, row, "PREPARATION") == absent
    assert c._classify_sessionless_run_cancel_v1(_REQ, row, "OUTCOME_VISIBLE") == absent
    assert c._classify_sessionless_run_cancel_v1(_REQ, replace(row, session_id="scope"), "ORDINARY") == absent
    with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
        c._classify_sessionless_run_cancel_v1(_REQ, None, "ORDINARY")
    with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
        c._classify_sessionless_run_cancel_v1(_REQ, replace(row, run_id="different"), "ORDINARY")
    post = _plan(row).result.after
    assert c._classify_sessionless_run_cancel_v1(_REQ, post, "ORDINARY").kind == "REQUIRE_ORIGINAL_RECEIPT"
    for reason, expected in (("user_cancelled", "ALREADY_REQUESTED_SAME_REASON"), ("timeout", "RUN_CANCEL_REQUEST_CONFLICT")):
        request = replace(_REQ, first_cancel_reason=reason, request_id="later")
        observed = c._classify_sessionless_run_cancel_v1(request, post, "ORDINARY")
        assert isinstance(observed, c._RunCancelObservationV1)
        array = b"\x81" + c._encode_run_row(post)
        root = sha256(b"DAYU_HOST_STORE_RUN_PUBLIC_ROWS_V1\0" + b"\0" * 7 + b"\x01" + len(array).to_bytes(8, "big") + array)
        assert observed.kind == expected and observed.current == post and observed.applied is False
        assert observed.row_root_sha256 == root.digest()


@pytest.mark.parametrize("state", ("succeeded", "failed", "cancelled", "unsettled"))
def test_terminal_observation_never_mints_a_legacy_first_id(state: str) -> None:
    """已终结行只观察，只有同一 V1 ID 才要求原回执。"""
    previous = _plan(_before()).result.after
    terminal = replace(previous, state=state, completed_at=_CANCEL, row_version=9)
    assert c._classify_sessionless_run_cancel_v1(_REQ, terminal, "ORDINARY").kind == "REQUIRE_ORIGINAL_RECEIPT"
    assert c._classify_sessionless_run_cancel_v1(replace(_REQ, request_id="other"), terminal, "ORDINARY").kind == "TERMINAL_OBSERVED"
    legacy = replace(terminal, first_cancel_request_id=None, cancel_request_lineage="LEGACY_TERMINAL")
    observed = c._classify_sessionless_run_cancel_v1(_REQ, legacy, "ORDINARY")
    assert isinstance(observed, c._RunCancelObservationV1)
    assert observed.kind == "TERMINAL_OBSERVED" and observed.applied is False
    assert observed.current.first_cancel_request_id is None


def test_time_and_version_edge_cases() -> None:
    """原时间 chronology、真实数值边沿和正整数样本必须同时匹配。"""
    before = _before()
    high = (1 << 63) - 1
    with pytest.raises(c.HostStoreRunCancelIdentityError, match=_CONFLICT):
        c._classify_sessionless_run_cancel_v1(replace(_REQ, expected_row_version=high), replace(before, row_version=high), "ORDINARY")
    max_clock = 253_402_300_799_999_999
    assert _plan(before, clock=max_clock).result.after.cancel_requested_at == "9999-12-31T23:59:59.999999Z"
    for bad in (True, 0, max_clock + 1, _CLOCK - 9_000_000):
        with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
            _plan(before, clock=bad)


def test_native_large_observed_row_feeds_pure_codec(tmp_path: Path) -> None:
    """真实 c07 RUN_READ 原 TEXT/REAL 可生成完整大逻辑结果。"""
    path = tmp_path / "cancel-large.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA synchronous=FULL")
        writer.execute("PRAGMA foreign_keys=ON")
        writer.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(writer)
        writer.commit()
        writer.execute(
            "INSERT INTO runs(run_id,service_type,state,created_at,started_at,owner_pid,"
            "owner_process_start_time,metadata_json,row_version) VALUES (?,'prompt','running',?,?,42,?,?,7)",
            (_REQ.run_id, _STAMP, _STAMP, 5e-324, _metadata(70_000)),
        )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        raw = h._read_run_v1(reader, c.HostStoreRunReadRequestV1(_REQ.run_id))
        before = c.decode_host_store_run_read_response_v1(raw).rows[0]
        original = c._encode_run_row(before)
        assert (len(original), sha256(original).hexdigest()) == (
            70_143, "0cbd81a7237cb1050621108048409b16dd417658e2de8bae3998e45c27b769ba",
        )
        result = _plan(before).canonical_result_bytes
        assert (len(result), sha256(result).hexdigest()) == (
            140_376, "e7892ba732f254fa0892becd87ae98bd58b85ecb2e1c3b6fd7aaf6c1674e18b1",
        )
        assert reader.execute("SELECT state,row_version,cancel_request_lineage FROM runs").fetchone() == ("running", 7, "NONE")
        assert reader.execute("SELECT count(*) FROM host_store_operation_receipts").fetchone() == (0,)


def test_exact_result_version_boundary_and_wrong_mode() -> None:
    """完整字节的 65536/65537 界唯一选择结果版本。"""
    row = _before(32_582)
    at_limit, above = _plan(row), _plan(row, replace(_REQ, request_id=_REQ.request_id + "a"))
    assert (len(at_limit.canonical_result_bytes), at_limit.canonical_result_bytes[:3]) == (65_536, b"\xa5\x00\x01")
    assert (len(above.canonical_result_bytes), above.canonical_result_bytes[:3]) == (65_537, b"\xa5\x00\x02")
    for frame, wrong in ((at_limit, b"\x02"), (above, b"\x01")):
        raw = frame.canonical_result_bytes
        assert c.decode_host_store_run_cancel_first_result_v1(raw) == frame.result
        for invalid in (raw[:2] + wrong + raw[3:], raw[:-1], raw + b"\x00"):
            with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
                c.decode_host_store_run_cancel_first_result_v1(invalid)
    with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
        c.decode_host_store_run_cancel_first_result_v1(b"x" * 33_688_580)


def test_result_biggest_valid_metadata_and_session_are_preserved() -> None:
    """两条最大 metadata 行及最大可达 full result 保完整原字段。"""
    row = _before(16_777_216)
    plan = _plan(row)
    assert (len(plan.canonical_result_bytes), plan.result_sha256.hex()) == (
        33_554_808, "aa01970a371e81932d8717b71307d990de72e8e18b230068974757e53ed451e4",
    )
    assert plan.pre_business_root_sha256.hex() == "b58b8f677adce47835b32fcc6c4c9289e662a7536b9d2c11be38878fd3aa50a0"
    assert plan.post_business_root_sha256.hex() == "0eebe5876953cb3920fec77bf78f7559b9ee89b554dfd668e7fb760d7f908216"
    del plan
    original_time = "2026-01-02T03:04:05.100000+08:00"
    before = replace(
        row, run_id="r" * 256, session_id="z" * 256, service_type="p" * 256,
        scene_name="s" * 256, created_at=original_time, started_at=original_time, error_summary="e" * 65_536,
        owner_pid=(1 << 63) - 1, owner_boot_id="b" * 256, row_version=(1 << 63) - 2,
    )
    after = replace(
        before, cancel_requested_at=_CANCEL, cancel_requested_reason="user_cancelled",
        first_cancel_request_id="i" * 128, cancel_request_lineage="V1", row_version=(1 << 63) - 1,
    )
    pair = c.HostStoreRunCancelFirstResultV1(before, after)
    raw = c.encode_host_store_run_cancel_first_result_v1(pair)
    assert (len(raw), sha256(raw).hexdigest()) == (
        33_688_579, "61657c86f1f42ace8944ed6c16bfdee748aec0817cea41070cdbcc270a4645b5",
    )
    assert c.decode_host_store_run_cancel_first_result_v1(raw) == pair
    del raw
    null_pair = c.HostStoreRunCancelFirstResultV1(replace(before, session_id=None), replace(after, session_id=None))
    raw = c.encode_host_store_run_cancel_first_result_v1(null_pair)
    assert (len(raw), sha256(raw).hexdigest()) == (
        33_688_063, "a2f38ef28e43e7192f371d569a9fe2339f1ad847080ad3678fa5a1bae6dea1b6",
    )
    assert c.decode_host_store_run_cancel_first_result_v1(raw) == null_pair


def _original_receipt(plan: c._RunCancelFirstPlanV1, *, changed: Mapping[int, a.HostStoreReceiptScalarV1] | None = None) -> bytes:
    """在原 A0 结构夹具上合成可独立 rehash 的回执材料，不提交。

    Args:
        plan: 纯计划的真实业务 bytes。
        changed: 可选的精确被改字段。
    Returns:
        原结构 A0 wrapper，boot/M/epoch 仅为结构输入。
    Raises:
        HostStoreOperationReceiptSchemaError: 不满足 A0 的合成分支。
    """
    golden = loads(_BEGIN.read_bytes())
    sample = next(v for v in golden["vectors"] if v["fields"][3] == "RUN_CANCEL_REQUEST_V1" and v["fields"][13] == "APPLIED")
    fields = cast(list[a.HostStoreReceiptScalarV1], [
        bytes.fromhex(raw) if raw is not None and field["kind"] in ("blob", "digest") else raw
        for field, raw in zip(golden["body_fields"], sample["fields"], strict=True)
    ])
    fields[6:9] = [plan.request_sha256, plan.canonical_request_bytes, plan.semantic_key_sha256]
    fields[11:13] = [plan.pre_business_root_sha256, plan.post_business_root_sha256]
    fields[14:16] = [plan.result_sha256, plan.canonical_result_bytes]
    fields[95:99] = [_REQ.run_id, _REQ.request_id, _REQ.request_id, 8]
    fields[101] = _CLOCK
    for key, value in (changed or {}).items():
        fields[key] = value
    return a.HostStoreReceiptArchiveSerializerV1.encode_receipt(
        a.HostStoreReceiptArchiveSerializerV1.seal(a.HostStoreOperationReceiptBodyV1(tuple(fields))),
    )


def _context(current: c.RunRecordV1, request: c.HostStoreRunCancelRequestV1 = _REQ) -> c._RunCancelOriginalRequiredV1:
    """从真实纯 classifier 取有原谱系的待查状态。

    Args:
        current: 验待查原回执的当前合成行。
        request: 同一 first ID 的申请。
    Returns:
        无权威意味的已判定待查材料。
    Raises:
        AssertionError: 不能形成本分支。
    """
    result = c._classify_sessionless_run_cancel_v1(request, current, "ORDINARY")
    assert isinstance(result, c._RunCancelOriginalRequiredV1)
    return result


def test_original_replay_after_terminal_and_same_version_comparison() -> None:
    """同版本精确后像和随后已终结都恢复原版本字节。"""
    plan = _plan(_before())
    raw = _original_receipt(plan)
    post = plan.result.after
    ordinal = a.HostStoreReceiptArchiveSerializerV1.decode_receipt(raw).body.fields[0]
    matched = h._match_run_cancel_original_receipt_v1(_context(post), raw, _BUILD)
    assert matched.result == plan.result and matched.receipt_ordinal == ordinal
    body = raw[2:-35]
    receipt_digest = sha256(b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0" + len(body).to_bytes(8, "big") + body).digest()
    assert raw[-35:] == b"\x01\x58\x20" + receipt_digest and matched.receipt_sha256 == receipt_digest.hex()
    kind3 = (
        b"\xa9\x00\x01\x01\x03\x02\x6erun_size_probe"
        b"\x03\x74a22-synthetic-cancel\x04\x74a22-synthetic-cancel"
        b"\x05\x67APPLIED\x06\x08\x07\x01\x08\x58\x20"
    ) + receipt_digest
    assert matched.expected_operation_member == kind3
    later = replace(post, state="succeeded", completed_at=_CANCEL, row_version=9, metadata_json="{}")
    assert h._match_run_cancel_original_receipt_v1(_context(later), raw, _BUILD) == matched
    for drift in (
        replace(post, metadata_json="{}"), replace(post, owner_pid=43), replace(post, row_version=7),
        replace(later, cancel_requested_reason="timeout"), replace(later, cancel_requested_at="2026-01-01T19:04:05.100000Z"),
    ):
        with pytest.raises(c.HostStoreRunCancelIdentityError, match=_REPLAY_ERROR):
            h._match_run_cancel_original_receipt_v1(_context(drift), raw, _BUILD)


def test_original_match_refuses_valid_rehashed_but_wrong_material() -> None:
    """相同 envelope 形状或重算外层摘要仍不足以替换首办。"""
    plan = _plan(_before())
    current = _context(plan.result.after)
    raw = _original_receipt(plan)
    for mutate in (
        {4: 2}, {13: "IDEMPOTENT"}, {6: bytes(32)}, {8: bytes(32)}, {11: bytes(32)}, {12: bytes(32)},
        {14: bytes(32)}, {95: "different-run"}, {96: "other-id"}, {97: "other-first"},
        {98: 9}, {101: _CLOCK + 1}, {7: b"\x01"},
    ):
        with pytest.raises(c.HostStoreRunCancelIdentityError, match=_REPLAY_ERROR):
            h._match_run_cancel_original_receipt_v1(current, _original_receipt(plan, changed=mutate), _BUILD)
    hostile_result = c.encode_host_store_run_cancel_first_result_v1(
        replace(plan.result, before=replace(plan.result.before, owner_pid=43), after=replace(plan.result.after, owner_pid=43)),
    )
    with pytest.raises(c.HostStoreRunCancelIdentityError, match=_REPLAY_ERROR):
        h._match_run_cancel_original_receipt_v1(
            current, _original_receipt(plan, changed={14: sha256(hostile_result).digest(), 15: hostile_result}), _BUILD,
        )
    for context, body, build in (
        (current, raw[:-1], _BUILD), (current, raw, bytes(32)),
        (_context(plan.result.after, replace(_REQ, expected_row_version=6)), raw, _BUILD),
        (_context(plan.result.after, replace(_REQ, first_cancel_reason="timeout")), raw, _BUILD),
    ):
        with pytest.raises(c.HostStoreRunCancelIdentityError, match=_REPLAY_ERROR):
            h._match_run_cancel_original_receipt_v1(context, body, build)


@pytest.mark.parametrize("visibility", ("PREPARATION", "OUTCOME_VISIBLE"))
def test_detached_candidate_and_original_context_recheck_visibility(visibility: c.HostStoreRunVisibilityV1) -> None:
    """相同公开列组合也不能替代当前普通行的实际三态判断。"""
    before = _before()
    candidate = c._classify_sessionless_run_cancel_v1(_REQ, before, "ORDINARY")
    assert isinstance(candidate, c._RunCancelFirstCandidateV1)
    with pytest.raises(c.HostStoreOperationReadError, match=_SHAPE):
        c._plan_run_cancel_first_v1(replace(candidate, visibility=visibility), _CLOCK, _BUILD)
    plan = _plan(before)
    original = _context(plan.result.after)
    with pytest.raises(c.HostStoreRunCancelIdentityError, match=_REPLAY_ERROR):
        h._match_run_cancel_original_receipt_v1(replace(original, visibility=visibility), _original_receipt(plan), _BUILD)
