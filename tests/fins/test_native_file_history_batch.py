"""S4a operation codec、历史 policy bootstrap 和 journal 首次绑定 CPU 测试。"""

from __future__ import annotations

import hashlib
import asyncio
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Iterator
from types import TracebackType
import io
import json
import os
import stat
from dataclasses import replace
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import (
    NativeDeleteIntent,
    NativeFileLocationKind,
    NativeFileVersionRecordV1,
    NativeFileVersionReference,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryOperationV1,
    NativeHistoryPolicy,
    NativeMetadataAssignment,
    NativeMetadataManifestEntry,
    NativeOperationState,
    NativePublishIntent,
    NativeReadAttempt,
    NativeReadLimits,
    NativeReadBudget,
    NativeReadReservation,
    NativeReadOutcome,
    NativeTargetState,
    encode_native_policy,
    native_policy_sha256,
    native_record_sha256,
)
from dayu.fins.storage import native_history_journal
from dayu.fins.storage.native_history_journal import (
    NativeHistoryJournalStore,
    decode_native_operation,
    encode_native_operation,
)
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from dayu.fins.storage._fs_native_history import _NativeFsOwner, _native_tree_manifest, _remove_native_tree

_NOW = datetime(2026, 10, 21, 3, 0, tzinfo=timezone.utc)
_LATER = datetime(2027, 10, 21, 3, 0, tzinfo=timezone.utc)
_BODY_HASH = hashlib.sha256(b"abc").hexdigest()
_SOURCE_META = b'{"files":[]}'
_PROCESSED_META = b'{"files":[],"file_history":{}}'
_META_HASH = hashlib.sha256(_SOURCE_META).hexdigest()


def _policy(*, repository_id: UUID | None = None, store_id: UUID | None = None) -> NativeHistoryPolicy:
    """建立有界且同 backend 可轮换的测试策略。

    Args:
        repository_id: 可选 repository 身份。
        store_id: 可选 store 身份。
    Returns:
        新的策略值。
    Raises:
        NativeHistoryError: 测试参数非法。
    """

    return NativeHistoryPolicy(
        repository_id=repository_id or uuid4(),
        store_id=store_id or uuid4(),
        policy_id=uuid4(),
        endpoint_url="https://s3.example.invalid",
        region="us-east-1",
        bucket="history-test-bucket",
        retention_seconds=86_400,
        connect_timeout_seconds=1.0,
        read_timeout_seconds=2.0,
        max_operation_targets=8,
        max_metadata_files=16,
        max_metadata_bytes=10_000,
        read_limits=NativeReadLimits(
            max_object_bytes=10_000,
            max_native_read_reservation_bytes=100_000,
            max_backend_attempts=32,
            max_read_chunk_bytes=4096,
        ),
    )


def _manifest() -> tuple[NativeMetadataManifestEntry, ...]:
    """建立非空且有固定相对路径的 before 清单。

    Args:
        无。
    Returns:
        一个 metadata 文件条目。
    Raises:
        NativeHistoryError: 测试常量非法。
    """

    return (NativeMetadataManifestEntry("filings/doc_1/meta.json", len(_SOURCE_META), _META_HASH),)


def _initial(policy: NativeHistoryPolicy, *, before: bool = True) -> NativeHistoryOperationV1:
    """建立初始 OPEN operation。

    Args:
        policy: 绑定策略。
        before: 是否存在非空 before metadata。
    Returns:
        未冻 operation。
    Raises:
        NativeHistoryError: 测试常量非法。
    """

    return NativeHistoryOperationV1(
        operation_id=uuid4().hex,
        ticker="ABC",
        repository_id=policy.repository_id,
        store_id=policy.store_id,
        policy_id=policy.policy_id,
        policy_sha256=native_policy_sha256(policy),
        created_at=_NOW,
        state=NativeOperationState.OPEN,
        targets_frozen=False,
        targets=(),
        delete_targets=(),
        read_attempts=(),
        before_target_exists=before,
        before_manifest=_manifest() if before else (),
        prepared_manifest=None,
        after_manifest=None,
        assignments=(),
    )


def _target(policy: NativeHistoryPolicy, operation_id: str, *, state: NativeTargetState) -> NativePublishIntent:
    """建立含合法状态依赖的 publish target。

    Args:
        policy: 原始策略。
        operation_id: 所属 operation。
        state: 欲生成的 target 状态。
    Returns:
        强类型意图。
    Raises:
        NativeHistoryError: 状态或测试值非法。
    """

    target_id = uuid4()
    version_id = uuid4()
    final_key = "ABC/filings/doc_1/report.pdf"
    staging_key = f".dayu-staging/native/{operation_id}/{target_id}/{_BODY_HASH}"
    staged = state in {
        NativeTargetState.STAGED,
        NativeTargetState.COPY_DISPATCHED,
        NativeTargetState.COPIED,
        NativeTargetState.READ_VERIFIED,
        NativeTargetState.RECORD_DURABLE,
    }
    copied = state in {NativeTargetState.COPIED, NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
    verified = state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
    record = (
        NativeFileVersionRecordV1(
            repository_id=policy.repository_id,
            store_id=policy.store_id,
            policy_id=policy.policy_id,
            policy_sha256=native_policy_sha256(policy),
            file_version_id=version_id,
            operation_id=operation_id,
            final_key=final_key,
            staging_key=staging_key,
            staging_version_id="stage-v1",
            final_version_id="final-v1",
            raw_sha256=_BODY_HASH,
            byte_length=3,
            content_type="application/pdf",
            recorded_at=_NOW,
            retain_until=_LATER,
        )
        if verified
        else None
    )
    return NativePublishIntent(
        target_id=target_id,
        file_version_id=version_id,
        final_key=final_key,
        staging_key=staging_key,
        raw_sha256=_BODY_HASH,
        byte_length=3,
        content_type="application/pdf",
        metadata={"purpose": "test"},
        recorded_at=_NOW,
        retain_until=_LATER,
        location_kind=NativeFileLocationKind.SOURCE,
        target_state=state,
        staging_version_id="stage-v1" if staged else None,
        final_version_id="final-v1" if copied else None,
        record_candidate=record,
    )


def _advanced(
    policy: NativeHistoryPolicy,
    *,
    state: NativeTargetState = NativeTargetState.READ_VERIFIED,
    complete: bool = True,
) -> NativeHistoryOperationV1:
    """建立已冻 target 与可选配对读取证据的合成 wire。

    Args:
        policy: 原始策略。
        state: target 状态。
        complete: 是否有唯一 COMPLETE。
    Returns:
        强类型 operation。
    Raises:
        NativeHistoryError: 领域模型拒绝非法测试值。
    """

    initial = _initial(policy)
    target = _target(policy, initial.operation_id, state=state)
    attempts = (
        (NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),) if complete else ()
    )
    after = None
    assignments: tuple[NativeMetadataAssignment, ...] = ()
    if state is NativeTargetState.RECORD_DURABLE:
        assert target.record_candidate is not None
        reference = NativeFileVersionReference(
            policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
        )
        assignments = (NativeMetadataAssignment(target.target_id, "filings/doc_1/meta.json", "report.pdf", reference),)
        after = _manifest()
    return replace(
        initial,
        targets_frozen=True,
        targets=(target,),
        read_attempts=attempts,
        prepared_manifest=_manifest(),
        after_manifest=after,
        assignments=assignments,
    )


def _json_bytes(value: dict[str, JsonValue]) -> bytes:
    """对测试修改后的 JSON 值生成 canonical bytes。

    Args:
        value: 测试 JSON 对象。
    Returns:
        规范字节。
    Raises:
        TypeError: 测试数据不可编码。
    """

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _write_portfolio_files(ticker_root: Path, files: dict[str, bytes]) -> tuple[NativeMetadataManifestEntry, ...]:
    """在测试 ticker 根写入原字节并生成精确预期清单。

    Args:
        ticker_root: pytest workspace 内的固定 ticker 根。
        files: 相对路径到原字节的映射。
    Returns:
        UTF-8 路径排序的 manifest。
    Raises:
        OSError: 测试文件创建失败。
    """

    entries: list[NativeMetadataManifestEntry] = []
    for relative_path, raw in files.items():
        path = ticker_root.joinpath(*relative_path.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        entries.append(NativeMetadataManifestEntry(relative_path, len(raw), hashlib.sha256(raw).hexdigest()))
    return tuple(sorted(entries, key=lambda entry: entry.relative_path.encode("utf-8")))


def test_exact_codec_all_nested_shapes_and_canonical_rejection() -> None:
    """覆盖完整 target、delete、attempt、manifest、assignment 与严格键。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 严格编码性质被破坏。
    """

    policy = _policy()
    operation = _advanced(policy, state=NativeTargetState.RECORD_DURABLE)
    target = operation.targets[0]
    assert target.record_candidate is not None
    old_ref = NativeFileVersionReference(policy.repository_id, uuid4(), "a" * 64)
    operation = replace(
        operation,
        delete_targets=(NativeDeleteIntent("ABC/materials/doc_2/old.pdf", old_ref),),
        read_attempts=(
            NativeReadAttempt(1, uuid4(), None, old_ref, 4, NativeReadOutcome.FAILED, 1),
            NativeReadAttempt(2, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),
        ),
    )
    raw = encode_native_operation(operation, policy)
    assert decode_native_operation(raw, policy) == operation
    assert not raw.endswith(b"\n")
    data = json.loads(raw)
    assert data["targets"][0]["location_kind"] == "SOURCE"
    assert data["targets"][0]["record_candidate"]["retention_mode"] == "COMPLIANCE"
    assert data["assignments"][0]["reference"]["repository_id"] == str(policy.repository_id)
    assert raw == _json_bytes(data)

    bad_values = []
    for section in ("targets", "delete_targets", "read_attempts", "before_manifest", "assignments"):
        broken = json.loads(raw)
        broken[section][0]["unexpected"] = 1
        bad_values.append(_json_bytes(broken))
    nested_record = json.loads(raw)
    nested_record["targets"][0]["record_candidate"]["unexpected"] = 1
    bad_values.append(_json_bytes(nested_record))
    nested_ref = json.loads(raw)
    nested_ref["assignments"][0]["reference"]["unexpected"] = 1
    bad_values.append(_json_bytes(nested_ref))
    missing = json.loads(raw)
    del missing["targets"][0]["location_kind"]
    bad_values.append(_json_bytes(missing))
    for bad in bad_values:
        with pytest.raises(NativeHistoryError):
            decode_native_operation(bad, policy)
    with pytest.raises(NativeHistoryError):
        decode_native_operation(raw.replace(b'"schema":', b'"schema":"duplicate","schema":', 1), policy)
    with pytest.raises(NativeHistoryError):
        decode_native_operation(raw + b"\n", policy)
    with pytest.raises(NativeHistoryError):
        decode_native_operation(raw[:-1] + b',"x":NaN}', policy)


def test_bidirectional_publication_attempt_pairing() -> None:
    """READ_VERIFIED/RECORD_DURABLE 与唯一 COMPLETE 精确双向配对。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 配对约束失效。
    """

    policy = _policy()
    for state in (NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE):
        valid = _advanced(policy, state=state)
        assert decode_native_operation(encode_native_operation(valid, policy), policy) == valid
        for attempts in (
            (),
            valid.read_attempts + (replace(valid.read_attempts[0], ordinal=2, read_id=uuid4()),),
            (replace(valid.read_attempts[0], actual_received_bytes=2),),
            (replace(valid.read_attempts[0], target_id=uuid4()),),
        ):
            with pytest.raises(NativeHistoryError):
                encode_native_operation(replace(valid, read_attempts=attempts), policy)
    copied = _advanced(policy, state=NativeTargetState.COPIED, complete=False)
    reserved = replace(
        copied,
        read_attempts=(
            NativeReadAttempt(1, uuid4(), copied.targets[0].target_id, None, 4, NativeReadOutcome.RESERVED, None),
        ),
    )
    assert decode_native_operation(encode_native_operation(reserved, policy), policy) == reserved
    with pytest.raises(NativeHistoryError):
        encode_native_operation(
            replace(
                copied,
                read_attempts=(
                    NativeReadAttempt(1, uuid4(), copied.targets[0].target_id, None, 4, NativeReadOutcome.COMPLETE, 3),
                ),
            ),
            policy,
        )


def test_codec_type_depth_and_capacity_bounds() -> None:
    """bool/int、非法 UTF-8、深度和原策略 cap 均受限。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 有界解码性质失效。
    """

    policy = _policy()
    raw = encode_native_operation(_initial(policy), policy)
    data = json.loads(raw)
    data["version"] = True
    with pytest.raises(NativeHistoryError):
        decode_native_operation(_json_bytes(data), policy)
    data = json.loads(raw)
    data["before_target_exists"] = 1
    with pytest.raises(NativeHistoryError):
        decode_native_operation(_json_bytes(data), policy)
    with pytest.raises(NativeHistoryError):
        decode_native_operation(raw + b"\xff", policy)
    deep = b"[" * 11 + b"0" + b"]" * 11
    with pytest.raises(NativeHistoryError):
        decode_native_operation(deep, policy)
    cap = (
        65_536
        + policy.max_operation_targets * 262_144
        + policy.read_limits.max_backend_attempts * 1024
        + policy.max_metadata_files * 32_768
    )
    with pytest.raises(NativeHistoryError) as error:
        decode_native_operation(b" " * (cap + 1), policy)
    assert error.value.code is NativeHistoryErrorCode.CAPACITY


def test_prepared_target_uses_original_policy_object_cap_and_old_policy_read(tmp_path: Path) -> None:
    """无 attempt 的 PREPARED 长度也须满足 P1；P2 收紧不拒 P1 只读。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 原策略容量或历史读取边界失效。
    """

    p1 = _policy()
    initial = _initial(p1, before=False)
    target = _target(p1, initial.operation_id, state=NativeTargetState.PREPARED)
    legal = replace(initial, targets=(target,))
    raw = encode_native_operation(legal, p1)
    oversized = replace(target, byte_length=p1.read_limits.max_object_bytes + 1)
    with pytest.raises(NativeHistoryError) as error:
        encode_native_operation(replace(initial, targets=(oversized,)), p1)
    assert error.value.code is NativeHistoryErrorCode.CAPACITY
    decoded = json.loads(raw)
    decoded["targets"][0]["byte_length"] = p1.read_limits.max_object_bytes + 1
    with pytest.raises(NativeHistoryError) as error:
        decode_native_operation(_json_bytes(decoded), p1)
    assert error.value.code is NativeHistoryErrorCode.CAPACITY

    p2 = replace(p1, policy_id=uuid4(), read_limits=replace(p1.read_limits, max_object_bytes=2))
    NativeHistoryRecordStore(tmp_path, p1, create_directories=True).publish_policy_once(p1)
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    journal = (
        tmp_path / ".dayu" / "fins_history" / "v1" / str(p1.repository_id) / "operations" / f"{legal.operation_id}.json"
    )
    journal.write_bytes(raw)
    journal.chmod(0o600)
    assert NativeHistoryJournalStore(tmp_path, p2, create_directories=False).read_operation(legal.operation_id) == legal


def test_initial_create_once_codec_nonempty_before_and_policy_rotation(tmp_path: Path) -> None:
    """初态非空 before 值可持久 roundtrip，旧 OPEN 按原 P1 重读。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 首次绑定或轮换语义失效。
    """

    p1 = _policy()
    records = NativeHistoryRecordStore(tmp_path, p1, create_directories=True)
    records.publish_policy_once(p1)
    initial = _initial(p1, before=True)
    before_path = tmp_path / "portfolio" / "ABC" / "filings" / "doc_1" / "meta.json"
    before_path.parent.mkdir(parents=True)
    before_path.write_bytes(_SOURCE_META)
    store = NativeHistoryJournalStore(tmp_path, p1, create_directories=True)
    store.create_operation_once(initial)
    store.create_operation_once(initial)
    assert store.read_operation(initial.operation_id) == initial
    p2 = replace(p1, policy_id=uuid4(), max_metadata_files=1)
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    rotated = NativeHistoryJournalStore(tmp_path, p2, create_directories=False)
    assert rotated.read_operation(initial.operation_id) == initial
    with pytest.raises(NativeHistoryError):
        rotated.create_operation_once(_initial(p2))
    with pytest.raises(NativeHistoryConflict):
        store.create_operation_once(replace(initial, created_at=_LATER))


def test_policy_temp_and_linked_final_are_preserved_but_unknown_name_fails(tmp_path: Path) -> None:
    """合法 S1 temp 不扩大 cap、不当正式策略，未知目录项拒绝。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: bootstrap 安全分类失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    policies = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "policies"
    final = policies / f"{policy.policy_id}.json"
    linked_temp = policies / f".{policy.policy_id}.json.abcdefgh.tmp"
    os.link(final, linked_temp)
    assert store._policies_by_id()[policy.policy_id] == policy
    linked_temp.unlink()
    orphan = policies / f".{uuid4()}.json.abcdefgh.tmp"
    orphan.write_bytes(b"incomplete")
    orphan.chmod(0o600)
    assert store._policies_by_id()[policy.policy_id] == policy
    (policies / "unknown.json").write_bytes(b"x")
    with pytest.raises(NativeHistoryError):
        store._policies_by_id()


def test_journal_crash_link_window_and_poison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """link 后目录 fsync 故障保留证据，旧 owner poison，fresh 可读。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 故障注入工具。
    Returns:
        无。
    Raises:
        AssertionError: 不确定窗口可被误报成功。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    initial = _initial(policy, before=False)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    original = native_history_journal._fsync_directory

    def fail_once(descriptor: int) -> None:
        """仅首个 journal 目录 sync 失败。

        Args:
            descriptor: owner 目录句柄。
        Returns:
            无。
        Raises:
            OSError: 注入一次失败。
        """

        monkeypatch.setattr(native_history_journal, "_fsync_directory", original)
        raise OSError("injected journal directory fsync failure")

    monkeypatch.setattr(native_history_journal, "_fsync_directory", fail_once)
    with pytest.raises(OSError):
        store.create_operation_once(initial)
    with pytest.raises(NativeHistoryError) as error:
        store.create_operation_once(initial)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    assert fresh.read_operation(initial.operation_id) == initial


def test_final_operations_directory_close_error_poisons_same_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """最终目录 close 不确定时同实例必须拒绝不同新 operation ID。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 最后 close 故障注入。
    Returns:
        无。
    Raises:
        AssertionError: poison 门失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    first = _initial(policy, before=False)
    second = _initial(policy, before=False)
    operations = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    operations_stat = operations.stat()
    original = native_history_journal._close_fd_checked
    closes = 0

    def close_then_fail(descriptor: int, primary: BaseException | None) -> None:
        """仅在本次 create 的 operations 最终 close 后抛错。

        Args:
            descriptor: 待关闭目录句柄。
            primary: 已存在主错误。
        Returns:
            无。
        Raises:
            OSError: 注入最终 close 失败。
        """

        nonlocal closes
        current = os.fstat(descriptor)
        is_operations = (current.st_dev, current.st_ino) == (operations_stat.st_dev, operations_stat.st_ino)
        if is_operations:
            closes += 1
        original(descriptor, primary)
        if is_operations and closes == 3:
            monkeypatch.setattr(native_history_journal, "_close_fd_checked", original)
            raise OSError("injected final operations directory close failure")

    monkeypatch.setattr(native_history_journal, "_close_fd_checked", close_then_fail)
    with pytest.raises(OSError, match="injected final"):
        store.create_operation_once(first)
    assert closes == 3
    with pytest.raises(NativeHistoryError) as error:
        store.create_operation_once(second)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert not (operations / f"{second.operation_id}.json").exists()


def test_initial_before_scans_all_raw_files_and_strict_document_metadata(tmp_path: Path) -> None:
    """manifest/registry/body 原字节均计入，四类文档位置严格解析。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 完整树扫描或清单比对失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    files = {
        "meta.json": b"company registry bytes",
        "资料.json": b"raw UTF-8 registry name",
        "filings/filing_manifest.json": b"filing registry bytes",
        "filings/_download_rejections.json": b"rejection registry bytes",
        "filings/doc_1/meta.json": _SOURCE_META,
        "filings/.rejections/rejected_1/meta.json": _SOURCE_META,
        "materials/material_manifest.json": b"material registry bytes",
        "processed/manifest.json": b"processed registry bytes",
        "processed/doc_2/tool_snapshot_meta.json": _PROCESSED_META,
        "processed/doc_2/sections.json": b"body included in original before manifest",
    }
    manifest = _write_portfolio_files(ticker_root, files)
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    store.create_operation_once(initial)
    assert store.read_operation(initial.operation_id) == initial
    assert len(manifest) == len(files)


def test_initial_before_allows_fixed_empty_structural_roots(tmp_path: Path) -> None:
    """已存在 ticker 可含三个空结构根且 manifest 为空。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 固定空根被误拒。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    for name in ("filings", "materials", "processed"):
        (ticker_root / name).mkdir(parents=True)
    initial = replace(_initial(policy, before=False), before_target_exists=True)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    store.create_operation_once(initial)
    assert store.read_operation(initial.operation_id) == initial


def test_initial_before_mismatch_rejected_before_journal_and_idempotent_retry(tmp_path: Path) -> None:
    """真实 ticker 存在性与 L/H 清单不一致时零新 journal；同字节重试幂等。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: begin 快照核对失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker_root, {"meta.json": b"company"})
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    false_absence = _initial(policy, before=False)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(false_absence)
    journal_root = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    assert not (journal_root / f"{false_absence.operation_id}.json").exists()
    wrong_hash = replace(manifest[0], raw_sha256="0" * 64)
    wrong_manifest = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=(wrong_hash,))
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(wrong_manifest)
    assert not (journal_root / f"{wrong_manifest.operation_id}.json").exists()
    correct = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store.create_operation_once(correct)
    (ticker_root / "meta.json").write_bytes(b"changed after first begin")
    store.create_operation_once(correct)
    assert store.read_operation(correct.operation_id) == correct


@pytest.mark.parametrize(
    "directory", ["filings/doc_missing", "filings/.rejections", "materials/doc_missing", "processed/doc_missing"]
)
def test_initial_before_rejects_extra_empty_business_directory(tmp_path: Path, directory: str) -> None:
    """相同文件元组下额外可见空业务目录必须拒绝。

    Args:
        tmp_path: pytest workspace。
        directory: 待注入的空业务目录。
    Returns:
        无。
    Raises:
        AssertionError: 目录闭包失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    (ticker_root / directory).mkdir(parents=True)
    initial = replace(_initial(policy, before=False), before_target_exists=True)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(initial)


def test_rejections_directory_requires_valid_metadata_subtree(tmp_path: Path) -> None:
    """`.rejections` 中只有普通文件仍不构成有效拒绝文档子树。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 目录闭包把普通文件错当有效文档。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker_root, {"filings/.rejections/stray.json": b"stray"})
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(initial)


def test_initial_before_rejects_symlinked_portfolio_directory(tmp_path: Path) -> None:
    """ticker 下业务目录即使指向同 UID 有效树也不能经 symlink 扫描。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 目录 nofollow 门失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    ticker_root.mkdir(parents=True)
    outside = tmp_path / "outside-filings"
    _write_portfolio_files(outside, {"doc_1/meta.json": _SOURCE_META})
    (ticker_root / "filings").symlink_to(outside, target_is_directory=True)
    initial = replace(_initial(policy, before=False), before_target_exists=True)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises((NativeHistoryError, OSError)):
        store.create_operation_once(initial)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "unreadable", "invalid_strict_meta"])
def test_initial_before_rejects_unsafe_file_and_bad_document_metadata(tmp_path: Path, kind: str) -> None:
    """拒绝 symlink、树外 alias、无法读取文件和不合法文档 metadata。

    Args:
        tmp_path: pytest workspace。
        kind: 故障类别。
    Returns:
        无。
    Raises:
        AssertionError: 文件安全或 S3b strict codec 门失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker_root, {"filings/doc_1/meta.json": _SOURCE_META})
    meta = ticker_root / "filings" / "doc_1" / "meta.json"
    if kind == "symlink":
        meta.unlink()
        outside = tmp_path / "outside-file"
        outside.write_bytes(_SOURCE_META)
        meta.symlink_to(outside)
    elif kind == "hardlink":
        os.link(meta, tmp_path / "outside-alias")
    elif kind == "unreadable":
        meta.chmod(0o000)
    else:
        meta.write_bytes(b'{"files":[{"name":"report.pdf","uri":"s3://bucket/key"}]}')
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises((NativeHistoryError, OSError)):
        store.create_operation_once(initial)


@pytest.mark.parametrize("bound", ["files", "bytes"])
def test_initial_before_enforces_file_count_and_total_byte_caps(tmp_path: Path, bound: str) -> None:
    """真实扫描按当前 P1 的文件数和原字节总额独立拒绝超限。

    Args:
        tmp_path: pytest workspace。
        bound: 被缩紧的策略额度。
    Returns:
        无。
    Raises:
        AssertionError: 实际扫描容量门失效。
    """

    base = _policy()
    policy = replace(base, max_metadata_files=1) if bound == "files" else replace(base, max_metadata_bytes=4)
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    if bound == "files":
        _write_portfolio_files(ticker_root, {"meta.json": b"a", "registry.json": b"b"})
    else:
        _write_portfolio_files(ticker_root, {"meta.json": b"12345"})
    initial = replace(_initial(policy, before=False), before_target_exists=True)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises(NativeHistoryError) as error:
        store.create_operation_once(initial)
    assert error.value.code is NativeHistoryErrorCode.CAPACITY


@pytest.mark.parametrize("window", ["short_eof", "close"])
def test_initial_before_requires_full_eof_and_successful_file_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str
) -> None:
    """读取不足或文件 close 未确认时绝不建立初始 journal。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 文件读取故障注入。
        window: 短读 EOF 或 close 窗口。
    Returns:
        无。
    Raises:
        AssertionError: 错误证据被误报为完整 before。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker_root, {"meta.json": b"nonempty company bytes"})
    file_stat = (ticker_root / "meta.json").stat()
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    if window == "short_eof":
        original_read = native_history_journal.os.read

        def premature_eof(descriptor: int, amount: int) -> bytes:
            """仅对指定 metadata 文件提前返回 EOF。

            Args:
                descriptor: 文件句柄。
                amount: 读取长度。
            Returns:
                空字节或原读取结果。
            Raises:
                OSError: 原读取失败。
            """

            current = os.fstat(descriptor)
            if (current.st_dev, current.st_ino) == (file_stat.st_dev, file_stat.st_ino):
                return b""
            return original_read(descriptor, amount)

        monkeypatch.setattr(native_history_journal.os, "read", premature_eof)
    else:
        original_close = native_history_journal._close_fd_checked

        def close_then_fail(descriptor: int, primary: BaseException | None) -> None:
            """成功关闭 metadata fd 后注入 close 未确认。

            Args:
                descriptor: 文件或目录句柄。
                primary: 先前错误。
            Returns:
                无。
            Raises:
                OSError: 注入文件 close 失败。
            """

            current = os.fstat(descriptor)
            match = (current.st_dev, current.st_ino) == (file_stat.st_dev, file_stat.st_ino)
            original_close(descriptor, primary)
            if match:
                raise OSError("injected metadata file close failure")

        monkeypatch.setattr(native_history_journal, "_close_fd_checked", close_then_fail)
    with pytest.raises((NativeHistoryError, OSError)):
        store.create_operation_once(initial)
    journal_root = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    assert not (journal_root / f"{initial.operation_id}.json").exists()


def test_initial_before_detects_ticker_directory_replacement_during_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """扫描已锚定旧目录后 ticker 路径变更，create 必须拒绝。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 路径替换注入。
    Returns:
        无。
    Raises:
        AssertionError: 重开链身份核验失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker_root = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker_root, {"meta.json": b"company"})
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    original = native_history_journal._read_metadata_file

    def replace_ticker(parent_fd: int, name: str, cap: int) -> bytes:
        """在文件读取前把可见 ticker 目录替换为另一 inode。

        Args:
            parent_fd: 已打开的原目录句柄。
            name: 原文件名。
            cap: 文件额度。
        Returns:
            旧目录中的原字节。
        Raises:
            NativeHistoryError: 原始安全读取失败。
        """

        ticker_root.rename(ticker_root.with_name("ABC-moved"))
        ticker_root.mkdir(mode=0o755)
        monkeypatch.setattr(native_history_journal, "_read_metadata_file", original)
        return original(parent_fd, name, cap)

    monkeypatch.setattr(native_history_journal, "_read_metadata_file", replace_ticker)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(initial)


def test_fixed_private_read_rejects_symlink_and_external_hardlink(tmp_path: Path) -> None:
    """固定 journal 读取拒绝符号链接和外部硬链接 alias。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 安全打开约束失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    initial = _initial(policy, before=False)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    store.create_operation_once(initial)
    journal = (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "operations"
        / f"{initial.operation_id}.json"
    )
    external = tmp_path / "external-alias"
    os.link(journal, external)
    with pytest.raises(NativeHistoryError):
        store.read_operation(initial.operation_id)

    external.unlink()
    journal.unlink()
    journal.symlink_to(tmp_path / "missing")
    with pytest.raises(NativeHistoryError):
        store.read_operation(initial.operation_id)


def test_create_rejects_replaced_fsynced_temp_and_poisons_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """已 fsync temp 名被替换后不得报告 final 耐久。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: 精确 link 窗口注入。
    Returns:
        无。
    Raises:
        AssertionError: 替换证据未被拒绝或被删除。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    original_link = os.link
    root = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    replaced_names: list[str] = []

    def substitute_then_link(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int, follow_symlinks: bool) -> None:
        """在真实 link 前替换同名源文件。

        Args:
            src: temp 名。
            dst: final 名。
            src_dir_fd: 源父目录。
            dst_dir_fd: 目标父目录。
            follow_symlinks: 原调用的 nofollow 标志。
        Returns:
            无。
        Raises:
            OSError: 实际 I/O 失败。
        """

        source = root / src
        source.rename(root / f"{src}.original-evidence")
        source.write_bytes(b"injected noncanonical journal")
        source.chmod(0o600)
        replaced_names.append(src)
        original_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(native_history_journal.os, "link", substitute_then_link)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(initial)
    assert replaced_names and (root / replaced_names[0]).exists()
    assert (root / f"{initial.operation_id}.json").read_bytes() == b"injected noncanonical journal"
    with pytest.raises(NativeHistoryError) as error:
        store.create_operation_once(_initial(policy, before=False))
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("addition", ["file", "empty_business_directory"])
def test_before_root_mutation_after_enumeration_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, addition: str
) -> None:
    """同 inode 的根目录在扫描期间新增条目必须拒绝 begin。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: 根枚举之后的确定注入。
        addition: 文件或空业务目录。
    Returns:
        无。
    Raises:
        AssertionError: 新增条目被遗漏后仍发布 journal。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker, {"meta.json": b"company"})
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    original = native_history_journal._read_metadata_file

    def add_after_enumeration(parent_fd: int, name: str, cap: int) -> bytes:
        """读取已枚举文件时新增根条目。

        Args:
            parent_fd: 已打开目录。
            name: 文件名。
            cap: 字节额度。
        Returns:
            原文件字节。
        Raises:
            OSError: 实际 I/O 失败。
        """

        raw = original(parent_fd, name, cap)
        if addition == "file":
            (ticker / "unseen.json").write_bytes(b"new")
        else:
            (ticker / "filings" / "ghost").mkdir(parents=True)
        return raw

    monkeypatch.setattr(native_history_journal, "_read_metadata_file", add_after_enumeration)
    with pytest.raises(NativeHistoryError):
        store.create_operation_once(initial)
    journal = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    assert not (journal / f"{initial.operation_id}.json").exists()


def test_before_close_uncertainty_blocks_same_owner_but_fresh_owner_can_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """关闭不确定后必须换 fresh owner，普通验证拒绝仍可纠正重试。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: 文件 close 故障注入。
    Returns:
        无。
    Raises:
        AssertionError: 同 owner 在 close 未确认后继续发布。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker, {"meta.json": b"company"})
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    original = os.close
    metadata_stat = (ticker / "meta.json").stat()

    def close_then_raise(descriptor: int) -> None:
        """仅目标 metadata 的真实 close 后抛不确定错误。

        Args:
            descriptor: 已打开资源。
        Returns:
            无。
        Raises:
            OSError: 目标 close 不确定。
        """

        current = os.fstat(descriptor)
        original(descriptor)
        if (current.st_dev, current.st_ino) == (metadata_stat.st_dev, metadata_stat.st_ino):
            raise OSError("injected close uncertainty")

    monkeypatch.setattr(native_history_journal.os, "close", close_then_raise)
    with pytest.raises(OSError, match="uncertainty"):
        store.create_operation_once(initial)
    monkeypatch.setattr(native_history_journal.os, "close", original)
    with pytest.raises(NativeHistoryError) as error:
        store.create_operation_once(initial)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises(NativeHistoryError):
        fresh.create_operation_once(replace(initial, before_manifest=()))
    fresh.create_operation_once(initial)
    assert fresh.read_operation(initial.operation_id) == initial


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_cleanup_control_flow_priority_preserves_exception_identity(
    monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """普通主错遇 cleanup 控制流必须传播同一控制对象，原控制流仍优先。

    Args:
        monkeypatch: close 注入。
        control_type: 四种取消或进程控制流。
    Returns:
        无。
    Raises:
        AssertionError: 传播对象或优先级错误。
    """

    control = control_type()
    ordinary = OSError("ordinary failure")

    def fail_close(descriptor: int) -> None:
        """模拟 close 产生指定控制对象。

        Args:
            descriptor: 合成 fd，无实际资源。
        Returns:
            无。
        Raises:
            BaseException: 原控制对象。
        """

        raise control

    monkeypatch.setattr(native_history_journal.os, "close", fail_close)
    with pytest.raises(control_type) as caught:
        native_history_journal._close_fd_checked(-1, ordinary)
    assert caught.value is control
    with pytest.raises(control_type) as caught:
        native_history_journal._close_fd_checked(-1, control)
    assert caught.value is control


@pytest.mark.parametrize("actual", [0, 4])
def test_old_reference_complete_rejects_nonexact_actual_length(actual: int) -> None:
    """旧 ref 的 COMPLETE 也必须严格等于声明 L。

    Args:
        actual: 与 L3 不相等的实际读取长度。
    Returns:
        无。
    Raises:
        AssertionError: 矛盾成功长度获准 roundtrip。
    """

    policy = _policy()
    reference = NativeFileVersionReference(policy.repository_id, uuid4(), "a" * 64)
    valid = replace(
        _initial(policy),
        read_attempts=(NativeReadAttempt(1, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    wire = json.loads(encode_native_operation(valid, policy))
    wire["read_attempts"][0]["actual_received_bytes"] = actual
    with pytest.raises(NativeHistoryError):
        decode_native_operation(_json_bytes(wire), policy)
    invalid = replace(valid, read_attempts=(replace(valid.read_attempts[0], actual_received_bytes=actual),))
    with pytest.raises(NativeHistoryError):
        encode_native_operation(invalid, policy)


@pytest.mark.parametrize(
    "length,outcome,actual",
    [
        (3, NativeReadOutcome.COMPLETE, 3),
        (0, NativeReadOutcome.COMPLETE, 0),
        (3, NativeReadOutcome.FAILED, 1),
        (3, NativeReadOutcome.FAILED, 4),
    ],
)
def test_old_reference_exact_complete_and_failed_wire_controls(
    length: int, outcome: NativeReadOutcome, actual: int
) -> None:
    """精确成功、零长度成功、失败短读与额外探测字节仍合法。

    Args:
        length: 声明 L。
        outcome: 成功或失败。
        actual: 实际返回字节。
    Returns:
        无。
    Raises:
        AssertionError: 合法 wire 被拒绝。
    """

    policy = _policy()
    reference = NativeFileVersionReference(policy.repository_id, uuid4(), "a" * 64)
    operation = replace(
        _initial(policy),
        read_attempts=(NativeReadAttempt(1, uuid4(), None, reference, length + 1, outcome, actual),),
    )
    assert decode_native_operation(encode_native_operation(operation, policy), policy) == operation


def test_parent_directory_replacement_is_detected_after_anchored_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """父目录在打开后被替换时，旧目录字节不能冒充当前 journal。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 路径替换故障注入工具。
    Returns:
        无。
    Raises:
        AssertionError: 替换后读取被误报成功。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    initial = _initial(policy, before=False)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    store.create_operation_once(initial)
    operations = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    original = native_history_journal._private_read

    def replace_parent(path: Path, cap: int, directory_fd: int, *, links: int = 1) -> bytes:
        """在 journal fd 已固定后替换名字对应的目录。

        Args:
            path: 固定 owner 文件路径。
            cap: 读取字节上限。
            directory_fd: 已打开的父目录句柄。
            links: 允许的 link count。
        Returns:
            原目录的完整字节。
        Raises:
            NativeHistoryError: 原始安全读取失败。
        """

        if path.parent == operations:
            moved = operations.with_name("operations-moved")
            operations.rename(moved)
            operations.mkdir(mode=0o700)
            monkeypatch.setattr(native_history_journal, "_private_read", original)
        return original(path, cap, directory_fd, links=links)

    monkeypatch.setattr(native_history_journal, "_private_read", replace_parent)
    with pytest.raises(NativeHistoryError):
        store.read_operation(initial.operation_id)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_original_control_flow_survives_ordinary_cleanup(
    monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """原控制流遇普通 cleanup 错误仍传播原对象。

    Args:
        monkeypatch: close 故障注入。
        control_type: 原始控制流类型。
    Returns:
        无。
    Raises:
        AssertionError: 原控制流身份被替换。
    """

    control = control_type()

    def ordinary_cleanup(descriptor: int) -> None:
        """产生普通清理错误。

        Args:
            descriptor: 合成句柄。
        Returns:
            无。
        Raises:
            OSError: 合成关闭错误。
        """

        raise OSError("ordinary cleanup")

    monkeypatch.setattr(native_history_journal.os, "close", ordinary_cleanup)
    with pytest.raises(control_type) as caught:
        native_history_journal._close_fd_checked(-1, control)
    assert caught.value is control


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_private_read_cleanup_control_flow_preserves_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """private read 的普通主错不能遮蔽 cleanup 控制流。

    Args:
        tmp_path: 隔离目录。
        monkeypatch: read/close 注入。
        control_type: 清理控制流类型。
    Returns:
        无。
    Raises:
        AssertionError: 控制对象被吞或替换。
    """

    path = tmp_path / "private.json"
    path.write_bytes(b"test")
    path.chmod(0o600)
    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original_close = os.close
    control = control_type()

    def failed_read(descriptor: int, amount: int) -> bytes:
        """产生普通读取错误。

        Args:
            descriptor: 文件句柄。
            amount: 读取数量。
        Returns:
            不返回。
        Raises:
            OSError: 原读取失败。
        """

        raise OSError("ordinary read")

    def control_close(descriptor: int) -> None:
        """真实关闭文件后产生控制流。

        Args:
            descriptor: 文件句柄。
        Returns:
            不返回。
        Raises:
            BaseException: 指定原控制对象。
        """

        original_close(descriptor)
        raise control

    monkeypatch.setattr(native_history_journal.os, "read", failed_read)
    monkeypatch.setattr(native_history_journal.os, "close", control_close)
    try:
        with pytest.raises(control_type) as caught:
            native_history_journal._private_read(path, 10, parent_fd)
        assert caught.value is control
    finally:
        original_close(parent_fd)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("ordinary_primary", [False, True])
def test_ticker_cleanup_attempts_remaining_owned_resources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    control_type: type[BaseException],
    ordinary_primary: bool,
) -> None:
    """多个已生目录必须全部尝试关闭，cleanup 控制流按原身份传播。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: 目录操作和 close 注入。
        control_type: 清理控制流类型。
        ordinary_primary: 打开 ticker 时是否先产生普通主错。
    Returns:
        无。
    Raises:
        AssertionError: 清理被提前中止或控制流身份被替换。
    """

    policy = _policy()
    ticker = tmp_path / "portfolio" / "ABC"
    ticker.mkdir(parents=True)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    portfolio_stat = ticker.parent.stat()
    original_close = os.close
    original_open = native_history_journal._open_metadata_directory
    closed: list[tuple[int, int]] = []
    control = control_type()

    def close_and_control(descriptor: int) -> None:
        """仅 portfolio close 产生控制流，其余关闭仍记录。

        Args:
            descriptor: 目录句柄。
        Returns:
            无。
        Raises:
            BaseException: 指定控制对象。
        """

        current = os.fstat(descriptor)
        identity = (current.st_dev, current.st_ino)
        closed.append(identity)
        original_close(descriptor)
        if identity == (portfolio_stat.st_dev, portfolio_stat.st_ino):
            raise control

    def maybe_fail_ticker(parent_fd: int, name: str) -> int:
        """按测试参数在 ticker 打开前产生普通错误。

        Args:
            parent_fd: 父目录句柄。
            name: 单级名字。
        Returns:
            实际打开的目录 fd。
        Raises:
            OSError: 注入或实际打开错误。
        """

        if name == "ABC" and ordinary_primary:
            raise OSError("ordinary ticker open")
        return original_open(parent_fd, name)

    monkeypatch.setattr(native_history_journal.os, "close", close_and_control)
    monkeypatch.setattr(native_history_journal, "_open_metadata_directory", maybe_fail_ticker)
    with pytest.raises(control_type) as caught:
        store._open_ticker_fd("ABC")
    assert caught.value is control
    assert len(closed) == (2 if ordinary_primary else 3)
    workspace_stat = tmp_path.stat()
    assert (workspace_stat.st_dev, workspace_stat.st_ino) in closed
    if not ordinary_primary:
        ticker_stat = ticker.stat()
        assert (ticker_stat.st_dev, ticker_stat.st_ino) in closed


@pytest.mark.parametrize("fault", ["cancellation", "validation_and_close"])
def test_begin_uncertainty_poisons_even_when_primary_is_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """取消或普通校验主错附带 close 不确定时均阻止同 owner。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: 扫描和 close 注入。
        fault: 取消或校验主错加 close 错误。
    Returns:
        无。
    Raises:
        AssertionError: 不确定 begin 后仍能写入。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    ticker = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(ticker, {"meta.json": b"company"})
    initial = replace(_initial(policy, before=False), before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    original_read = native_history_journal._read_metadata_file
    original_close = os.close
    ticker_stat = ticker.stat()
    failure = (
        asyncio.CancelledError()
        if fault == "cancellation"
        else NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    )

    def fail_scan(parent_fd: int, name: str, cap: int) -> bytes:
        """以原对象中断扫描。

        Args:
            parent_fd: 已打开父目录。
            name: 文件名字。
            cap: 字节额度。
        Returns:
            不返回。
        Raises:
            BaseException: 测试指定主错。
        """

        raise failure

    def maybe_fail_close(descriptor: int) -> None:
        """验证主错时使 ticker close 不确定。

        Args:
            descriptor: 已打开资源。
        Returns:
            无。
        Raises:
            OSError: 测试指定 close 错误。
        """

        current = os.fstat(descriptor)
        original_close(descriptor)
        if fault == "validation_and_close" and (current.st_dev, current.st_ino) == (
            ticker_stat.st_dev,
            ticker_stat.st_ino,
        ):
            raise OSError("ticker close unknown")

    monkeypatch.setattr(native_history_journal, "_read_metadata_file", fail_scan)
    monkeypatch.setattr(native_history_journal.os, "close", maybe_fail_close)
    with pytest.raises(type(failure)) as caught:
        store.create_operation_once(initial)
    assert caught.value is failure
    monkeypatch.setattr(native_history_journal, "_read_metadata_file", original_read)
    monkeypatch.setattr(native_history_journal.os, "close", original_close)
    with pytest.raises(NativeHistoryError) as blocked:
        store.create_operation_once(initial)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    NativeHistoryJournalStore(tmp_path, policy, create_directories=True).create_operation_once(initial)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_create_temp_cleanup_control_flow_still_closes_parent_and_poisons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """temp 写入普通失败后的 cleanup 控制流仍须关闭父目录并 poison。

    Args:
        tmp_path: 隔离 workspace。
        monkeypatch: write/close 故障注入。
        control_type: 关闭 temp 时的控制流。
    Returns:
        无。
    Raises:
        AssertionError: 控制流身份、剩余清理或 poison 不满足。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    original_write = os.write
    original_close = os.close
    temp_descriptors: list[int] = []
    closed_after_temp: list[int] = []
    control = control_type()

    def failed_write(descriptor: int, data: bytes) -> int:
        """temp 第一次写入产生普通错误。

        Args:
            descriptor: temp fd。
            data: 预期 canonical 字节。
        Returns:
            不返回。
        Raises:
            OSError: 注入写入失败。
        """

        temp_descriptors.append(descriptor)
        raise OSError("ordinary temp write")

    def close_temp_with_control(descriptor: int) -> None:
        """真实关闭 temp 后抛控制流并记录后续 parent 清理。

        Args:
            descriptor: 待关闭资源。
        Returns:
            无。
        Raises:
            BaseException: 原控制对象。
        """

        original_close(descriptor)
        if temp_descriptors:
            closed_after_temp.append(descriptor)
            if descriptor == temp_descriptors[0]:
                raise control

    monkeypatch.setattr(native_history_journal.os, "write", failed_write)
    monkeypatch.setattr(native_history_journal.os, "close", close_temp_with_control)
    with pytest.raises(control_type) as caught:
        store.create_operation_once(initial)
    assert caught.value is control
    assert len(closed_after_temp) == 2
    monkeypatch.setattr(native_history_journal.os, "write", original_write)
    monkeypatch.setattr(native_history_journal.os, "close", original_close)
    with pytest.raises(NativeHistoryError) as blocked:
        store.create_operation_once(initial)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


def _body_path(tmp_path: Path, policy: NativeHistoryPolicy, operation_id: str, target_id: UUID) -> Path:
    """派生固定 body candidate 的磁盘路径。

    Args:
        tmp_path: pytest workspace 根。
        policy: 绑定策略。
        operation_id: canonical 批次 id。
        target_id: 候选 target 身份。
    Returns:
        固定 owner 内的 body 路径。
    Raises:
        无。
    """

    return (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "operations"
        / operation_id
        / f"{target_id}.body"
    )


def _write_journal(tmp_path: Path, policy: NativeHistoryPolicy, operation: NativeHistoryOperationV1) -> None:
    """绕过 create_operation_once，直接按 canonical 字节落地任意合法 operation 夹具。

    Args:
        tmp_path: pytest workspace 根。
        policy: operation 所绑定的原始策略。
        operation: 已满足完整 codec/领域校验的夹具。
    Returns:
        无。
    Raises:
        NativeHistoryError: operation/policy 不规范。
    """

    raw = encode_native_operation(operation, policy)
    journal = (
        tmp_path
        / ".dayu"
        / "fins_history"
        / "v1"
        / str(policy.repository_id)
        / "operations"
        / f"{operation.operation_id}.json"
    )
    journal.write_bytes(raw)
    journal.chmod(0o600)


def _retarget_intent(
    target: NativePublishIntent,
    target_id: UUID,
    *,
    operation_id: str | None = None,
    byte_length: int | None = None,
    raw_sha256: str | None = None,
) -> NativePublishIntent:
    """把意图换绑到新 operation_id/target_id/原始字节属性，并同步重写 staging_key 与配对 record。

    Args:
        target: 原始意图。
        target_id: 欲绑定的新候选 target 身份。
        operation_id: 可选覆盖的所属批次 id。
        byte_length: 可选覆盖的原始长度。
        raw_sha256: 可选覆盖的原始摘要。
    Returns:
        身份、staging_key 与配对 record 一致替换后的意图。
    Raises:
        AssertionError: staging_key 形状与测试预期不符。
    """

    parts = target.staging_key.split("/")
    assert len(parts) == 5
    final_operation_id = operation_id if operation_id is not None else parts[2]
    final_sha256 = raw_sha256 if raw_sha256 is not None else target.raw_sha256
    final_length = byte_length if byte_length is not None else target.byte_length
    parts[2] = final_operation_id
    parts[3] = str(target_id)
    parts[4] = final_sha256
    new_staging_key = "/".join(parts)
    record = target.record_candidate
    if record is not None:
        record = replace(
            record,
            operation_id=final_operation_id,
            staging_key=new_staging_key,
            raw_sha256=final_sha256,
            byte_length=final_length,
        )
    return replace(
        target,
        target_id=target_id,
        staging_key=new_staging_key,
        raw_sha256=final_sha256,
        byte_length=final_length,
        record_candidate=record,
    )


def _retarget(operation: NativeHistoryOperationV1, operation_id: str, target_id: UUID) -> NativeHistoryOperationV1:
    """把 `_advanced` 生成的单 target 合成 operation 换绑到指定 operation_id/target_id。

    Args:
        operation: 由 `_advanced` 生成的单 target operation。
        operation_id: 欲绑定的 canonical 批次 id。
        target_id: 欲绑定的候选 target 身份。
    Returns:
        字段一致替换后的 operation。
    Raises:
        AssertionError: 测试前置条件不满足。
    """

    assert len(operation.targets) == 1
    old_id = operation.targets[0].target_id
    retargeted = _retarget_intent(operation.targets[0], target_id, operation_id=operation_id)
    retargeted_record = retargeted.record_candidate
    attempts = tuple(
        replace(attempt, target_id=target_id) if attempt.target_id == old_id else attempt
        for attempt in operation.read_attempts
    )
    assignments = tuple(
        (
            replace(
                assignment,
                target_id=target_id,
                reference=replace(
                    assignment.reference,
                    record_sha256=(
                        native_record_sha256(retargeted_record)
                        if retargeted_record is not None
                        else assignment.reference.record_sha256
                    ),
                ),
            )
            if assignment.target_id == old_id
            else assignment
        )
        for assignment in operation.assignments
    )
    return replace(
        operation,
        operation_id=operation_id,
        targets=(retargeted,),
        read_attempts=attempts,
        assignments=assignments,
    )


def test_freeze_candidate_creates_body_and_verify_reads_back(tmp_path: Path) -> None:
    """未登记 target 首次 freeze 落盘，verify 只读核验同字节。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 创建或核验语义失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    source = io.BytesIO(data)
    assert store.freeze_candidate(initial.operation_id, target_id, source, len(data), _BODY_HASH) is None
    assert source.closed
    path = _body_path(tmp_path, policy, initial.operation_id, target_id)
    assert path.read_bytes() == data
    file_stat = path.stat()
    assert oct(file_stat.st_mode)[-3:] == "600"
    assert file_stat.st_nlink == 1
    assert store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH) is None


def test_freeze_candidate_empty_body_create_and_verify(tmp_path: Path) -> None:
    """L=0 的空候选同样须完整落盘并经 EOF 探针。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 空候选语义失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    digest = hashlib.sha256(b"").hexdigest()
    source = io.BytesIO(b"")
    assert store.freeze_candidate(initial.operation_id, target_id, source, 0, digest) is None
    assert source.closed
    assert _body_path(tmp_path, policy, initial.operation_id, target_id).read_bytes() == b""
    assert store.verify_candidate(initial.operation_id, target_id, 0, digest) is None


def test_freeze_candidate_same_instance_unregistered_idempotent(tmp_path: Path) -> None:
    """同实例对未登记 target 的二次 freeze 走记账幂等而非重建。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 记账幂等未生效或重建了 final。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abcdef"
    digest = hashlib.sha256(data).hexdigest()
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), digest)
    path = _body_path(tmp_path, policy, initial.operation_id, target_id)
    before_ino = path.stat().st_ino
    second_source = io.BytesIO(data)
    assert store.freeze_candidate(initial.operation_id, target_id, second_source, len(data), digest) is None
    assert second_source.closed
    assert path.stat().st_ino == before_ino


def test_fresh_store_verify_orphan_then_freeze_conflicts_without_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """fresh store 的孤立 V 不授予记账；随后 freeze 必冲突，且 V 期间零 mkdir/fsync。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于零写入断言的注入。
    Returns:
        无。
    Raises:
        AssertionError: fresh store 越权接管或 V 触及了写入门。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    creator = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    creator.create_operation_once(initial)
    target_id = uuid4()
    data = b"xyz123"
    digest = hashlib.sha256(data).hexdigest()
    creator.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), digest)

    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)

    def forbid_mkdir(name: str, mode: int, *, dir_fd: int | None = None) -> None:
        """verify 路径上禁止任何 mkdir。

        Args:
            name: 待建目录名。
            mode: 权限位。
            dir_fd: 父目录句柄。
        Returns:
            无。
        Raises:
            AssertionError: verify 触发了 mkdir。
        """

        raise AssertionError("verify 不得 mkdir")

    def forbid_fsync(descriptor: int) -> None:
        """verify 路径上禁止任何 fsync。

        Args:
            descriptor: 待同步句柄。
        Returns:
            无。
        Raises:
            AssertionError: verify 触发了 fsync。
        """

        raise AssertionError("verify 不得 fsync")

    with monkeypatch.context() as scoped:
        scoped.setattr(native_history_journal.os, "mkdir", forbid_mkdir)
        scoped.setattr(native_history_journal, "_fsync_directory", forbid_fsync)
        assert fresh.verify_candidate(initial.operation_id, target_id, len(data), digest) is None

    source = io.BytesIO(data)
    with pytest.raises(NativeHistoryConflict):
        fresh.freeze_candidate(initial.operation_id, target_id, source, len(data), digest)
    assert source.closed


def test_freeze_candidate_registered_prepared_idempotent_exact_and_mismatch(tmp_path: Path) -> None:
    """已登记 PREPARED 的 freeze 走 journal identity 幂等比较，参数错配必须冲突。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 幂等或错配语义失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    target = _retarget_intent(_target(policy, initial.operation_id, state=NativeTargetState.PREPARED), target_id)
    legal = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, legal)

    second_source = io.BytesIO(data)
    assert store.freeze_candidate(initial.operation_id, target_id, second_source, len(data), _BODY_HASH) is None
    assert second_source.closed

    mismatched_source = io.BytesIO(data)
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(initial.operation_id, target_id, mismatched_source, len(data) + 1, _BODY_HASH)
    assert mismatched_source.closed


@pytest.mark.parametrize("state", [NativeTargetState.PUT_DISPATCHED, NativeTargetState.STAGED])
def test_freeze_rejects_dispatched_or_staged_targets_but_verify_diagnoses(
    tmp_path: Path, state: NativeTargetState
) -> None:
    """未冻 PUT_DISPATCHED/STAGED 的 target 拒绝 freeze，verify 仍可诊断既有 body。

    Args:
        tmp_path: pytest workspace。
        state: 待验证的未冻 target 状态。
    Returns:
        无。
    Raises:
        AssertionError: 矩阵行为被破坏。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    target = _retarget_intent(_target(policy, initial.operation_id, state=state), target_id)
    legal = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, legal)

    source = io.BytesIO(data)
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(initial.operation_id, target_id, source, len(data), _BODY_HASH)
    assert source.closed
    assert store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH) is None


def test_freeze_blocked_for_entire_operation_when_any_target_put_dispatched(tmp_path: Path) -> None:
    """任一 target 处于 PUT_DISPATCHED 时，整个 operation 的 freeze 均须拒绝。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 跨 target 阻断未生效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    blocking_target = _target(policy, initial.operation_id, state=NativeTargetState.PUT_DISPATCHED)
    legal = replace(initial, targets=(blocking_target,))
    _write_journal(tmp_path, policy, legal)

    unrelated_target_id = uuid4()
    source = io.BytesIO(b"abc")
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(initial.operation_id, unrelated_target_id, source, 3, _BODY_HASH)
    assert source.closed
    assert not _body_path(tmp_path, policy, initial.operation_id, unrelated_target_id).exists()


@pytest.mark.parametrize(
    "state,verify_allowed",
    [
        (NativeTargetState.STAGED, True),
        (NativeTargetState.COPY_DISPATCHED, True),
        (NativeTargetState.COPIED, False),
        (NativeTargetState.READ_VERIFIED, False),
        (NativeTargetState.RECORD_DURABLE, False),
    ],
)
def test_freeze_and_verify_matrix_when_targets_frozen(
    tmp_path: Path, state: NativeTargetState, verify_allowed: bool
) -> None:
    """已冻 target 的 freeze 恒拒绝；verify 诊断阶段放行，终局阶段同样拒绝。

    Args:
        tmp_path: pytest workspace。
        state: 已冻 target 的状态。
        verify_allowed: 该状态下 verify 是否应当成功。
    Returns:
        无。
    Raises:
        AssertionError: 矩阵行为被破坏。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    complete = state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
    advanced = _advanced(policy, state=state, complete=complete)
    legal = _retarget(advanced, initial.operation_id, target_id)
    _write_journal(tmp_path, policy, legal)

    source = io.BytesIO(data)
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(initial.operation_id, target_id, source, len(data), _BODY_HASH)
    assert source.closed

    if verify_allowed:
        assert store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH) is None
    else:
        with pytest.raises(NativeHistoryConflict):
            store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH)


@pytest.mark.parametrize(
    "state,frozen,needs_after",
    [
        (NativeOperationState.HALTED, False, False),
        (NativeOperationState.ABORTED, False, False),
        (NativeOperationState.METADATA_COMMITTED, True, True),
        (NativeOperationState.CLEANUP_PENDING, True, True),
        (NativeOperationState.DONE, True, True),
    ],
)
def test_freeze_and_verify_rejected_for_terminal_operation_states(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: NativeOperationState,
    frozen: bool,
    needs_after: bool,
) -> None:
    """终态 operation 的两个候选入口均须零 body I/O 直接拒绝。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于零写入断言的注入。
        state: 终态 operation 状态。
        frozen: 该终态要求的 targets_frozen 取值。
        needs_after: 该终态是否要求非空 after_manifest。
    Returns:
        无。
    Raises:
        AssertionError: 终态未零 I/O 拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    terminal = replace(
        initial,
        state=state,
        targets_frozen=frozen,
        prepared_manifest=_manifest() if frozen else None,
        after_manifest=_manifest() if needs_after else None,
    )
    _write_journal(tmp_path, policy, terminal)

    def forbid_mkdir(name: str, mode: int, *, dir_fd: int | None = None) -> None:
        """终态拒绝路径上不得建立新 body 子目录。

        Args:
            name: 待建目录名。
            mode: 权限位。
            dir_fd: 父目录句柄。
        Returns:
            无。
        Raises:
            AssertionError: 终态触发了 mkdir。
        """

        raise AssertionError("终态不得 mkdir")

    def forbid_link(
        src: str,
        dst: str,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        """终态拒绝路径上不得建立新 body 链接。

        Args:
            src: 源名称。
            dst: 目标名称。
            src_dir_fd: 源父目录句柄。
            dst_dir_fd: 目标父目录句柄。
            follow_symlinks: 是否解析符号链接。
        Returns:
            无。
        Raises:
            AssertionError: 终态触发了 link。
        """

        raise AssertionError("终态不得 link")

    monkeypatch.setattr(native_history_journal.os, "mkdir", forbid_mkdir)
    monkeypatch.setattr(native_history_journal.os, "link", forbid_link)

    target_id = uuid4()
    source = io.BytesIO(b"abc")
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(initial.operation_id, target_id, source, 3, _BODY_HASH)
    assert source.closed
    with pytest.raises(NativeHistoryConflict):
        store.verify_candidate(initial.operation_id, target_id, 3, _BODY_HASH)


def test_freeze_blocked_by_readonly_configuration_but_verify_allowed(tmp_path: Path) -> None:
    """create_directories=False 拒绝两类 freeze，仍允许只读 verify。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 只读配置语义失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    writer = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    writer.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    writer.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    readonly = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    source = io.BytesIO(data)
    with pytest.raises(NativeHistoryError) as error:
        readonly.freeze_candidate(initial.operation_id, uuid4(), source, len(data), _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert source.closed
    assert readonly.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH) is None


def test_poisoned_store_rejects_both_candidate_entries(tmp_path: Path) -> None:
    """一旦 poison，freeze 与 verify 两个入口均须 MIGRATION_REQUIRED。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: poison 未阻断两个入口。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)
    store._poisoned = True
    source = io.BytesIO(data)
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, uuid4(), source, len(data), _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert source.closed
    with pytest.raises(NativeHistoryError) as error:
        store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("actual_length", [2, 4])
def test_freeze_create_rejects_source_length_mismatch(tmp_path: Path, actual_length: int) -> None:
    """声明 L 与 source 实际字节数不符时必须拒绝且不留 final。

    Args:
        tmp_path: pytest workspace。
        actual_length: source 实际提供的字节数。
    Returns:
        无。
    Raises:
        AssertionError: 短/长源未被拒绝或留下了 final。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    source = io.BytesIO(b"a" * actual_length)
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, target_id, source, 3, hashlib.sha256(b"aaa").hexdigest())
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert source.closed
    assert not _body_path(tmp_path, policy, initial.operation_id, target_id).exists()


def test_freeze_create_rejects_wrong_hash(tmp_path: Path) -> None:
    """长度相符但摘要不符的候选必须拒绝且不留 final。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 错误摘要未被拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    source = io.BytesIO(b"xyz")
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, target_id, source, 3, _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert source.closed
    assert not _body_path(tmp_path, policy, initial.operation_id, target_id).exists()


def test_freeze_create_rejects_non_bytes_and_oversized_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """source.read 返回非 bytes 或超量字节必须立即拒绝，不继续 drain。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于替换 source.read 的注入。
    Returns:
        无。
    Raises:
        AssertionError: 违规返回值未被拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)

    def return_text(size: int = -1) -> bytes:
        """违反契约返回字符串而非 bytes。

        Args:
            size: 调用方请求量，测试忽略。
        Returns:
            非法返回值，签名仅为匹配 read。
        Raises:
            无。
        """

        return "not-bytes"  # type: ignore[return-value]

    non_bytes_source = io.BytesIO(b"abc")
    monkeypatch.setattr(non_bytes_source, "read", return_text)
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, uuid4(), non_bytes_source, 3, _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert non_bytes_source.closed

    def return_oversized(size: int = -1) -> bytes:
        """违反契约返回超过请求量的字节。

        Args:
            size: 调用方请求量。
        Returns:
            超出请求量的字节。
        Raises:
            无。
        """

        return b"a" * (size + 1)

    second_store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    oversized_source = io.BytesIO(b"abc")
    monkeypatch.setattr(oversized_source, "read", return_oversized)
    with pytest.raises(NativeHistoryError) as error:
        second_store.freeze_candidate(initial.operation_id, uuid4(), oversized_source, 3, _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert oversized_source.closed


def test_freeze_compare_existing_tolerates_misaligned_chunk_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """幂等逐字节比较须容忍 source 与 final 不同的短读块边界。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于制造错位块边界的注入。
    Returns:
        无。
    Raises:
        AssertionError: 错位边界下比较失败或被误拒。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abcdef"
    digest = hashlib.sha256(data).hexdigest()
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), digest)

    target = _retarget_intent(
        _target(policy, initial.operation_id, state=NativeTargetState.PREPARED),
        target_id,
        byte_length=len(data),
        raw_sha256=digest,
    )
    legal = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, legal)

    misaligned = io.BytesIO(data)
    original_read = misaligned.read

    def odd_chunk_read(size: int = -1) -> bytes:
        """以与 P1 chunk cap 不同的小块返回数据，制造错位边界。

        Args:
            size: 调用方请求量。
        Returns:
            不超过2字节的较小分块。
        Raises:
            无。
        """

        return original_read(min(size, 2) if size >= 0 else size)

    monkeypatch.setattr(misaligned, "read", odd_chunk_read)
    assert store.freeze_candidate(initial.operation_id, target_id, misaligned, len(data), digest) is None
    assert misaligned.closed


def test_freeze_compare_existing_detects_byte_mismatch(tmp_path: Path) -> None:
    """幂等比较须发现与声明 L/H 不符的 final/source 字节差异。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 字节差异未被发现。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abcdef"
    digest = hashlib.sha256(data).hexdigest()
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), digest)

    target = _retarget_intent(
        _target(policy, initial.operation_id, state=NativeTargetState.PREPARED),
        target_id,
        byte_length=len(data),
        raw_sha256=digest,
    )
    legal = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, legal)

    corrupted_source = io.BytesIO(b"abcXef")
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, target_id, corrupted_source, len(data), digest)
    assert error.value.code is NativeHistoryErrorCode.CONFLICT
    assert corrupted_source.closed


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_freeze_admission_reject_source_close_control_flow_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """准入拒绝分支的 source.close 控制流必须原样传播且 poison。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于注入 source.close 失败的夹具。
        control_type: 待测试的控制流异常类型。
    Returns:
        无。
    Raises:
        AssertionError: 控制流 identity 未保留或未 poison。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    control = control_type()

    def fail_close() -> None:
        """准入拒绝后 source.close 产生指定控制对象。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 原控制对象。
        """

        raise control

    source = io.BytesIO(b"abc")
    monkeypatch.setattr(source, "close", fail_close)
    with pytest.raises(control_type) as caught:
        store.freeze_candidate(initial.operation_id, uuid4(), source, 3, _BODY_HASH)
    assert caught.value is control
    assert store._poisoned is True


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_freeze_create_control_flow_primary_survives_ordinary_source_close_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """写入期控制流取消必须优先于随后的普通 source.close 失败，并 poison。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于注入 source.read/close 失败的夹具。
        control_type: 待测试的控制流异常类型。
    Returns:
        无。
    Raises:
        AssertionError: 优先级或 poison 语义失效。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    control = control_type()
    close_calls = 0

    def fail_read(size: int = -1) -> bytes:
        """首次 read 即抛出指定控制流模拟写入期取消。

        Args:
            size: 调用方请求量，测试忽略。
        Returns:
            无。
        Raises:
            BaseException: 原控制对象。
        """

        raise control

    def fail_close() -> None:
        """记录调用并抛出普通清理错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: 注入普通清理失败。
        """

        nonlocal close_calls
        close_calls += 1
        raise OSError("ordinary source close failure")

    source = io.BytesIO(b"abc")
    monkeypatch.setattr(source, "read", fail_read)
    monkeypatch.setattr(source, "close", fail_close)
    with pytest.raises(control_type) as caught:
        store.freeze_candidate(initial.operation_id, uuid4(), source, 3, _BODY_HASH)
    assert caught.value is control
    assert close_calls == 1
    assert store._poisoned is True


def test_freeze_create_does_not_link_when_source_close_fails_before_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """source.close 在 link 前失败必须阻止本次 link，且不留下 final。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于注入 source.close 失败的夹具。
    Returns:
        无。
    Raises:
        AssertionError: link 前关闭失败未阻止 link。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    source = io.BytesIO(data)

    def fail_close() -> None:
        """首次 close 即失败模拟 link 前关闭异常。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: 注入关闭失败。
        """

        raise OSError("source close failed before link")

    monkeypatch.setattr(source, "close", fail_close)
    with pytest.raises(NativeHistoryError) as caught:
        store.freeze_candidate(initial.operation_id, target_id, source, len(data), _BODY_HASH)
    assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
    assert isinstance(caught.value.__cause__, OSError)
    assert not _body_path(tmp_path, policy, initial.operation_id, target_id).exists()
    assert store._poisoned is True


def test_freeze_create_preserves_linked_final_when_late_close_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """link 后的子目录 close 失败仍须保留已落盘 final，但不得颁发成功记账。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于定向注入子目录 close 失败的夹具。
    Returns:
        无。
    Raises:
        AssertionError: 证据被删除或失败未传播。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    sub_dir = _body_path(tmp_path, policy, initial.operation_id, uuid4()).parent
    store.freeze_candidate(initial.operation_id, uuid4(), io.BytesIO(b"xyz"), 3, hashlib.sha256(b"xyz").hexdigest())
    sub_dir_stat = sub_dir.stat()
    sub_dir_identity = (sub_dir_stat.st_dev, sub_dir_stat.st_ino)

    target_id = uuid4()
    data = b"abc"
    body_path = _body_path(tmp_path, policy, initial.operation_id, target_id)
    original_close = os.close
    triggered = False

    def fail_sub_directory_close(descriptor: int) -> None:
        """仅令已核验的 body 子目录首次 close 失败，其余 close 如常。

        Args:
            descriptor: 待关闭句柄。
        Returns:
            无。
        Raises:
            OSError: 指定窗口注入失败。
        """

        nonlocal triggered
        current = os.fstat(descriptor)
        identity = (current.st_dev, current.st_ino)
        original_close(descriptor)
        if not triggered and identity == sub_dir_identity and body_path.exists():
            triggered = True
            raise OSError("injected sub directory close failure")

    monkeypatch.setattr(native_history_journal.os, "close", fail_sub_directory_close)
    with pytest.raises(NativeHistoryError) as caught:
        store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)
    assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
    assert isinstance(caught.value.__cause__, OSError)
    monkeypatch.setattr(native_history_journal.os, "close", original_close)
    assert body_path.read_bytes() == data
    assert store._poisoned is True
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    with pytest.raises(NativeHistoryConflict):
        fresh.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)


def test_freeze_create_and_idempotent_both_fsync_operations_root_even_when_subdirectory_preexists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """已存在的 operation 子目录不得让 operations 父目录 fsync 门被跳过。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于记录 fsync 目标身份的夹具。
    Returns:
        无。
    Raises:
        AssertionError: C 或 I 路径跳过了 operations 父目录 fsync 门。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    operations_path = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"
    operations_stat_before = operations_path.stat()
    operations_identity = (operations_stat_before.st_dev, operations_stat_before.st_ino)

    synced: list[tuple[int, int]] = []
    original_fsync = native_history_journal._fsync_directory

    def record_fsync(descriptor: int) -> None:
        """记录每次 fsync 目标身份后沿用真实实现。

        Args:
            descriptor: 已核验目录句柄。
        Returns:
            无。
        Raises:
            OSError: 真实 fsync 失败。
        """

        current = os.fstat(descriptor)
        synced.append((current.st_dev, current.st_ino))
        original_fsync(descriptor)

    monkeypatch.setattr(native_history_journal, "_fsync_directory", record_fsync)
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)
    assert synced.count(operations_identity) == 1
    synced.clear()

    second_source = io.BytesIO(data)
    store.freeze_candidate(initial.operation_id, target_id, second_source, len(data), _BODY_HASH)
    assert synced.count(operations_identity) == 1


def test_freeze_create_poisons_when_operations_root_replaced_mid_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """operations 根在校验窗口内被替换必须被发现并 poison。

    Args:
        tmp_path: pytest workspace。
        monkeypatch: 用于在首次 fsync 后模拟替换的夹具。
    Returns:
        无。
    Raises:
        AssertionError: 替换未被发现或未 poison。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    operations_path = tmp_path / ".dayu" / "fins_history" / "v1" / str(policy.repository_id) / "operations"

    original_fsync = native_history_journal._fsync_directory
    replaced = False

    def replace_once(descriptor: int) -> None:
        """首次 fsync 后把 operations 根替换为新目录模拟并发替换。

        Args:
            descriptor: 已核验目录句柄。
        Returns:
            无。
        Raises:
            OSError: 真实 fsync 失败。
        """

        nonlocal replaced
        original_fsync(descriptor)
        if not replaced:
            replaced = True
            os.rename(operations_path, tmp_path / "operations-old")
            operations_path.mkdir(mode=0o700)

    monkeypatch.setattr(native_history_journal, "_fsync_directory", replace_once)
    with pytest.raises(NativeHistoryError) as error:
        store.freeze_candidate(initial.operation_id, uuid4(), io.BytesIO(b"abc"), 3, _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert store._poisoned is True


def test_verify_rejects_symlinked_body_file(tmp_path: Path) -> None:
    """既有 body 为 symlink 时 verify 必须拒绝且 poison。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: symlink 未被拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    body_path = _body_path(tmp_path, policy, initial.operation_id, target_id)
    outside = tmp_path / "outside-body"
    outside.write_bytes(data)
    body_path.unlink()
    body_path.symlink_to(outside)

    with pytest.raises(NativeHistoryError) as error:
        store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert store._poisoned is True


def test_verify_rejects_body_file_with_external_hardlink_alias(tmp_path: Path) -> None:
    """既有 body 出现未知外部硬链接必须拒绝。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 外部 alias 未被拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    data = b"abc"
    store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), _BODY_HASH)

    body_path = _body_path(tmp_path, policy, initial.operation_id, target_id)
    os.link(body_path, tmp_path / "outside-alias")

    with pytest.raises(NativeHistoryError) as error:
        store.verify_candidate(initial.operation_id, target_id, len(data), _BODY_HASH)
    assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD


def test_verify_uses_original_p1_cap_even_under_tighter_current_p2(tmp_path: Path) -> None:
    """P2 收紧对象上限不得让旧 P1 freeze 的候选本地验证被拒绝。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: 新 store 用自身更紧的 cap 误拒了旧 P1 候选。
    """

    p1 = _policy()
    NativeHistoryRecordStore(tmp_path, p1, create_directories=True).publish_policy_once(p1)
    writer = NativeHistoryJournalStore(tmp_path, p1, create_directories=True)
    initial = _initial(p1, before=False)
    writer.create_operation_once(initial)
    target_id = uuid4()
    data = b"a" * 50
    digest = hashlib.sha256(data).hexdigest()
    writer.freeze_candidate(initial.operation_id, target_id, io.BytesIO(data), len(data), digest)

    p2 = replace(p1, policy_id=uuid4(), read_limits=replace(p1.read_limits, max_object_bytes=10))
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    reader = NativeHistoryJournalStore(tmp_path, p2, create_directories=False)
    assert reader.verify_candidate(initial.operation_id, target_id, len(data), digest) is None


def test_read_operation_succeeds_without_body_for_committed_target_and_candidate_api_rejects(
    tmp_path: Path,
) -> None:
    """COPIED+ 的已提交 target 无需本地 body；read_operation 不受影响，candidate API 仍须拒绝。

    Args:
        tmp_path: pytest workspace。
    Returns:
        无。
    Raises:
        AssertionError: read_operation 受 body 缺失影响，或 candidate API 未拒绝。
    """

    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    advanced = _advanced(policy, state=NativeTargetState.RECORD_DURABLE)
    _write_journal(tmp_path, policy, advanced)

    assert store.read_operation(advanced.operation_id) == advanced
    target_id = advanced.targets[0].target_id
    with pytest.raises(NativeHistoryConflict):
        store.freeze_candidate(advanced.operation_id, target_id, io.BytesIO(b"abc"), 3, _BODY_HASH)
    with pytest.raises(NativeHistoryConflict):
        store.verify_candidate(advanced.operation_id, target_id, 3, _BODY_HASH)


def _fix_body_fixture(
    tmp_path: Path, route: str, *, chunk_cap: int = 4096
) -> tuple[NativeHistoryJournalStore, NativeHistoryPolicy, str, UUID, Path]:
    """建立修复回归的真实候选上下文。

    Args:
        tmp_path: 独立文件系统根。
        route: C、I 或 V。
        chunk_cap: 原策略读取上限。
    Returns:
        store、policy、operation_id、target_id、body 路径。
    Raises:
        NativeHistoryError: 夹具构造失败。
    """
    policy = _policy()
    policy = replace(policy, read_limits=replace(policy.read_limits, max_read_chunk_bytes=chunk_cap))
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target_id = uuid4()
    if route != "C":
        store.freeze_candidate(initial.operation_id, target_id, io.BytesIO(b"abc"), 3, _BODY_HASH)
    return store, policy, initial.operation_id, target_id, _body_path(tmp_path, policy, initial.operation_id, target_id)


@pytest.mark.parametrize("route", ["I", "V"])
@pytest.mark.parametrize("window", ["read", "close"])
@pytest.mark.parametrize("mutation", ["final", "directory", "alias", "mode", "size"])
def test_body_fix_read_and_close_identity_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, window: str, mutation: str
) -> None:
    """读取与关闭期间的名字、目录或安全属性漂移不得成功。

    Args:
        tmp_path: 独立根。
        monkeypatch: 故障注入。
        route: I/V 路由。
        window: read 或 close 窗口。
        mutation: 身份变化类型。
    Returns:
        无。
    Raises:
        AssertionError: 漂移没有拒绝并 poison。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    identity = (body.stat().st_dev, body.stat().st_ino)
    original_read, original_close = os.read, os.close
    triggered = False

    def mutate() -> None:
        """在审查窗口制造真实文件变化。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: 文件系统故障。
        """
        nonlocal triggered
        triggered = True
        if mutation == "final":
            body.rename(body.with_suffix(".evidence"))
            body.write_bytes(b"XYZ")
            body.chmod(0o600)
        elif mutation == "directory":
            body.parent.rename(body.parent.with_name(operation + "-evidence"))
            body.parent.mkdir(mode=0o700)
        elif mutation == "alias":
            os.link(body, body.parent / f".{body.name}.abcdefgh.tmp")
        elif mutation == "mode":
            body.chmod(0o644)
        else:
            body.write_bytes(b"abcd")

    def read(descriptor: int, size: int) -> bytes:
        """真实读取后改变固定名字。

        Args:
            descriptor: fd。
            size: 请求量。
        Returns:
            真实字节。
        Raises:
            OSError: 读取失败。
        """
        current = os.fstat(descriptor)
        raw = original_read(descriptor, size)
        if not triggered and window == "read" and (current.st_dev, current.st_ino) == identity:
            mutate()
        return raw

    def close(descriptor: int) -> None:
        """真实关闭后改变固定名字。

        Args:
            descriptor: fd。
        Returns:
            无。
        Raises:
            OSError: 关闭失败。
        """
        current = os.fstat(descriptor)
        original_close(descriptor)
        if not triggered and window == "close" and (current.st_dev, current.st_ino) == identity:
            mutate()

    monkeypatch.setattr(native_history_journal.os, "read", read)
    monkeypatch.setattr(native_history_journal.os, "close", close)
    with pytest.raises(NativeHistoryError):
        if route == "I":
            store.freeze_candidate(operation, target, io.BytesIO(b"abc"), 3, _BODY_HASH)
        else:
            store.verify_candidate(operation, target, 3, _BODY_HASH)
    assert triggered and store._poisoned


@pytest.mark.parametrize("route", ["I", "V"])
def test_body_fix_unknown_owner_alias_rejected(tmp_path: Path, route: str) -> None:
    """形似 owner 的未知双名仍必须拒绝并保留。

    Args:
        tmp_path: 独立根。
        route: I/V 路由。
    Returns:
        无。
    Raises:
        AssertionError: 未知 alias 获准。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    alias = body.parent / f".{body.name}.abcdefgh.tmp"
    os.link(body, alias)
    with pytest.raises(NativeHistoryError):
        if route == "I":
            store.freeze_candidate(operation, target, io.BytesIO(b"abc"), 3, _BODY_HASH)
        else:
            store.verify_candidate(operation, target, 3, _BODY_HASH)
    assert body.exists() and alias.exists() and store._poisoned


@pytest.mark.parametrize("window", ["source_close", "link"])
def test_body_fix_create_actual_content_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str) -> None:
    """同 inode 等长内容改变不得生成成功候选。

    Args:
        tmp_path: 独立根。
        monkeypatch: 注入变化。
        window: 源关闭或发布窗口。
    Returns:
        无。
    Raises:
        AssertionError: 错误内容成功。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, "C")
    source = io.BytesIO(b"abc")
    source_close, original_link = source.close, os.link

    def close() -> None:
        """源关闭后等长改写 temp。

        Args:
            无。
        Returns:
            无。
        Raises:
            OSError: 文件写失败。
        """
        source_close()
        if window == "source_close":
            temp = next(body.parent.glob(f".{body.name}.*.tmp"))
            temp.write_bytes(b"XYZ")

    def link(
        src: str,
        dst: str,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        """真实 link 后改写 final 原 inode。

        Args:
            src: 源名字。
            dst: 目标名字。
            src_dir_fd: 源目录。
            dst_dir_fd: 目标目录。
            follow_symlinks: 是否跟随链接。
        Returns:
            无。
        Raises:
            OSError: 发布失败。
        """
        original_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=follow_symlinks)
        if window == "link":
            body.write_bytes(b"XYZ")

    monkeypatch.setattr(source, "close", close)
    monkeypatch.setattr(native_history_journal.os, "link", link)
    with pytest.raises(NativeHistoryError):
        store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    assert store._poisoned and (operation, target) not in store._frozen_candidates
    assert list(body.parent.iterdir())


@pytest.mark.parametrize("route", ["C", "I"])
def test_body_fix_chunk_request_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str) -> None:
    """单次返回量不得超过请求，即使仍小于总长。

    Args:
        tmp_path: 独立根。
        monkeypatch: 注入违规源。
        route: C/I。
    Returns:
        无。
    Raises:
        AssertionError: 超量块没有即时拒绝。
    """
    store, _, operation, target, _ = _fix_body_fixture(tmp_path, route, chunk_cap=2)
    source = io.BytesIO(b"abc")
    calls: list[int] = []

    def read(size: int = -1) -> bytes:
        """返回全部字节违反 read 请求。

        Args:
            size: 请求量。
        Returns:
            首次全部字节，其后 EOF。
        Raises:
            无。
        """
        calls.append(size)
        return b"abc" if len(calls) == 1 else b""

    monkeypatch.setattr(source, "read", read)
    with pytest.raises(NativeHistoryError) as caught:
        store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert calls == [2] and source.closed and store._poisoned


@pytest.mark.parametrize(
    "route,resource",
    [
        (r, k)
        for r in ("C", "I", "V")
        for k in ("source", "file", "operations", "subdirectory")
        if r != "V" or k not in {"source", "operations"}
    ],
)
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_body_fix_close_once_and_controls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, resource: str, failure: type[BaseException]
) -> None:
    """成功读取后的每种关闭故障均恰尝试一次并保留控制流。

    Args:
        tmp_path: 独立根。
        monkeypatch: 定向关闭注入。
        route: C/I/V。
        resource: 关闭资源类别。
        failure: 普通或控制流异常。
    Returns:
        无。
    Raises:
        AssertionError: 重复关闭、资源遗漏或错误身份改变。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    source = io.BytesIO(b"abc")
    source_close, original_close = source.close, os.close
    active = False
    admit_freeze, admit_verify = store._admit_freeze, store._admit_verify

    def freeze_admission(
        operation_id: str, target_id: UUID, length: int, digest: str
    ) -> native_history_journal._FreezeRoute:
        """原准入完成后启用候选故障。

        Args:
            operation_id: 批次。
            target_id: 目标。
            length: 长度。
            digest: 摘要。
        Returns:
            原准入结果。
        Raises:
            NativeHistoryError: 准入拒绝。
        """
        nonlocal active
        result = admit_freeze(operation_id, target_id, length, digest)
        active = True
        return result

    def verify_admission(
        operation_id: str, target_id: UUID, length: int, digest: str
    ) -> native_history_journal._VerifyRoute:
        """原只读准入完成后启用候选故障。

        Args:
            operation_id: 批次。
            target_id: 目标。
            length: 长度。
            digest: 摘要。
        Returns:
            原准入结果。
        Raises:
            NativeHistoryError: 准入拒绝。
        """
        nonlocal active
        result = admit_verify(operation_id, target_id, length, digest)
        active = True
        return result

    monkeypatch.setattr(store, "_admit_freeze", freeze_admission)
    monkeypatch.setattr(store, "_admit_verify", verify_admission)
    error = failure("body close fault")
    failed_fd: int | None = None
    fault_calls = 0
    source_calls = 0
    closed: list[int] = []
    operations_identity = body.parent.parent.stat().st_ino
    body.parent.mkdir(mode=0o700, exist_ok=True)
    sub_identity = body.parent.stat().st_ino

    def close_source() -> None:
        """记录源关闭且仅注入目标源。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 指定故障。
        """
        nonlocal source_calls, fault_calls
        source_calls += 1
        source_close()
        if resource == "source":
            fault_calls += 1
            raise error

    def close_fd(descriptor: int) -> None:
        """真实关闭后抛错，重复关闭相同 fd 必须被发现。

        Args:
            descriptor: 待关闭 fd。
        Returns:
            无。
        Raises:
            BaseException: 注入故障。
        """
        nonlocal failed_fd, fault_calls
        if descriptor == failed_fd:
            fault_calls += 1
            raise error
        info = os.fstat(descriptor)
        matches = active and (
            (resource == "file" and stat.S_ISREG(info.st_mode))
            or (resource == "operations" and info.st_ino == operations_identity)
            or (resource == "subdirectory" and info.st_ino == sub_identity)
        )
        original_close(descriptor)
        closed.append(descriptor)
        if failed_fd is None and matches:
            failed_fd = descriptor
            fault_calls += 1
            raise error

    monkeypatch.setattr(source, "close", close_source)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(BaseException) as caught:
        if route == "V":
            store.verify_candidate(operation, target, 3, _BODY_HASH)
        else:
            store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    if failure is OSError:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert caught.value.__cause__ is error
    else:
        assert caught.value is error
    assert fault_calls == 1 and store._poisoned
    if route != "V":
        assert source_calls == 1
    assert closed


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_body_fix_admission_close_poison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool, failure: type[BaseException]
) -> None:
    """纯预检错误与关闭错误合并后仍 poison。

    Args:
        tmp_path: 独立根。
        monkeypatch: 关闭注入。
        missing: 是否缺 operation。
        failure: 清理异常类型。
    Returns:
        无。
    Raises:
        AssertionError: poison 或异常 identity 错误。
    """
    store, _, operation, target, _ = _fix_body_fixture(tmp_path, "C")
    error = failure("source cleanup")
    calls = 0
    source = io.BytesIO(b"abc")

    def close() -> None:
        """记录一次清理故障。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 原始错误。
        """
        nonlocal calls
        calls += 1
        raise error

    monkeypatch.setattr(source, "close", close)
    with pytest.raises(BaseException) as caught:
        store.freeze_candidate(
            uuid4().hex if missing else operation, target, source, 3 if missing else True, _BODY_HASH
        )
    if failure is OSError:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is (
            NativeHistoryErrorCode.NOT_FOUND if missing else NativeHistoryErrorCode.INVALID_RECORD
        )
    else:
        assert caught.value is error
    assert calls == 1 and store._poisoned


def test_body_fix_candidate_missing_poison(tmp_path: Path) -> None:
    """实际候选缺失是执行失败而非纯参数拒绝。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 执行缺失未 poison。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, "I")
    body.unlink()
    with pytest.raises(NativeHistoryError) as caught:
        store.freeze_candidate(operation, target, io.BytesIO(b"abc"), 3, _BODY_HASH)
    assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND
    assert store._poisoned


@pytest.mark.parametrize("route", ["C", "I"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("primary_control", [False, True])
def test_body_fix_multiple_cleanup_priority_and_remaining_resources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    control_type: type[BaseException],
    primary_control: bool,
) -> None:
    """普通关闭主错后首个控制流优先，已有主控制流始终保留。

    Args:
        tmp_path: 独立根。
        monkeypatch: 多资源故障注入。
        route: C/I。
        control_type: 应保留的控制流。
        primary_control: 是否在读阶段已有主控制流。
    Returns:
        无。
    Raises:
        AssertionError: 控制流 identity、恰一次或剩余清理失效。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    body.parent.mkdir(mode=0o700, exist_ok=True)
    sub_inode = body.parent.stat().st_ino
    source = io.BytesIO(b"abc")
    source_close, original_close = source.close, os.close
    selected = control_type("selected control")
    later = GeneratorExit("later control") if control_type is not GeneratorExit else SystemExit("later control")
    source_calls = 0
    file_calls = 0
    directory_calls = 0
    active = False

    def read(size: int = -1) -> bytes:
        """读阶段开始后注入主控制流或返回内容。

        Args:
            size: 请求量。
        Returns:
            有界字节。
        Raises:
            BaseException: 原主控制流。
        """
        nonlocal active
        active = True
        if primary_control:
            raise selected
        return b"abc" if size == 3 else b""

    def close_source() -> None:
        """源清理产生第一个或后续控制流。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 清理控制流。
        """
        nonlocal source_calls
        source_calls += 1
        source_close()
        raise later if primary_control else selected

    def close_fd(descriptor: int) -> None:
        """真实关闭所有出生资源，并在 file/sub 清理施加连续故障。

        Args:
            descriptor: 出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 普通关闭错或后续控制流。
        """
        nonlocal file_calls, directory_calls
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active and stat.S_ISREG(info.st_mode):
            file_calls += 1
            raise OSError("file close failed")
        if active and info.st_ino == sub_inode:
            directory_calls += 1
            raise later

    monkeypatch.setattr(source, "read", read)
    monkeypatch.setattr(source, "close", close_source)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    assert caught.value is selected
    assert source_calls == file_calls == directory_calls == 1
    assert store._poisoned


@pytest.mark.parametrize("route", ["C", "I"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("resource", ["operations", "subdirectory"])
def test_body_fix_directory_cleanup_controls_after_primary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, control_type: type[BaseException], resource: str
) -> None:
    """普通 fsync 主错后目录 close 控制流不跳过其它出生资源。

    Args:
        tmp_path: 独立根。
        monkeypatch: fsync 与 close 故障。
        route: C/I。
        control_type: 清理控制流。
        resource: 目标目录。
    Returns:
        无。
    Raises:
        AssertionError: 原对象或剩余清理丢失。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    body.parent.mkdir(mode=0o700, exist_ok=True)
    expected = {body.parent.parent.stat().st_ino, body.parent.stat().st_ino}
    target_inode = body.parent.parent.stat().st_ino if resource == "operations" else body.parent.stat().st_ino
    selected = control_type("directory control")
    source = io.BytesIO(b"abc")
    original_close, original_source_close = os.close, source.close
    active = False
    closed: list[int] = []
    source_calls = 0

    def fail_sync(descriptor: int) -> None:
        """两个目录 fd 出生后制造普通主错。

        Args:
            descriptor: operations fd。
        Returns:
            无。
        Raises:
            OSError: 原始 fsync 故障。
        """
        nonlocal active
        active = True
        raise OSError("directory fsync primary")

    def close_fd(descriptor: int) -> None:
        """继续所有目录清理并在指定目录产生控制流。

        Args:
            descriptor: 已出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 指定控制流。
        """
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active:
            closed.append(info.st_ino)
            if info.st_ino == target_inode:
                raise selected

    def close_source() -> None:
        """证明源在目录失败时仍恰一次清理。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        nonlocal source_calls
        source_calls += 1
        original_source_close()

    monkeypatch.setattr(native_history_journal, "_fsync_directory", fail_sync)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    monkeypatch.setattr(source, "close", close_source)
    with pytest.raises(control_type) as caught:
        store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    assert caught.value is selected
    assert set(closed) == expected and len(closed) == 2
    assert source_calls == 1 and store._poisoned


@pytest.mark.parametrize("route", ["C", "I", "V"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_body_fix_file_cleanup_control_after_content_primary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, control_type: type[BaseException]
) -> None:
    """内容主错后的文件 close 控制流保留身份并继续目录与源清理。

    Args:
        tmp_path: 独立根。
        monkeypatch: 读与文件清理注入。
        route: C/I/V。
        control_type: 文件关闭控制流。
    Returns:
        无。
    Raises:
        AssertionError: 控制流或剩余清理不符。
    """
    store, _, operation, target, body = _fix_body_fixture(tmp_path, route)
    body.parent.mkdir(mode=0o700, exist_ok=True)
    source = io.BytesIO(b"abc")
    selected = control_type("file cleanup control")
    original_read, original_close, source_close = os.read, os.close, source.close
    active = False
    files = 0
    directories = 0
    sources = 0
    body_inode = body.stat().st_ino if body.exists() else None

    def fail_source(size: int = -1) -> bytes:
        """内容读取阶段制造普通主错误。

        Args:
            size: 请求量。
        Returns:
            无。
        Raises:
            NativeHistoryError: 固定内容拒绝。
        """
        nonlocal active
        active = True
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)

    def read_fd(descriptor: int, size: int) -> bytes:
        """V 在真实 body fd 上制造普通主错误。

        Args:
            descriptor: 读取 fd。
            size: 请求量。
        Returns:
            非 body 的真实字节。
        Raises:
            NativeHistoryError: 内容主错误。
        """
        if route == "V" and os.fstat(descriptor).st_ino == body_inode:
            return fail_source(size)
        return original_read(descriptor, size)

    def close_fd(descriptor: int) -> None:
        """文件关闭抛控制流，目录仍成功关闭。

        Args:
            descriptor: 出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 原关闭控制流。
        """
        nonlocal files, directories
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active and stat.S_ISREG(info.st_mode):
            files += 1
            raise selected
        if active and stat.S_ISDIR(info.st_mode):
            directories += 1

    def close_source() -> None:
        """证明内容错后源仍恰一次关闭。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        nonlocal sources
        sources += 1
        source_close()

    monkeypatch.setattr(source, "read", fail_source)
    monkeypatch.setattr(source, "close", close_source)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        if route == "V":
            store.verify_candidate(operation, target, 3, _BODY_HASH)
        else:
            store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    assert caught.value is selected
    assert files == directories == 1
    assert sources == (0 if route == "V" else 1)
    assert store._poisoned


@pytest.mark.parametrize("route", ["C", "I", "V"])
@pytest.mark.parametrize("failure", ["hash", "missing", "corrupt", "io", "cancel", "keyboard", "system", "generator"])
def test_body_fix_second_policy_binding_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, failure: str
) -> None:
    """已验证 operation 后二次读取 P1 的错绑、消失或故障必须在 body 前 poison。

    Args:
        tmp_path: 独立根。
        monkeypatch: 第二次真实 bootstrap 前的故障注入。
        route: C/I/V 路由。
        failure: 同 ID 替换、缺失、损坏、I/O 或控制流。
    Returns:
        无。
    Raises:
        AssertionError: P1 绑定、错误 identity、关闭次数或零 body 执行不符。
    """
    store, policy, operation, target, body = _fix_body_fixture(tmp_path, route, chunk_cap=2)
    policy_path = body.parent.parent.parent / "policies" / f"{policy.policy_id}.json"
    changed = replace(policy, read_limits=replace(policy.read_limits, max_read_chunk_bytes=3))
    assert changed.policy_id == policy.policy_id and native_policy_sha256(changed) != native_policy_sha256(policy)
    original_bootstrap = store._policies_by_id
    original_freeze, original_verify = store._freeze_execute, store._verify_execute
    source = io.BytesIO(b"abc")
    original_close = source.close
    close_calls = 0
    bootstrap_calls = 0
    execution_calls = 0
    error_types: dict[str, type[BaseException]] = {
        "io": OSError,
        "cancel": asyncio.CancelledError,
        "keyboard": KeyboardInterrupt,
        "system": SystemExit,
        "generator": GeneratorExit,
    }
    error = error_types.get(failure, OSError)("second policy read fault")
    before = body.read_bytes() if body.exists() else None
    before_memo = dict(store._frozen_candidates)

    def bootstrap() -> dict[UUID, NativeHistoryPolicy]:
        """在第二次真实读取前改变已知 P1 文件或抛原异常。

        Args:
            无。
        Returns:
            实际磁盘 bootstrap 结果。
        Raises:
            BaseException: 原控制流或 I/O 对象。
        """
        nonlocal bootstrap_calls
        bootstrap_calls += 1
        if bootstrap_calls == 2:
            if failure == "hash":
                policy_path.write_bytes(encode_native_policy(changed))
            elif failure == "missing":
                policy_path.unlink()
            elif failure == "corrupt":
                policy_path.write_bytes(b"{}")
            else:
                raise error
        return original_bootstrap()

    def freeze(
        route_value: native_history_journal._FreezeRoute, owned_source: io.BytesIO, length: int, digest: str
    ) -> None:
        """记录并执行真实 body 路由，不能以假执行掩盖错绑。

        Args:
            route_value: 实际准入结果。
            owned_source: 真实源。
            length: 长度。
            digest: 摘要。
        Returns:
            无。
        Raises:
            BaseException: 原 body 结果。
        """
        nonlocal execution_calls
        execution_calls += 1
        original_freeze(route_value, owned_source, length, digest)

    def verify(route_value: native_history_journal._VerifyRoute, length: int, digest: str) -> None:
        """记录并执行真实只读 body 路由。

        Args:
            route_value: 实际准入结果。
            length: 长度。
            digest: 摘要。
        Returns:
            无。
        Raises:
            BaseException: 原 body 结果。
        """
        nonlocal execution_calls
        execution_calls += 1
        original_verify(route_value, length, digest)

    def close() -> None:
        """记录源恰一次关闭。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        nonlocal close_calls
        close_calls += 1
        original_close()

    monkeypatch.setattr(store, "_policies_by_id", bootstrap)
    monkeypatch.setattr(store, "_freeze_execute", freeze)
    monkeypatch.setattr(store, "_verify_execute", verify)
    monkeypatch.setattr(source, "close", close)
    with pytest.raises(BaseException) as caught:
        if route == "V":
            store.verify_candidate(operation, target, 3, _BODY_HASH)
        else:
            store.freeze_candidate(operation, target, source, 3, _BODY_HASH)
    if failure in {"hash", "missing", "corrupt", "io"}:
        assert isinstance(caught.value, NativeHistoryError)
        expected_code = (
            NativeHistoryErrorCode.NOT_FOUND
            if failure == "missing"
            else NativeHistoryErrorCode.OUTCOME_UNKNOWN if failure == "io" else NativeHistoryErrorCode.INVALID_RECORD
        )
        assert caught.value.code is expected_code
        if failure == "io":
            assert caught.value.__cause__ is error
    else:
        assert caught.value is error
    assert store._poisoned and bootstrap_calls == 2 and execution_calls == 0
    assert close_calls == (0 if route == "V" else 1)
    assert (body.read_bytes() if body.exists() else None) == before
    assert store._frozen_candidates == before_memo
    if route == "V":
        original_close()


@pytest.mark.parametrize("route", ["C", "I", "V"])
def test_body_fix_different_policy_rotation_keeps_original_p1(tmp_path: Path, route: str) -> None:
    """真正不同 ID 的更紧 P2 不替换 journal 绑定的旧 P1。

    Args:
        tmp_path: 独立根。
        route: C/I/V 路由。
    Returns:
        无。
    Raises:
        AssertionError: 当前 P2 cap 错误替代原 P1。
    """
    _, p1, operation, target, _ = _fix_body_fixture(tmp_path, route, chunk_cap=2)
    p2 = replace(p1, policy_id=uuid4(), read_limits=replace(p1.read_limits, max_object_bytes=1))
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=route != "V")
    if route == "I":
        initial = store.read_operation(operation)
        intent = _retarget_intent(
            _target(p1, operation, state=NativeTargetState.PREPARED), target, byte_length=3, raw_sha256=_BODY_HASH
        )
        _write_journal(tmp_path, p1, replace(initial, targets=(intent,)))
    if route == "V":
        assert store.verify_candidate(operation, target, 3, _BODY_HASH) is None
    else:
        source = io.BytesIO(b"abc")
        assert store.freeze_candidate(operation, target, source, 3, _BODY_HASH) is None
        assert source.closed
    assert not store._poisoned


def _cas_fixture(
    tmp_path: Path,
) -> tuple[NativeHistoryJournalStore, NativeHistoryPolicy, NativeHistoryOperationV1, NativePublishIntent]:
    """建立仅证明本地 CAS gate 的合成 owner，不声称真实 intent/guard。

    Args:
        tmp_path: 独立工作区。
    Returns:
        store、原 P1、初始 operation 和符合新增 retention 等式的 target。
    Raises:
        NativeHistoryError: 夹具非法。
    """
    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    target = replace(
        _target(policy, initial.operation_id, state=NativeTargetState.PREPARED),
        retain_until=_NOW + timedelta(seconds=policy.retention_seconds),
    )
    store.freeze_candidate(initial.operation_id, target.target_id, io.BytesIO(b"abc"), 3, _BODY_HASH)
    return store, policy, initial, target


def test_cas_append_dispatch_and_stale(tmp_path: Path) -> None:
    """C memo 追加和 PUT marker 各为单动作，旧 expected 不得成为 ACK。

    Args:
        tmp_path: 独立工作区。
    Returns:
        无。
    Raises:
        AssertionError: 单动作或 stale CAS 失效。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    prepared = replace(initial, targets=(target,))
    assert store.replace_operation(initial, prepared) is None
    assert store.read_operation(initial.operation_id) == prepared
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(initial, prepared)
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(prepared, prepared)
    dispatched = replace(prepared, targets=(replace(target, target_state=NativeTargetState.PUT_DISPATCHED),))
    assert store.replace_operation(prepared, dispatched) is None
    assert store.read_operation(initial.operation_id) == dispatched
    assert not store._poisoned
    assert encode_native_operation(dispatched, policy)


@pytest.mark.parametrize("state", [NativeOperationState.HALTED, NativeOperationState.ABORTED])
def test_cas_stop_only_and_no_revival(tmp_path: Path, state: NativeOperationState) -> None:
    """停止记录不清理 body，终态不能恢复或重写。

    Args:
        tmp_path: 独立根。
        state: 停止状态。
    Returns:
        无。
    Raises:
        AssertionError: 停止边越界。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    stopped = replace(initial, state=state)
    store.replace_operation(initial, stopped)
    body = _body_path(tmp_path, policy, initial.operation_id, target.target_id)
    assert body.read_bytes() == b"abc"
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(stopped, initial)


@pytest.mark.parametrize("microsecond", [0, 1, 999999])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_cas_new_target_retention_exact(tmp_path: Path, microsecond: int, offset: int) -> None:
    """原 P1 的整秒与向上整秒仅接受唯一截止。

    Args:
        tmp_path: 独立根。
        microsecond: recorded_at 的微秒。
        offset: 相对正确截止秒数。
    Returns:
        无。
    Raises:
        AssertionError: retention 等式未生效。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    recorded = _NOW.replace(microsecond=microsecond)
    exact = _NOW + timedelta(seconds=policy.retention_seconds + (1 if microsecond else 0))
    target = replace(target, recorded_at=recorded, retain_until=exact + timedelta(seconds=offset))
    updated = replace(initial, targets=(target,))
    operations = _body_path(tmp_path, policy, initial.operation_id, target.target_id).parent.parent
    before = set(operations.iterdir())
    if offset:
        with pytest.raises(NativeHistoryError) as error:
            store.replace_operation(initial, updated)
        assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD
        assert set(operations.iterdir()) == before
        assert store.read_operation(initial.operation_id) == initial
        assert not store._poisoned
    else:
        store.replace_operation(initial, updated)
        assert store.read_operation(initial.operation_id) == updated


@pytest.mark.parametrize("fresh_verify", [False, True])
def test_cas_fresh_body_is_not_append_authority(tmp_path: Path, fresh_verify: bool) -> None:
    """fresh V 或孤立 body 不能代替同实例 C 记账。

    Args:
        tmp_path: 独立根。
        fresh_verify: 是否先执行 V。
    Returns:
        无。
    Raises:
        AssertionError: fresh owner 获得新增权限。
    """
    _, policy, initial, target = _cas_fixture(tmp_path)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    if fresh_verify:
        store.verify_candidate(initial.operation_id, target.target_id, 3, _BODY_HASH)
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert store.read_operation(initial.operation_id) == initial


@pytest.mark.parametrize("change", ["ticker", "created", "read", "freeze", "delete", "before", "combined"])
def test_cas_immutable_root_and_multi_action_rejected(tmp_path: Path, change: str) -> None:
    """合法 wire 的恒定字段或复合动作仍不获替换许可。

    Args:
        tmp_path: 独立根。
        change: 单字段或复合动作。
    Returns:
        无。
    Raises:
        AssertionError: 限定动作边界失效。
    """
    store, _, initial, target = _cas_fixture(tmp_path)
    updated = replace(initial, state=NativeOperationState.HALTED)
    if change == "ticker":
        updated = replace(updated, ticker="XYZ")
    elif change == "created":
        updated = replace(updated, created_at=_LATER)
    elif change == "read":
        attempt = NativeReadAttempt(
            1,
            uuid4(),
            None,
            NativeFileVersionReference(initial.repository_id, uuid4(), _BODY_HASH),
            4,
            NativeReadOutcome.RESERVED,
            None,
        )
        updated = replace(updated, read_attempts=(attempt,))
    elif change == "freeze":
        updated = replace(initial, targets_frozen=True, prepared_manifest=())
    elif change == "delete":
        updated = replace(updated, delete_targets=(NativeDeleteIntent(target.final_key, None),))
    elif change == "before":
        updated = replace(updated, before_target_exists=True)
    else:
        updated = replace(updated, targets=(target,))
    with pytest.raises(NativeHistoryError):
        store.replace_operation(initial, updated)
    assert store.read_operation(initial.operation_id) == initial
    assert not store._poisoned


def _cas_state_target(
    target: NativePublishIntent, state: NativeTargetState, policy: NativeHistoryPolicy, operation: str
) -> NativePublishIntent:
    """建立字段配对完整的合成历史状态，不伪造真实 SDK 成功证明。

    Args:
        target: 原意图。
        state: 合成 wire 状态。
        policy: 原 P1。
        operation: operation 身份。
    Returns:
        合法领域 target。
    Raises:
        NativeHistoryError: 字段闭合非法。
    """
    staged = state not in {NativeTargetState.PREPARED, NativeTargetState.PUT_DISPATCHED}
    copied = state in {NativeTargetState.COPIED, NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
    verified = state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
    record = (
        NativeFileVersionRecordV1(
            repository_id=policy.repository_id,
            store_id=policy.store_id,
            policy_id=policy.policy_id,
            policy_sha256=native_policy_sha256(policy),
            file_version_id=target.file_version_id,
            operation_id=operation,
            final_key=target.final_key,
            staging_key=target.staging_key,
            staging_version_id="stage-v1",
            final_version_id="final-v1",
            raw_sha256=target.raw_sha256,
            byte_length=target.byte_length,
            content_type=target.content_type,
            recorded_at=target.recorded_at,
            retain_until=target.retain_until,
        )
        if verified
        else None
    )
    return replace(
        target,
        target_state=state,
        staging_version_id="stage-v1" if staged else None,
        final_version_id="final-v1" if copied else None,
        record_candidate=record,
    )


@pytest.mark.parametrize(
    "old,new,frozen,allowed",
    [
        (NativeTargetState.PREPARED, NativeTargetState.PUT_DISPATCHED, False, True),
        (NativeTargetState.PUT_DISPATCHED, NativeTargetState.STAGED, False, False),
        (NativeTargetState.STAGED, NativeTargetState.COPY_DISPATCHED, False, False),
        (NativeTargetState.STAGED, NativeTargetState.COPY_DISPATCHED, True, True),
        (NativeTargetState.COPY_DISPATCHED, NativeTargetState.COPIED, True, False),
        (NativeTargetState.COPIED, NativeTargetState.READ_VERIFIED, True, False),
        (NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE, True, False),
        (NativeTargetState.STAGED, NativeTargetState.PREPARED, False, False),
        (NativeTargetState.PREPARED, NativeTargetState.STAGED, False, False),
    ],
)
def test_cas_target_edges_with_legal_wire(
    tmp_path: Path, old: NativeTargetState, new: NativeTargetState, frozen: bool, allowed: bool
) -> None:
    """完整合法 wire 不能代替物理成功门，只有两个 marker 边开放。

    Args:
        tmp_path: 独立根。
        old: 原状态。
        new: 目标状态。
        frozen: 业务集合是否冻结。
        allowed: 本切片许可结果。
    Returns:
        无。
    Raises:
        AssertionError: 非物理边界失效。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    # 保留历史旧 retention；marker 不重新计算旧 target。
    target = replace(target, retain_until=_LATER)
    old_target = _cas_state_target(target, old, policy, initial.operation_id)
    new_target = _cas_state_target(target, new, policy, initial.operation_id)
    old_attempts = (
        (NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),)
        if old in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
        else ()
    )
    new_attempts = old_attempts or (
        (NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),)
        if new in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
        else ()
    )
    expected = replace(
        initial,
        targets=(old_target,),
        targets_frozen=frozen,
        prepared_manifest=() if frozen else None,
        read_attempts=old_attempts,
    )
    if not frozen and new is NativeTargetState.COPY_DISPATCHED:
        with pytest.raises(NativeHistoryError):
            replace(expected, targets=(new_target,), read_attempts=new_attempts)
        return
    updated = replace(expected, targets=(new_target,), read_attempts=new_attempts)
    _write_journal(tmp_path, policy, expected)
    assert decode_native_operation(encode_native_operation(updated, policy), policy) == updated
    if allowed:
        # 已登记 marker 在 fresh 实例仍不要求重造 C 成功项。
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
        store.replace_operation(expected, updated)
        assert store.read_operation(initial.operation_id) == updated
    else:
        with pytest.raises(NativeHistoryConflict):
            store.replace_operation(expected, updated)
        assert store.read_operation(initial.operation_id) == expected
        assert not store._poisoned


@pytest.mark.parametrize(
    "change", ["version", "key", "length", "content_type", "metadata", "recorded", "retain", "failure", "id", "hash"]
)
def test_cas_target_identity_immutable(tmp_path: Path, change: str) -> None:
    """已有 target 的各身份和业务字段不可随 marker 改写。

    Args:
        tmp_path: 独立根。
        change: 欲改变字段。
    Returns:
        无。
    Raises:
        AssertionError: 恒定字段被替换。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    expected = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, expected)
    changed = replace(target, target_state=NativeTargetState.PUT_DISPATCHED)
    if change == "version":
        changed = replace(changed, file_version_id=uuid4())
    elif change == "key":
        changed = replace(changed, final_key="ABC/filings/doc_1/other.pdf")
    elif change == "length":
        changed = replace(changed, byte_length=2)
    elif change == "content_type":
        changed = replace(changed, content_type=None)
    elif change == "metadata":
        changed = replace(changed, metadata={"other": "value"})
    elif change == "recorded":
        changed = replace(changed, recorded_at=_NOW + timedelta(seconds=1))
    elif change == "retain":
        changed = replace(changed, retain_until=_LATER)
    elif change == "failure":
        changed = replace(changed, failure_code=NativeHistoryErrorCode.OUTCOME_UNKNOWN)
    elif change == "id":
        changed = _retarget_intent(changed, uuid4())
    else:
        digest = hashlib.sha256(b"xyz").hexdigest()
        changed = replace(
            changed,
            raw_sha256=digest,
            staging_key=f".dayu-staging/native/{initial.operation_id}/{target.target_id}/{digest}",
        )
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(expected, replace(expected, targets=(changed,)))
    assert store.read_operation(initial.operation_id) == expected


@pytest.mark.parametrize("mode", ["append", "dispatch", "abort", "halt"])
def test_cas_unknown_dispatch_only_halt(tmp_path: Path, mode: str) -> None:
    """未知 dispatch 不允许新动作或 ABORTED，HALTED 独立保留全部证据。

    Args:
        tmp_path: 独立根。
        mode: 请求动作。
    Returns:
        无。
    Raises:
        AssertionError: 未知结果阻断失效。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    other = replace(
        _target(policy, initial.operation_id, state=NativeTargetState.PUT_DISPATCHED),
        final_key="ABC/filings/doc_1/z.pdf",
    )
    expected = replace(initial, targets=tuple(sorted((target, other), key=lambda t: t.final_key)))
    _write_journal(tmp_path, policy, expected)
    if mode == "halt":
        updated = replace(expected, state=NativeOperationState.HALTED)
        store.replace_operation(expected, updated)
        assert store.read_operation(initial.operation_id) == updated
        return
    if mode == "abort":
        with pytest.raises(NativeHistoryError):
            # 领域层亦先拒未知 dispatch 的 ABORTED。
            replace(expected, state=NativeOperationState.ABORTED)
        return
    if mode == "dispatch":
        targets = (replace(target, target_state=NativeTargetState.PUT_DISPATCHED), other)
    else:
        added = replace(
            _target(policy, initial.operation_id, state=NativeTargetState.PREPARED), final_key="ABC/filings/doc_1/a.pdf"
        )
        targets = (*expected.targets, added)
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(expected, replace(expected, targets=tuple(sorted(targets, key=lambda t: t.final_key))))


@pytest.mark.parametrize("outcome", list(NativeReadOutcome))
def test_cas_read_evidence_immutable_and_reserved_abort(tmp_path: Path, outcome: NativeReadOutcome) -> None:
    """既有读取结果不能经 CAS 完成；RESERVED 独立阻断 ABORTED。

    Args:
        tmp_path: 独立根。
        outcome: 原读取结果。
    Returns:
        无。
    Raises:
        AssertionError: 预算边或 abort 收紧失效。
    """
    store, policy, initial, _ = _cas_fixture(tmp_path)
    attempt = NativeReadAttempt(
        1,
        uuid4(),
        None,
        NativeFileVersionReference(policy.repository_id, uuid4(), _BODY_HASH),
        4,
        outcome,
        None if outcome is NativeReadOutcome.RESERVED else 3,
    )
    expected = replace(initial, read_attempts=(attempt,))
    _write_journal(tmp_path, policy, expected)
    altered = replace(attempt, outcome=NativeReadOutcome.FAILED, actual_received_bytes=0)
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(
            expected, replace(expected, read_attempts=(altered,), state=NativeOperationState.HALTED)
        )
    aborted = replace(expected, state=NativeOperationState.ABORTED)
    if outcome is NativeReadOutcome.RESERVED:
        with pytest.raises(NativeHistoryConflict):
            store.replace_operation(expected, aborted)
    else:
        store.replace_operation(expected, aborted)


@pytest.mark.parametrize("delta", [0, 1])
def test_cas_retention_overflow_before_temp(tmp_path: Path, delta: int) -> None:
    """整数秒相加和 ceil 加秒的溢出都在写前固定拒绝。

    Args:
        tmp_path: 独立根。
        delta: 相加溢出或仅 ceil 溢出。
    Returns:
        无。
    Raises:
        AssertionError: 溢出未拒绝或发生写入。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    last = datetime.max.replace(tzinfo=timezone.utc, microsecond=0)
    recorded = last - timedelta(seconds=policy.retention_seconds - delta)
    if not delta:
        recorded = recorded.replace(microsecond=1)
    target = replace(target, recorded_at=recorded, retain_until=last)
    root = _body_path(tmp_path, policy, initial.operation_id, target.target_id).parent.parent
    before = set(root.iterdir())
    with pytest.raises(NativeHistoryError) as caught:
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert set(root.iterdir()) == before and not store._poisoned


@pytest.mark.parametrize("wrong_p2", [False, True])
def test_cas_original_p1_under_p2_rotation(tmp_path: Path, wrong_p2: bool) -> None:
    """同 store 换当前 P2 不得改变新增 retention 或编码的原 P1。

    Args:
        tmp_path: 独立根。
        wrong_p2: 是否仅匹配 P2 截止。
    Returns:
        无。
    Raises:
        AssertionError: 旧 P1 被 P2 替换。
    """
    store, p1, initial, target = _cas_fixture(tmp_path)
    p2 = replace(
        p1,
        policy_id=uuid4(),
        retention_seconds=p1.retention_seconds + 1,
        read_limits=replace(p1.read_limits, max_object_bytes=1),
    )
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    # 只更换当前策略；C memo 仍由本实例实际成功创建，不能 fresh 捏造。
    store._current_policy = p2
    if wrong_p2:
        target = replace(target, retain_until=target.retain_until + timedelta(seconds=1))
        with pytest.raises(NativeHistoryError) as caught:
            store.replace_operation(initial, replace(initial, targets=(target,)))
        assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    else:
        store.replace_operation(initial, replace(initial, targets=(target,)))


@pytest.mark.parametrize("fault", ["missing", "corrupt", "inode", "alias", "memo"])
def test_cas_body_gate_rejects_bad_evidence(tmp_path: Path, fault: str) -> None:
    """新增 body 必须精确绑定 memo 和当前文件，不能只信 H/L。

    Args:
        tmp_path: 独立根。
        fault: body 或 memo 故障。
    Returns:
        无。
    Raises:
        AssertionError: 不安全 body 成功。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    body = _body_path(tmp_path, policy, initial.operation_id, target.target_id)
    if fault == "missing":
        body.unlink()
    elif fault == "corrupt":
        body.write_bytes(b"XYZ")
    elif fault == "inode":
        body.rename(body.with_suffix(".evidence"))
        body.write_bytes(b"abc")
        body.chmod(0o600)
    elif fault == "alias":
        os.link(body, body.parent / f".{body.name}.abcdefgh.tmp")
    else:
        memo = store._frozen_candidates[(initial.operation_id, target.target_id)]
        store._frozen_candidates[(initial.operation_id, target.target_id)] = (uuid4(), *memo[1:])
    with pytest.raises(NativeHistoryError):
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert store.read_operation(initial.operation_id) == initial
    assert store._poisoned is (fault != "memo")


@pytest.mark.parametrize("fault", ["missing", "noncanonical", "corrupt", "alias", "stale"])
def test_cas_raw_journal_admission(tmp_path: Path, fault: str) -> None:
    """CAS 比较实际 canonical bytes，旧双名只读可识别但不可覆盖。

    Args:
        tmp_path: 独立根。
        fault: 磁盘输入变化。
    Returns:
        无。
    Raises:
        AssertionError: 错误字节被覆盖。
    """
    store, policy, initial, _ = _cas_fixture(tmp_path)
    path = store._operation_path(initial.operation_id)
    if fault == "missing":
        path.unlink()
    elif fault == "noncanonical":
        path.write_bytes(path.read_bytes() + b"\n")
    elif fault == "corrupt":
        path.write_bytes(b"{}")
    elif fault == "alias":
        os.link(path, path.parent / f".{path.name}.abcdefgh.tmp")
    else:
        _write_journal(tmp_path, policy, replace(initial, state=NativeOperationState.HALTED))
    before = path.read_bytes() if path.exists() else None
    with pytest.raises(NativeHistoryError) as error:
        store.replace_operation(initial, replace(initial, state=NativeOperationState.ABORTED))
    assert (path.read_bytes() if path.exists() else None) == before
    if fault in {"alias", "stale"}:
        assert error.value.code is NativeHistoryErrorCode.CONFLICT and not store._poisoned
    elif fault == "missing":
        assert error.value.code is NativeHistoryErrorCode.NOT_FOUND
    else:
        assert error.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


def test_cas_frozen_caller_bytes_and_sorted_append(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """新增目标排序，冻结后的 caller Mapping 变化不得改变已核写入 payload。

    Args:
        tmp_path: 独立根。
        monkeypatch: 在 body 门改变 caller Mapping。
    Returns:
        无。
    Raises:
        AssertionError: caller 变化污染持久字节。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    old = replace(
        _target(policy, initial.operation_id, state=NativeTargetState.PREPARED), final_key="ABC/filings/doc_1/z.pdf"
    )
    expected = replace(initial, targets=(old,))
    _write_journal(tmp_path, policy, expected)
    target = replace(target, final_key="ABC/filings/doc_1/a.pdf")
    metadata = {"purpose": "frozen"}
    object.__setattr__(target, "metadata", metadata)
    updated = replace(expected, targets=(target, old))
    original = store._cas_body_gate

    def gate(operation_id: str, intent: NativePublishIntent, p1: NativeHistoryPolicy, *, created: bool) -> None:
        """冻结后改变 caller 的可变底层，再执行真实 body 门。

        Args:
            operation_id: 批次。
            intent: 脱离 caller 的解码值。
            p1: 原策略。
            created: 新增标记。
        Returns:
            无。
        Raises:
            BaseException: 原 body 门错误。
        """
        metadata["purpose"] = "changed"
        original(operation_id, intent, p1, created=created)

    monkeypatch.setattr(store, "_cas_body_gate", gate)
    store.replace_operation(expected, updated)
    result = store.read_operation(initial.operation_id)
    assert [t.final_key for t in result.targets] == sorted(t.final_key for t in result.targets)
    assert result.targets[0].metadata["purpose"] == "frozen"


@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize(
    "window", ["open", "write", "file_fsync", "file_close", "replace", "final_read", "dir_fsync", "dir_close"]
)
def test_cas_write_fault_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[BaseException], window: str
) -> None:
    """写前/写后实际故障必须失败并 poison，真实 close 后抛错也不重复关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 文件系统局部注入。
        failure: 普通或控制流类型。
        window: temp、replace、读回或目录窗口。
    Returns:
        无。
    Raises:
        AssertionError: 失败返回成功、重复 close 或错误对象丢失。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    updated = replace(initial, targets=(target,))
    path = store._operation_path(initial.operation_id)
    directory_inode = path.parent.stat().st_ino
    original_kernel = store._replace_cas_bytes
    original_open, original_write, original_fsync, original_close, original_replace, original_read = (
        os.open,
        os.write,
        os.fsync,
        os.close,
        os.replace,
        os.read,
    )
    active = False
    replaced = False
    faults = 0
    failed_fd: int | None = None
    closes_after_fault = 0
    selected = failure("CAS injected window")

    def kernel(final: Path, old_raw: bytes, new_raw: bytes, info: os.stat_result, directory_fd: int) -> None:
        """所有前置门完成后启用真实写内核故障。

        Args:
            final: 固定 final。
            old_raw: 冻结旧字节。
            new_raw: 冻结新字节。
            info: 原身份。
            directory_fd: operations fd。
        Returns:
            无。
        Raises:
            BaseException: 原内核错误。
        """
        nonlocal active
        active = True
        original_kernel(final, old_raw, new_raw, info, directory_fd)

    def trigger() -> None:
        """记录首个故障并传播原对象。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 原对象。
        """
        nonlocal faults
        faults += 1
        raise selected

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """仅在本调用 temp 创建注入 open 故障。

        Args:
            name: 文件名。
            flags: 打开标志。
            mode: 模式。
            dir_fd: 目录锚。
        Returns:
            实际 fd。
        Raises:
            BaseException: 本窗口故障。
        """
        if active and window == "open" and flags & os.O_CREAT:
            trigger()
        return original_open(name, flags, mode, dir_fd=dir_fd)

    def write_fd(descriptor: int, raw: bytes) -> int:
        """注入 temp 短写阶段故障。

        Args:
            descriptor: temp fd。
            raw: 待写字节。
        Returns:
            实际写入量。
        Raises:
            BaseException: 写入故障。
        """
        if active and window == "write":
            trigger()
        return original_write(descriptor, raw)

    def sync_fd(descriptor: int) -> None:
        """区分文件与目录 fsync 故障。

        Args:
            descriptor: 实际 fd。
        Returns:
            无。
        Raises:
            BaseException: fsync 故障。
        """
        regular = stat.S_ISREG(os.fstat(descriptor).st_mode)
        if active and ((window == "file_fsync" and regular) or (window == "dir_fsync" and not regular)):
            trigger()
        original_fsync(descriptor)

    def close_fd(descriptor: int) -> None:
        """真实关闭后报告故障，证明所有权已转移且剩余目录仍清理。

        Args:
            descriptor: 出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 关闭故障。
        """
        nonlocal failed_fd, closes_after_fault
        if descriptor == failed_fd:
            trigger()
        info = os.fstat(descriptor)
        original_close(descriptor)
        if faults:
            closes_after_fault += 1
        matches = (
            active
            and not faults
            and (
                (window == "file_close" and stat.S_ISREG(info.st_mode))
                or (window == "dir_close" and replaced and info.st_ino == directory_inode)
            )
        )
        if matches:
            failed_fd = descriptor
            trigger()

    def replace_fd(src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None) -> None:
        """记录真实 replace 是否已执行。

        Args:
            src: temp 名称。
            dst: final 名称。
            src_dir_fd: 源目录。
            dst_dir_fd: 目标目录。
        Returns:
            无。
        Raises:
            BaseException: replace 故障。
        """
        nonlocal replaced
        if active and window == "replace":
            trigger()
        original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        replaced = True

    def read_fd(descriptor: int, size: int) -> bytes:
        """仅在 replace 后 final 实际读取注入故障。

        Args:
            descriptor: fd。
            size: 有界请求量。
        Returns:
            真实字节。
        Raises:
            BaseException: final 读回故障。
        """
        if active and replaced and window == "final_read" and stat.S_ISREG(os.fstat(descriptor).st_mode):
            trigger()
        return original_read(descriptor, size)

    monkeypatch.setattr(store, "_replace_cas_bytes", kernel)
    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "write", write_fd)
    monkeypatch.setattr(native_history_journal.os, "fsync", sync_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    monkeypatch.setattr(native_history_journal.os, "replace", replace_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    with pytest.raises(BaseException) as caught:
        store.replace_operation(initial, updated)
    assert faults == 1 and store._poisoned
    if failure is OSError:
        assert (
            isinstance(caught.value, NativeHistoryError) and caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        )
        assert caught.value.__cause__ is selected
    else:
        assert caught.value is selected
    assert path.read_bytes() == encode_native_operation(updated if replaced else initial, policy)
    assert closes_after_fault >= 1
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(initial, updated)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("where", ["temp", "last_cas", "final"])
def test_cas_actual_content_and_last_compare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str) -> None:
    """真实等长内容变化与末次 final 替换不能通过静态 inode 推断成功。

    Args:
        tmp_path: 独立根。
        monkeypatch: 等长改写窗口。
        where: temp、末次 CAS 或发布 final。
    Returns:
        无。
    Raises:
        AssertionError: 改写未拒绝或不确定证据被删除。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    path = store._operation_path(initial.operation_id)
    original_fsync, original_replace = os.fsync, os.replace
    changed = False
    replaced = False

    def sync_fd(descriptor: int) -> None:
        """temp 完成 fsync 时改写 temp 或既有 final。

        Args:
            descriptor: fsync fd。
        Returns:
            无。
        Raises:
            OSError: 真实 fsync 故障。
        """
        nonlocal changed
        original_fsync(descriptor)
        if not changed and stat.S_ISREG(os.fstat(descriptor).st_mode):
            changed = True
            if where == "temp":
                temp = next(path.parent.glob(f".{path.name}.*.tmp"))
                temp.write_bytes(b"X" * temp.stat().st_size)
            elif where == "last_cas":
                old = path.read_bytes()
                path.rename(path.with_suffix(".evidence"))
                path.write_bytes(old)
                path.chmod(0o600)

    def replace_fd(src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None) -> None:
        """真实 replace 后改写新 inode 内容。

        Args:
            src: temp。
            dst: final。
            src_dir_fd: 源目录。
            dst_dir_fd: 目标目录。
        Returns:
            无。
        Raises:
            OSError: 真实 replace 失败。
        """
        nonlocal replaced
        original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        replaced = True
        if where == "final":
            path.write_bytes(b"X" * path.stat().st_size)

    monkeypatch.setattr(native_history_journal.os, "fsync", sync_fd)
    monkeypatch.setattr(native_history_journal.os, "replace", replace_fd)
    with pytest.raises(NativeHistoryError):
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert store._poisoned and replaced is (where == "final")
    if not replaced:
        assert list(path.parent.glob(f".{path.name}.*.tmp"))
    assert path.exists()


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("primary_control", [False, True, None])
def test_cas_cleanup_priority_and_all_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException], primary_control: bool | None
) -> None:
    """写入主错后 file 和 dir 连续清理故障遵循 BP2，且每个 fd 关闭一次。

    Args:
        tmp_path: 独立根。
        monkeypatch: 主错与多清理故障。
        control_type: 被保留控制流。
        primary_control: 主普通错、主控制流或无主错。
    Returns:
        无。
    Raises:
        AssertionError: BP2 identity 或剩余资源清理失败。
    """
    store, _, initial, target = _cas_fixture(tmp_path)
    original_write, original_close = os.write, os.close
    selected = control_type("chosen CAS control")
    later = GeneratorExit("later") if control_type is not GeneratorExit else SystemExit("later")
    active = False
    files = 0
    dirs = 0

    def write_fd(descriptor: int, raw: bytes) -> int:
        """真实 temp 已出生后产生主错。

        Args:
            descriptor: temp fd。
            raw: 冻结字节。
        Returns:
            无。
        Raises:
            BaseException: 原主控制流或普通错误。
        """
        nonlocal active
        active = True
        if primary_control is None:
            return original_write(descriptor, raw)
        if primary_control:
            raise selected
        raise OSError("CAS ordinary primary")

    def close_fd(descriptor: int) -> None:
        """所有出生 fd 真实关闭后再产生各清理错误。

        Args:
            descriptor: fd。
        Returns:
            无。
        Raises:
            BaseException: 独立清理错误。
        """
        nonlocal files, dirs
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active and stat.S_ISREG(info.st_mode):
            files += 1
            if primary_control or primary_control is None:
                raise OSError("CAS ordinary file cleanup")
            raise selected
        if active and stat.S_ISDIR(info.st_mode):
            dirs += 1
            raise selected if primary_control is None else later

    monkeypatch.setattr(native_history_journal.os, "write", write_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert caught.value is selected
    assert files == dirs == 1 and store._poisoned
    monkeypatch.setattr(native_history_journal.os, "write", original_write)


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_cas_body_cleanup_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException]
) -> None:
    """body 普通读错之后 close 控制流保持原对象，并关闭其它目录。

    Args:
        tmp_path: 独立根。
        monkeypatch: body read/close 注入。
        control_type: close 控制流。
    Returns:
        无。
    Raises:
        AssertionError: body 错误优先级或清理不符。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    body = _body_path(tmp_path, policy, initial.operation_id, target.target_id)
    inode = body.stat().st_ino
    original_read, original_close = os.read, os.close
    selected = control_type("body cleanup control")
    active = False
    files = 0
    dirs = 0

    def read_fd(descriptor: int, size: int) -> bytes:
        """仅在真实 body fd 制造普通读错。

        Args:
            descriptor: fd。
            size: 有界量。
        Returns:
            其它文件的真实字节。
        Raises:
            OSError: body 普通读错。
        """
        nonlocal active
        if os.fstat(descriptor).st_ino == inode:
            active = True
            raise OSError("body read primary")
        return original_read(descriptor, size)

    def close_fd(descriptor: int) -> None:
        """body close 抛控制流但两个持有目录仍继续关闭。

        Args:
            descriptor: fd。
        Returns:
            无。
        Raises:
            BaseException: 原控制流。
        """
        nonlocal files, dirs
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active and info.st_ino == inode:
            files += 1
            raise selected
        if active and stat.S_ISDIR(info.st_mode):
            dirs += 1

    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert caught.value is selected and files == 1 and dirs == 2
    assert store._poisoned


@pytest.mark.parametrize(
    "old_state",
    [NativeOperationState.METADATA_COMMITTED, NativeOperationState.CLEANUP_PENDING, NativeOperationState.DONE],
)
@pytest.mark.parametrize(
    "new_state",
    [
        NativeOperationState.METADATA_COMMITTED,
        NativeOperationState.CLEANUP_PENDING,
        NativeOperationState.DONE,
        NativeOperationState.HALTED,
    ],
)
def test_cas_committed_edges_need_future_physical_owner(
    tmp_path: Path, old_state: NativeOperationState, new_state: NativeOperationState
) -> None:
    """G3 三条合法终态边先核真实 S1；旧 subset 合成 durable 缺 record 仍拒绝。

    Args:
        tmp_path: 独立根。
        old_state: 原 committed 状态。
        new_state: 请求状态。
    Returns:
        无。
    Raises:
        AssertionError: 无物理门的状态变化获准。
    """
    store, policy, _, _ = _cas_fixture(tmp_path)
    expected = replace(_advanced(policy, state=NativeTargetState.RECORD_DURABLE), state=old_state)
    _write_journal(tmp_path, policy, expected)
    allowed = (old_state, new_state) in {
        (NativeOperationState.METADATA_COMMITTED, NativeOperationState.CLEANUP_PENDING),
        (NativeOperationState.METADATA_COMMITTED, NativeOperationState.DONE),
        (NativeOperationState.CLEANUP_PENDING, NativeOperationState.DONE),
    }
    if allowed:
        with pytest.raises(NativeHistoryError) as caught:
            store.replace_operation(expected, replace(expected, state=new_state))
        assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND
    else:
        with pytest.raises(NativeHistoryConflict):
            store.replace_operation(expected, replace(expected, state=new_state))
    assert store.read_operation(expected.operation_id) == expected and not store._poisoned


@pytest.mark.parametrize(
    "change",
    [
        "operation_id",
        "repository",
        "store",
        "policy",
        "policy_hash",
        "before_manifest",
        "delete_order",
        "prepared_manifest",
    ],
)
def test_cas_other_immutable_fields(tmp_path: Path, change: str) -> None:
    """其它根身份、持久清单和 delete 顺序保持不可变。

    Args:
        tmp_path: 独立根。
        change: 被改字段。
    Returns:
        无。
    Raises:
        AssertionError: 恒定字段被接受。
    """
    store, policy, expected, target = _cas_fixture(tmp_path)
    if change == "before_manifest":
        expected = replace(expected, before_target_exists=True)
    if change == "delete_order":
        expected = replace(
            expected,
            delete_targets=(
                NativeDeleteIntent(target.final_key, None),
                NativeDeleteIntent("ABC/filings/doc_1/other.pdf", None),
            ),
        )
    if change == "prepared_manifest":
        expected = replace(
            expected,
            targets=(_cas_state_target(target, NativeTargetState.STAGED, policy, expected.operation_id),),
            targets_frozen=True,
            prepared_manifest=(),
        )
    _write_journal(tmp_path, policy, expected)
    updated = replace(expected, state=NativeOperationState.HALTED)
    if change == "operation_id":
        updated = replace(updated, operation_id=uuid4().hex)
    elif change == "repository":
        updated = replace(updated, repository_id=uuid4())
    elif change == "store":
        updated = replace(updated, store_id=uuid4())
    elif change == "policy":
        updated = replace(updated, policy_id=uuid4())
    elif change == "policy_hash":
        updated = replace(updated, policy_sha256="0" * 64)
    elif change == "before_manifest":
        updated = replace(updated, before_manifest=_manifest())
    elif change == "delete_order":
        updated = replace(updated, delete_targets=tuple(reversed(expected.delete_targets)))
    else:
        updated = replace(updated, prepared_manifest=_manifest())
    with pytest.raises(NativeHistoryError):
        store.replace_operation(expected, updated)
    assert store.read_operation(expected.operation_id) == expected and not store._poisoned


@pytest.mark.parametrize("mode", ["two_add", "two_dispatch", "add_dispatch"])
def test_cas_one_action_cardinality(tmp_path: Path, mode: str) -> None:
    """多个合法 target 动作不能在同一 CAS 合并。

    Args:
        tmp_path: 独立根。
        mode: 多动作形式。
    Returns:
        无。
    Raises:
        AssertionError: 多动作被接受。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    other = replace(
        _target(policy, initial.operation_id, state=NativeTargetState.PREPARED), final_key="ABC/filings/doc_1/z.pdf"
    )
    if mode == "two_add":
        expected = initial
        targets = (target, other)
    elif mode == "two_dispatch":
        expected = replace(initial, targets=(target, other))
        targets = tuple(replace(t, target_state=NativeTargetState.PUT_DISPATCHED) for t in expected.targets)
    else:
        expected = replace(initial, targets=(target,))
        targets = (replace(target, target_state=NativeTargetState.PUT_DISPATCHED), other)
    _write_journal(tmp_path, policy, expected)
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(expected, replace(expected, targets=targets))
    assert store.read_operation(initial.operation_id) == expected


@pytest.mark.parametrize("amount", [0, 1])
def test_cas_short_writes_and_zero_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, amount: int) -> None:
    """有限短写必须循环完成，零进展写不得发布。

    Args:
        tmp_path: 独立根。
        monkeypatch: 写入限制。
        amount: 每次最多字节数。
    Returns:
        无。
    Raises:
        AssertionError: 短写或零写处理错误。
    """
    store, _, initial, target = _cas_fixture(tmp_path)
    updated = replace(initial, targets=(target,))
    original = os.write

    def write_fd(descriptor: int, raw: bytes) -> int:
        """真实有限短写或零进展。

        Args:
            descriptor: temp fd。
            raw: 冻结字节。
        Returns:
            实际字节数。
        Raises:
            OSError: 实际写入失败。
        """
        return original(descriptor, raw[:amount]) if amount else 0

    monkeypatch.setattr(native_history_journal.os, "write", write_fd)
    if amount:
        store.replace_operation(initial, updated)
        assert store.read_operation(initial.operation_id) == updated
    else:
        with pytest.raises(NativeHistoryError) as caught:
            store.replace_operation(initial, updated)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert store._poisoned


@pytest.mark.parametrize("readonly", [False, True])
def test_cas_poisoned_readonly_refusal(tmp_path: Path, readonly: bool) -> None:
    """poison 与 readonly 都在候选读写前拒绝 CAS。

    Args:
        tmp_path: 独立根。
        readonly: 是否为只读实例。
    Returns:
        无。
    Raises:
        AssertionError: 入口失效门被绕过。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    if readonly:
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    else:
        store._poisoned = True
    with pytest.raises(NativeHistoryError) as caught:
        store.replace_operation(initial, replace(initial, targets=(target,)))
    assert caught.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


def test_cas_same_instance_serialization(tmp_path: Path) -> None:
    """同实例锁使并发同 expected 仅一个成功；不外推为跨进程 CAS。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 同实例重复 expected 被双重接受。
    """
    store, _, initial, target = _cas_fixture(tmp_path)
    updated = replace(initial, targets=(target,))

    def apply() -> str:
        """提交同一期望并标记显式冲突。

        Args:
            无。
        Returns:
            成功或冲突标记。
        Raises:
            NativeHistoryError: 非预期错误。
        """
        try:
            store.replace_operation(initial, updated)
            return "success"
        except NativeHistoryConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(apply), pool.submit(apply)
        results = [first.result(), second.result()]
    assert sorted(results) == ["conflict", "success"]
    assert store.read_operation(initial.operation_id) == updated


@pytest.mark.parametrize("fault", ["failure_code", "delete_key"])
def test_cas_new_intent_stricter_than_legal_wire(tmp_path: Path, fault: str) -> None:
    """新 PREPARED 的 null failure 与不冲突旧 delete 集合须显式核验。

    Args:
        tmp_path: 独立根。
        fault: 合法 wire 但不合新增准入的证据。
    Returns:
        无。
    Raises:
        AssertionError: 领域合法被误作完整新增许可。
    """
    store, policy, expected, target = _cas_fixture(tmp_path)
    if fault == "failure_code":
        target = replace(target, failure_code=NativeHistoryErrorCode.OUTCOME_UNKNOWN)
    else:
        expected = replace(expected, delete_targets=(NativeDeleteIntent(target.final_key, None),))
        _write_journal(tmp_path, policy, expected)
    updated = replace(expected, targets=(target,))
    assert decode_native_operation(encode_native_operation(updated, policy), policy) == updated
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(expected, updated)
    assert store.read_operation(expected.operation_id) == expected and not store._poisoned


@pytest.mark.parametrize(
    "field", ["staging_version", "final_version", "record_candidate", "after_manifest", "assignments"]
)
def test_cas_remaining_immutable_physical_evidence(tmp_path: Path, field: str) -> None:
    """完整合法的历史版本、record 和 metadata 证据不可通过停止或 marker 改写。

    Args:
        tmp_path: 独立根。
        field: 不可变证据字段。
    Returns:
        无。
    Raises:
        AssertionError: 合法 wire 越过证据 owner。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    if field in {"staging_version", "final_version"}:
        state = NativeTargetState.STAGED if field == "staging_version" else NativeTargetState.COPIED
        target = _cas_state_target(target, state, policy, initial.operation_id)
        expected = replace(initial, targets=(target,), targets_frozen=True, prepared_manifest=())
        if field == "staging_version":
            changed = replace(target, target_state=NativeTargetState.COPY_DISPATCHED, staging_version_id="other-stage")
            updated = replace(expected, targets=(changed,))
        else:
            updated = replace(
                expected, state=NativeOperationState.HALTED, targets=(replace(target, final_version_id="other-final"),)
            )
    elif field == "record_candidate":
        expected = _advanced(policy, state=NativeTargetState.READ_VERIFIED)
        target = expected.targets[0]
        assert target.record_candidate is not None
        changed_record = replace(target.record_candidate, final_version_id="other-final")
        changed = replace(target, final_version_id="other-final", record_candidate=changed_record)
        updated = replace(expected, state=NativeOperationState.HALTED, targets=(changed,))
    else:
        expected = _advanced(policy, state=NativeTargetState.RECORD_DURABLE)
        if field == "after_manifest":
            updated = replace(expected, state=NativeOperationState.HALTED, after_manifest=())
        else:
            assignment = replace(expected.assignments[0], metadata_relative_path="filings/doc_2/meta.json")
            updated = replace(expected, state=NativeOperationState.HALTED, assignments=(assignment,))
    _write_journal(tmp_path, policy, expected)
    assert decode_native_operation(encode_native_operation(updated, policy), policy) == updated
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(expected, updated)
    assert store.read_operation(expected.operation_id) == expected and not store._poisoned


class _ScandirCleanupProbe:
    """代理真实 iterator，仅在指定遍历/关闭窗口抛原对象，支持旧 with 与显式 close。"""

    def __init__(
        self,
        real: Iterator[os.DirEntry[str]],
        close: Callable[[], None],
        primary: BaseException | None,
        cleanup: BaseException | None,
        events: list[str],
    ) -> None:
        """接管一个真实 scandir iterator。

        Args:
            real: 实际流式 iterator。
            close: 实际 close 方法。
            primary: 取到一个真实 entry 后抛出的主对象。
            cleanup: 实际 close 后抛出的清理对象。
            events: 目标 iterator 的操作记录。
        Returns:
            无。
        Raises:
            无。
        """
        self.real = real
        self.real_close = close
        self.primary = primary
        self.cleanup = cleanup
        self.events = events

    def __iter__(self) -> _ScandirCleanupProbe:
        """按真实流式顺序遍历。

        Args:
            无。
        Returns:
            本代理。
        Raises:
            无。
        """
        return self

    def __next__(self) -> os.DirEntry[str]:
        """真实取得 entry 后注入一次主错。

        Args:
            无。
        Returns:
            实际目录项。
        Raises:
            BaseException: 原主对象或真实 StopIteration。
        """
        entry = next(self.real)
        self.events.append("entry")
        if self.primary is not None:
            raise self.primary
        return entry

    def __enter__(self) -> _ScandirCleanupProbe:
        """支持冻结候选原 with 路径，确保 RED 来自错误优先级。

        Args:
            无。
        Returns:
            本代理。
        Raises:
            无。
        """
        return self

    def __exit__(
        self, error_type: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> bool:
        """模拟原 with 退出语义，不掩盖清理故障。

        Args:
            error_type: 原异常类型。
            error: 原异常对象。
            traceback: 原堆栈。
        Returns:
            不抑制异常。
        Raises:
            BaseException: 实际关闭或注入清理错误。
        """
        self.close()
        return False

    def close(self) -> None:
        """真实关闭 iterator 后报告清理异常，记录每次 attempt。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 指定清理对象。
        """
        self.events.append("iterator-close")
        self.real_close()
        if self.cleanup is not None:
            raise self.cleanup


@pytest.mark.parametrize("site", ["policy_first", "policy_second", "journal_alias", "metadata"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize(
    "scenario",
    [
        "control_ordinary",
        "control_control",
        "ordinary_control",
        "none_control",
        "none_ordinary",
        "ordinary_ordinary",
        "control_multi",
        "ordinary_multi",
        "none_ordinary_multi",
    ],
)
def test_cas_scandir_cleanup_identity_public_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, control_type: type[BaseException], scenario: str
) -> None:
    """三个公共可达 site 的遍历/iterator/fd 清理必须精确保留 BP2 对象和顺序。

    Args:
        tmp_path: 独立 fixture 根。
        monkeypatch: 只代理实际 scandir 与实际 fd close。
        site: 两次 policy、双名 journal 或 create metadata 扫描。
        control_type: 待验证原控制流。
        scenario: 主错和一或两次清理错误组合。
    Returns:
        无。
    Raises:
        AssertionError: 原对象、恰一次关闭、poison 或零写入不符。
    """
    if site == "metadata":
        policy = _policy()
        NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
        initial = _initial(policy)
        ticker = tmp_path / "portfolio" / initial.ticker
        _write_portfolio_files(ticker, {"filings/doc_1/meta.json": _SOURCE_META})
        selected_inode = ticker.stat().st_ino
        nth = 1
    else:
        store, policy, initial, _ = _cas_fixture(tmp_path)
        selected_dir = store._policies if site.startswith("policy") else store._operations
        selected_inode = selected_dir.stat().st_ino
        nth = 2 if site == "policy_second" else 1
    path = store._operation_path(initial.operation_id)
    old_bytes = path.read_bytes() if path.exists() else None
    alias = path.parent / f".{path.name}.abcdefgh.tmp"
    if site == "journal_alias":
        os.link(path, alias)
    selected = control_type("selected scandir control")
    other = (
        SystemExit("other cleanup control")
        if control_type is not SystemExit
        else GeneratorExit("other cleanup control")
    )
    ordinary_primary = OSError("scandir primary")
    ordinary_cleanup = OSError("scandir cleanup")
    primary: BaseException | None = None
    cleanup: BaseException
    directory_error: BaseException | None = None
    expected: BaseException
    if scenario.startswith("control_"):
        primary = selected
        cleanup = other if scenario == "control_control" else ordinary_cleanup
        directory_error = other if scenario == "control_multi" else None
        expected = selected
    elif scenario.startswith("ordinary_"):
        primary = ordinary_primary
        cleanup = ordinary_cleanup if scenario == "ordinary_ordinary" else selected
        directory_error = other if scenario == "ordinary_multi" else None
        expected = ordinary_primary if scenario == "ordinary_ordinary" else selected
    else:
        cleanup = selected if scenario == "none_control" else ordinary_cleanup
        directory_error = selected if scenario == "none_ordinary_multi" else None
        expected = selected if directory_error is not None or scenario == "none_control" else ordinary_cleanup
    original_scandir, original_close = os.scandir, os.close
    seen = 0
    events: list[str] = []
    outer_close_attempts = 0

    def scandir(descriptor: int) -> _ScandirCleanupProbe:
        """只为指定第 n 个真实目标 fd 激活异常。

        Args:
            descriptor: 实际借用目录 fd。
        Returns:
            拥有真实 iterator 的代理。
        Raises:
            OSError: 实际打开故障。
        """
        nonlocal seen
        real = original_scandir(descriptor)
        matches = os.fstat(descriptor).st_ino == selected_inode
        if matches:
            seen += 1
        targeted = matches and seen == nth
        return _ScandirCleanupProbe(
            real, real.close, primary if targeted else None, cleanup if targeted else None, events if targeted else []
        )

    def close_fd(descriptor: int) -> None:
        """iterator 尝试关闭后仍真实关闭外层 fd，并可再产生清理控制流。

        Args:
            descriptor: 实际出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 指定外层清理错误。
        """
        nonlocal outer_close_attempts
        info = os.fstat(descriptor)
        original_close(descriptor)
        if "iterator-close" in events and info.st_ino == selected_inode:
            outer_close_attempts += 1
            events.append("directory-close")
            if directory_error is not None:
                raise directory_error

    monkeypatch.setattr(native_history_journal.os, "scandir", scandir)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(BaseException) as caught:
        if site == "metadata":
            store.create_operation_once(initial)
        else:
            store.replace_operation(initial, replace(initial, state=NativeOperationState.HALTED))
    if isinstance(expected, OSError) and site != "metadata":
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert caught.value.__cause__ is expected
    else:
        assert caught.value is expected
    assert events.count("iterator-close") == outer_close_attempts == 1
    assert events.index("iterator-close") < events.index("directory-close")
    assert store._poisoned
    assert (path.read_bytes() if path.exists() else None) == old_bytes
    if site == "journal_alias":
        assert alias.exists()


def _before_fixture(tmp_path: Path, layout: str = "filings") -> tuple[
    NativeHistoryJournalStore,
    NativeHistoryPolicy,
    NativeHistoryOperationV1,
    NativeFileVersionReference,
    NativeFileVersionRecordV1,
    Path,
]:
    """建立真实 S1 record 和完整 current=before 树，仅证明本地诊断。

    Args:
        tmp_path: 独立根。
        layout: 四种业务位置之一。
    Returns:
        store、P1、operation、ref、record、metadata 路径。
    Raises:
        NativeHistoryError: 夹具非法。
    """
    policy = _policy()
    records = NativeHistoryRecordStore(tmp_path, policy, create_directories=True)
    records.publish_policy_once(policy)
    initial = _initial(policy, before=False)
    target = _target(policy, initial.operation_id, state=NativeTargetState.READ_VERIFIED)
    assert target.record_candidate is not None
    directory = f"{layout}/doc_1"
    key = f"ABC/{directory}/report.pdf"
    record = replace(target.record_candidate, final_key=key)
    reference = records.publish_record_once(record)
    ref_json = native_history_journal._reference_json(reference)
    if layout == "processed":
        payload: dict[str, JsonValue] = {"files": ["report.pdf"], "file_history": {"report.pdf": ref_json}}
        relative = f"{directory}/tool_snapshot_meta.json"
    else:
        payload = {
            "files": [
                {
                    "name": "report.pdf",
                    "uri": f"s3://{policy.bucket}/{key}",
                    "native_history": ref_json,
                    "size": 3,
                    "sha256": _BODY_HASH,
                    "content_type": "application/pdf",
                }
            ]
        }
        relative = f"{directory}/meta.json"
    ticker = tmp_path / "portfolio" / "ABC"
    manifest = _write_portfolio_files(
        ticker, {relative: _json_bytes(payload), "registry.json": b"[]", "empty.bin": b""}
    )
    initial = replace(initial, before_target_exists=True, before_manifest=manifest)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    store.create_operation_once(initial)
    return store, policy, initial, reference, record, ticker / relative


def _before_rebind(
    tmp_path: Path, policy: NativeHistoryPolicy, operation: NativeHistoryOperationV1
) -> NativeHistoryOperationV1:
    """把测试实际树原字节冻结为新合成 before，不代替被测 oracle。

    Args:
        tmp_path: fixture 根。
        policy: 原 P1。
        operation: 原快照。
    Returns:
        完整新 before 快照。
    Raises:
        NativeHistoryError: 合成 wire 非法。
    """
    ticker = tmp_path / "portfolio" / operation.ticker
    files = {str(p.relative_to(ticker)): p.read_bytes() for p in ticker.rglob("*") if p.is_file()}
    entries = tuple(
        sorted(
            (
                NativeMetadataManifestEntry(name, len(raw), hashlib.sha256(raw).hexdigest())
                for name, raw in files.items()
            ),
            key=lambda e: e.relative_path.encode("utf-8"),
        )
    )
    operation = replace(operation, before_manifest=entries)
    _write_journal(tmp_path, policy, operation)
    return operation


@pytest.mark.parametrize("layout", ["filings", "materials", "filings/.rejections", "processed"])
@pytest.mark.parametrize("readonly", [False, True])
def test_before_oracle_four_layouts_and_readonly(tmp_path: Path, layout: str, readonly: bool) -> None:
    """四类真实 metadata/S1 投影可只读诊断，不发行 mutation 许可。

    Args:
        tmp_path: fixture 根。
        layout: 位置。
        readonly: 是否只读实例。
    Returns:
        无。
    Raises:
        AssertionError: 位置投影错误或持久状态改变。
    """
    store, policy, operation, reference, record, _ = _before_fixture(tmp_path, layout)
    if readonly:
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    raw = store._operation_path(operation.operation_id).read_bytes()
    assert store._read_before_reference(operation, reference) == record
    assert store._operation_path(operation.operation_id).read_bytes() == raw
    assert not store._frozen_candidates and not store._poisoned


@pytest.mark.parametrize("fault", ["changed", "extra", "missing", "query_missing"])
def test_before_oracle_stable_mismatch_is_conflict(tmp_path: Path, fault: str) -> None:
    """稳定的 before 不一致或缺查询不是损坏，不 poison。

    Args:
        tmp_path: fixture 根。
        fault: 稳定差异。
    Returns:
        无。
    Raises:
        AssertionError: 错误分类或错误成功。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    ticker = metadata.parent.parent.parent
    if fault == "changed":
        (ticker / "registry.json").write_bytes(b"{}")
    elif fault == "extra":
        (ticker / "new.bin").write_bytes(b"new")
    elif fault == "missing":
        (ticker / "registry.json").unlink()
    else:
        reference = NativeFileVersionReference(operation.repository_id, uuid4(), _BODY_HASH)
    with pytest.raises(NativeHistoryConflict):
        store._read_before_reference(operation, reference)
    assert not store._poisoned


@pytest.mark.parametrize("field", ["uri", "size_bool", "sha", "mime", "name"])
def test_before_oracle_semantic_record_position_binding(tmp_path: Path, field: str) -> None:
    """before raw 完全匹配仍不能绕过每项完整 key/URI/L/H/MIME 绑定。

    Args:
        tmp_path: fixture 根。
        field: 被改的位置字段。
    Returns:
        无。
    Raises:
        AssertionError: 记录位置错绑成功。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    payload = json.loads(metadata.read_text())
    item = payload["files"][0]
    if field == "uri":
        item["uri"] = item["uri"].replace("history-test-bucket", "wrong-bucket")
    elif field == "size_bool":
        item["size"] = True
    elif field == "sha":
        item["sha256"] = "0" * 64
    elif field == "mime":
        item["content_type"] = "text/plain"
    else:
        item["name"] = "other.pdf"
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize("optional", ["absent", "null"])
def test_before_oracle_optional_fields_and_null_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optional: str
) -> None:
    """缺/null 可选字段不虚构约束，null ref 不 lookup。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 记录真实 lookup。
        optional: 缺键或 null。
    Returns:
        无。
    Raises:
        AssertionError: 可选字段误拒或 null lookup。
    """
    store, policy, operation, reference, record, metadata = _before_fixture(tmp_path)
    payload = json.loads(metadata.read_text())
    for name in ["size", "sha256", "content_type"]:
        if optional == "absent":
            payload["files"][0].pop(name)
        else:
            payload["files"][0][name] = None
    payload["files"].append({"name": "untracked.pdf", "uri": "local:old", "native_history": None})
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    original = store._records.read_record
    lookups: list[NativeFileVersionReference] = []

    def lookup(ref: NativeFileVersionReference) -> NativeFileVersionRecordV1:
        """记录每个真实非空 lookup。

        Args:
            ref: 实际引用。
        Returns:
            实际 S1 record。
        Raises:
            NativeHistoryError: 原 owner 错误。
        """
        lookups.append(ref)
        return original(ref)

    monkeypatch.setattr(store._records, "read_record", lookup)
    assert store._read_before_reference(operation, reference) == record
    assert lookups == [reference]


@pytest.mark.parametrize("mode", ["unrelated_wrong_position", "unrelated_missing_record", "duplicate_query_wrong_doc"])
def test_before_oracle_all_occurrences_no_early_return(tmp_path: Path, mode: str) -> None:
    """命中查询后仍验证后续所有非空 ref，每个出现不能去重跳过。

    Args:
        tmp_path: fixture 根。
        mode: 后续无关或重复错误引用。
    Returns:
        无。
    Raises:
        AssertionError: 首个命中遮蔽错误。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    payload = json.loads(metadata.read_text())
    if mode == "duplicate_query_wrong_doc":
        other = metadata.parent.parent / "doc_2" / "meta.json"
        other.parent.mkdir()
        other.write_text(json.dumps(payload))
    else:
        second = dict(payload["files"][0])
        second["name"] = "z.pdf"
        if mode == "unrelated_missing_record":
            second["native_history"] = native_history_journal._reference_json(
                NativeFileVersionReference(policy.repository_id, uuid4(), _BODY_HASH)
            )
        payload["files"].append(second)
        metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is (
        NativeHistoryErrorCode.NOT_FOUND
        if mode == "unrelated_missing_record"
        else NativeHistoryErrorCode.INVALID_RECORD
    )
    assert store._poisoned is (mode != "unrelated_missing_record")


@pytest.mark.parametrize("larger", [False, True])
def test_before_oracle_uses_p1_caps_not_p2(tmp_path: Path, larger: bool) -> None:
    """P2 收紧/放宽不替换旧 before 的 P1 metadata 预算。

    Args:
        tmp_path: fixture 根。
        larger: 当前 P2 是否更宽。
    Returns:
        无。
    Raises:
        AssertionError: 当前 P2 错误成为预算真源。
    """
    _, policy, operation, reference, record, _ = _before_fixture(tmp_path)
    p2 = replace(
        policy, policy_id=uuid4(), max_metadata_files=32 if larger else 1, max_metadata_bytes=20000 if larger else 1
    )
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=False)
    assert store._read_before_reference(operation, reference) == record


def test_before_oracle_record_policy_rotation_and_second_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """record 可来自另一历史 policy；重读 bucket policy 仍必须精确匹配 record hash。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 第二次 read_policy 的真实文件变化。
    Returns:
        无。
    Raises:
        AssertionError: 历史 policy 误拒或二次错绑获准。
    """
    store, p1, operation, _, record, metadata = _before_fixture(tmp_path)
    p3 = replace(p1, policy_id=uuid4(), retention_seconds=p1.retention_seconds + 1)
    records = NativeHistoryRecordStore(tmp_path, p3, create_directories=True)
    records.publish_policy_once(p3)
    record = replace(record, policy_id=p3.policy_id, policy_sha256=native_policy_sha256(p3), file_version_id=uuid4())
    reference = records.publish_record_once(record)
    payload = json.loads(metadata.read_text())
    payload["files"][0]["native_history"] = native_history_journal._reference_json(reference)
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, p1, operation)
    assert store._read_before_reference(operation, reference) == record
    original = store._records.read_policy
    calls = 0

    def policy_read(policy_id: UUID) -> NativeHistoryPolicy:
        """在 record owner 首次验证之后改写同 ID policy。

        Args:
            policy_id: 目标历史 ID。
        Returns:
            实际 owner 读取值。
        Raises:
            NativeHistoryError: 原 owner 错误。
        """
        nonlocal calls
        if policy_id == p3.policy_id:
            calls += 1
            if calls == 2:
                path = records._policy_path(policy_id)
                path.write_bytes(encode_native_policy(replace(p3, retention_seconds=p3.retention_seconds + 1)))
        return original(policy_id)

    monkeypatch.setattr(store._records, "read_policy", policy_read)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize(
    "bad",
    [
        b'{"files":[],"files":[]}',
        b'{"files":[{"name":"x","uri":"s3:x"}]}',
        b'{"files":NaN}',
        b"\xff",
        b'{"files":[{"name":"x","uri":"s3:x","native_history":null},{"name":"X","uri":"s3:x","native_history":null}]}',
    ],
)
def test_before_oracle_strict_metadata_codec(tmp_path: Path, bad: bytes) -> None:
    """完整 raw=before 不放宽既有 JSON/历史字段 strict codec。

    Args:
        tmp_path: fixture 根。
        bad: 不合法业务 raw。
    Returns:
        无。
    Raises:
        AssertionError: strict codec 被绕过。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    metadata.write_bytes(bad)
    operation = _before_rebind(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    expected_code = (
        NativeHistoryErrorCode.MIGRATION_REQUIRED
        if b'"name":"x","uri":"s3:x"}' in bad
        else NativeHistoryErrorCode.INVALID_RECORD
    )
    assert caught.value.code is expected_code


@pytest.mark.parametrize("mode", ["file", "directory", "root", "parent", "journal"])
def test_before_oracle_later_lookup_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    """后续 S1 lookup 中改写已扫文件/祖先或 journal，不得凭首轮成功返回。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 真实 lookup 后改写。
        mode: 变动窗口。
    Returns:
        无。
    Raises:
        AssertionError: 第二遍或末尾锚定丢失。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    original = store._records.read_record
    ticker = tmp_path / "portfolio" / "ABC"
    changed = False

    def lookup(ref: NativeFileVersionReference) -> NativeFileVersionRecordV1:
        """返回真实 record 之前施加已可检测的本地变动。

        Args:
            ref: 原引用。
        Returns:
            原 record。
        Raises:
            NativeHistoryError: 原 owner 错误。
        """
        nonlocal changed
        record = original(ref)
        if not changed:
            changed = True
            if mode == "file":
                metadata.write_bytes(metadata.read_bytes().replace(b"application/pdf", b"application/xyz"))
            elif mode == "directory":
                (metadata.parent / "later.bin").write_bytes(b"later")
            elif mode == "root":
                ticker.rename(ticker.with_name("ABC-evidence"))
                ticker.mkdir()
            elif mode == "parent":
                portfolio = ticker.parent
                portfolio.rename(portfolio.with_name("portfolio-evidence"))
                portfolio.mkdir()
            else:
                _write_journal(tmp_path, policy, replace(operation, state=NativeOperationState.HALTED))
        return record

    monkeypatch.setattr(store._records, "read_record", lookup)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert changed
    assert caught.value.code is (
        NativeHistoryErrorCode.CONFLICT if mode == "journal" else NativeHistoryErrorCode.INVALID_RECORD
    )
    assert store._poisoned is (mode != "journal")


def test_before_oracle_one_contents_sequence_stat_only_second_walk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """每个实际树文件只打开内容一次；第二遍不重读/重解析；短读仍完成。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 真实文件 read/open 统计。
    Returns:
        无。
    Raises:
        AssertionError: 重复内容扫描或无 EOF。
    """
    store, _, operation, reference, record, metadata = _before_fixture(tmp_path)
    before_mode = metadata.stat().st_mode
    ticker = tmp_path / "portfolio" / "ABC"
    identities = {p.stat().st_ino for p in ticker.rglob("*") if p.is_file()}
    original_open, original_read = os.open, os.read
    opened: dict[int, int] = {}
    probes: set[int] = set()

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """统计真实 portfolio 内容 fd 出生。

        Args:
            name: 名字。
            flags: 打开标志。
            mode: 模式。
            dir_fd: 锚。
        Returns:
            真实 fd。
        Raises:
            OSError: 原打开错。
        """
        descriptor = original_open(name, flags, mode, dir_fd=dir_fd)
        info = os.fstat(descriptor)
        if stat.S_ISREG(info.st_mode) and info.st_ino in identities:
            opened[info.st_ino] = opened.get(info.st_ino, 0) + 1
        return descriptor

    def read_fd(descriptor: int, size: int) -> bytes:
        """真实短块读取并记录各文件真实 EOF。

        Args:
            descriptor: fd。
            size: 请求量。
        Returns:
            最多 7 字节的实际数据。
        Raises:
            OSError: 原读取错。
        """
        inode = os.fstat(descriptor).st_ino
        if inode in identities:
            assert 0 < size <= 8192
            raw = original_read(descriptor, min(size, 7))
            if not raw:
                probes.add(inode)
            return raw
        return original_read(descriptor, size)

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    assert store._read_before_reference(operation, reference) == record
    assert opened == {inode: 1 for inode in identities} and probes == identities
    assert metadata.stat().st_mode == before_mode


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "empty_business", "empty_rejections", "root_symlink"])
def test_before_oracle_unsafe_tree(tmp_path: Path, kind: str) -> None:
    """普通权限允许，但不安全类型/链接和不完整业务目录不能接受。

    Args:
        tmp_path: fixture 根。
        kind: 不安全树形态。
    Returns:
        无。
    Raises:
        AssertionError: 不安全树获准。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    ticker = tmp_path / "portfolio" / "ABC"
    if kind == "symlink":
        metadata.rename(tmp_path / "metadata-evidence")
        metadata.symlink_to(tmp_path / "metadata-evidence")
    elif kind == "hardlink":
        os.link(metadata, tmp_path / "alias-evidence")
    elif kind == "fifo":
        os.mkfifo(ticker / "unsafe.fifo")
    elif kind == "empty_business":
        (ticker / "materials" / "empty_doc").mkdir(parents=True)
    elif kind == "empty_rejections":
        (ticker / "filings" / ".rejections").mkdir()
    else:
        ticker.rename(ticker.with_name("ABC-evidence"))
        ticker.symlink_to(ticker.with_name("ABC-evidence"), target_is_directory=True)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize("state", list(NativeOperationState))
def test_before_oracle_no_open_only_gate(tmp_path: Path, state: NativeOperationState) -> None:
    """所有合法历史状态均可诊断固定 before，不授权恢复或写入。

    Args:
        tmp_path: fixture 根。
        state: 合法 operation 状态。
    Returns:
        无。
    Raises:
        AssertionError: 诊断被额外 OPEN 门拒绝。
    """
    store, policy, operation, reference, record, _ = _before_fixture(tmp_path)
    if state in {
        NativeOperationState.METADATA_COMMITTED,
        NativeOperationState.CLEANUP_PENDING,
        NativeOperationState.DONE,
    }:
        operation = replace(operation, state=state, targets_frozen=True, prepared_manifest=(), after_manifest=())
    else:
        operation = replace(operation, state=state)
    _write_journal(tmp_path, policy, operation)
    assert store._read_before_reference(operation, reference) == record


@pytest.mark.parametrize("mode", ["absent", "empty_present", "stale", "parameter", "poison"])
def test_before_oracle_absence_precheck_and_stale(tmp_path: Path, mode: str) -> None:
    """缺 before 根/无查询、纯参数或 stale 不污染正常诊断；poison 则拒绝。

    Args:
        tmp_path: fixture 根。
        mode: 预检或根存在性场景。
    Returns:
        无。
    Raises:
        AssertionError: 正常拒绝分类不符。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    if mode in {"absent", "empty_present"}:
        ticker = tmp_path / "portfolio" / "ABC"
        ticker.rename(ticker.with_name("ABC-evidence"))
        operation = replace(operation, before_target_exists=False, before_manifest=())
        _write_journal(tmp_path, policy, operation)
        if mode == "empty_present":
            ticker.mkdir()
    elif mode == "stale":
        _write_journal(tmp_path, policy, replace(operation, state=NativeOperationState.HALTED))
    elif mode == "parameter":
        operation = replace(operation, policy_sha256="0" * 64)
    else:
        store._poisoned = True
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    expected_code = (
        NativeHistoryErrorCode.INVALID_RECORD
        if mode == "parameter"
        else NativeHistoryErrorCode.MIGRATION_REQUIRED if mode == "poison" else NativeHistoryErrorCode.CONFLICT
    )
    assert caught.value.code is expected_code
    assert store._poisoned is (mode == "poison")
    if mode in {"absent", "empty_present"}:
        assert (tmp_path / "portfolio" / "ABC-evidence" / "filings" / "doc_1" / "meta.json").exists()
    else:
        assert metadata.parent.exists()


@pytest.mark.parametrize("window", ["file_open", "file_read", "file_close", "dir_close", "lookup"])
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_before_oracle_fault_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window: str, failure: type[BaseException]
) -> None:
    """新只读资源及 S1 lookup 的普通/四种控制流均失败、poison、继续清理。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 真实 fd 与 S1 故障。
        window: 故障窗口。
        failure: 原错误类型。
    Returns:
        无。
    Raises:
        AssertionError: 关闭、错误 identity 或零成功不符。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    file_inode = metadata.stat().st_ino
    dir_inode = metadata.parent.stat().st_ino
    selected = failure("oracle injected fault")
    original_open, original_read, original_close, original_lookup = (
        os.open,
        os.read,
        os.close,
        store._records.read_record,
    )
    journal = store._operation_path(operation.operation_id)
    before = journal.read_bytes()
    triggered = 0
    remaining = 0
    failed_fd: int | None = None

    def fail() -> None:
        """记录并抛原故障。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 原对象。
        """
        nonlocal triggered
        triggered += 1
        raise selected

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """只在实际 metadata 内容 open 注入。

        Args:
            name: 名字。
            flags: flags。
            mode: 模式。
            dir_fd: 父锚。
        Returns:
            实际 fd。
        Raises:
            BaseException: 选定故障。
        """
        if (
            window == "file_open"
            and name == metadata.name
            and dir_fd is not None
            and os.fstat(dir_fd).st_ino == dir_inode
        ):
            fail()
        return original_open(name, flags, mode, dir_fd=dir_fd)

    def read_fd(descriptor: int, size: int) -> bytes:
        """对实际 metadata fd 注入读取故障。

        Args:
            descriptor: fd。
            size: 请求量。
        Returns:
            真实字节。
        Raises:
            BaseException: 选定故障。
        """
        if window == "file_read" and os.fstat(descriptor).st_ino == file_inode:
            fail()
        return original_read(descriptor, size)

    def close_fd(descriptor: int) -> None:
        """实际 close 后报错，重试相同 fd 或跳过剩余 fd 必须失败。

        Args:
            descriptor: fd。
        Returns:
            无。
        Raises:
            BaseException: 指定关闭故障。
        """
        nonlocal remaining, failed_fd
        if failed_fd == descriptor:
            fail()
        info = os.fstat(descriptor)
        original_close(descriptor)
        if triggered and stat.S_ISDIR(info.st_mode):
            remaining += 1
        if not triggered and (
            (window == "file_close" and info.st_ino == file_inode)
            or (window == "dir_close" and info.st_ino == dir_inode)
        ):
            failed_fd = descriptor
            fail()

    def lookup(ref: NativeFileVersionReference) -> NativeFileVersionRecordV1:
        """真实 S1 读取成功后注入，无未接管 S1 资源。

        Args:
            ref: 实际 ref。
        Returns:
            真实 record。
        Raises:
            BaseException: 选定故障。
        """
        record = original_lookup(ref)
        if window == "lookup":
            fail()
        return record

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    monkeypatch.setattr(store._records, "read_record", lookup)
    with pytest.raises(BaseException) as caught:
        store._read_before_reference(operation, reference)
    if failure is OSError:
        assert (
            isinstance(caught.value, NativeHistoryError) and caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        )
        assert caught.value.__cause__ is selected
    else:
        assert caught.value is selected
    assert triggered == 1 and remaining >= 1 and store._poisoned
    assert journal.read_bytes() == before


@pytest.mark.parametrize("scenario", ["primary_control", "ordinary_primary", "none_ordinary"])
@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_before_oracle_scandir_multiple_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, control_type: type[BaseException]
) -> None:
    """iterator 与三层根 fd 的连续 cleanup 保留原/首控制对象，全部 close 一次。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 实际 iterator 与根 fd 的清理注入。
        scenario: 初始错误组合。
        control_type: 应保留控制对象。
    Returns:
        无。
    Raises:
        AssertionError: BP2 或剩余根清理失败。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    ticker = tmp_path / "portfolio" / "ABC"
    inode = ticker.stat().st_ino
    portfolio_inode = ticker.parent.stat().st_ino
    workspace_inode = tmp_path.stat().st_ino
    selected = control_type("first oracle control")
    later = (
        SystemExit("later oracle control") if control_type is not SystemExit else GeneratorExit("later oracle control")
    )
    original_scandir, original_close = os.scandir, os.close
    events: list[str] = []
    closed: list[int] = []
    primary = (
        selected
        if scenario == "primary_control"
        else OSError("ordinary enumerate") if scenario == "ordinary_primary" else None
    )
    cleanup = selected if scenario == "ordinary_primary" else OSError("ordinary iterator close")

    def scandir(descriptor: int) -> _ScandirCleanupProbe:
        """在真实 ticker iterator 接管时注入 BP2 组合。

        Args:
            descriptor: 真实 fd。
        Returns:
            实际 iterator 的代理。
        Raises:
            OSError: 原打开错误。
        """
        real = original_scandir(descriptor)
        targeted = os.fstat(descriptor).st_ino == inode
        return _ScandirCleanupProbe(
            real, real.close, primary if targeted else None, cleanup if targeted else None, events if targeted else []
        )

    def close_fd(descriptor: int) -> None:
        """iterator 关闭后仍尝试三层根，并施加两个不同控制。

        Args:
            descriptor: 根 fd。
        Returns:
            无。
        Raises:
            BaseException: 原控制对象。
        """
        info = os.fstat(descriptor)
        original_close(descriptor)
        if "iterator-close" in events and info.st_ino in {inode, portfolio_inode, workspace_inode}:
            closed.append(info.st_ino)
            if info.st_ino == inode:
                raise selected if scenario == "none_ordinary" else later
            if info.st_ino == portfolio_inode:
                raise later

    monkeypatch.setattr(native_history_journal.os, "scandir", scandir)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value is selected
    assert events.count("iterator-close") == 1
    assert closed == [inode, portfolio_inode, workspace_inode]
    assert store._poisoned


def test_before_oracle_zero_write_side_effects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """成功诊断不调用 mkdir/write/fsync/replace/unlink，亦不发行 memo。

    Args:
        tmp_path: fixture 根。
        monkeypatch: 禁止任何写系统调用。
    Returns:
        无。
    Raises:
        AssertionError: 出现写副作用。
    """
    store, _, operation, reference, record, _ = _before_fixture(tmp_path)

    def deny(*args: str | Path | bytes | int | None, **kwargs: str | Path | bytes | int | None) -> None:
        """所有写入调用都直接令测试失败。

        Args:
            args: 系统调用参数。
            kwargs: 关键字参数。
        Returns:
            不返回。
        Raises:
            AssertionError: 发生写入。
        """
        raise AssertionError("oracle attempted mutation")

    for name in ["mkdir", "write", "fsync", "replace", "unlink"]:
        monkeypatch.setattr(native_history_journal.os, name, deny)
    assert store._read_before_reference(operation, reference) == record
    assert store._frozen_candidates == {}


@pytest.mark.parametrize("size", [1, True])
def test_before_oracle_size_one_exact_integer(tmp_path: Path, size: int | bool) -> None:
    """真实 L=1 时 bool 也不能因 Python 数值相等而通过。

    Args:
        tmp_path: 独立根。
        size: 严格 int 或 bool。
    Returns:
        无。
    Raises:
        AssertionError: bool 与 int 混同。
    """
    store, policy, operation, _, record, metadata = _before_fixture(tmp_path)
    digest = hashlib.sha256(b"x").hexdigest()
    record = replace(
        record,
        file_version_id=uuid4(),
        byte_length=1,
        raw_sha256=digest,
        staging_key=record.staging_key.rsplit("/", 1)[0] + "/" + digest,
    )
    reference = store._records.publish_record_once(record)
    payload = json.loads(metadata.read_text())
    payload["files"][0].update(
        native_history=native_history_journal._reference_json(reference), size=size, sha256=record.raw_sha256
    )
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    if type(size) is int:
        assert store._read_before_reference(operation, reference) == record
    else:
        with pytest.raises(NativeHistoryError) as caught:
            store._read_before_reference(operation, reference)
        assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize(
    "key", ["XYZ/filings/doc_1/report.pdf", "ABC/materials/doc_1/report.pdf", "ABC/filings/doc_2/report.pdf"]
)
def test_before_oracle_real_record_wrong_whole_position(tmp_path: Path, key: str) -> None:
    """真实 S1 引用不能用错 ticker、category 或 document 的记录代替。

    Args:
        tmp_path: 独立根。
        key: 另一个完整位置。
    Returns:
        无。
    Raises:
        AssertionError: 完整 key 未绑定。
    """
    store, policy, operation, _, record, metadata = _before_fixture(tmp_path)
    reference = store._records.publish_record_once(replace(record, file_version_id=uuid4(), final_key=key))
    payload = json.loads(metadata.read_text())
    payload["files"][0]["native_history"] = native_history_journal._reference_json(reference)
    payload["files"][0]["uri"] = f"s3://{policy.bucket}/{key}"
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize("fault", ["early_eof", "surplus", "oversized", "not_bytes"])
def test_before_oracle_actual_read_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """真实文件读序列上拒绝短 EOF、额外字节、超 request 和非 bytes。

    Args:
        tmp_path: 独立根。
        monkeypatch: 只代理目标 inode 的真实读取。
        fault: 边界故障。
    Returns:
        无。
    Raises:
        AssertionError: 读取故障成功。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    inode, original = metadata.stat().st_ino, os.read
    injected = False

    def read(fd: int, length: int) -> bytes | bytearray:
        """读真实 fd 后仅对目标注入边界故障。

        Args:
            fd: 借用 fd。
            length: 冻结 request。
        Returns:
            注入故障或真实 bytes。
        Raises:
            OSError: 真实读取失败。
        """
        nonlocal injected
        result = original(fd, length)
        if os.fstat(fd).st_ino != inode or injected:
            return result
        if fault == "surplus" and result:
            return result
        injected = True
        if fault == "early_eof":
            return b""
        if fault == "surplus":
            return b"x"
        if fault == "oversized":
            return b"x" * (length + 1)
        return bytearray(result)

    monkeypatch.setattr(native_history_journal.os, "read", read)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert injected and caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize("fault", ["mode", "uid"])
def test_before_oracle_full_file_signature(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """后续真实 S1 lookup 时变更已扫描文件 mode 或首 stat UID 均拒绝。

    Args:
        tmp_path: 独立根。
        monkeypatch: UID 仅注入不安全 stat，mode 用真实 chmod。
        fault: 签名字段。
    Returns:
        无。
    Raises:
        AssertionError: 不安全签名接受。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    if fault == "mode":
        original = store._records.read_record

        def lookup(ref: NativeFileVersionReference) -> NativeFileVersionRecordV1:
            """完成真实读取后改变当前 metadata 权限。

            Args:
                ref: 真实引用。
            Returns:
                真实 record。
            Raises:
                NativeHistoryError: 真实 S1 失败。
            """
            record = original(ref)
            metadata.chmod(stat.S_IMODE(metadata.stat().st_mode) ^ stat.S_IXUSR)
            return record

        monkeypatch.setattr(store._records, "read_record", lookup)
    else:
        original_stat = os.stat
        inode = metadata.stat().st_ino

        def changed_stat(
            path: str | bytes | os.PathLike[str] | os.PathLike[bytes] | int,
            *,
            dir_fd: int | None = None,
            follow_symlinks: bool = True,
        ) -> os.stat_result:
            """只把目标实际 stat 的 UID 改成非当前用户。

            Args:
                path: 实际路径或 fd。
                dir_fd: 父目录 fd 或 None。
                follow_symlinks: 原调用的链接跟随选择。
            Returns:
                实际或不安全 UID stat。
            Raises:
                OSError: 实际 stat 失败。
            """
            result = original_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
            if result.st_ino == inode:
                fields = list(result)
                fields[4] = result.st_uid + 1
                return os.stat_result(fields)
            return result

        monkeypatch.setattr(native_history_journal.os, "stat", changed_stat)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned


@pytest.mark.parametrize("fault", ["heterogeneous", "missing_history"])
def test_before_oracle_processed_codec_shape(tmp_path: Path, fault: str) -> None:
    """processed 保留 strings+完整 file_history 的实际布局。

    Args:
        tmp_path: 独立根。
        fault: 异类 item 或缺 history。
    Returns:
        无。
    Raises:
        AssertionError: codec ABI 被旁路。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path, "processed")
    payload = json.loads(metadata.read_text())
    if fault == "heterogeneous":
        payload["files"].append({"name": "wrong.pdf", "native_history": None})
    else:
        payload.pop("file_history")
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    expected = (
        NativeHistoryErrorCode.MIGRATION_REQUIRED
        if fault == "missing_history"
        else NativeHistoryErrorCode.INVALID_RECORD
    )
    assert caught.value.code is expected and store._poisoned


def test_before_oracle_unknown_root_metadata_not_parsed(tmp_path: Path) -> None:
    """根 meta.json 不属于四类布局，只按实际字节冻结和流式核验。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 未知文件被忽略或错误解析。
    """
    store, policy, operation, reference, record, metadata = _before_fixture(tmp_path)
    (metadata.parent.parent.parent / "meta.json").write_bytes(b"not-json\xff")
    operation = _before_rebind(tmp_path, policy, operation)
    assert store._read_before_reference(operation, reference) == record


def test_before_oracle_enumeration_capacity(tmp_path: Path) -> None:
    """原 P1 的目录枚举界在任何 extra-file conflict 前有界拒绝。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 枚举无限制或分类错误。
    """
    store, policy, operation, reference, _, metadata = _before_fixture(tmp_path)
    ticker = metadata.parent.parent.parent
    for index in range(5 * policy.max_metadata_files + 5):
        (ticker / f"extra-{index:03}.bin").write_bytes(b"")
    with pytest.raises(NativeHistoryError) as caught:
        store._read_before_reference(operation, reference)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not store._poisoned


def test_before_oracle_i64_entry_bound() -> None:
    """派生枚举界的乘加在 I64 边缘精确，不使用浮点。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 乘加溢出未拒绝。
    """
    policy = _policy()
    fixed = 65536 + policy.max_operation_targets * 262144 + policy.read_limits.max_backend_attempts * 1024
    bound = ((1 << 63) - 1 - fixed) // 32768
    assert native_history_journal._before_entry_limit(replace(policy, max_metadata_files=bound)) == 5 * bound + 4
    with pytest.raises(NativeHistoryError) as caught:
        replace(policy, max_metadata_files=bound + 1)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY


@pytest.mark.parametrize("site", ["directory_open", "scandir_birth"])
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_before_oracle_directory_iterator_birth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, failure: type[BaseException]
) -> None:
    """目录/iterator 出生失败仍关闭外层已生资源，原控制对象不丢失。

    Args:
        tmp_path: 独立根。
        monkeypatch: 只在业务树指定资源出生前抛错。
        site: 目录 open 或 scandir birth。
        failure: 普通或控制流错误。
    Returns:
        无。
    Raises:
        AssertionError: 资源泄漏、控制流替换或未 poison。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    ticker_inode = metadata.parent.parent.parent.stat().st_ino
    original_open, original_scan, original_close = os.open, os.scandir, os.close
    selected = failure("before oracle birth")
    closed: list[int] = []
    fired = False

    def open_directory(path: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """业务目录出生前注入，其它打开保持真实。

        Args:
            path: 真实名字。
            flags: 真实 flags。
            mode: open mode。
            dir_fd: 父 fd。
        Returns:
            真实 fd。
        Raises:
            BaseException: 唯一选择错误。
        """
        nonlocal fired
        if (
            site == "directory_open"
            and path == "filings"
            and dir_fd is not None
            and os.fstat(dir_fd).st_ino == ticker_inode
        ):
            fired = True
            raise selected
        return original_open(path, flags, mode, dir_fd=dir_fd)

    def scan(path: int) -> Iterator[os.DirEntry[str]]:
        """iterator 尚未返回 owner 时注入。

        Args:
            path: 真实业务目录 fd。
        Returns:
            真实 iterator。
        Raises:
            BaseException: 唯一选择错误。
        """
        nonlocal fired
        if site == "scandir_birth" and os.fstat(path).st_ino == ticker_inode:
            fired = True
            raise selected
        return original_scan(path)

    def close(fd: int) -> None:
        """记录出生故障后的所有真实关闭。

        Args:
            fd: 已生 fd。
        Returns:
            无。
        Raises:
            OSError: 实际 close 失败。
        """
        if fired:
            closed.append(os.fstat(fd).st_ino)
        original_close(fd)

    monkeypatch.setattr(native_history_journal.os, "open", open_directory)
    monkeypatch.setattr(native_history_journal.os, "scandir", scan)
    monkeypatch.setattr(native_history_journal.os, "close", close)
    with pytest.raises(BaseException) as caught:
        store._read_before_reference(operation, reference)
    if failure is OSError:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is selected
    else:
        assert caught.value is selected
    assert fired and closed.count(ticker_inode) == 1 and len(closed) == 3 and store._poisoned


@pytest.mark.parametrize("layout", ["filings", "materials", "filings/.rejections", "processed"])
def test_read_budget_old_reference_roundtrip(tmp_path: Path, layout: str) -> None:
    """真实 oracle/S1 上只验证本地 reserve 与旧 ref COMPLETE，不声称物理 GET。

    Args:
        tmp_path: 独立根。
        layout: 四类位置。
    Returns:
        无。
    Raises:
        AssertionError: 本地预算、一次终结或不变字段门不符。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path, layout)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(operation, read_id, None, reference, 3)
    attempt = NativeReadAttempt(1, read_id, None, reference, 4, NativeReadOutcome.RESERVED, None)
    assert reserved == replace(operation, read_attempts=(attempt,))
    assert token.ordinal == 1 and token.reserved_bytes == 4 and token.byte_length == 3
    assert budget.reserved_bytes == 4 and budget.attempts == 1
    budget.start(token)
    budget.observe(token, 3)
    complete = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert complete == replace(
        reserved, read_attempts=(replace(attempt, outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=3),)
    )
    assert budget.reserved_bytes == 4 and store.read_operation(operation.operation_id) == complete
    with pytest.raises(NativeHistoryConflict):
        store.complete_read_after_success(complete, read_id, budget, token, b"abc")
    assert not store._poisoned


@pytest.mark.parametrize("state", list(NativeTargetState))
def test_read_budget_publication_copied_only(tmp_path: Path, state: NativeTargetState) -> None:
    """原已冻 COPIED target 才可发行，publication 不能走旧 ref 完成门。

    Args:
        tmp_path: 独立根。
        state: 合法 target 状态。
    Returns:
        无。
    Raises:
        AssertionError: 过早/重复 publication 被准入。
    """
    store, policy, operation, _ = _cas_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=state)
    attempts = ()
    if state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}:
        attempts = (NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),)
    frozen = state not in {NativeTargetState.PREPARED, NativeTargetState.PUT_DISPATCHED}
    operation = replace(
        operation,
        targets_frozen=frozen,
        prepared_manifest=() if frozen else None,
        targets=(target,),
        read_attempts=attempts,
    )
    _write_journal(tmp_path, policy, operation)
    if state is NativeTargetState.COPIED:
        reserved, budget, token = store.reserve_read(operation, uuid4(), target.target_id, None, 3)
        with pytest.raises(NativeHistoryConflict):
            store.complete_read_after_success(reserved, reserved.read_attempts[-1].read_id, budget, token, b"abc")
    else:
        with pytest.raises(NativeHistoryConflict):
            store.reserve_read(operation, uuid4(), target.target_id, None, 3)
    assert not store._poisoned


@pytest.mark.parametrize("outcome", list(NativeReadOutcome))
def test_read_budget_replay_and_pending_gate(tmp_path: Path, outcome: NativeReadOutcome) -> None:
    """所有历史 outcome 都全额重放，B3 只在完整重放之后阻止当前重试。

    Args:
        tmp_path: 独立根。
        outcome: 历史合法 outcome。
    Returns:
        无。
    Raises:
        AssertionError: 退款、跳过或 pending 自动重试。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    prior = NativeReadAttempt(
        1, uuid4(), None, reference, 4, outcome, None if outcome is NativeReadOutcome.RESERVED else 3
    )
    operation = replace(operation, read_attempts=(prior,))
    _write_journal(tmp_path, policy, operation)
    if outcome is NativeReadOutcome.COMPLETE:
        reserved, budget, token = store.reserve_read(operation, uuid4(), None, reference, 3)
        assert token.ordinal == 2 and budget.reserved_bytes == 8 and budget.attempts == 2
        assert reserved.read_attempts[0] == prior
    else:
        with pytest.raises(NativeHistoryConflict):
            store.reserve_read(operation, uuid4(), None, reference, 3)
    assert not store._poisoned


@pytest.mark.parametrize("cap", ["object", "total", "attempts", "chunk"])
def test_read_budget_four_min_caps(tmp_path: Path, cap: str) -> None:
    """当前 P2 只约束新读准入，四字段 min 不改 P1 历史读语义。

    Args:
        tmp_path: 独立根。
        cap: 独立缩紧的字段。
    Returns:
        无。
    Raises:
        AssertionError: 重放漏费或四项 min 失效。
    """
    _, p1, operation, reference, _, _ = _before_fixture(tmp_path)
    prior = NativeReadAttempt(1, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3)
    operation = replace(operation, read_attempts=(prior,))
    _write_journal(tmp_path, p1, operation)
    limits = replace(
        p1.read_limits,
        **(
            {"max_object_bytes": 2}
            if cap == "object"
            else (
                {"max_native_read_reservation_bytes": 7}
                if cap == "total"
                else {"max_backend_attempts": 1} if cap == "attempts" else {"max_read_chunk_bytes": 1}
            )
        ),
    )
    p2 = replace(
        p1,
        policy_id=uuid4(),
        read_limits=limits,
        max_operation_targets=1 if cap == "attempts" else p1.max_operation_targets,
    )
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    assert store.read_operation(operation.operation_id) == operation
    if cap == "chunk":
        reserved, budget, token = store.reserve_read(operation, uuid4(), None, reference, 3)
        assert budget.limits == limits and budget.reserved_bytes == 8 and token.ordinal == 2
        assert reserved.policy_id == p1.policy_id
    else:
        with pytest.raises(NativeHistoryError) as caught:
            store.reserve_read(operation, uuid4(), None, reference, 3)
        assert caught.value.code is NativeHistoryErrorCode.CAPACITY
        assert store.read_operation(operation.operation_id) == operation
    assert not store._poisoned


def test_read_budget_two_full_replays_before_b3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """三种 outcome 包括 actual0 均按原 amount 顺序双重全重放，然后 B3 拒绝。

    Args:
        tmp_path: 独立根。
        monkeypatch: 包装真实 replay 记录预算结果。
    Returns:
        无。
    Raises:
        AssertionError: 早拒/退款/遗漏。
    """
    store, p1, operation, reference, _, _ = _before_fixture(tmp_path)
    attempts = (
        NativeReadAttempt(1, uuid4(), None, reference, 1, NativeReadOutcome.COMPLETE, 0),
        NativeReadAttempt(2, uuid4(), None, reference, 3, NativeReadOutcome.FAILED, 0),
        NativeReadAttempt(3, uuid4(), None, reference, 4, NativeReadOutcome.RESERVED, None),
    )
    operation = replace(operation, read_attempts=attempts)
    _write_journal(tmp_path, p1, operation)
    original = native_history_journal._replay_read_budget
    calls: list[tuple[NativeReadLimits, int, int]] = []

    def replay(op: NativeHistoryOperationV1, limits: NativeReadLimits) -> NativeReadBudget:
        """执行真实重放并记录次数和全额收费。

        Args:
            op: 完整快照。
            limits: 本次上限。
        Returns:
            真实 budget。
        Raises:
            NativeHistoryError: 真实重放失败。
        """
        assert op.read_attempts == attempts
        budget = original(op, limits)
        calls.append((limits, budget.attempts, budget.reserved_bytes))
        return budget

    monkeypatch.setattr(native_history_journal, "_replay_read_budget", replay)
    with pytest.raises(NativeHistoryConflict):
        store.reserve_read(operation, uuid4(), None, reference, 3)
    assert calls == [(p1.read_limits, 3, 8), (p1.read_limits, 3, 8)]
    assert store.read_operation(operation.operation_id) == operation and not store._poisoned


@pytest.mark.parametrize("value", [True, 1.0, -1, 1 << 63, (1 << 63) - 1])
def test_read_budget_invalid_new_length(tmp_path: Path, value: int | float | bool) -> None:
    """拒绝 bool/float/负值及 L+1 超 I64，零新写。

    Args:
        tmp_path: 独立根。
        value: 无效长度。
    Returns:
        无。
    Raises:
        AssertionError: 非 exact 合法长度发行。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    caught = pytest.raises(NativeHistoryError, store.reserve_read, operation, uuid4(), None, reference, value)
    expected = (
        NativeHistoryErrorCode.INVALID_RECORD
        if type(value) is not int or value < 0
        else NativeHistoryErrorCode.CAPACITY
    )
    assert (
        caught.value.code is expected
        and store.read_operation(operation.operation_id) == operation
        and not store._poisoned
    )


def test_read_budget_i64_arithmetic_no_huge_allocation() -> None:
    """纯算术 L=I64-1 可预留 I64，零长度仍付1，恰 cap 后无退款。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 边界数值丢失。
    """
    top = (1 << 63) - 1
    budget = NativeReadBudget(NativeReadLimits(top, top, 2, 1))
    token = budget.reserve(top - 1)
    assert (token.byte_length, token.reserved_bytes, token.ordinal) == (top - 1, top, 1)
    with pytest.raises(NativeHistoryError) as caught:
        budget.reserve(0)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    tiny = NativeReadBudget(NativeReadLimits(1, 1, 1, 1))
    zero = tiny.reserve(0)
    assert zero.reserved_bytes == tiny.reserved_bytes == tiny.attempts == 1
    tiny.start(zero)
    tiny.observe(zero, 0)
    with pytest.raises(NativeHistoryError):
        tiny.start(zero)
    with pytest.raises(NativeHistoryError):
        tiny.reserve(0)


@pytest.mark.parametrize("fault", ["new_token", "new_budget", "fresh_store", "wrong_read_id", "extra_budget_reserve"])
def test_read_budget_issuance_identity(tmp_path: Path, fault: str) -> None:
    """相同字段不能重建同 store 发行身份，预算二次 reserve 也不能隐匿。

    Args:
        tmp_path: 独立根。
        fault: 身份错配。
    Returns:
        无。
    Raises:
        AssertionError: 伪身份成功终结。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(operation, read_id, None, reference, 3)
    if fault == "new_token":
        token = NativeReadReservation(token.ordinal, token.reserved_bytes, token.byte_length)
    elif fault == "new_budget":
        budget = NativeReadBudget(budget.limits)
        budget.reserve(3)
    elif fault == "fresh_store":
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    elif fault == "wrong_read_id":
        read_id = uuid4()
    else:
        budget.reserve(0)
    with pytest.raises(NativeHistoryConflict):
        store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert store.read_operation(operation.operation_id) == reserved and not store._poisoned


@pytest.mark.parametrize("content", [b"ab", b"abcd", b"xyz", bytearray(b"abc")])
def test_read_budget_wrong_content(tmp_path: Path, content: bytes | bytearray) -> None:
    """非法 content 不写 COMPLETE，不以标量或 bytearray 代替原 bytes。

    Args:
        tmp_path: 独立根。
        content: 反例内容。
    Returns:
        无。
    Raises:
        AssertionError: 非 exact L/H/bytes 获准。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(operation, read_id, None, reference, 3)
    caught = pytest.raises(
        NativeHistoryError, store.complete_read_after_success, reserved, read_id, budget, token, content
    )
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert store.read_operation(operation.operation_id) == reserved and not store._poisoned


@pytest.mark.parametrize("state", list(NativeOperationState))
def test_read_budget_active_open_only(tmp_path: Path, state: NativeOperationState) -> None:
    """B2 只限制活动 batch mutation；历史 read_operation 保持 P1 可读。

    Args:
        tmp_path: 独立根。
        state: operation 状态。
    Returns:
        无。
    Raises:
        AssertionError: 非 OPEN 获准或历史只读被阻断。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    if state in {
        NativeOperationState.METADATA_COMMITTED,
        NativeOperationState.CLEANUP_PENDING,
        NativeOperationState.DONE,
    }:
        operation = replace(operation, state=state, targets_frozen=True, prepared_manifest=(), after_manifest=())
    else:
        operation = replace(operation, state=state)
    _write_journal(tmp_path, policy, operation)
    assert store.read_operation(operation.operation_id) == operation
    if state is NativeOperationState.OPEN:
        store.reserve_read(operation, uuid4(), None, reference, 3)
    else:
        with pytest.raises(NativeHistoryConflict):
            store.reserve_read(operation, uuid4(), None, reference, 3)
        assert store.read_operation(operation.operation_id) == operation
    assert not store._poisoned


@pytest.mark.parametrize("fault", ["registry", "empty_dir", "missing", "uri", "missing_record", "query_absent"])
def test_read_budget_fresh_real_oracle_failure(tmp_path: Path, fault: str) -> None:
    """预算直接消费实际全 before oracle，传播整树、投影和 S1 反例。

    Args:
        tmp_path: 独立根。
        fault: 真实 oracle 失败。
    Returns:
        无。
    Raises:
        AssertionError: 简化位置检查绕过真实 oracle。
    """
    store, policy, operation, reference, record, metadata = _before_fixture(tmp_path)
    ticker = metadata.parent.parent.parent
    if fault == "registry":
        (ticker / "registry.json").write_bytes(b"{}")
    elif fault == "empty_dir":
        (ticker / "materials" / "empty").mkdir(parents=True)
    elif fault == "missing":
        (ticker / "empty.bin").unlink()
    elif fault == "uri":
        metadata.write_bytes(metadata.read_bytes().replace(b"s3://", b"S3://"))
        operation = _before_rebind(tmp_path, policy, operation)
    elif fault == "missing_record":
        path = store._root / "records" / f"{record.file_version_id}.json"
        path.unlink()
    else:
        reference = NativeFileVersionReference(operation.repository_id, uuid4(), _BODY_HASH)
    with pytest.raises(NativeHistoryError) as caught:
        store.reserve_read(operation, uuid4(), None, reference, 3)
    expected = (
        NativeHistoryErrorCode.INVALID_RECORD
        if fault in {"empty_dir", "uri"}
        else NativeHistoryErrorCode.NOT_FOUND if fault == "missing_record" else NativeHistoryErrorCode.CONFLICT
    )
    assert caught.value.code is expected
    assert store.read_operation(operation.operation_id) == operation
    assert store._poisoned is (fault in {"empty_dir", "uri"})


def test_read_budget_complete_fresh_oracle_and_public_cas_reject(tmp_path: Path) -> None:
    """旧 ref 完成必须 fresh 全树，公开 CAS 仍禁止 attempt mutation。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 缓存旧 oracle 或公开写 attempt。
    """
    store, _, operation, reference, _, metadata = _before_fixture(tmp_path)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(operation, read_id, None, reference, 3)
    complete = replace(
        reserved,
        read_attempts=(
            replace(reserved.read_attempts[0], outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=3),
        ),
    )
    with pytest.raises(NativeHistoryConflict):
        store.replace_operation(reserved, complete)
    (metadata.parent.parent.parent / "registry.json").write_bytes(b"{}")
    with pytest.raises(NativeHistoryConflict):
        store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert store.read_operation(operation.operation_id) == reserved and not store._poisoned


@pytest.mark.parametrize("phase", ["reserve", "complete"])
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize(
    "window", ["open", "write", "file_fsync", "file_close", "replace", "final_read", "dir_fsync", "dir_close"]
)
def test_read_budget_write_fault_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[BaseException], window: str, phase: str
) -> None:
    """写前/写后实际故障必须失败并 poison，真实 close 后抛错也不重复关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 文件系统局部注入。
        failure: 普通或控制流类型。
        window: temp、replace、读回或目录窗口。
        phase: reserve 或旧 ref complete。
    Returns:
        无。
    Raises:
        AssertionError: 失败返回成功、重复 close 或错误对象丢失。
    """
    store, policy, initial, reference, _, _ = _before_fixture(tmp_path)
    read_id = uuid4()
    budget = NativeReadBudget(policy.read_limits)
    token = budget.reserve(3)
    if phase == "complete":
        initial, budget, token = store.reserve_read(initial, read_id, None, reference, 3)
        updated = replace(
            initial,
            read_attempts=(
                replace(initial.read_attempts[0], outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=3),
            ),
        )
    else:
        updated = replace(
            initial,
            read_attempts=(NativeReadAttempt(1, read_id, None, reference, 4, NativeReadOutcome.RESERVED, None),),
        )
    path = store._operation_path(initial.operation_id)
    directory_inode = path.parent.stat().st_ino
    original_kernel = store._replace_cas_bytes
    original_open, original_write, original_fsync, original_close, original_replace, original_read = (
        os.open,
        os.write,
        os.fsync,
        os.close,
        os.replace,
        os.read,
    )
    active = False
    replaced = False
    faults = 0
    failed_fd: int | None = None
    closes_after_fault = 0
    selected = failure("CAS injected window")

    def kernel(final: Path, old_raw: bytes, new_raw: bytes, info: os.stat_result, directory_fd: int) -> None:
        """所有前置门完成后启用真实写内核故障。

        Args:
            final: 固定 final。
            old_raw: 冻结旧字节。
            new_raw: 冻结新字节。
            info: 原身份。
            directory_fd: operations fd。
        Returns:
            无。
        Raises:
            BaseException: 原内核错误。
        """
        nonlocal active
        active = True
        original_kernel(final, old_raw, new_raw, info, directory_fd)

    def trigger() -> None:
        """记录首个故障并传播原对象。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 原对象。
        """
        nonlocal faults
        faults += 1
        raise selected

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """仅在本调用 temp 创建注入 open 故障。

        Args:
            name: 文件名。
            flags: 打开标志。
            mode: 模式。
            dir_fd: 目录锚。
        Returns:
            实际 fd。
        Raises:
            BaseException: 本窗口故障。
        """
        if active and window == "open" and flags & os.O_CREAT:
            trigger()
        return original_open(name, flags, mode, dir_fd=dir_fd)

    def write_fd(descriptor: int, raw: bytes) -> int:
        """注入 temp 短写阶段故障。

        Args:
            descriptor: temp fd。
            raw: 待写字节。
        Returns:
            实际写入量。
        Raises:
            BaseException: 写入故障。
        """
        if active and window == "write":
            trigger()
        return original_write(descriptor, raw)

    def sync_fd(descriptor: int) -> None:
        """区分文件与目录 fsync 故障。

        Args:
            descriptor: 实际 fd。
        Returns:
            无。
        Raises:
            BaseException: fsync 故障。
        """
        regular = stat.S_ISREG(os.fstat(descriptor).st_mode)
        if active and ((window == "file_fsync" and regular) or (window == "dir_fsync" and not regular)):
            trigger()
        original_fsync(descriptor)

    def close_fd(descriptor: int) -> None:
        """真实关闭后报告故障，证明所有权已转移且剩余目录仍清理。

        Args:
            descriptor: 出生 fd。
        Returns:
            无。
        Raises:
            BaseException: 关闭故障。
        """
        nonlocal failed_fd, closes_after_fault
        if descriptor == failed_fd:
            trigger()
        info = os.fstat(descriptor)
        original_close(descriptor)
        if faults:
            closes_after_fault += 1
        matches = (
            active
            and not faults
            and (
                (window == "file_close" and stat.S_ISREG(info.st_mode))
                or (window == "dir_close" and replaced and info.st_ino == directory_inode)
            )
        )
        if matches:
            failed_fd = descriptor
            trigger()

    def replace_fd(src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None) -> None:
        """记录真实 replace 是否已执行。

        Args:
            src: temp 名称。
            dst: final 名称。
            src_dir_fd: 源目录。
            dst_dir_fd: 目标目录。
        Returns:
            无。
        Raises:
            BaseException: replace 故障。
        """
        nonlocal replaced
        if active and window == "replace":
            trigger()
        original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        replaced = True

    def read_fd(descriptor: int, size: int) -> bytes:
        """仅在 replace 后 final 实际读取注入故障。

        Args:
            descriptor: fd。
            size: 有界请求量。
        Returns:
            真实字节。
        Raises:
            BaseException: final 读回故障。
        """
        if active and replaced and window == "final_read" and stat.S_ISREG(os.fstat(descriptor).st_mode):
            trigger()
        return original_read(descriptor, size)

    monkeypatch.setattr(store, "_replace_cas_bytes", kernel)
    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "write", write_fd)
    monkeypatch.setattr(native_history_journal.os, "fsync", sync_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    monkeypatch.setattr(native_history_journal.os, "replace", replace_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    with pytest.raises(BaseException) as caught:
        if phase == "complete":
            store.complete_read_after_success(initial, read_id, budget, token, b"abc")
        else:
            store.reserve_read(initial, read_id, None, reference, 3)
    assert faults == 1 and store._poisoned and not store._read_issuance
    if failure is OSError:
        assert (
            isinstance(caught.value, NativeHistoryError) and caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        )
        assert caught.value.__cause__ is selected
    else:
        assert caught.value is selected
    assert path.read_bytes() == encode_native_operation(updated if replaced else initial, policy)
    assert closes_after_fault >= 1
    with pytest.raises(NativeHistoryError) as blocked:
        if phase == "complete":
            store.complete_read_after_success(initial, read_id, budget, token, b"abc")
        else:
            store.reserve_read(initial, read_id, None, reference, 3)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("control_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
@pytest.mark.parametrize("primary_control", [False, True, None])
def test_read_budget_cleanup_priority_and_all_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_type: type[BaseException], primary_control: bool | None
) -> None:
    """写入主错后 file 和 dir 连续清理故障遵循 BP2，且每个 fd 关闭一次。

    Args:
        tmp_path: 独立根。
        monkeypatch: 主错与多清理故障。
        control_type: 被保留控制流。
        primary_control: 主普通错、主控制流或无主错。
    Returns:
        无。
    Raises:
        AssertionError: BP2 identity 或剩余资源清理失败。
    """
    store, _, initial, reference, _, _ = _before_fixture(tmp_path)
    original_write, original_close = os.write, os.close
    selected = control_type("chosen CAS control")
    later = GeneratorExit("later") if control_type is not GeneratorExit else SystemExit("later")
    active = False
    files = 0
    dirs = 0

    def write_fd(descriptor: int, raw: bytes) -> int:
        """真实 temp 已出生后产生主错。

        Args:
            descriptor: temp fd。
            raw: 冻结字节。
        Returns:
            无。
        Raises:
            BaseException: 原主控制流或普通错误。
        """
        nonlocal active
        active = True
        if primary_control is None:
            return original_write(descriptor, raw)
        if primary_control:
            raise selected
        raise OSError("CAS ordinary primary")

    def close_fd(descriptor: int) -> None:
        """所有出生 fd 真实关闭后再产生各清理错误。

        Args:
            descriptor: fd。
        Returns:
            无。
        Raises:
            BaseException: 独立清理错误。
        """
        nonlocal files, dirs
        info = os.fstat(descriptor)
        original_close(descriptor)
        if active and stat.S_ISREG(info.st_mode):
            files += 1
            if primary_control or primary_control is None:
                raise OSError("CAS ordinary file cleanup")
            raise selected
        if active and stat.S_ISDIR(info.st_mode):
            dirs += 1
            raise selected if primary_control is None else later

    monkeypatch.setattr(native_history_journal.os, "write", write_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(control_type) as caught:
        store.reserve_read(initial, uuid4(), None, reference, 3)
    assert caught.value is selected
    assert files == dirs == 1 and store._poisoned and not store._read_issuance
    monkeypatch.setattr(native_history_journal.os, "write", original_write)


@pytest.mark.parametrize("phase", ["reserve", "complete"])
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_read_budget_response_identity_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str, failure: type[BaseException]
) -> None:
    """真实耐久后登记/终结响应丢失不能发许可，保留已写现场并 poison。

    Args:
        tmp_path: 独立根。
        monkeypatch: 包装实际私有 identity 登记/移除后抛错。
        phase: reserve 或 complete。
        failure: 普通或控制异常。
    Returns:
        无。
    Raises:
        AssertionError: 丢响应被当成功或身份可重发。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    read_id = uuid4()
    budget = NativeReadBudget(policy.read_limits)
    token = budget.reserve(3)
    if phase == "complete":
        operation, budget, token = store.reserve_read(operation, read_id, None, reference, 3)
    selected = failure("read identity response loss")
    original_register, original_retire = store._register_read_issuance, store._retire_read_issuance

    def register(op: str, rid: UUID, issuance: native_history_journal._ReadIssuance) -> None:
        """真实登记后模拟响应丢失。

        Args:
            op: 原 operation。
            rid: 原 read_id。
            issuance: 原真实对象身份。
        Returns:
            无。
        Raises:
            BaseException: 所选响应丢失。
        """
        original_register(op, rid, issuance)
        raise selected

    def retire(op: str, rid: UUID) -> None:
        """真实终结后模拟响应丢失。

        Args:
            op: 原 operation。
            rid: 原 read_id。
        Returns:
            无。
        Raises:
            BaseException: 所选响应丢失。
        """
        original_retire(op, rid)
        raise selected

    monkeypatch.setattr(store, "_register_read_issuance", register)
    monkeypatch.setattr(store, "_retire_read_issuance", retire)
    with pytest.raises(BaseException) as caught:
        if phase == "reserve":
            store.reserve_read(operation, read_id, None, reference, 3)
        else:
            store.complete_read_after_success(operation, read_id, budget, token, b"abc")
    if failure is OSError:
        assert (
            isinstance(caught.value, NativeHistoryError)
            and caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
            and caught.value.__cause__ is selected
        )
    else:
        assert caught.value is selected
    actual = store.read_operation(operation.operation_id)
    assert actual.read_attempts[-1].read_id == read_id
    assert actual.read_attempts[-1].outcome is (
        NativeReadOutcome.RESERVED if phase == "reserve" else NativeReadOutcome.COMPLETE
    )
    assert store._poisoned and not store._read_issuance
    with pytest.raises(NativeHistoryError) as blocked:
        store.reserve_read(actual, uuid4(), None, reference, 3)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "noncanonical",
        "stale",
        "alias",
        "duplicate_id",
        "gap",
        "actual_bool",
        "complete_actual",
        "both_selectors",
        "dangling_target",
    ],
)
def test_read_budget_full_canonical_admission(tmp_path: Path, fault: str) -> None:
    """预算必须完整校验真实 wire，不能按目标 read_id 局部跳过损坏项。

    Args:
        tmp_path: 独立根。
        fault: 实际磁盘 wire 反例。
    Returns:
        无。
    Raises:
        AssertionError: 损坏/过时字节被覆盖。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    path = store._operation_path(operation.operation_id)
    if fault == "missing":
        path.unlink()
    elif fault == "noncanonical":
        path.write_bytes(path.read_bytes() + b"\n")
    elif fault == "stale":
        _write_journal(tmp_path, policy, replace(operation, state=NativeOperationState.HALTED))
    elif fault == "alias":
        os.link(path, path.parent / f".{path.name}.abcdefgh.tmp")
    else:
        first = native_history_journal._attempt_json(
            NativeReadAttempt(1, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3)
        )
        second = native_history_journal._attempt_json(
            NativeReadAttempt(2, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3)
        )
        if fault == "duplicate_id":
            second["read_id"] = first["read_id"]
        elif fault == "gap":
            second["ordinal"] = 3
        elif fault == "actual_bool":
            second["actual_received_bytes"] = True
        elif fault == "complete_actual":
            second["actual_received_bytes"] = 2
        elif fault == "both_selectors":
            second["target_id"] = str(uuid4())
        else:
            second["target_id"], second["file_reference"] = str(uuid4()), None
        raw = native_history_journal._operation_json(operation)
        raw["read_attempts"] = [first, second]
        path.write_bytes(native_history_journal._dump(raw))
    before = path.read_bytes() if path.exists() else None
    with pytest.raises(NativeHistoryError) as caught:
        store.reserve_read(operation, uuid4(), None, reference, 3)
    expected = (
        NativeHistoryErrorCode.NOT_FOUND
        if fault == "missing"
        else NativeHistoryErrorCode.CONFLICT if fault in {"stale", "alias"} else NativeHistoryErrorCode.INVALID_RECORD
    )
    assert caught.value.code is expected
    assert (path.read_bytes() if path.exists() else None) == before
    assert store._poisoned is (fault not in {"missing", "stale", "alias"})


@pytest.mark.parametrize("length", [0, (1 << 63) - 2])
def test_read_budget_publication_length_math(tmp_path: Path, length: int) -> None:
    """真实本地 COPIED wire 的 L=0/最大合法 L 预留，不分配对应内容也不调用 SDK。

    Args:
        tmp_path: 独立根。
        length: 纯算术边界 L。
    Returns:
        无。
    Raises:
        AssertionError: L+1 或 wire I64 边界错误。
    """
    top = (1 << 63) - 1
    policy = replace(_policy(), read_limits=NativeReadLimits(top, top, 32, 1))
    records = NativeHistoryRecordStore(tmp_path, policy, create_directories=True)
    records.publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    operation = _initial(policy, before=False)
    store.create_operation_once(operation)
    target = replace(_target(policy, operation.operation_id, state=NativeTargetState.COPIED), byte_length=length)
    operation = replace(operation, targets_frozen=True, prepared_manifest=(), targets=(target,))
    _write_journal(tmp_path, policy, operation)
    reserved, budget, token = store.reserve_read(operation, uuid4(), target.target_id, None, length)
    assert token.byte_length == length and token.reserved_bytes == length + 1
    assert budget.reserved_bytes == length + 1 and reserved.read_attempts[-1].reserved_bytes == length + 1


def test_read_budget_exact_total_cap_no_refund(tmp_path: Path) -> None:
    """完成只记录 L 不退 EOF 预留，累计恰 cap 后下一读拒绝。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: COMPLETE 退款或跨当前 min cap。
    """
    _, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    prior = NativeReadAttempt(1, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3)
    operation = replace(operation, read_attempts=(prior,))
    _write_journal(tmp_path, policy, operation)
    p2 = replace(
        policy, policy_id=uuid4(), read_limits=replace(policy.read_limits, max_native_read_reservation_bytes=8)
    )
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    rid = uuid4()
    reserved, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    complete = store.complete_read_after_success(reserved, rid, budget, token, b"abc")
    assert budget.reserved_bytes == 8 and complete.read_attempts[0] == prior
    with pytest.raises(NativeHistoryError) as caught:
        store.reserve_read(complete, uuid4(), None, reference, 3)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not store._poisoned


def test_read_budget_record_own_policy_rotation(tmp_path: Path) -> None:
    """record 的真实原 policy 可不同于 operation P1；不杜撰 record.ticker。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 同 backend 不同历史 policy 被误拒。
    """
    store, p1, operation, _, record, metadata = _before_fixture(tmp_path)
    historical = replace(p1, policy_id=uuid4(), retention_seconds=p1.retention_seconds + 1)
    records = NativeHistoryRecordStore(tmp_path, historical, create_directories=True)
    records.publish_policy_once(historical)
    reference = records.publish_record_once(
        replace(
            record,
            policy_id=historical.policy_id,
            policy_sha256=native_policy_sha256(historical),
            file_version_id=uuid4(),
        )
    )
    payload = json.loads(metadata.read_text())
    payload["files"][0]["native_history"] = native_history_journal._reference_json(reference)
    metadata.write_text(json.dumps(payload))
    operation = _before_rebind(tmp_path, p1, operation)
    rid = uuid4()
    reserved, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    complete = store.complete_read_after_success(reserved, rid, budget, token, b"abc")
    assert complete.policy_id == p1.policy_id and complete.read_attempts[0].file_reference == reference


@pytest.mark.parametrize("fault", ["readonly", "poison", "missing_target", "length_mismatch", "duplicate_id"])
def test_read_budget_clean_precheck(tmp_path: Path, fault: str) -> None:
    """状态/参数/identity 拒绝没有新 attempt，不扩大预算写 seam。

    Args:
        tmp_path: 独立根。
        fault: 纯拒绝场景。
    Returns:
        无。
    Raises:
        AssertionError: 无效准入写盘。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    rid = uuid4()
    target: UUID | None = None
    ref: NativeFileVersionReference | None = reference
    length = 3
    if fault == "readonly":
        store = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    elif fault == "poison":
        store._poisoned = True
    elif fault == "missing_target":
        target, ref = uuid4(), None
    elif fault == "length_mismatch":
        length = 2
    else:
        operation = replace(
            operation, read_attempts=(NativeReadAttempt(1, rid, None, reference, 4, NativeReadOutcome.COMPLETE, 3),)
        )
        _write_journal(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError) as caught:
        store.reserve_read(operation, rid, target, ref, length)
    expected = (
        NativeHistoryErrorCode.MIGRATION_REQUIRED
        if fault in {"readonly", "poison"}
        else NativeHistoryErrorCode.INVALID_RECORD if fault == "length_mismatch" else NativeHistoryErrorCode.CONFLICT
    )
    assert caught.value.code is expected and store.read_operation(operation.operation_id) == operation
    assert store._poisoned is (fault == "poison")


def test_read_budget_concurrent_stale_expected(tmp_path: Path) -> None:
    """同 store 两个相同 expected 只能一个追加，不声称跨进程线性化。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: stale expected 覆盖。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)

    def reserve() -> bool:
        """尝试一次完整活动 batch 预留。

        Args:
            无。
        Returns:
            成功追加为 True，stale 为 False。
        Raises:
            NativeHistoryError: 其它失败。
        """
        try:
            store.reserve_read(operation, uuid4(), None, reference, 3)
            return True
        except NativeHistoryConflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        result = list(executor.map(lambda _: reserve(), range(2)))
    assert sorted(result) == [False, True] and len(store.read_operation(operation.operation_id).read_attempts) == 1


@pytest.mark.parametrize("state", [NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED])
def test_read_budget_unknown_dispatch_blocks_old_ref(tmp_path: Path, state: NativeTargetState) -> None:
    """任何未知 PUT/COPY marker 阻断新 reservation，旧 ref 也不旁路。

    Args:
        tmp_path: 独立根。
        state: 未知 dispatch。
    Returns:
        无。
    Raises:
        AssertionError: marker 被跳过。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    frozen = state is NativeTargetState.COPY_DISPATCHED
    target = _target(policy, operation.operation_id, state=state)
    operation = replace(operation, targets=(target,), targets_frozen=frozen, prepared_manifest=() if frozen else None)
    _write_journal(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryConflict):
        store.reserve_read(operation, uuid4(), None, reference, 3)
    assert store.read_operation(operation.operation_id) == operation and not store._poisoned


@pytest.mark.parametrize("phase", ["reserve", "complete"])
def test_read_budget_single_unbroken_store_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str) -> None:
    """重放、oracle、CAS、登记/终结边界均在同一次外层 RLock 内。

    Args:
        tmp_path: 独立根。
        monkeypatch: 包装实际 helper，在另一线程尝试非阻塞 acquire。
        phase: reserve 或 complete。
    Returns:
        无。
    Raises:
        AssertionError: 某步骤释放了 store 锁。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    rid = uuid4()
    if phase == "complete":
        operation, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    else:
        budget = NativeReadBudget(store._current_policy.read_limits)
        token = budget.reserve(3)
    original_replay, original_oracle, original_kernel = (
        store._read_budget_replays,
        store._read_before_reference,
        store._replace_cas_bytes,
    )
    original_register, original_retire = store._register_read_issuance, store._retire_read_issuance
    calls: list[str] = []
    with ThreadPoolExecutor(max_workers=1) as executor:

        def can_acquire() -> bool:
            """另一线程探测当前 owner 锁。

            Args:
                无。
            Returns:
                当前线程能取得锁为 True。
            Raises:
                RuntimeError: 锁异常。
            """
            acquired = store._lock.acquire(blocking=False)
            if acquired:
                store._lock.release()
            return acquired

        def check(name: str) -> None:
            """断言其它线程在关键步骤不能取得锁。

            Args:
                name: 实际步骤。
            Returns:
                无。
            Raises:
                AssertionError: 外层锁不连续。
            """
            assert executor.submit(can_acquire).result() is False
            calls.append(name)

        def replay(op: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> NativeReadBudget:
            """探测并执行真实双重重放。

            Args:
                op: 冻结快照。
                policy: 原 P1。
            Returns:
                原真实 min budget。
            Raises:
                NativeHistoryError: 真实重放失败。
            """
            check("replays")
            return original_replay(op, policy)

        def oracle(op: NativeHistoryOperationV1, ref: NativeFileVersionReference) -> NativeFileVersionRecordV1:
            """探测并调用真实 oracle，不替代其证明。

            Args:
                op: 冻结快照。
                ref: 原引用。
            Returns:
                真实 record。
            Raises:
                NativeHistoryError: 真实 oracle 拒绝。
            """
            check("oracle")
            return original_oracle(op, ref)

        def kernel(path: Path, old: bytes, new: bytes, info: os.stat_result, fd: int) -> None:
            """探测并执行实际 byte CAS。

            Args:
                path: 原路径。
                old: 原 bytes。
                new: 新 bytes。
                info: 原 stat。
                fd: 外层目录 fd。
            Returns:
                无。
            Raises:
                BaseException: 实际 CAS 错误。
            """
            check("CAS")
            original_kernel(path, old, new, info, fd)

        def register(op: str, read_id: UUID, issuance: native_history_journal._ReadIssuance) -> None:
            """探测并登记实际原对象。

            Args:
                op: 批次。
                read_id: 读取身份。
                issuance: 原对象绑定。
            Returns:
                无。
            Raises:
                NativeHistoryError: 实际登记失败。
            """
            check("register")
            original_register(op, read_id, issuance)

        def retire(op: str, read_id: UUID) -> None:
            """探测并终结实际原对象。

            Args:
                op: 批次。
                read_id: 读取身份。
            Returns:
                无。
            Raises:
                KeyError: 实际终结失败。
            """
            check("retire")
            original_retire(op, read_id)

        monkeypatch.setattr(store, "_read_budget_replays", replay)
        monkeypatch.setattr(store, "_read_before_reference", oracle)
        monkeypatch.setattr(store, "_replace_cas_bytes", kernel)
        monkeypatch.setattr(store, "_register_read_issuance", register)
        monkeypatch.setattr(store, "_retire_read_issuance", retire)
        if phase == "complete":
            store.complete_read_after_success(operation, rid, budget, token, b"abc")
        else:
            store.reserve_read(operation, rid, None, reference, 3)
    assert calls == ["replays", "oracle", "CAS", "retire" if phase == "complete" else "register"]


@pytest.mark.parametrize("amount", [0, 1])
def test_read_budget_actual_short_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, amount: int) -> None:
    """实际短写循环完成；零进度保留旧盘且不发 token。

    Args:
        tmp_path: 独立根。
        monkeypatch: 实际 write 限块。
        amount: 每次写入上限。
    Returns:
        无。
    Raises:
        AssertionError: 无耐久成功或短写未完成。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    original = os.write

    def write(fd: int, raw: bytes) -> int:
        """执行真实短写或零进展。

        Args:
            fd: 实际 temp。
            raw: 原待写 bytes。
        Returns:
            实际写量。
        Raises:
            OSError: 实际 write 错误。
        """
        return original(fd, raw[:amount]) if amount else 0

    monkeypatch.setattr(native_history_journal.os, "write", write)
    if amount:
        after, _, _ = store.reserve_read(operation, uuid4(), None, reference, 3)
        assert store.read_operation(operation.operation_id) == after
    else:
        with pytest.raises(NativeHistoryError) as caught:
            store.reserve_read(operation, uuid4(), None, reference, 3)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert (
            store.read_operation(operation.operation_id) == operation and store._poisoned and not store._read_issuance
        )


@pytest.mark.parametrize("phase", ["reserve", "complete"])
@pytest.mark.parametrize("mutation", ["last_expected", "temp_bytes", "final_bytes"])
def test_read_budget_actual_cas_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str, mutation: str
) -> None:
    """末次完整原 bytes 和 temp/final 实际读回都必须执行，等长同 inode 变更也拒绝。

    Args:
        tmp_path: 独立根。
        monkeypatch: kernel 前/实际 fsync/replace 后注入真实字节变化。
        phase: reserve 或 complete。
        mutation: 最后原值、temp 或 final。
    Returns:
        无。
    Raises:
        AssertionError: 忽略真实内容或清掉现场。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    rid = uuid4()
    budget = NativeReadBudget(policy.read_limits)
    token = budget.reserve(3)
    if phase == "complete":
        operation, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    path = store._operation_path(operation.operation_id)
    original_kernel, original_sync, original_replace = store._replace_cas_bytes, os.fsync, os.replace
    active = False
    changed = False

    def kernel(final: Path, old: bytes, new: bytes, info: os.stat_result, fd: int) -> None:
        """激活真实 kernel 窗口。

        Args:
            final: 原 final。
            old: 原值 bytes。
            new: 新值 bytes。
            info: 原身份。
            fd: operations fd。
        Returns:
            无。
        Raises:
            BaseException: 实际 kernel 拒绝。
        """
        nonlocal active
        active = True
        original_kernel(final, old, new, info, fd)

    def sync(fd: int) -> None:
        """实际 temp fsync 后等长更改 temp 或原 final。

        Args:
            fd: 实际 fd。
        Returns:
            无。
        Raises:
            OSError: 实际同步失败。
        """
        nonlocal changed
        original_sync(fd)
        if active and not changed and stat.S_ISREG(os.fstat(fd).st_mode) and mutation != "final_bytes":
            candidate = path if mutation == "last_expected" else next(path.parent.glob(f".{path.name}.*.tmp"))
            raw = candidate.read_bytes()
            assert b'"state":"OPEN"' in raw
            candidate.write_bytes(raw.replace(b'"state":"OPEN"', b'"state":"DONE"'))
            changed = True

    def replace_file(src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None) -> None:
        """真实 replace 后等长更改 final 内容。

        Args:
            src: 原 temp 名字。
            dst: 原 final 名字。
            src_dir_fd: 源 fd。
            dst_dir_fd: 目标 fd。
        Returns:
            无。
        Raises:
            OSError: 真实 replace 失败。
        """
        nonlocal changed
        original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        if active and mutation == "final_bytes":
            raw = path.read_bytes()
            path.write_bytes(raw.replace(b'"state":"OPEN"', b'"state":"DONE"'))
            changed = True

    monkeypatch.setattr(store, "_replace_cas_bytes", kernel)
    monkeypatch.setattr(native_history_journal.os, "fsync", sync)
    monkeypatch.setattr(native_history_journal.os, "replace", replace_file)
    with pytest.raises(NativeHistoryError):
        if phase == "complete":
            store.complete_read_after_success(operation, rid, budget, token, b"abc")
        else:
            store.reserve_read(operation, rid, None, reference, 3)
    assert changed and store._poisoned and not store._read_issuance and path.exists()
    if mutation != "final_bytes":
        assert list(path.parent.glob(f".{path.name}.*.tmp"))


@pytest.mark.parametrize("control", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit])
def test_read_budget_no_primary_three_cleanup_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: type[BaseException]
) -> None:
    """真实链重核先普通 close 错，再两个控制 close 错，首控制 identity 胜出。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅真实链句柄关闭后注入错误。
        control: 首控制流类型。
    Returns:
        无。
    Raises:
        AssertionError: 首控制丢失或某 fd 未关闭。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    original_kernel, original_chain, original_close = store._replace_cas_bytes, store._assert_chain_matches_fd, os.close
    active = False
    cleanup = False
    closes = 0
    selected = control("first cleanup control")
    later = GeneratorExit("later cleanup") if control is not GeneratorExit else SystemExit("later cleanup")

    def kernel(path: Path, old: bytes, new: bytes, info: os.stat_result, fd: int) -> None:
        """只在真实 CAS kernel 内激活链清理窗口。

        Args:
            path: final。
            old: 原 bytes。
            new: 新 bytes。
            info: 原身份。
            fd: 外层 operations fd。
        Returns:
            无。
        Raises:
            BaseException: 原 kernel 错误。
        """
        nonlocal active
        active = True
        original_kernel(path, old, new, info, fd)

    def chain(path: Path, fd: int) -> None:
        """实际链重新打开时出生额外父/子句柄。

        Args:
            path: 实际固定目录。
            fd: 外层目录 fd。
        Returns:
            无。
        Raises:
            BaseException: 原链/清理错误。
        """
        nonlocal cleanup
        if active:
            cleanup = True
        original_chain(path, fd)

    def close(fd: int) -> None:
        """真实关闭后注入三个连续 cleanup 错误。

        Args:
            fd: 实际已生句柄。
        Returns:
            无。
        Raises:
            BaseException: 普通、首控制或后控制。
        """
        nonlocal closes
        original_close(fd)
        if cleanup:
            closes += 1
            if closes == 1:
                raise OSError("first ordinary cleanup")
            if closes == 2:
                raise selected
            raise later

    monkeypatch.setattr(store, "_replace_cas_bytes", kernel)
    monkeypatch.setattr(store, "_assert_chain_matches_fd", chain)
    monkeypatch.setattr(native_history_journal.os, "close", close)
    with pytest.raises(control) as caught:
        store.reserve_read(operation, uuid4(), None, reference, 3)
    assert caught.value is selected and closes == 3 and store._poisoned and not store._read_issuance


def test_read_budget_mixed_minima(tmp_path: Path) -> None:
    """P2 同时放宽/收紧不同字段，返回预算必须逐字段独立 min。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 误用单个 policy 全四字段。
    """
    _, p1, operation, reference, _, _ = _before_fixture(tmp_path)
    p2 = replace(p1, policy_id=uuid4(), read_limits=NativeReadLimits(20000, 8, 64, 1))
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    _, budget, _ = store.reserve_read(operation, uuid4(), None, reference, 3)
    assert budget.limits == NativeReadLimits(10000, 8, 32, 1)


@pytest.mark.parametrize("fault", ["neither", "both", "nil_read", "nil_target", "uuid_reference"])
def test_read_budget_selector_format(tmp_path: Path, fault: str) -> None:
    """selector 恰一且各 UUID 非 nil，裸 UUID 不是 file reference。

    Args:
        tmp_path: 独立根。
        fault: selector 格式反例。
    Returns:
        无。
    Raises:
        AssertionError: 非法 selector 写入。
    """
    store, _, operation, reference, _, _ = _before_fixture(tmp_path)
    rid = UUID(int=0) if fault == "nil_read" else uuid4()
    target = UUID(int=0) if fault == "nil_target" else uuid4() if fault == "both" else None
    ref: NativeFileVersionReference | UUID | None = (
        None if fault in {"neither", "nil_target"} else uuid4() if fault == "uuid_reference" else reference
    )
    caught = pytest.raises(NativeHistoryError, store.reserve_read, operation, rid, target, ref, 3)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert store.read_operation(operation.operation_id) == operation and not store._poisoned


@pytest.mark.parametrize("state", list(NativeOperationState))
def test_read_budget_complete_open_only(tmp_path: Path, state: NativeOperationState) -> None:
    """持有原 token 也不能终结非 OPEN journal，历史诊断仍可读。

    Args:
        tmp_path: 独立根。
        state: 当前合法状态。
    Returns:
        无。
    Raises:
        AssertionError: 原 token 绕过活动状态门。
    """
    store, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    rid = uuid4()
    operation, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    if state in {
        NativeOperationState.METADATA_COMMITTED,
        NativeOperationState.CLEANUP_PENDING,
        NativeOperationState.DONE,
    }:
        operation = replace(operation, state=state, targets_frozen=True, prepared_manifest=(), after_manifest=())
    else:
        operation = replace(operation, state=state)
    _write_journal(tmp_path, policy, operation)
    if state is NativeOperationState.OPEN:
        assert (
            store.complete_read_after_success(operation, rid, budget, token, b"abc").read_attempts[0].outcome
            is NativeReadOutcome.COMPLETE
        )
    else:
        with pytest.raises(NativeHistoryConflict):
            store.complete_read_after_success(operation, rid, budget, token, b"abc")
        assert store.read_operation(operation.operation_id) == operation
    assert not store._poisoned


def test_read_budget_exact_attempt_cap(tmp_path: Path) -> None:
    """旧 attempt 加新 attempt 恰当前次数 cap 通过，完成后下一次仍拒绝。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 次数退款或 off-by-one。
    """
    _, policy, operation, reference, _, _ = _before_fixture(tmp_path)
    operation = replace(
        operation, read_attempts=(NativeReadAttempt(1, uuid4(), None, reference, 4, NativeReadOutcome.COMPLETE, 3),)
    )
    _write_journal(tmp_path, policy, operation)
    p2 = replace(
        policy,
        policy_id=uuid4(),
        max_operation_targets=2,
        read_limits=replace(policy.read_limits, max_backend_attempts=2),
    )
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    rid = uuid4()
    reserved, budget, token = store.reserve_read(operation, rid, None, reference, 3)
    assert token.ordinal == budget.attempts == 2
    complete = store.complete_read_after_success(reserved, rid, budget, token, b"abc")
    with pytest.raises(NativeHistoryError) as caught:
        store.reserve_read(complete, uuid4(), None, reference, 3)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not store._poisoned


def _remaining_metadata_fixture(
    tmp_path: Path,
) -> tuple[
    NativeHistoryJournalStore, NativeHistoryPolicy, NativeHistoryOperationV1, bytes, NativeMetadataManifestEntry
]:
    """建立 metadata-only 本地 prepared fixture，不代表 FS/SDK 已成功。

    Args:
        tmp_path: 独立根。
    Returns:
        store、P1、合法已冻 wire、原 bytes、entry。
    Raises:
        NativeHistoryError: 合成 wire 不合法。
    """
    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    raw = b"[]"
    entry = NativeMetadataManifestEntry("registry.json", len(raw), hashlib.sha256(raw).hexdigest())
    staging = tmp_path / ".dayu" / "repo_batches" / initial.operation_id / initial.ticker
    _write_portfolio_files(staging, {entry.relative_path: raw})
    frozen = replace(initial, targets_frozen=True, prepared_manifest=(entry,))
    _write_journal(tmp_path, policy, frozen)
    return store, policy, frozen, raw, entry


def test_remaining_record_advance_real_s1(tmp_path: Path) -> None:
    """合法 synthetic READ_VERIFIED 只检验真实 S1 publish+advance，不证明 GET。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: S1/readback/CAS 未完成。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    attempt = NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3)
    operation = replace(operation, targets=(target,), read_attempts=(attempt,))
    _write_journal(tmp_path, policy, operation)
    after = store.publish_record_and_advance(operation, target.target_id)
    assert after.targets[0] == replace(target, target_state=NativeTargetState.RECORD_DURABLE)
    assert target.record_candidate is not None
    ref = NativeFileVersionReference(
        policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
    )
    assert store._records.read_record(ref) == target.record_candidate


def test_remaining_metadata_file_and_tree(tmp_path: Path) -> None:
    """固定 private candidate source 被消费关闭，实际整树 exact 验证。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 候选未真实写入或源未关闭。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source = io.BytesIO(raw)
    store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert source.closed
    store.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    assert (store._operations / operation.operation_id / "metadata" / entry.relative_path).read_bytes() == raw


def test_remaining_after_metadata_only_freeze(tmp_path: Path) -> None:
    """metadata-only 三树来源证明后首次 after+完整 assignments 一次冻结。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 实际来源 gate 缺失。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    after = replace(operation, after_manifest=(entry,))
    store.replace_operation(operation, after)
    assert store.read_operation(operation.operation_id) == after


def test_remaining_g2_exact_value_span() -> None:
    """结构 slot 外 CRLF、业务数字及空白逐字节保持。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 不是精确 ref token patch。
    """
    reference = NativeFileVersionReference(uuid4(), uuid4(), _BODY_HASH)
    assignment = NativeMetadataAssignment(uuid4(), "filings/doc_1/meta.json", "report.pdf", reference)
    raw = b'{\r\n "business": -0.0e+1, "files": [{"name":"report.pdf", "uri":"s3:x", "native_history" : null }]\r\n} '
    replacement = native_history_journal._dump(native_history_journal._reference_json(reference))
    expected = raw.replace(b"null", replacement)
    assert (
        native_history_journal._patch_metadata_reference_values(
            raw, NativeFileLocationKind.SOURCE, (assignment,), byte_cap=10000
        )
        == expected
    )


def test_remaining_terminal_absence_cas(tmp_path: Path) -> None:
    """synthetic MC 只验证三根 absence 的本地 DONE CAS，不证明实际 FS commit。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 合法局部终态边缺失。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    operation = replace(
        operation, state=NativeOperationState.METADATA_COMMITTED, prepared_manifest=(), after_manifest=()
    )
    _write_journal(tmp_path, policy, operation)
    staging_root = tmp_path / ".dayu" / "repo_batches" / operation.operation_id
    (staging_root / operation.ticker / "registry.json").unlink()
    (staging_root / operation.ticker).rmdir()
    staging_root.rmdir()
    after = replace(operation, state=NativeOperationState.DONE)
    store.replace_operation(operation, after)
    assert store.read_operation(operation.operation_id) == after


def _remaining_target_fixture(
    tmp_path: Path, layout: str = "filings"
) -> tuple[NativeHistoryJournalStore, NativeHistoryPolicy, NativeHistoryOperationV1, bytes, NativeMetadataAssignment]:
    """本地实际 body/prepared/S1 流程；合成 STAGED/COMPLETE 不证明远端调用。

    Args:
        tmp_path: 独立根。
        layout: 四类真实布局。
    Returns:
        已真实 S1 耐久 operation、prepared raw 和唯一 assignment。
    Raises:
        NativeHistoryError: 任何真实本地门失败。
    """
    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    kind = (
        NativeFileLocationKind.PROCESSED
        if layout == "processed"
        else (NativeFileLocationKind.REJECTED if layout == "filings/.rejections" else NativeFileLocationKind.SOURCE)
    )
    target = _target(policy, initial.operation_id, state=NativeTargetState.STAGED)
    target = replace(target, location_kind=kind, final_key=f"ABC/{layout}/doc_1/report.pdf")
    relative, filename = native_history_journal._target_metadata_position(target)
    payload: dict[str, JsonValue]
    if kind is NativeFileLocationKind.PROCESSED:
        payload = {"files": [filename], "file_history": {filename: None}, "opaque": {"x": [1, True]}}
    else:
        payload = {
            "files": [
                {
                    "name": filename,
                    "uri": f"s3://{policy.bucket}/{target.final_key}",
                    "size": 3,
                    "sha256": _BODY_HASH,
                    "content_type": "application/pdf",
                    "native_history": None,
                }
            ]
        }
    raw = _json_bytes(payload)
    staged = tmp_path / ".dayu" / "repo_batches" / initial.operation_id / initial.ticker
    manifest = _write_portfolio_files(
        staged, {relative: raw, "registry.json": b"[ -0.1e+2 ]", "opaque.bin": b"opaque\0"}
    )
    store.freeze_candidate(initial.operation_id, target.target_id, io.BytesIO(b"abc"), 3, _BODY_HASH)
    before = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, before)
    frozen = replace(before, targets_frozen=True, prepared_manifest=manifest)
    store.replace_operation(before, frozen)
    verified = _target(policy, initial.operation_id, state=NativeTargetState.READ_VERIFIED)
    assert verified.record_candidate is not None
    record = replace(
        verified.record_candidate,
        final_key=target.final_key,
        file_version_id=target.file_version_id,
        staging_key=target.staging_key,
    )
    verified = replace(
        target, target_state=NativeTargetState.READ_VERIFIED, final_version_id="final-v1", record_candidate=record
    )
    # 本地 receipt fixture 是合法 COMPLETE，不模拟 backend 请求或补发 token。
    frozen = replace(
        frozen,
        targets=(verified,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    _write_journal(tmp_path, policy, frozen)
    durable = store.publish_record_and_advance(frozen, target.target_id)
    reference = NativeFileVersionReference(policy.repository_id, target.file_version_id, native_record_sha256(record))
    return store, policy, durable, raw, NativeMetadataAssignment(target.target_id, relative, filename, reference)


def _remaining_write_candidate(
    root: Path,
    store: NativeHistoryJournalStore,
    operation: NativeHistoryOperationV1,
    assignment: NativeMetadataAssignment,
) -> tuple[NativeMetadataManifestEntry, ...]:
    """逐文件调用真实候选 writer，测试端独立仅替换已知 null token。

    Args:
        root: fixture 根。
        store: 真实 owner。
        operation: RECORD_DURABLE wire。
        assignment: 唯一引用位置。
    Returns:
        实际候选 manifest。
    Raises:
        NativeHistoryError: 文件 writer 失败。
    """
    assert operation.prepared_manifest is not None
    entries: list[NativeMetadataManifestEntry] = []
    staging = root / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    for item in operation.prepared_manifest:
        raw = (staging / item.relative_path).read_bytes()
        if item.relative_path == assignment.metadata_relative_path:
            assert raw.count(b"null") == 1
            raw = raw.replace(b"null", _json_bytes(native_history_journal._reference_json(assignment.reference)))
        entry = NativeMetadataManifestEntry(item.relative_path, len(raw), hashlib.sha256(raw).hexdigest())
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
        entries.append(entry)
    return tuple(entries)


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
def test_remaining_four_layout_full_local_flow(tmp_path: Path, layout: str) -> None:
    """四类完整 prepared→S1→candidate→after 与 fresh owner recovery，零 SDK。

    Args:
        tmp_path: 独立根。
        layout: 真实布局。
    Returns:
        无。
    Raises:
        AssertionError: 任一实际来源门缺失。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path, layout)
    store._validate_recovery_evidence(operation, policy)  # candidate 还缺席但 staging 必须真实。
    manifest = _remaining_write_candidate(tmp_path, store, operation, assignment)
    store.verify_metadata_candidate_tree(operation.operation_id, manifest)
    store._validate_recovery_evidence(operation, policy)  # partial 完整子集仍需 exact G2。
    after = replace(operation, after_manifest=manifest, assignments=(assignment,))
    store.replace_operation(operation, after)
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    fresh._validate_recovery_evidence(after, policy)
    fresh.verify_metadata_candidate_tree(after.operation_id, manifest)
    assert fresh.read_operation(after.operation_id) == after and not fresh._poisoned


@pytest.mark.parametrize(
    "case", ["bytes", "extra", "missing", "mode", "symlink", "unknown_temp", "empty_document", "empty_rejection"]
)
def test_remaining_candidate_tree_rejects_actual_fault(tmp_path: Path, case: str) -> None:
    """真实候选文件、布局及完整闭包反例，不把声明 manifest 当作物理证明。

    Args:
        tmp_path: 独立根。
        case: 实际破坏。
    Returns:
        无。
    Raises:
        AssertionError: 坏树获准。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    root = store._operations / operation.operation_id / "metadata"
    path = root / entry.relative_path
    if case == "bytes":
        path.write_bytes(b"{}")
    elif case == "extra":
        (root / "extra.bin").write_bytes(b"x")
    elif case == "missing":
        path.unlink()
    elif case == "mode":
        path.chmod(0o640)
    elif case == "symlink":
        path.unlink()
        path.symlink_to(tmp_path / "absent")
    elif case == "unknown_temp":
        (root / ".registry.json.12345678.tmp").write_bytes(raw)
    elif case == "empty_document":
        (root / "filings" / "doc_1").mkdir(parents=True, mode=0o700)
        (root / "filings").chmod(0o700)
    else:
        (root / "filings" / ".rejections" / "doc_1").mkdir(parents=True, mode=0o700)
        (root / "filings").chmod(0o700)
        (root / "filings" / ".rejections").chmod(0o700)
    before = (store._operations / f"{operation.operation_id}.json").read_bytes()
    with pytest.raises(NativeHistoryError):
        store.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    assert (store._operations / f"{operation.operation_id}.json").read_bytes() == before


@pytest.mark.parametrize("payload", [b"", b"[]", b"x" * 8193])
def test_remaining_metadata_idempotent_readonly_and_alias(tmp_path: Path, payload: bytes) -> None:
    """L0/跨chunk真实EOF、owner历史双名、existing idempotent和readonly零创建。

    Args:
        tmp_path: 独立根。
        payload: unknown registry 原 bytes，不送 metadata codec。
    Returns:
        无。
    Raises:
        AssertionError: source/alias/readonly语义不符。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    entry = NativeMetadataManifestEntry("registry.json", len(payload), hashlib.sha256(payload).hexdigest())
    for _ in range(2):
        source = io.BytesIO(payload)
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
        assert source.closed
    root = store._operations / operation.operation_id / "metadata"
    os.link(root / entry.relative_path, root / ".registry.json.12345678.tmp")
    ro = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    ro.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(payload))
    assert (root / ".registry.json.12345678.tmp").exists()
    source = io.BytesIO(payload)
    with pytest.raises(NativeHistoryError) as caught:
        ro.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and source.closed


@pytest.mark.parametrize(
    "fault", ["short", "long", "hash", "read", "source_close", "temp_fsync", "link", "final_fsync"]
)
def test_remaining_metadata_writer_faults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """真实 owned source/本地耐久故障均恰一次close并保留journal及不确定现场。

    Args:
        tmp_path: 独立根。
        monkeypatch: 精确故障注入。
        fault: 实际故障窗口。
    Returns:
        无。
    Raises:
        AssertionError: 误写journal或漏poison/close。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source = io.BytesIO(
        raw[:-1] if fault == "short" else raw + b"x" if fault == "long" else b"{}" if fault == "hash" else raw
    )
    original_close = source.close
    closes = 0
    error = OSError("metadata fault")

    def close() -> None:
        nonlocal closes
        closes += 1
        original_close()
        if fault == "source_close":
            raise error

    monkeypatch.setattr(source, "close", close)
    if fault == "read":

        def read(_size: int = -1) -> bytes:
            raise error

        monkeypatch.setattr(source, "read", read)
    original_fsync = os.fsync
    if fault in {"temp_fsync", "final_fsync"}:

        def fsync(fd: int) -> None:
            info = os.fstat(fd)
            if (fault == "temp_fsync" and stat.S_ISREG(info.st_mode)) or (
                fault == "final_fsync" and stat.S_ISDIR(info.st_mode) and source.closed
            ):
                raise error
            original_fsync(fd)

        monkeypatch.setattr(native_history_journal.os, "fsync", fsync)
    if fault == "link":

        def link(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int, follow_symlinks: bool) -> None:
            raise error

        monkeypatch.setattr(native_history_journal.os, "link", link)
    with pytest.raises(NativeHistoryError):
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert closes == 1 and store._poisoned and store.read_operation(operation.operation_id) == operation
    if fault in {"short", "long", "hash", "read", "source_close", "temp_fsync", "link"}:
        assert not (store._operations / operation.operation_id / "metadata" / entry.relative_path).exists()


@pytest.mark.parametrize("control_factory", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_remaining_metadata_source_primary_control_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_factory: type[BaseException]
) -> None:
    """read control 原对象不被close普通错覆盖，源恰一次且所有外层fd继续关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 注入原对象。
        control_factory: 四类控制流。
    Returns:
        无。
    Raises:
        AssertionError: BP2身份或ownership失效。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source = io.BytesIO(raw)
    error = control_factory("primary")
    closes = 0

    def read(_size: int = -1) -> bytes:
        raise error

    def close() -> None:
        nonlocal closes
        closes += 1
        raise OSError("cleanup")

    monkeypatch.setattr(source, "read", read)
    monkeypatch.setattr(source, "close", close)
    with pytest.raises(BaseException) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value is error and closes == 1 and store._poisoned


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("fault", ["partial_bad", "prepared_missing", "assignment", "after_bytes"])
def test_remaining_recovery_rejects_sources(tmp_path: Path, layout: str, fault: str) -> None:
    """完整实际record下，partialG2/丢prepared/错assignment及after内容均拒绝。

    Args:
        tmp_path: 独立根。
        layout: 四类布局。
        fault: 本地反例。
    Returns:
        无。
    Raises:
        AssertionError: recovery接受假来源。
    """
    store, policy, operation, raw, assignment = _remaining_target_fixture(tmp_path, layout)
    manifest = _remaining_write_candidate(tmp_path, store, operation, assignment)
    path = store._operations / operation.operation_id / "metadata" / assignment.metadata_relative_path
    if fault == "partial_bad":
        path.write_bytes(raw)
    elif fault == "prepared_missing":
        (
            tmp_path
            / ".dayu"
            / "repo_batches"
            / operation.operation_id
            / operation.ticker
            / assignment.metadata_relative_path
        ).unlink()
    else:
        after = replace(operation, after_manifest=manifest, assignments=(assignment,))
        store.replace_operation(operation, after)
        operation = after
        if fault == "assignment":
            # codec合法，实际位置换成null；重冻manifest以隔离持久位置绑定。
            path.write_bytes(raw)
            entries = tuple(
                (
                    replace(item, byte_length=len(raw), raw_sha256=hashlib.sha256(raw).hexdigest())
                    if item.relative_path == assignment.metadata_relative_path
                    else item
                )
                for item in manifest
            )
            operation = replace(operation, after_manifest=entries)
            _write_journal(tmp_path, policy, operation)
        else:
            path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(NativeHistoryError):
        store._validate_recovery_evidence(operation, policy)


@pytest.mark.parametrize("state", [NativeOperationState.METADATA_COMMITTED, NativeOperationState.CLEANUP_PENDING])
@pytest.mark.parametrize(
    "residual", ["none", "native", "batch", "backup", "native_unknown", "batch_empty", "backup_file", "native_symlink"]
)
def test_remaining_g3_real_record_three_roots(tmp_path: Path, state: NativeOperationState, residual: str) -> None:
    """真实S1终态三根：整个owner根/空root/未知项都阻DONE；不读取current。

    Args:
        tmp_path: 独立根。
        state: 合法来源状态。
        residual: 三固定根实际现场。
    Returns:
        无。
    Raises:
        AssertionError: absence或record被scalar替代。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    operation = replace(operation, state=state, after_manifest=operation.prepared_manifest, assignments=(assignment,))
    _write_journal(tmp_path, policy, operation)
    batch = tmp_path / ".dayu" / "repo_batches" / operation.operation_id
    for p in sorted(batch.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    batch.rmdir()
    native = store._operations / operation.operation_id
    for p in native.iterdir():
        p.unlink()
    native.rmdir()
    backup = tmp_path / ".dayu" / "repo_backups" / f"{operation.ticker}.bak.{operation.operation_id}"
    if residual.startswith("native"):
        if residual == "native_symlink":
            native.symlink_to(tmp_path, target_is_directory=True)
        else:
            native.mkdir(mode=0o700)
            if residual == "native_unknown":
                (native / "unknown").write_bytes(b"evidence")
    elif residual.startswith("batch"):
        batch.mkdir()
    elif residual.startswith("backup"):
        backup.parent.mkdir(exist_ok=True)
        backup.write_bytes(b"unsafe") if residual == "backup_file" else backup.mkdir()
    # current不可用且不应被读取。
    (tmp_path / "portfolio").symlink_to(tmp_path / "absent")
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    fresh._validate_recovery_evidence(operation, policy)
    done = replace(operation, state=NativeOperationState.DONE)
    if residual == "none":
        fresh.replace_operation(operation, done)
        assert fresh.read_operation(operation.operation_id) == done
    else:
        with pytest.raises(NativeHistoryError) as caught:
            fresh.replace_operation(operation, done)
        assert caught.value.code is (
            NativeHistoryErrorCode.INVALID_RECORD
            if residual in {"native_symlink", "backup_file"}
            else NativeHistoryErrorCode.CLEANUP_INCOMPLETE
        )
        assert fresh.read_operation(operation.operation_id) == operation
        assert fresh._poisoned == (residual in {"native_symlink", "backup_file"})
        if state is NativeOperationState.METADATA_COMMITTED and not fresh._poisoned:
            pending = replace(operation, state=NativeOperationState.CLEANUP_PENDING)
            fresh.replace_operation(operation, pending)
            assert fresh.read_operation(operation.operation_id) == pending


@pytest.mark.parametrize(
    "layout", [NativeFileLocationKind.SOURCE, NativeFileLocationKind.REJECTED, NativeFileLocationKind.PROCESSED]
)
@pytest.mark.parametrize("whitespace", [b" ", b"\t", b"\r", b"\n", b"\r\n \t"])
@pytest.mark.parametrize("number", [b"-0", b"1e+20", b"-1.2300E-8", b"0.00001"])
def test_remaining_g2_lexical_matrix(layout: NativeFileLocationKind, whitespace: bytes, number: bytes) -> None:
    """所有JSON词法、转义key/字符串伪括号及非ASCII保留，真实slot独立字节期望。

    Args:
        layout: metadata codec种类。
        whitespace: 四类空白组合。
        number: 严格合法全部数字形态。
    Returns:
        无。
    Raises:
        AssertionError: 超出真实引用value span修改。
    """
    reference = NativeFileVersionReference(uuid4(), uuid4(), _BODY_HASH)
    name = "报告😀.pdf"
    assignment = NativeMetadataAssignment(
        uuid4(),
        (
            "processed/doc_1/tool_snapshot_meta.json"
            if layout is NativeFileLocationKind.PROCESSED
            else (
                "filings/.rejections/doc_1/meta.json"
                if layout is NativeFileLocationKind.REJECTED
                else "filings/doc_1/meta.json"
            )
        ),
        name,
        reference,
    )
    key = json.dumps(name, ensure_ascii=True).encode()
    if layout is NativeFileLocationKind.PROCESSED:
        raw = (
            b'{"fi\\u006ces":['
            + key
            + b'],"file_histo\\u0072y":{'
            + key
            + b':null},"x":'
            + number
            + b',"fake":"} null \\"native_history\\":null ["}'
        )
    else:
        raw = (
            b'{"fi\\u006ces":[{"na\\u006de":'
            + key
            + b',"uri":"s3:x","native_histo\\u0072y":null}],"x":'
            + number
            + b',"fake":"} null \\"native_history\\":null ["}'
        )
    raw = whitespace + raw + whitespace
    replacement = _json_bytes(native_history_journal._reference_json(reference))
    # 仅第一个实际null，字符串的伪null保持。
    index = raw.index(b":null") + 1
    expected = raw[:index] + replacement + raw[index + 4 :]
    actual = native_history_journal._patch_metadata_reference_values(raw, layout, (assignment,), byte_cap=len(expected))
    assert actual == expected
    with pytest.raises(NativeHistoryError) as caught:
        native_history_journal._patch_metadata_reference_values(raw, layout, (assignment,), byte_cap=len(expected) - 1)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY
    assert native_history_journal._patch_metadata_reference_values(raw, layout, (), byte_cap=len(raw)) == raw


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("prior_null", [False, True])
@pytest.mark.parametrize("declare", [False, True])
def test_remaining_delete_whole_document(tmp_path: Path, layout: str, prior_null: bool, declare: bool) -> None:
    """完整删除旧document需显式逐file delete；null和真实S1 prior都按原值绑定。

    Args:
        tmp_path: 独立根。
        layout: 四类布局。
        prior_null: 原引用是否null。
        declare: 是否显式声明整个旧inventory删除。
    Returns:
        无。
    Raises:
        AssertionError: 省略delete、错prior或完整删除语义失效。
    """
    store, policy, operation, reference, record, path = _before_fixture(tmp_path, layout)
    if prior_null:
        raw = path.read_bytes()
        encoded = _json_bytes(native_history_journal._reference_json(reference))
        assert encoded in raw
        path.write_bytes(raw.replace(encoded, b"null"))
        operation = _before_rebind(tmp_path, policy, operation)
    prior = None if prior_null else reference
    changed = replace(operation, delete_targets=(NativeDeleteIntent(record.final_key, prior),))
    store.replace_operation(operation, changed)
    assert store.read_operation(operation.operation_id) == changed
    staging = tmp_path / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    prepared = _write_portfolio_files(staging, {"registry.json": b"[]", "empty.bin": b""})
    # 未声明版本也使用同一个真实before，只取消持久delete用于负例。
    if not declare:
        _write_journal(tmp_path, policy, operation)
        changed = operation
    frozen = replace(changed, targets_frozen=True, prepared_manifest=prepared)
    if declare:
        store.replace_operation(changed, frozen)
        for entry in prepared:
            raw = (staging / entry.relative_path).read_bytes()
            store.write_metadata_candidate_file(frozen.operation_id, entry, io.BytesIO(raw))
        after = replace(frozen, after_manifest=prepared)
        store.replace_operation(frozen, after)
        store._validate_recovery_evidence(after, policy)
    else:
        with pytest.raises(NativeHistoryConflict):
            store.replace_operation(changed, frozen)
        assert store.read_operation(changed.operation_id) == changed and not store._poisoned


@pytest.mark.parametrize("failure", ["wrong_prior", "not_inventory", "target_overlap", "append_two", "unsorted"])
def test_remaining_delete_append_refuses_bad_action(tmp_path: Path, failure: str) -> None:
    """delete须原before完整key/prior，单动作与UTF8顺序不可越过。

    Args:
        tmp_path: 独立根。
        failure: 结构或来源反例。
    Returns:
        无。
    Raises:
        AssertionError: 非法delete写入。
    """
    store, policy, operation, reference, record, _ = _before_fixture(tmp_path)
    deleted = NativeDeleteIntent(record.final_key, reference)
    if failure == "wrong_prior":
        deleted = replace(deleted, prior_reference=None)
    elif failure == "not_inventory":
        deleted = replace(deleted, final_key="ABC/filings/doc_1/other.pdf")
    elif failure == "target_overlap":
        target = _target(policy, operation.operation_id, state=NativeTargetState.PREPARED)
        operation = replace(operation, targets=(target,))
        _write_journal(tmp_path, policy, operation)
    deletions = (deleted,)
    if failure in {"append_two", "unsorted"}:
        other = NativeDeleteIntent("ABC/filings/doc_1/a.pdf", None)
        deletions = (other, deleted) if failure == "append_two" else (deleted, other)
    with pytest.raises(NativeHistoryError):
        store.replace_operation(operation, replace(operation, delete_targets=deletions))
    assert store.read_operation(operation.operation_id) == operation and not store._poisoned


@pytest.mark.parametrize(
    "fault", ["source_change", "prepared_change", "no_body", "not_staged", "missing_target_slot", "new_ref"]
)
def test_remaining_first_prepared_source_gates(tmp_path: Path, fault: str) -> None:
    """首次prepared不能只冻结manifest：actualbefore、staging、STAGED/body/新slot全部真实。

    Args:
        tmp_path: 独立根。
        fault: 具体缺失或变动。
    Returns:
        无。
    Raises:
        AssertionError: 坏prepared冻结。
    """
    store, policy, initial, target = _cas_fixture(tmp_path)
    target = replace(target, target_state=NativeTargetState.STAGED, staging_version_id="stage-v1")
    operation = replace(initial, targets=(target,))
    source: dict[str, JsonValue] = {"files": [{"name": "report.pdf", "uri": "s3:x", "native_history": None}]}
    raw = _json_bytes(source)
    staging = tmp_path / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    prepared = _write_portfolio_files(staging, {"filings/doc_1/meta.json": raw})
    if fault == "source_change":
        _write_portfolio_files(tmp_path / "portfolio" / operation.ticker, {"registry.json": b"[]"})
    elif fault == "prepared_change":
        (staging / "filings/doc_1/meta.json").write_bytes(raw + b" ")
    elif fault == "no_body":
        (store._operations / operation.operation_id / f"{target.target_id}.body").unlink()
    elif fault == "not_staged":
        operation = replace(
            operation,
            targets=(replace(target, target_state=NativeTargetState.PUT_DISPATCHED, staging_version_id=None),),
        )
    elif fault == "missing_target_slot":
        prepared = _write_portfolio_files(staging, {"filings/doc_1/meta.json": _SOURCE_META})
    else:
        reference = NativeFileVersionReference(policy.repository_id, uuid4(), _BODY_HASH)
        source["files"] = [
            {"name": "report.pdf", "uri": "s3:x", "native_history": native_history_journal._reference_json(reference)}
        ]
        prepared = _write_portfolio_files(staging, {"filings/doc_1/meta.json": _json_bytes(source)})
    _write_journal(tmp_path, policy, operation)
    with pytest.raises(NativeHistoryError):
        store.replace_operation(operation, replace(operation, targets_frozen=True, prepared_manifest=prepared))
    assert store.read_operation(operation.operation_id) == operation


@pytest.mark.parametrize(
    "fault", ["business", "whitespace", "unknown", "missing_assignment", "wrong_filename", "wrong_target"]
)
def test_remaining_after_exact_source_gate(tmp_path: Path, fault: str) -> None:
    """首次after任意span外变化及assignment不完整均不得提交。

    Args:
        tmp_path: 独立根。
        fault: 实际反例。
    Returns:
        无。
    Raises:
        AssertionError: 任意after获准。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    entries = _remaining_write_candidate(tmp_path, store, operation, assignment)
    root = store._operations / operation.operation_id / "metadata"
    assignments = (assignment,)
    if fault in {"business", "whitespace", "unknown"}:
        relative = "opaque.bin" if fault == "unknown" else assignment.metadata_relative_path
        raw = (root / relative).read_bytes()
        raw = raw + b" " if fault != "business" else raw.replace(b'"size":3', b'"size":4')
        (root / relative).write_bytes(raw)
        entries = tuple(
            (
                replace(item, byte_length=len(raw), raw_sha256=hashlib.sha256(raw).hexdigest())
                if item.relative_path == relative
                else item
            )
            for item in entries
        )
    elif fault == "missing_assignment":
        assignments = ()
    elif fault == "wrong_filename":
        assignments = (replace(assignment, filename="other.pdf"),)
    else:
        assignments = (replace(assignment, target_id=uuid4()),)
    with pytest.raises(NativeHistoryError):
        store.replace_operation(operation, replace(operation, after_manifest=entries, assignments=assignments))
    assert store.read_operation(operation.operation_id) == operation


@pytest.mark.parametrize("failure", ["journal_replace", "record_response", "record_dir_fsync"])
def test_remaining_record_persist_before_failure_fresh_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """S1实际耐久后响应/byteCAS失败，旧READ_VERIFIED保留且fresh只做本地createonce重入。

    Args:
        tmp_path: 独立根。
        monkeypatch: 实际成功后的失败窗口。
        failure: 记录响应或journal replace。
    Returns:
        无。
    Raises:
        AssertionError: 丢记录、误推进或可用poison实例续行。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    operation = replace(
        operation,
        targets=(target,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    _write_journal(tmp_path, policy, operation)
    error = OSError("response lost")
    original_record = NativeHistoryRecordStore.publish_record_once
    original_replace = os.replace
    original_fsync = os.fsync
    if failure == "record_dir_fsync":
        assert target.record_candidate is not None
        original_record(store._records, target.record_candidate)
    with monkeypatch.context() as patch:
        if failure == "record_response":

            def publish(
                owner: NativeHistoryRecordStore, record: NativeFileVersionRecordV1
            ) -> NativeFileVersionReference:
                original_record(owner, record)
                raise error

            patch.setattr(NativeHistoryRecordStore, "publish_record_once", publish)
        elif failure == "record_dir_fsync":
            identity = (store._root / "records").stat()

            def fsync(fd: int) -> None:
                actual = os.fstat(fd)
                if (actual.st_dev, actual.st_ino) == (identity.st_dev, identity.st_ino):
                    raise error
                original_fsync(fd)

            patch.setattr(native_history_journal.os, "fsync", fsync)
        else:

            def swap(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int) -> None:
                if dst == f"{operation.operation_id}.json":
                    raise error
                original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

            patch.setattr(native_history_journal.os, "replace", swap)
        with pytest.raises(NativeHistoryError) as caught:
            store.publish_record_and_advance(operation, target.target_id)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and store._poisoned
    assert store.read_operation(operation.operation_id) == operation
    assert target.record_candidate is not None
    reference = NativeFileVersionReference(
        policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
    )
    assert store._records.read_record(reference) == target.record_candidate
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    after = fresh.publish_record_and_advance(operation, target.target_id)
    assert after.targets[0].target_state is NativeTargetState.RECORD_DURABLE


@pytest.mark.parametrize("layout", [NativeFileLocationKind.SOURCE, NativeFileLocationKind.PROCESSED])
@pytest.mark.parametrize("depth", [0, 11, 50, 900])
def test_remaining_g2_multiple_spans_shrink_and_grow(layout: NativeFileLocationKind, depth: int) -> None:
    """两个ref多span同时缩短/增长，最终恰cap算术不被中途增长误拒；深度不偷加10。

    Args:
        layout: source或processed结构。
        depth: 与引用无关的真实嵌套深度。
    Returns:
        无。
    Raises:
        AssertionError: 多span或cap数学失效。
    """
    first = NativeFileVersionReference(uuid4(), uuid4(), _BODY_HASH)
    second = NativeFileVersionReference(uuid4(), uuid4(), _BODY_HASH)
    old = _json_bytes(native_history_journal._reference_json(first))
    padded = old.replace(b",", b",                 ")
    if layout is NativeFileLocationKind.PROCESSED:
        raw = (
            b'{"files":["a","b"],"file_history":{"a":null,"b":'
            + padded
            + b'},"deep":'
            + b"[" * depth
            + b"0"
            + b"]" * depth
            + b"}"
        )
        relative = "processed/doc_1/tool_snapshot_meta.json"
    else:
        raw = (
            b'{"files":[{"name":"a","uri":"s3:x","native_history":null},{"name":"b","uri":"s3:x","native_history":'
            + padded
            + b'}],"deep":'
            + b"[" * depth
            + b"0"
            + b"]" * depth
            + b"}"
        )
        relative = "filings/doc_1/meta.json"
    assignments = (
        NativeMetadataAssignment(uuid4(), relative, "a", first),
        NativeMetadataAssignment(uuid4(), relative, "b", second),
    )
    expected = raw.replace(b"null", old).replace(padded, _json_bytes(native_history_journal._reference_json(second)))
    assert (
        native_history_journal._patch_metadata_reference_values(raw, layout, assignments, byte_cap=len(expected))
        == expected
    )
    for bad in (
        (assignments[0], assignments[0]),
        (replace(assignments[0], filename="missing"),),
        (assignments[0], replace(assignments[1], filename="a")),
    ):
        with pytest.raises(NativeHistoryError):
            native_history_journal._patch_metadata_reference_values(raw, layout, bad, byte_cap=10000)


@pytest.mark.parametrize("expired_at", [1, 2])
def test_remaining_record_two_deadlines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expired_at: int) -> None:
    """只替换UTC时钟；首次截止零record，第二次截止保留真实record且旧journal不可推进。

    Args:
        tmp_path: 独立根。
        monkeypatch: 时钟注入，不替代任何S1成功。
        expired_at: 精确等于截止的检查序号。
    Returns:
        无。
    Raises:
        AssertionError: 任一截止被跳过。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    operation = replace(
        operation,
        targets=(target,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    _write_journal(tmp_path, policy, operation)
    calls = 0

    class ClockMeta(type):
        def __instancecheck__(cls, value: object) -> bool:
            return isinstance(value, datetime)

    class Clock(datetime, metaclass=ClockMeta):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            nonlocal calls
            calls += 1
            return _LATER if calls >= expired_at else _NOW

    monkeypatch.setattr(native_history_journal, "datetime", Clock)
    with pytest.raises(NativeHistoryError) as caught:
        store.publish_record_and_advance(operation, target.target_id)
    assert caught.value.code is NativeHistoryErrorCode.RETENTION_UNAVAILABLE
    assert calls == expired_at and store._poisoned and store.read_operation(operation.operation_id) == operation
    assert target.record_candidate is not None
    reference = NativeFileVersionReference(
        policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
    )
    if expired_at == 2:
        assert store._records.read_record(reference) == target.record_candidate
    else:
        with pytest.raises(NativeHistoryError) as missing:
            store._records.read_record(reference)
        assert missing.value.code is NativeHistoryErrorCode.NOT_FOUND


@pytest.mark.parametrize("case", ["bad_path", "bad_hash", "not_frozen", "missing_operation", "poisoned"])
def test_remaining_metadata_admission_always_closes(tmp_path: Path, case: str) -> None:
    """进入文件API即接管source，所有纯准入失败也恰一次close且无candidate发行。

    Args:
        tmp_path: 独立根。
        case: 准入反例。
    Returns:
        无。
    Raises:
        AssertionError: source泄漏或越过准入。
    """
    store, policy, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    opid = operation.operation_id
    if case == "bad_path":
        entry = replace(entry, relative_path="filings/doc_1/extra/metadata.bin")
    elif case == "bad_hash":
        entry = replace(entry, raw_sha256="0" * 64)
    elif case == "not_frozen":
        operation = replace(operation, targets_frozen=False, prepared_manifest=None)
        _write_journal(tmp_path, policy, operation)
    elif case == "missing_operation":
        opid = uuid4().hex
    else:
        store._poisoned = True
    source = io.BytesIO(raw)
    with pytest.raises(NativeHistoryError):
        store.write_metadata_candidate_file(opid, entry, source)
    assert source.closed
    root = store._operations / operation.operation_id / "metadata"
    assert not (root / "registry.json").exists()
    if case != "bad_hash":
        assert not root.exists()
    else:
        assert store._poisoned and any(root.glob(".*.tmp"))


@pytest.mark.parametrize("control_factory", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
@pytest.mark.parametrize("primary_control", [False, True])
def test_remaining_metadata_multiple_cleanup_bp2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_factory: type[BaseException], primary_control: bool
) -> None:
    """source+两目录清理故障继续关闭全链，primarycontrol或首cleanupcontrol原对象优先。

    Args:
        tmp_path: 独立根。
        monkeypatch: 多窗口故障。
        control_factory: 四种控制流。
        primary_control: 主read是否已经控制流。
    Returns:
        无。
    Raises:
        AssertionError: 重试close、漏外层资源或BP2覆盖。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source = io.BytesIO(raw)
    first = control_factory("first")
    second = control_factory("second")
    primary = first if primary_control else OSError("primary")
    phase = False
    closed: list[int] = []
    source_closes = 0
    original_close = os.close
    source_close = source.close

    def read(_size: int = -1) -> bytes:
        raise primary

    def close_source() -> None:
        nonlocal phase, source_closes
        source_closes += 1
        source_close()
        phase = True
        raise second if primary_control else first

    def close_fd(fd: int) -> None:
        directory = stat.S_ISDIR(os.fstat(fd).st_mode)
        original_close(fd)
        if phase and directory:
            closed.append(fd)
            if len(closed) == 1:
                raise second
            if len(closed) == 2:
                raise OSError("outer cleanup")

    monkeypatch.setattr(source, "read", read)
    monkeypatch.setattr(source, "close", close_source)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    with pytest.raises(BaseException) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value is first and source_closes == 1 and store._poisoned
    assert len(closed) >= 7 and len(closed) == len(set(closed))


@pytest.mark.parametrize(
    "fault", ["shortwrite_zero", "read_not_bytes", "oversized_read", "late_temp_bytes", "final_bytes", "temp_collision"]
)
def test_remaining_metadata_real_io_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """temp出生/流式协议/源close后temp及final实际字节变更都不能返回成功。

    Args:
        tmp_path: 独立根。
        monkeypatch: 真实I/O窗口注入。
        fault: 具体窗口。
    Returns:
        无。
    Raises:
        AssertionError: 只靠stat或返回长度伪成功。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source = io.BytesIO(raw)
    if fault == "shortwrite_zero":
        monkeypatch.setattr(native_history_journal.os, "write", lambda _fd, _raw: 0)
    elif fault == "read_not_bytes":
        monkeypatch.setattr(source, "read", lambda _size=-1: bytearray(raw))
    elif fault == "oversized_read":
        monkeypatch.setattr(source, "read", lambda _size=-1: raw * 10000)
    elif fault == "late_temp_bytes":
        original_close = source.close

        def close() -> None:
            original_close()
            root = store._operations / operation.operation_id / "metadata"
            temp = next(root.glob(".*.tmp"))
            temp.write_bytes(b"{}")

        monkeypatch.setattr(source, "close", close)
    elif fault == "final_bytes":
        original_link = os.link

        def link(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int, follow_symlinks: bool) -> None:
            original_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=follow_symlinks)
            (store._operations / operation.operation_id / "metadata" / dst).write_bytes(b"{}")

        monkeypatch.setattr(native_history_journal.os, "link", link)
    else:
        fixed = uuid4()
        monkeypatch.setattr(native_history_journal, "uuid4", lambda: fixed)
        root = store._operations / operation.operation_id / "metadata"
        root.mkdir(parents=True, mode=0o700)
        root.parent.chmod(0o700)
        (root / f".registry.json.{fixed.hex[:8]}.tmp").write_bytes(b"preserve")
    with pytest.raises(NativeHistoryError):
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert source.closed and store._poisoned and store.read_operation(operation.operation_id) == operation
    if fault == "temp_collision":
        assert (
            next((store._operations / operation.operation_id / "metadata").glob(".*.tmp")).read_bytes() == b"preserve"
        )


@pytest.mark.parametrize("fault", ["missing_record", "bad_record", "missing_policy"])
@pytest.mark.parametrize(
    "state",
    [
        NativeOperationState.METADATA_COMMITTED,
        NativeOperationState.CLEANUP_PENDING,
        NativeOperationState.DONE,
        NativeOperationState.ABORTED,
    ],
)
def test_remaining_terminal_real_bindings_missing(tmp_path: Path, fault: str, state: NativeOperationState) -> None:
    """终态不依赖current但真实持久引用不可省略；历史policy丢失同样拒绝。

    Args:
        tmp_path: 独立根。
        fault: S1真实损坏。
        state: 合法可诊断终态。
    Returns:
        无。
    Raises:
        AssertionError: 终态只信journal标量。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    target = operation.targets[0]
    if state is NativeOperationState.ABORTED:
        operation = replace(
            operation,
            state=state,
            targets=(),
            targets_frozen=False,
            prepared_manifest=None,
            after_manifest=None,
            assignments=(),
            read_attempts=(
                NativeReadAttempt(1, uuid4(), None, assignment.reference, 4, NativeReadOutcome.COMPLETE, 3),
            ),
        )
    else:
        operation = replace(
            operation, state=state, after_manifest=operation.prepared_manifest, assignments=(assignment,)
        )
    _write_journal(tmp_path, policy, operation)
    path = store._root / "records" / f"{target.file_version_id}.json"
    if fault == "missing_record":
        path.unlink()
    elif fault == "bad_record":
        path.write_bytes(b"{}")
    else:
        (store._root / "policies" / f"{policy.policy_id}.json").unlink()
    with pytest.raises(NativeHistoryError):
        store._validate_recovery_evidence(operation, policy)


@pytest.mark.parametrize(
    "fault", ["appear_during_fsync", "missing_native_parent", "ancestor_symlink", "fsync", "close"]
)
def test_remaining_g3_stability_durability_faults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """固定absence各末次窗口必须稳定且成功fsync/close，未知不写DONE。

    Args:
        tmp_path: 独立根。
        monkeypatch: 真目录窗口。
        fault: 具体失败。
    Returns:
        无。
    Raises:
        AssertionError: 未知被当清理完成。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    operation = replace(
        operation, state=NativeOperationState.METADATA_COMMITTED, prepared_manifest=(), after_manifest=()
    )
    _write_journal(tmp_path, policy, operation)
    batch = tmp_path / ".dayu" / "repo_batches" / operation.operation_id
    (batch / operation.ticker / "registry.json").unlink()
    (batch / operation.ticker).rmdir()
    batch.rmdir()
    if fault == "missing_native_parent":
        # journal所在operations不可删，改名使固定必需链缺席。
        store._operations.rename(store._operations.with_name("lost-operations"))
    elif fault == "ancestor_symlink":
        parent = tmp_path / ".dayu" / "repo_batches"
        parent.rename(parent.with_name("saved-batches"))
        parent.symlink_to(parent.with_name("saved-batches"), target_is_directory=True)
    original_fsync = os.fsync
    fired = False
    armed = False
    close_fired = False

    def fsync(fd: int) -> None:
        nonlocal fired, armed
        armed = True
        if not fired:
            fired = True
            if fault == "appear_during_fsync":
                batch.mkdir()
            elif fault == "fsync":
                raise OSError("fsync unknown")
        original_fsync(fd)

    if fault in {"appear_during_fsync", "fsync", "close"}:
        monkeypatch.setattr(native_history_journal.os, "fsync", fsync)
    if fault == "close":
        original_close = os.close

        def close(fd: int) -> None:
            nonlocal close_fired
            original_close(fd)
            if armed and not close_fired:
                close_fired = True
                raise OSError("close unknown")

        monkeypatch.setattr(native_history_journal.os, "close", close)
    with pytest.raises(NativeHistoryError):
        store.replace_operation(operation, replace(operation, state=NativeOperationState.DONE))
    assert store._poisoned or fault == "missing_native_parent"
    if fault == "close":
        assert close_fired


@pytest.mark.parametrize(
    "stage",
    [
        "prepared",
        "put",
        "staged_unfrozen",
        "staged_frozen",
        "copy",
        "copied",
        "verified",
        "durable",
        "after",
        "MC",
        "CP",
        "DONE",
        "ABORTED",
        "HALTED",
    ],
)
@pytest.mark.parametrize("missing_body", [False, True])
def test_remaining_recovery_state_source_matrix(tmp_path: Path, stage: str, missing_body: bool) -> None:
    """每个恢复行合法wire实际证据矩阵；markers无RPC，copied及终态不依赖body/current。

    Args:
        tmp_path: 独立根。
        stage: 严格状态行。
        missing_body: 是否删除body。
    Returns:
        无。
    Raises:
        AssertionError: 错行访问、误要求body或未知dispatch继续。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    original = operation.targets[0]
    target_state = {
        "prepared": NativeTargetState.PREPARED,
        "put": NativeTargetState.PUT_DISPATCHED,
        "staged_unfrozen": NativeTargetState.STAGED,
        "staged_frozen": NativeTargetState.STAGED,
        "copy": NativeTargetState.COPY_DISPATCHED,
        "copied": NativeTargetState.COPIED,
        "verified": NativeTargetState.READ_VERIFIED,
    }.get(stage, NativeTargetState.RECORD_DURABLE)
    target = replace(
        original,
        target_state=target_state,
        staging_version_id=None if stage in {"prepared", "put"} else "stage-v1",
        final_version_id=(
            "final-v1"
            if target_state
            in {NativeTargetState.COPIED, NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
            else None
        ),
        record_candidate=(
            original.record_candidate
            if target_state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
            else None
        ),
    )
    attempts = (
        operation.read_attempts
        if target_state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
        else ()
    )
    if stage in {"prepared", "put", "staged_unfrozen", "ABORTED"}:
        if stage == "ABORTED":
            target = replace(
                target, target_state=NativeTargetState.STAGED, final_version_id=None, record_candidate=None
            )
            attempts = ()
        operation = replace(
            operation,
            targets_frozen=False,
            prepared_manifest=None,
            targets=(target,),
            read_attempts=attempts,
            state=NativeOperationState.ABORTED if stage == "ABORTED" else NativeOperationState.OPEN,
        )
    elif stage in {"after", "MC", "CP", "DONE", "HALTED"}:
        manifest = _remaining_write_candidate(tmp_path, store, operation, assignment)
        operation = replace(
            operation,
            after_manifest=manifest,
            assignments=(assignment,),
            state={
                "after": NativeOperationState.OPEN,
                "MC": NativeOperationState.METADATA_COMMITTED,
                "CP": NativeOperationState.CLEANUP_PENDING,
                "DONE": NativeOperationState.DONE,
                "HALTED": NativeOperationState.HALTED,
            }[stage],
        )
    else:
        operation = replace(operation, targets=(target,), read_attempts=attempts)
    _write_journal(tmp_path, policy, operation)
    if missing_body:
        (store._operations / operation.operation_id / f"{original.target_id}.body").unlink()
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    body_required = stage in {"prepared", "staged_unfrozen", "staged_frozen"}
    code = (
        NativeHistoryErrorCode.OUTCOME_UNKNOWN
        if stage in {"put", "copy"}
        else (NativeHistoryErrorCode.MIGRATION_REQUIRED if stage == "HALTED" else NativeHistoryErrorCode.NOT_FOUND)
    )
    if stage in {"put", "copy", "HALTED"} or (missing_body and body_required):
        with pytest.raises(NativeHistoryError) as caught:
            fresh._validate_recovery_evidence(operation, policy)
        assert caught.value.code is code
    else:
        fresh._validate_recovery_evidence(operation, policy)
    assert fresh.read_operation(operation.operation_id) == operation


@pytest.mark.parametrize("mixed", [False, True])
def test_remaining_recovery_after_accepts_only_prepared_or_after(tmp_path: Path, mixed: bool) -> None:
    """after已冻时staging可逐file处于prepared/after，但不借current重构或重写。

    Args:
        tmp_path: 独立根。
        mixed: 是否将已知目标文件改为实际after。
    Returns:
        无。
    Raises:
        AssertionError: 合法mixed staging被误拒或写回。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    manifest = _remaining_write_candidate(tmp_path, store, operation, assignment)
    after = replace(operation, after_manifest=manifest, assignments=(assignment,))
    store.replace_operation(operation, after)
    staging = tmp_path / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    if mixed:
        raw = (store._operations / operation.operation_id / "metadata" / assignment.metadata_relative_path).read_bytes()
        (staging / assignment.metadata_relative_path).write_bytes(raw)
    before = {str(p.relative_to(staging)): p.read_bytes() for p in staging.rglob("*") if p.is_file()}
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    fresh._validate_recovery_evidence(after, policy)
    assert before == {str(p.relative_to(staging)): p.read_bytes() for p in staging.rglob("*") if p.is_file()}


@pytest.mark.parametrize("empty_roots", [False, True])
def test_remaining_empty_after_owner_creates_real_root(tmp_path: Path, empty_roots: bool) -> None:
    """空after仍要求真实candidate根，首次语义门可自建固定空root，结构根不是业务残留。

    Args:
        tmp_path: 独立根。
        empty_roots: staging中是否有合法空结构根。
    Returns:
        无。
    Raises:
        AssertionError: 虚拟空树或误拒合法结构根。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    staging = tmp_path / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    (staging / "registry.json").unlink()
    if empty_roots:
        for name in ("filings", "materials", "processed"):
            (staging / name).mkdir(parents=True, exist_ok=True)
    operation = replace(operation, prepared_manifest=())
    _write_journal(tmp_path, policy, operation)
    after = replace(operation, after_manifest=())
    store.replace_operation(operation, after)
    root = store._operations / operation.operation_id / "metadata"
    assert root.is_dir() and list(root.iterdir()) == []
    store.verify_metadata_candidate_tree(operation.operation_id, ())
    root.rmdir()
    with pytest.raises(NativeHistoryError) as caught:
        store.verify_metadata_candidate_tree(operation.operation_id, ())
    assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND


@pytest.mark.parametrize("what", ["source_mode", "candidate_mode", "candidate_bytes"])
def test_remaining_lookup_mutation_requires_final_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    """S1 lookup之后已读文件同inode等长或mode变更不能逃过全树末次stat。

    Args:
        tmp_path: 独立根。
        monkeypatch: 真实S1读回后的变更。
        what: 哪个来源/签名变化。
    Returns:
        无。
    Raises:
        AssertionError: lookup期间变化被成功证明。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    manifest = _remaining_write_candidate(tmp_path, store, operation, assignment)
    root = store._operations / operation.operation_id / "metadata"
    path = root / assignment.metadata_relative_path
    original = NativeHistoryRecordStore.read_record
    calls = 0

    def read(owner: NativeHistoryRecordStore, reference: NativeFileVersionReference) -> NativeFileVersionRecordV1:
        nonlocal calls
        record = original(owner, reference)
        calls += 1
        if calls == (3 if what == "source_mode" else 2):
            if what == "candidate_bytes":
                path.write_bytes(path.read_bytes())  # 等长、同inode、同H，但ctime/mtime改变。
            elif what == "candidate_mode":
                path.chmod(path.stat().st_mode ^ stat.S_IXUSR)
            else:
                prepared = (
                    tmp_path
                    / ".dayu"
                    / "repo_batches"
                    / operation.operation_id
                    / operation.ticker
                    / assignment.metadata_relative_path
                )
                prepared.chmod(prepared.stat().st_mode ^ stat.S_IXUSR)
        return record

    monkeypatch.setattr(NativeHistoryRecordStore, "read_record", read)
    with pytest.raises(NativeHistoryError):
        if what == "source_mode":
            store.replace_operation(operation, replace(operation, after_manifest=manifest, assignments=(assignment,)))
        else:
            store.verify_metadata_candidate_tree(operation.operation_id, manifest)
    assert store._poisoned


@pytest.mark.parametrize("object_cap", [2, 3])
def test_remaining_record_original_policy_with_tighter_p2(tmp_path: Path, object_cap: int) -> None:
    """P2只收紧新发行cap，实际record和S1owner始终P1，不改写历史policyhash。

    Args:
        tmp_path: 独立根。
        object_cap: 恰cap或超1。
    Returns:
        无。
    Raises:
        AssertionError: P1owner或mincap错误。
    """
    _, p1, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(p1, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    operation = replace(
        operation,
        targets=(target,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    _write_journal(tmp_path, p1, operation)
    p2 = replace(p1, policy_id=uuid4(), read_limits=replace(p1.read_limits, max_object_bytes=object_cap))
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    assert store.read_operation(operation.operation_id) == operation
    if object_cap == 2:
        with pytest.raises(NativeHistoryError) as caught:
            store.publish_record_and_advance(operation, target.target_id)
        assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not store._poisoned
        assert not (store._root / "records" / f"{target.file_version_id}.json").exists()
    else:
        after = store.publish_record_and_advance(operation, target.target_id)
        record = after.targets[0].record_candidate
        assert (
            record is not None and record.policy_id == p1.policy_id and record.policy_sha256 == native_policy_sha256(p1)
        )


@pytest.mark.parametrize("cap", [1, 2])
def test_remaining_metadata_cap_exact_and_plus_one(tmp_path: Path, cap: int) -> None:
    """metadata当前P2 bytes有效min的恰cap和超1，无退款或caller绕过。

    Args:
        tmp_path: 独立根。
        cap: 当前metadata容量。
    Returns:
        无。
    Raises:
        AssertionError: source或cap边界错误。
    """
    _, policy, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    p2 = replace(policy, policy_id=uuid4(), max_metadata_bytes=cap)
    NativeHistoryRecordStore(tmp_path, p2, create_directories=True).publish_policy_once(p2)
    store = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    source = io.BytesIO(raw)
    if cap == 1:
        with pytest.raises(NativeHistoryError) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
        assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not store._poisoned
    else:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
        store.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    assert source.closed


@pytest.mark.parametrize("failure", ["wrong_target", "already_durable", "unfrozen", "marker", "stale"])
def test_remaining_record_advance_admission_zero_publish(tmp_path: Path, failure: str) -> None:
    """record发行状态/全快照准入失败不会创建目标record或推进journal。

    Args:
        tmp_path: 独立根。
        failure: 合法wire的非法动作。
    Returns:
        无。
    Raises:
        AssertionError: 准入未完成就发行。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    operation = replace(
        operation,
        targets=(target,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    selected = target.target_id
    if failure == "wrong_target":
        selected = uuid4()
    elif failure == "already_durable":
        operation = replace(operation, targets=(replace(target, target_state=NativeTargetState.RECORD_DURABLE),))
    elif failure == "unfrozen":
        # unfrozen有READ_VERIFIED本身不合法，使用真实可编码STAGED动作反例。
        operation = replace(
            operation,
            targets_frozen=False,
            prepared_manifest=None,
            targets=(
                replace(target, target_state=NativeTargetState.STAGED, final_version_id=None, record_candidate=None),
            ),
            read_attempts=(),
        )
    elif failure == "marker":
        other = _target(policy, operation.operation_id, state=NativeTargetState.COPY_DISPATCHED)
        other = replace(other, final_key="ABC/filings/doc_2/report.pdf")
        operation = replace(operation, targets=tuple(sorted((target, other), key=lambda item: item.final_key)))
    _write_journal(tmp_path, policy, operation)
    expected = (
        replace(operation, created_at=operation.created_at + timedelta(seconds=1)) if failure == "stale" else operation
    )
    with pytest.raises(NativeHistoryError):
        store.publish_record_and_advance(expected, selected)
    assert store.read_operation(operation.operation_id) == operation and not store._poisoned
    assert not (store._root / "records" / f"{target.file_version_id}.json").exists()


@pytest.mark.parametrize("replace_old", [False, True])
@pytest.mark.parametrize("layout", ["filings", "processed"])
def test_remaining_old_reference_and_new_assignment(tmp_path: Path, replace_old: bool, layout: str) -> None:
    """真实旧A+新B及同slot替换A的完整public来源链，只有本批target产生assignment。

    Args:
        tmp_path: 独立根。
        replace_old: 替换旧slot或添加B。
        layout: source/processed。
    Returns:
        无。
    Raises:
        AssertionError: 老引用被重发行、目标遗漏或G2修改业务字段。
    """
    store, policy, initial, prior, _, path = _before_fixture(tmp_path, layout)
    relative = str(path.relative_to(tmp_path / "portfolio" / initial.ticker))
    filename = "report.pdf" if replace_old else "new.pdf"
    target = _target(policy, initial.operation_id, state=NativeTargetState.STAGED)
    target = replace(
        target,
        final_key=f"ABC/{layout}/doc_1/{filename}",
        location_kind=NativeFileLocationKind.PROCESSED if layout == "processed" else NativeFileLocationKind.SOURCE,
    )
    store.freeze_candidate(initial.operation_id, target.target_id, io.BytesIO(b"abc"), 3, _BODY_HASH)
    payload = native_history_journal.decode_file_metadata(path.read_bytes(), location_kind=target.location_kind)
    if not replace_old:
        if layout == "processed":
            payload["files"] = ["report.pdf", filename]
            payload["file_history"] = {"report.pdf": native_history_journal._reference_json(prior), filename: None}
        else:
            files = payload["files"]
            assert isinstance(files, list)
            files.append({"name": filename, "uri": f"s3://{policy.bucket}/{target.final_key}", "native_history": None})
    raw = _json_bytes(payload)
    source = tmp_path / "portfolio" / initial.ticker
    staged_files = {item.relative_path: (source / item.relative_path).read_bytes() for item in initial.before_manifest}
    staged_files[relative] = raw
    staging = tmp_path / ".dayu" / "repo_batches" / initial.operation_id / initial.ticker
    prepared = _write_portfolio_files(staging, staged_files)
    before = replace(initial, targets=(target,))
    _write_journal(tmp_path, policy, before)
    frozen = replace(before, targets_frozen=True, prepared_manifest=prepared)
    store.replace_operation(before, frozen)
    record_target = _target(policy, initial.operation_id, state=NativeTargetState.READ_VERIFIED)
    assert record_target.record_candidate is not None
    record = replace(
        record_target.record_candidate,
        file_version_id=target.file_version_id,
        staging_key=target.staging_key,
        final_key=target.final_key,
    )
    verified = replace(
        target, target_state=NativeTargetState.READ_VERIFIED, final_version_id="final-v1", record_candidate=record
    )
    frozen = replace(
        frozen,
        targets=(verified,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    _write_journal(tmp_path, policy, frozen)
    durable = store.publish_record_and_advance(frozen, target.target_id)
    reference = NativeFileVersionReference(policy.repository_id, target.file_version_id, native_record_sha256(record))
    assignment = NativeMetadataAssignment(target.target_id, relative, filename, reference)
    if replace_old:
        final_raw = raw.replace(
            _json_bytes(native_history_journal._reference_json(prior)),
            _json_bytes(native_history_journal._reference_json(reference)),
        )
    else:
        final_raw = raw.replace(b"null", _json_bytes(native_history_journal._reference_json(reference)))
    entries: list[NativeMetadataManifestEntry] = []
    for item in prepared:
        content = final_raw if item.relative_path == relative else staged_files[item.relative_path]
        entry = NativeMetadataManifestEntry(item.relative_path, len(content), hashlib.sha256(content).hexdigest())
        store.write_metadata_candidate_file(durable.operation_id, entry, io.BytesIO(content))
        entries.append(entry)
    after = replace(durable, after_manifest=tuple(entries), assignments=(assignment,))
    store.replace_operation(durable, after)
    assert store.read_operation(initial.operation_id) == after
    assert store._records.read_record(prior).file_version_id == prior.file_version_id
    for item in entries:
        content = final_raw if item.relative_path == relative else staged_files[item.relative_path]
        store.write_metadata_candidate_file(after.operation_id, item, io.BytesIO(content))  # after只幂等验证。
    assert not store._poisoned


@pytest.mark.parametrize("bad", ["missing", "wrong_target", "wrong_length", "double_complete", "copied_orphan"])
def test_remaining_record_invalid_complete_zero_s1(tmp_path: Path, bad: str) -> None:
    """真实磁盘malformed pairing须在S1发行前被完整codec重验拒绝。

    Args:
        tmp_path: 独立根。
        bad: 双向COMPLETE配对破坏。
    Returns:
        无。
    Raises:
        AssertionError: 非法receipt写出record。
    """
    store, policy, initial, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, initial.operation_id, state=NativeTargetState.READ_VERIFIED)
    operation = replace(
        initial,
        targets=(target,),
        read_attempts=(NativeReadAttempt(1, uuid4(), target.target_id, None, 4, NativeReadOutcome.COMPLETE, 3),),
    )
    payload = native_history_journal._operation_json(operation)
    attempt = native_history_journal._attempt_json(operation.read_attempts[0])
    if bad == "missing":
        payload["read_attempts"] = []
    elif bad == "wrong_target":
        attempt["target_id"] = str(uuid4())
        payload["read_attempts"] = [attempt]
    elif bad == "wrong_length":
        attempt["actual_received_bytes"] = 2
        payload["read_attempts"] = [attempt]
    elif bad == "double_complete":
        second = dict(attempt)
        second["ordinal"] = 2
        second["read_id"] = str(uuid4())
        payload["read_attempts"] = [attempt, second]
    else:
        targets = payload["targets"]
        assert isinstance(targets, list) and isinstance(targets[0], dict)
        targets[0]["target_state"] = NativeTargetState.COPIED.value
        targets[0]["record_candidate"] = None
    path = store._operations / f"{initial.operation_id}.json"
    malformed = native_history_journal._dump(payload)
    path.write_bytes(malformed)
    with pytest.raises(NativeHistoryError):
        store.publish_record_and_advance(operation, target.target_id)
    assert store._poisoned and path.read_bytes() == malformed
    assert not (store._root / "records" / f"{target.file_version_id}.json").exists()


def test_remaining_metadata_actual_o_excl_collision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """枚举完成后temp出生瞬间真实碰撞，拒绝覆盖并保留别人的字节。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅在实际temp open前创建同名现场。
    Returns:
        无。
    Raises:
        AssertionError: 覆盖或删除未知temp。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    original = os.open
    fired = False
    collision = ""

    def open_fd(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal fired, collision
        if isinstance(path, str) and path.startswith(".registry.json.") and flags & os.O_EXCL and not fired:
            fired = True
            collision = path
            fd = original(path, flags, mode, dir_fd=dir_fd)
            try:
                os.write(fd, b"foreign-evidence")
            finally:
                os.close(fd)
        return original(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    source = io.BytesIO(raw)
    with pytest.raises(NativeHistoryError) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert fired and source.closed and store._poisoned
    assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
    assert (store._operations / operation.operation_id / "metadata" / collision).read_bytes() == b"foreign-evidence"


@pytest.mark.parametrize("control_factory", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
@pytest.mark.parametrize("primary_control", [False, True])
def test_remaining_tree_fd_birth_close_bp2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control_factory: type[BaseException], primary_control: bool
) -> None:
    """真实file fd出生后fstat故障，close前已转移owner且外层完整关闭，BP2身份保持。

    Args:
        tmp_path: 独立根。
        monkeypatch: 出生/清理窗口。
        control_factory: 控制流种类。
        primary_control: 主fstat是否control。
    Returns:
        无。
    Raises:
        AssertionError: fd漏关、重试或控制被覆盖。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    first = control_factory("first")
    secondary = control_factory("second")
    primary = first if primary_control else OSError("birth fstat")
    target_fd: int | None = None
    triggered = False
    closed: list[int] = []
    original_open, original_fstat, original_close = os.open, os.fstat, os.close

    def open_fd(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal target_fd
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        if path == "registry.json" and flags & os.O_NOFOLLOW:
            target_fd = fd
        return fd

    def fstat(fd: int) -> os.stat_result:
        nonlocal triggered
        if fd == target_fd and not triggered:
            triggered = True
            raise primary
        return original_fstat(fd)

    def close(fd: int) -> None:
        original_close(fd)
        if triggered:
            closed.append(fd)
            if fd == target_fd:
                raise secondary if primary_control else first

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "fstat", fstat)
    monkeypatch.setattr(native_history_journal.os, "close", close)
    with pytest.raises(BaseException) as caught:
        store.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    assert triggered and caught.value is first and store._poisoned
    assert len(closed) >= 8 and len(closed) == len(set(closed))


def test_remaining_after_actual_replace_response_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """首次after真实替换后响应丢失，poison owner不能继续，fresh读取完整已冻原子结果。

    Args:
        tmp_path: 独立根。
        monkeypatch: 实际replace成功后抛错。
    Returns:
        无。
    Raises:
        AssertionError: 错认未写入或部分冻结。
    """
    store, policy, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    after = replace(operation, after_manifest=(entry,))
    original = os.replace

    def swap(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int) -> None:
        original(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        if dst == f"{operation.operation_id}.json":
            raise OSError("after response lost")

    with monkeypatch.context() as patch:
        patch.setattr(native_history_journal.os, "replace", swap)
        with pytest.raises(NativeHistoryError) as caught:
            store.replace_operation(operation, after)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and store._poisoned
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    assert fresh.read_operation(operation.operation_id) == after
    fresh._validate_recovery_evidence(after, policy)


@pytest.mark.parametrize("after_replace", [False, True])
def test_remaining_cleanup_done_write_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after_replace: bool
) -> None:
    """实际清理三根后DONE byteCAS前/后失败均未知，fresh只重读原/新持久状态。

    Args:
        tmp_path: 独立根。
        monkeypatch: 本地CAS窗口。
        after_replace: 是否已实际replace。
    Returns:
        无。
    Raises:
        AssertionError: cleanup后猜journal状态或poison实例续行。
    """
    store, policy, operation, _, assignment = _remaining_target_fixture(tmp_path)
    operation = replace(
        operation,
        state=NativeOperationState.CLEANUP_PENDING,
        after_manifest=operation.prepared_manifest,
        assignments=(assignment,),
    )
    _write_journal(tmp_path, policy, operation)
    batch = tmp_path / ".dayu" / "repo_batches" / operation.operation_id
    for p in sorted(batch.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    batch.rmdir()
    native = store._operations / operation.operation_id
    for p in native.iterdir():
        p.unlink()
    native.rmdir()
    done = replace(operation, state=NativeOperationState.DONE)
    original = os.replace

    def swap(src: str, dst: str, *, src_dir_fd: int, dst_dir_fd: int) -> None:
        if dst == f"{operation.operation_id}.json":
            if after_replace:
                original(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
            raise OSError("DONE response unknown")
        original(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    with monkeypatch.context() as patch:
        patch.setattr(native_history_journal.os, "replace", swap)
        with pytest.raises(NativeHistoryError) as caught:
            store.replace_operation(operation, done)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and store._poisoned
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    actual = fresh.read_operation(operation.operation_id)
    assert actual == (done if after_replace else operation)
    fresh._validate_recovery_evidence(actual, policy)
    assert (
        assignment.reference is not None
        and fresh._records.read_record(assignment.reference).final_key == actual.targets[0].final_key
    )


def _fix_metadata_layout_fixture(
    tmp_path: Path, layout: str
) -> tuple[NativeHistoryJournalStore, NativeHistoryPolicy, NativeHistoryOperationV1, dict[str, bytes]]:
    """用公开 create/prepared CAS 建立四布局的空 inventory 与同目录未知文件。

    Args:
        tmp_path: 独立根。
        layout: 已支持布局。
    Returns:
        store、P1、已冻 operation 和真实文件。
    Raises:
        NativeHistoryError: 真实本地 gate 失败。
    """
    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    filename = "tool_snapshot_meta.json" if layout == "processed" else "meta.json"
    strict = _PROCESSED_META if layout == "processed" else _SOURCE_META
    files = {f"{layout}/doc_1/{filename}": strict, f"{layout}/doc_1/extra.bin": b"unknown raw"}
    staging = tmp_path / ".dayu" / "repo_batches" / initial.operation_id / initial.ticker
    manifest = _write_portfolio_files(staging, files)
    operation = replace(initial, targets_frozen=True, prepared_manifest=manifest)
    store.replace_operation(initial, operation)
    return store, policy, operation, files


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("empty_first", [False, True])
def test_fix_partial_prepared_directory_subset(tmp_path: Path, layout: str, empty_first: bool) -> None:
    """partial 接受已建合法空业务目录及 unknown 先写，额外空目录拒绝，补齐后完整冻结。

    Args:
        tmp_path: 独立根。
        layout: 四布局。
        empty_first: 是否先只创建合法目录。
    Returns:
        无。
    Raises:
        AssertionError: 部分或完整闭包错误。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, layout)
    root = store._operations / operation.operation_id / "metadata"
    if empty_first:
        (root / layout / "doc_1").mkdir(parents=True, mode=0o700)
        (store._operations / operation.operation_id).chmod(0o700)
        for parent in (root, *[root / "/".join(layout.split("/")[:i]) for i in range(1, len(layout.split("/")) + 1)]):
            parent.chmod(0o700)
    else:
        assert operation.prepared_manifest is not None
        item = next(entry for entry in operation.prepared_manifest if entry.relative_path.endswith("extra.bin"))
        store.write_metadata_candidate_file(operation.operation_id, item, io.BytesIO(files[item.relative_path]))
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    fresh._validate_recovery_evidence(operation, policy)
    assert not fresh._poisoned
    extra = root / layout / "doc_extra"
    extra.mkdir(mode=0o700)
    with pytest.raises(NativeHistoryError) as caught:
        fresh._validate_recovery_evidence(operation, policy)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and not fresh._poisoned
    extra.rmdir()
    assert operation.prepared_manifest is not None
    with pytest.raises(NativeHistoryError):
        store.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    store.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
    after = replace(operation, after_manifest=operation.prepared_manifest)
    store.replace_operation(operation, after)
    fresh._validate_recovery_evidence(after, policy)
    assert fresh.read_operation(operation.operation_id) == after


@pytest.mark.parametrize("cap", ["files", "bytes"])
@pytest.mark.parametrize("partial", [False, True])
def test_fix_historical_recovery_p1_new_metadata_min_caps(tmp_path: Path, cap: str, partial: bool) -> None:
    """P2 收紧 files/bytes 不损坏历史诊断，但真正新文件与 after 仍按 min 拒绝。

    Args:
        tmp_path: 独立根。
        cap: 收紧维度。
        partial: 是否已有真实 partial 文件。
    Returns:
        无。
    Raises:
        AssertionError: 时间分层或新发行 gate 错误。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, "filings")
    assert operation.prepared_manifest is not None
    first = next(entry for entry in operation.prepared_manifest if entry.relative_path.endswith("extra.bin"))
    if partial:
        store.write_metadata_candidate_file(operation.operation_id, first, io.BytesIO(files[first.relative_path]))
    p2 = replace(
        policy,
        policy_id=uuid4(),
        max_metadata_files=1 if cap == "files" else policy.max_metadata_files,
        max_metadata_bytes=1 if cap == "bytes" else policy.max_metadata_bytes,
    )
    readonly = NativeHistoryJournalStore(tmp_path, p2, create_directories=False)
    assert readonly.read_operation(operation.operation_id) == operation
    readonly._validate_recovery_evidence(operation, policy)
    assert not readonly._poisoned
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    writer = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    source = io.BytesIO(files[first.relative_path])
    with pytest.raises(NativeHistoryError) as caught:
        writer.write_metadata_candidate_file(operation.operation_id, first, source)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and source.closed and not writer._poisoned
    with pytest.raises(NativeHistoryError) as caught:
        writer.replace_operation(operation, replace(operation, after_manifest=operation.prepared_manifest))
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not writer._poisoned
    assert writer.read_operation(operation.operation_id) == operation


@pytest.mark.parametrize("cap", ["targets", "object"])
def test_fix_new_record_still_uses_min_policy(tmp_path: Path, cap: str) -> None:
    """历史成功 receipt 可读，真实新 record 仍受 P2 target/object 有效限额。

    Args:
        tmp_path: 独立根。
        cap: 收紧维度。
    Returns:
        无。
    Raises:
        AssertionError: 新 record 准入放宽。
    """
    store, policy, operation, _, _ = _remaining_metadata_fixture(tmp_path)
    target = _target(policy, operation.operation_id, state=NativeTargetState.READ_VERIFIED)
    targets = (target,)
    if cap == "targets":
        second_id = uuid4()
        second_version = uuid4()
        assert target.record_candidate is not None
        second_key = "ABC/filings/doc_2/report.pdf"
        # staging_key 使用现有目标的真实固定格式，仅替换 target id。
        second_staging = target.staging_key.replace(str(target.target_id), str(second_id))
        second = replace(
            target,
            target_id=second_id,
            file_version_id=second_version,
            final_key=second_key,
            staging_key=second_staging,
            record_candidate=replace(
                target.record_candidate,
                file_version_id=second_version,
                final_key=second_key,
                staging_key=second_staging,
            ),
        )
        targets = (target, second)
    attempts = tuple(
        NativeReadAttempt(i, uuid4(), item.target_id, None, 4, NativeReadOutcome.COMPLETE, 3)
        for i, item in enumerate(targets, 1)
    )
    operation = replace(operation, targets=targets, read_attempts=attempts)
    _write_journal(tmp_path, policy, operation)
    p2 = replace(
        policy,
        policy_id=uuid4(),
        max_operation_targets=1 if cap == "targets" else policy.max_operation_targets,
        read_limits=replace(policy.read_limits, max_object_bytes=2) if cap == "object" else policy.read_limits,
    )
    fresh = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    assert fresh.read_operation(operation.operation_id) == operation
    with pytest.raises(NativeHistoryError) as caught:
        fresh.publish_record_and_advance(operation, target.target_id)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not fresh._poisoned
    assert fresh.read_operation(operation.operation_id) == operation
    assert store.read_operation(operation.operation_id) == operation


@pytest.mark.parametrize("change", ["unlink", "inode", "type"])
@pytest.mark.parametrize("boundary", ["file_eof", "capture", "stat_only", "alias", "directory_open", "relative_parent"])
def test_fix_observed_tree_identity_drift_poison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, boundary: str
) -> None:
    """真实已观察名字在新增各扫描边消失或漂移时，保留 INVALID_RECORD 并阻止后续写。

    Args:
        tmp_path: 独立根。
        monkeypatch: 在实际 OS 操作前注入一次真实文件系统变更。
        change: 删除、inode 替换或类型替换。
        boundary: 新内容、前置 stat、二遍、alias 或子目录打开边。
    Returns:
        无。
    Raises:
        AssertionError: 真实变更未检出或 owner 未 poison。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, "filings")
    assert operation.prepared_manifest is not None
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    staging = tmp_path / ".dayu" / "repo_batches" / operation.operation_id / operation.ticker
    candidate = store._operations / operation.operation_id / "metadata"
    path = staging / "filings/doc_1/meta.json"
    if boundary in {"capture", "stat_only", "alias", "relative_parent"}:
        path = candidate / "filings/doc_1/meta.json"
    if boundary in {"directory_open", "relative_parent"}:
        path = (staging if boundary == "directory_open" else candidate) / "filings/doc_1"
    if boundary == "alias":
        path = candidate / "filings/doc_1/.meta.json.12345678.tmp"
        os.link(candidate / "filings/doc_1/meta.json", path)
    old_stat = path.stat()
    inode = (old_stat.st_dev, old_stat.st_ino)
    changed = False
    ready = False
    relative_ready = False
    named = native_history_journal._tree_named_stat
    opened = native_history_journal._before_open_directory
    read = native_history_journal.os.read
    capture = native_history_journal._capture_tree_stat
    stat_only = native_history_journal._tree_stat_only
    relative_parent = native_history_journal._relative_tree_parent

    def mutate() -> None:
        """改变真实名字；参数无，返回无，OS 错误原样传播。"""
        nonlocal changed
        changed = True
        old = path.with_name(path.name + ".displaced")
        path.rename(old)
        if change == "inode":
            if old.is_dir():
                path.mkdir(mode=0o700)
            else:
                path.write_bytes(old.read_bytes())
                path.chmod(0o600)
        elif change == "type":
            if old.is_dir():
                path.write_bytes(b"replacement")
            else:
                path.mkdir(mode=0o700)

    def actual_read(fd: int, count: int) -> bytes:
        """执行真实 read 并在目标 EOF 后武装；参数 fd/count，返回 bytes，OS 错误传播。"""
        nonlocal ready
        result = read(fd, count)
        info = os.fstat(fd)
        if boundary == "file_eof" and not result and (info.st_dev, info.st_ino) == inode:
            ready = True
        return result

    def actual_named(parent: int | None, name: str | Path) -> os.stat_result:
        """在目标已观察名字复核前变更；参数 parent/name，返回真实 stat，错误传播。"""
        if not changed and ready and str(name) == path.name:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (info.st_dev, info.st_ino) == inode:
                mutate()
        return named(parent, name)

    def actual_open(parent: int | None, name: str | Path) -> int | None:
        """已观察子目录在真实 open 前变更；参数 parent/name，返回 fd/None，错误传播。"""
        if (
            (boundary == "directory_open" or (boundary == "relative_parent" and relative_ready))
            and not changed
            and str(name) == path.name
        ):
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (info.st_dev, info.st_ino) == inode:
                mutate()
        return opened(parent, name)

    def actual_capture(
        directory: int,
        relative: str,
        scan_policy: NativeHistoryPolicy,
        evidence: native_history_journal._TreeEvidence,
        *,
        private: bool,
    ) -> None:
        """首遍捕获时武装真实名字变更；参数为扫描上下文，返回无，错误传播。"""
        nonlocal ready
        if boundary in {"capture", "alias"}:
            ready = True
        capture(directory, relative, scan_policy, evidence, private=private)

    def actual_stat_only(
        directory: int, relative: str, scan_policy: NativeHistoryPolicy, evidence: native_history_journal._TreeEvidence
    ) -> None:
        """二遍开始后武装真实名字变更；参数为扫描上下文，返回无，错误传播。"""
        nonlocal ready
        if boundary == "stat_only":
            ready = True
        stat_only(directory, relative, scan_policy, evidence)

    def actual_relative_parent(
        root: int, relative: str, evidence: native_history_journal._TreeEvidence
    ) -> native_history_journal._TreeHandle:
        """配对读取进入父目录时才武装；参数为根/路径/证据，返回真实 handle，错误传播。"""
        nonlocal relative_ready
        relative_ready = True
        return relative_parent(root, relative, evidence)

    monkeypatch.setattr(native_history_journal, "_relative_tree_parent", actual_relative_parent)
    monkeypatch.setattr(native_history_journal, "_tree_named_stat", actual_named)
    monkeypatch.setattr(native_history_journal, "_before_open_directory", actual_open)
    monkeypatch.setattr(native_history_journal.os, "read", actual_read)
    monkeypatch.setattr(native_history_journal, "_capture_tree_stat", actual_capture)
    monkeypatch.setattr(native_history_journal, "_tree_stat_only", actual_stat_only)
    with pytest.raises(NativeHistoryError) as caught:
        store._validate_recovery_evidence(operation, policy)
    assert changed and caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and store._poisoned
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(operation, replace(operation, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    source = io.BytesIO(b"x")
    with pytest.raises(NativeHistoryError) as blocked:
        store.write_metadata_candidate_file(operation.operation_id, operation.prepared_manifest[0], source)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and source.closed


@pytest.mark.parametrize("control", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
@pytest.mark.parametrize(
    "cleanup", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_fix_real_lock_wait_source_owner(
    tmp_path: Path, control: type[BaseException], cleanup: type[BaseException] | None
) -> None:
    """另一线程持真实 RLock，等待中断仍关闭真实源恰一次并保留 BP2 原主控对象。

    Args:
        tmp_path: 独立根。
        control: 等锁时抛出的预建控制对象类型。
        cleanup: 源关闭后的次级错误类型。
    Returns:
        无。
    Raises:
        AssertionError: 线程、source 所有权或 BP2 错误。
    """
    import signal
    import threading
    from types import FrameType

    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    source_path = tmp_path / "owned-source"
    source_path.write_bytes(raw)
    primary = control("real lock wait")
    secondary = cleanup("source cleanup") if cleanup is not None else None

    class Source(io.BufferedReader):
        """包装真实源，仅在真实 close 完成后注入次错。"""

        def __init__(self) -> None:
            """打开真实文件；参数无，返回无，OS 错误传播。"""
            super().__init__(source_path.open("rb"))
            self.closes = 0

        def close(self) -> None:
            """真实关闭后抛次错；参数无，返回无，预建异常原样传播。"""
            self.closes += 1
            super().close()
            if secondary is not None:
                raise secondary

    source = Source()
    held, release = threading.Event(), threading.Event()

    def holder() -> None:
        """持真实 RLock 直到释放；参数无，返回无，异常传播至线程。"""
        with store._lock:
            held.set()
            release.wait(5)

    def alarm(signum: int, frame: FrameType | None) -> None:
        """用真实信号抛预建主控；参数 signal/frame，返回无，主控原样传播。"""
        raise primary

    thread = threading.Thread(target=holder)
    old_handler = signal.getsignal(signal.SIGALRM)
    old_timer = signal.getitimer(signal.ITIMER_REAL)
    thread.start()
    assert held.wait(2)
    try:
        signal.signal(signal.SIGALRM, alarm)
        signal.setitimer(signal.ITIMER_REAL, 0.015)
        with pytest.raises(BaseException) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
        assert caught.value is primary and source.closes == 1 and source.closed
        assert store._poisoned
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
        release.set()
        thread.join(2)
        signal.setitimer(signal.ITIMER_REAL, *old_timer)
        if not source.closed:
            io.BufferedReader.close(source)
    assert not thread.is_alive()


def _fix_r5_declared_fixture(
    tmp_path: Path, layout: str, filename: str
) -> tuple[NativeHistoryJournalStore, NativeHistoryPolicy, NativeHistoryOperationV1, dict[str, bytes], str]:
    """用公开 prepared CAS 声明合法形似 temp 的 final 及独立 note 文件。

    Args:
        tmp_path: 独立根。
        layout: 空串表示顶层，其余为四类布局。
        filename: 当前合法业务 final 名。
    Returns:
        store、P1、prepared operation、真实文件和目标相对路径。
    Raises:
        NativeHistoryError: 公开本地 gate 失败。
    """
    policy = _policy()
    NativeHistoryRecordStore(tmp_path, policy, create_directories=True).publish_policy_once(policy)
    store = NativeHistoryJournalStore(tmp_path, policy, create_directories=True)
    initial = _initial(policy, before=False)
    store.create_operation_once(initial)
    parent = f"{layout}/doc_1/" if layout else ""
    relative = parent + filename
    files = {relative: b"declared final raw", parent + "note": b"independent final"}
    if layout:
        strict_name = "tool_snapshot_meta.json" if layout == "processed" else "meta.json"
        files[parent + strict_name] = _PROCESSED_META if layout == "processed" else _SOURCE_META
    staged = tmp_path / ".dayu" / "repo_batches" / initial.operation_id / initial.ticker
    manifest = _write_portfolio_files(staged, files)
    operation = replace(initial, targets_frozen=True, prepared_manifest=manifest)
    store.replace_operation(initial, operation)
    return store, policy, operation, files, relative


@pytest.mark.parametrize("layout", ["", "filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("filename", [".note.12345678.tmp", ".note.abcdefgh.tmp"])
def test_fix_r5_temp_shaped_final_public_flow(tmp_path: Path, layout: str, filename: str) -> None:
    """合法 final 即使与另一 note 并存也完整流通、幂等且保持原 raw。

    Args:
        tmp_path: 独立根。
        layout: 顶层及四布局。
        filename: 合法 temp 外观名字。
    Returns:
        无。
    Raises:
        AssertionError: final 名字被误判或 raw 未保留。
    """
    store, policy, operation, files, relative = _fix_r5_declared_fixture(tmp_path, layout, filename)
    assert operation.prepared_manifest is not None
    item = next(entry for entry in operation.prepared_manifest if entry.relative_path == relative)
    for _ in range(2):
        source = io.BytesIO(files[relative])
        store.write_metadata_candidate_file(operation.operation_id, item, source)
        assert source.closed
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    fresh._validate_recovery_evidence(operation, policy)
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    fresh.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
    after = replace(operation, after_manifest=operation.prepared_manifest)
    store.replace_operation(operation, after)
    fresh._validate_recovery_evidence(after, policy)
    source = io.BytesIO(files[relative])
    store.write_metadata_candidate_file(operation.operation_id, item, source)
    assert source.closed and not store._poisoned and not fresh._poisoned
    assert fresh.read_operation(operation.operation_id) == after
    root = store._operations / operation.operation_id / "metadata"
    assert all((root / path).read_bytes() == raw for path, raw in files.items())


@pytest.mark.parametrize("filename", ["note", ".note.12345678.tmp"])
@pytest.mark.parametrize("case", ["genuine", "orphan", "wrong_inode", "external_alias", "mode", "symlink"])
def test_fix_r5_alias_evidence_remains_strict(tmp_path: Path, filename: str, case: str) -> None:
    """已声明 final 与真实 owner 双名可消歧，孤立/错 inode/未知 alias 仍拒。

    Args:
        tmp_path: 独立根。
        filename: 普通或 temp 外观业务名。
        case: 实际 alias 证据或损坏。
    Returns:
        无。
    Raises:
        AssertionError: 合法双名被拒或坏 alias 被忽略。
    """
    store, policy, operation, files, relative = _fix_r5_declared_fixture(tmp_path, "filings", filename)
    assert operation.prepared_manifest is not None
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    root = store._operations / operation.operation_id / "metadata"
    final = root / relative
    alias = final.with_name(f".{final.name}.abcdefgh.tmp")
    if case == "orphan":
        alias = final.with_name(".orphan.abcdefgh.tmp")
        alias.write_bytes(b"orphan")
        alias.chmod(0o600)
    elif case == "wrong_inode":
        alias.write_bytes(final.read_bytes())
        alias.chmod(0o600)
    elif case == "external_alias":
        alias = final.with_name("unknown-alias")
        os.link(final, alias)
    elif case == "symlink":
        alias.symlink_to(final.name)
    else:
        os.link(final, alias)
        if case == "mode":
            alias.chmod(0o640)
    fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    if case == "orphan":
        # caller 的 expected tuple 不能把未在实际 prepared/after 声明的 orphan 变成 final。
        orphan = NativeMetadataManifestEntry(
            str(alias.relative_to(root)), alias.stat().st_size, hashlib.sha256(alias.read_bytes()).hexdigest()
        )
        spoof = tuple(
            sorted((*operation.prepared_manifest, orphan), key=lambda item: item.relative_path.encode("utf-8"))
        )
        with pytest.raises(NativeHistoryError) as caught:
            fresh.verify_metadata_candidate_tree(operation.operation_id, spoof)
        assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and fresh._poisoned
        fresh = NativeHistoryJournalStore(tmp_path, policy, create_directories=False)
    if case != "genuine":
        with pytest.raises(NativeHistoryError) as caught:
            fresh.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
        assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD and fresh._poisoned
        assert alias.exists() or alias.is_symlink()
        return
    fresh.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
    fresh._validate_recovery_evidence(operation, policy)
    entry = next(item for item in operation.prepared_manifest if item.relative_path == relative)
    source = io.BytesIO(files[relative])
    store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert source.closed and alias.exists()
    assert final.stat().st_nlink == alias.stat().st_nlink == 2
    assert final.stat().st_ino == alias.stat().st_ino and final.read_bytes() == files[relative]
    after = replace(operation, after_manifest=operation.prepared_manifest)
    store.replace_operation(operation, after)
    fresh._validate_recovery_evidence(after, policy)
    assert not fresh._poisoned and not store._poisoned


@pytest.mark.parametrize("other_written", [False, True])
def test_fix_r5_temp_generation_declared_final_collision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other_written: bool
) -> None:
    """确定性 temp 撞已声明 final 时写入前冲突，既有或尚未写入业务位置均不占用。

    Args:
        tmp_path: 独立根。
        monkeypatch: 固定 owner temp 随机后缀。
        other_written: 另一业务 final 是否已经存在。
    Returns:
        无。
    Raises:
        AssertionError: temp 占用声明位置、覆写或源未关闭。
    """
    store, _, operation, files, relative = _fix_r5_declared_fixture(tmp_path, "filings", ".note.12345678.tmp")
    assert operation.prepared_manifest is not None
    business = next(item for item in operation.prepared_manifest if item.relative_path == relative)
    note = next(item for item in operation.prepared_manifest if item.relative_path.endswith("/note"))
    root = store._operations / operation.operation_id / "metadata"
    if other_written:
        store.write_metadata_candidate_file(operation.operation_id, business, io.BytesIO(files[relative]))
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()} if root.exists() else {}
    journal = (store._operations / f"{operation.operation_id}.json").read_bytes()
    monkeypatch.setattr(native_history_journal, "uuid4", lambda: UUID("12345678-0000-4000-8000-000000000000"))
    source = io.BytesIO(files[note.relative_path])
    with pytest.raises(NativeHistoryError) as caught:
        store.write_metadata_candidate_file(operation.operation_id, note, source)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT and source.closed and not store._poisoned
    observed = (
        {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()} if root.exists() else {}
    )
    assert observed == before and not (root / note.relative_path).exists()
    assert (root / business.relative_path).exists() is other_written
    assert (store._operations / f"{operation.operation_id}.json").read_bytes() == journal


class _FixR4bSource(io.BufferedReader):
    """真实文件源，记录实际 close 尝试并仅在真实关闭后注入次错。"""

    def __init__(self, path: Path, cleanup: BaseException | None) -> None:
        """打开真实源并绑定预建清理次错。

        Args:
            path: 本测试真实文件。
            cleanup: 可空的 close 次错对象。
        Returns:
            无。
        Raises:
            OSError: 真实打开失败。
        """
        super().__init__(path.open("rb"))
        self.close_calls = 0
        self.cleanup = cleanup

    def close(self) -> None:
        """先真实关闭且计数，再传播预建次错。

        Args:
            无。
        Returns:
            无。
        Raises:
            BaseException: 预建次错或真实 close 失败。
        """
        self.close_calls += 1
        super().close()
        if self.cleanup is not None:
            raise self.cleanup


def _fix_r4b_actual_entry_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    primary: BaseException,
    cleanup: BaseException | None,
) -> None:
    """真实 Python call 事件中断初始化/执行/close 入口，核连续 source owner 与 BP2。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅记录真实 os.open，不替换成功或生产锁。
        site: 真实 call 边。
        primary: 原主错对象。
        cleanup: 原清理次错对象。
    Returns:
        无。
    Raises:
        AssertionError: 原对象、单次 close、资源或磁盘状态错误。
    """
    import sys
    from types import FrameType

    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    path = tmp_path / "real-owned-source"
    path.write_bytes(raw)
    source = _FixR4bSource(path, cleanup)
    codes = {
        "executor_entry": NativeHistoryJournalStore._write_metadata_candidate_file_locked.__code__,
        "owner_init": native_history_journal._MetadataSourceOwner.__init__.__code__,
        "executor_init": native_history_journal._TreeHandle.__init__.__code__,
        "owner_close_entry": native_history_journal._MetadataSourceOwner.close.__code__,
    }
    target = codes[site]
    fired = False
    opened_fds: list[int] = []
    real_open = native_history_journal.os.open

    def opened(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录真实已生 fd；参数同 os.open，返回实际 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened_fds.append(fd)
        return fd

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """只在目标真实 call 事件抛一次；参数为 trace 上下文，返回无，主错原样传播。"""
        nonlocal fired
        if event == "call" and frame.f_code is target and not fired:
            fired = True
            raise primary

    journal = (store._operations / f"{operation.operation_id}.json").read_bytes()
    original_trace = sys.gettrace()
    monkeypatch.setattr(native_history_journal.os, "open", opened)
    try:
        sys.settrace(trace)
        with pytest.raises(BaseException) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
    finally:
        sys.settrace(original_trace)
        if not source.closed:
            io.BufferedReader.close(source)
    assert fired and source.closed and source.close_calls == 1
    if native_history_journal._is_control_flow_error(primary):
        assert caught.value is primary
    elif cleanup is not None and native_history_journal._is_control_flow_error(cleanup):
        assert caught.value is cleanup
    else:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is primary
    assert store._poisoned
    assert (store._operations / f"{operation.operation_id}.json").read_bytes() == journal
    assert not (store._operations / operation.operation_id / "metadata" / entry.relative_path).exists()
    for fd in set(opened_fds):
        with pytest.raises(OSError):
            os.fstat(fd)
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(operation, replace(operation, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("site", ["executor_entry", "owner_init", "executor_init", "owner_close_entry"])
@pytest.mark.parametrize("error_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError, OSError])
def test_fix_r4b_real_entry_and_initialization_source_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str, error_type: type[BaseException]
) -> None:
    """四个实际 callee 入口的控制或普通初始化错误均保持源责任连续。

    Args:
        tmp_path: 独立根。
        monkeypatch: 真实 fd 记录。
        site: 入口或初始化边。
        error_type: 原主错类型。
    Returns:
        无。
    Raises:
        AssertionError: 真实资源或错误优先级违约。
    """
    _fix_r4b_actual_entry_failure(tmp_path, monkeypatch, site, error_type("actual entry"), None)


@pytest.mark.parametrize(
    "primary_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError, OSError]
)
@pytest.mark.parametrize(
    "cleanup_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError, OSError]
)
def test_fix_r4b_callee_entry_cleanup_bp2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    primary_type: type[BaseException],
    cleanup_type: type[BaseException],
) -> None:
    """callee 真入口失败后的 raw close 次错遵守 BP2 原对象与单次关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 真实 fd 记录。
        primary_type: 主控或普通错误。
        cleanup_type: close 次生控流或普通错误。
    Returns:
        无。
    Raises:
        AssertionError: 清理覆盖原主控、错误提升或双 close。
    """
    _fix_r4b_actual_entry_failure(
        tmp_path, monkeypatch, "executor_entry", primary_type("actual entry"), cleanup_type("actual cleanup")
    )


@pytest.mark.parametrize("existing", [False, True])
def test_fix_r4b_single_source_close_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    """成功新写或幂等路径真实关闭恰一次，final 发布时源已成功关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 观察真实 link 边。
        existing: 是否已存在同 raw final。
    Returns:
        无。
    Raises:
        AssertionError: 提前发布或重复关闭。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    if existing:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    path = tmp_path / "real-source"
    path.write_bytes(raw)
    source = _FixR4bSource(path, None)
    real_link = native_history_journal.os.link
    publications = 0

    def linked(
        src: str | Path,
        dst: str | Path,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        """真实 link 前核成功 close；参数同 link，返回无，OS 错误传播。"""
        nonlocal publications
        assert source.closed and source.close_calls == 1
        publications += 1
        real_link(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(native_history_journal.os, "link", linked)
    store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert source.closed and source.close_calls == 1 and publications == int(not existing)
    store.verify_metadata_candidate_tree(operation.operation_id, (entry,))
    assert not store._poisoned


@pytest.mark.parametrize("change", ["mode", "content", "inode", "unlink"])
@pytest.mark.parametrize("window", ["compare_eof", "readback_eof", "last_named_check"])
def test_fix_r6_existing_final_real_damage_poison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, window: str
) -> None:
    """公开幂等路径在真实比较/读回/末次身份门发生损坏必须 poison。

    Args:
        tmp_path: 独立根。
        monkeypatch: 只在真实 OS 检查边注入一次真实变更。
        change: 实际文件损坏。
        window: 已观察 final 的检查窗口。
    Returns:
        无。
    Raises:
        AssertionError: 未检测真实损坏或仍允许后续写。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    final = store._operations / operation.operation_id / "metadata" / entry.relative_path
    original = final.stat()
    path = tmp_path / "real-source"
    path.write_bytes(raw)
    source = _FixR4bSource(path, None)
    actual_read = native_history_journal.os.read
    actual_check = native_history_journal._assert_body_unchanged
    eof_count = checks = 0
    changed = False

    def mutate() -> None:
        """真实改变已观察 final；参数无，返回无，OS 错误传播。"""
        nonlocal changed
        changed = True
        if change == "mode":
            final.chmod(0o640)
        elif change == "content":
            final.write_bytes(b"X" * len(raw))
        elif change == "inode":
            final.rename(final.with_name("displaced"))
            final.write_bytes(raw)
            final.chmod(0o600)
        else:
            final.unlink()

    def read(fd: int, count: int) -> bytes:
        """真实 read EOF 返回后注入；参数 fd/count，返回实际 bytes，OS 错误传播。"""
        nonlocal eof_count
        value = actual_read(fd, count)
        info = os.fstat(fd)
        if not value and count == 1 and (info.st_dev, info.st_ino) == (original.st_dev, original.st_ino):
            eof_count += 1
            if not changed and (
                (window == "compare_eof" and eof_count == 1) or (window == "readback_eof" and eof_count == 2)
            ):
                mutate()
        return value

    def check(path: Path, info: os.stat_result, directory: int, *, links: int) -> None:
        """末次 named 复核前变更真实 final；参数同旧 helper，返回无，错误原样传播。"""
        nonlocal checks
        if path == final:
            checks += 1
            if window == "last_named_check" and checks == 3 and not changed:
                mutate()
        actual_check(path, info, directory, links=links)

    journal = (store._operations / f"{operation.operation_id}.json").read_bytes()
    monkeypatch.setattr(native_history_journal.os, "read", read)
    monkeypatch.setattr(native_history_journal, "_assert_body_unchanged", check)
    with pytest.raises(NativeHistoryError) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert changed and source.closed and source.close_calls == 1 and store._poisoned
    if window == "last_named_check" and change == "unlink":
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN
        assert isinstance(caught.value.__cause__, FileNotFoundError)
    else:
        assert caught.value.code in {NativeHistoryErrorCode.INVALID_RECORD, NativeHistoryErrorCode.NOT_FOUND}
    assert (store._operations / f"{operation.operation_id}.json").read_bytes() == journal
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(operation, replace(operation, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    retry = io.BytesIO(raw)
    with pytest.raises(NativeHistoryError) as blocked:
        store.write_metadata_candidate_file(operation.operation_id, entry, retry)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and retry.closed


def test_fix_r6_clean_wrong_source_remains_conflict(tmp_path: Path) -> None:
    """真实 final 未改变时错误 source 保持纯 CONFLICT、单次关闭且可合法停止。

    Args:
        tmp_path: 独立根。
    Returns:
        无。
    Raises:
        AssertionError: 纯输入冲突被错误 poison。
    """
    store, _, operation, raw, entry = _remaining_metadata_fixture(tmp_path)
    store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(raw))
    path = tmp_path / "wrong-source"
    path.write_bytes(b"Z" * len(raw))
    source = _FixR4bSource(path, None)
    with pytest.raises(NativeHistoryError) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT and not store._poisoned
    assert source.closed and source.close_calls == 1
    final = store._operations / operation.operation_id / "metadata" / entry.relative_path
    assert final.read_bytes() == raw
    halted = replace(operation, state=NativeOperationState.HALTED)
    store.replace_operation(operation, halted)
    assert store.read_operation(operation.operation_id) == halted


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("cap", ["files", "bytes"])
@pytest.mark.parametrize("writable", [False, True])
def test_fix_r7_exact_frozen_public_verify_p1(tmp_path: Path, layout: str, cap: str, writable: bool) -> None:
    """公开已冻结 exact after 的历史验证用 P1，且不借 readonly flag 或 caller tuple 充权。

    Args:
        tmp_path: 独立根。
        layout: 四布局。
        cap: P2 收紧维度。
        writable: fresh owner 是否允许写；历史许可只由实际 after 决定。
    Returns:
        无。
    Raises:
        AssertionError: 历史策略、expected 或真实 raw 检查被放宽。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, layout)
    assert operation.prepared_manifest is not None
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    after = replace(operation, after_manifest=operation.prepared_manifest)
    store.replace_operation(operation, after)
    p2 = replace(
        policy,
        policy_id=uuid4(),
        max_metadata_files=1 if cap == "files" else policy.max_metadata_files,
        max_metadata_bytes=1 if cap == "bytes" else policy.max_metadata_bytes,
    )
    fresh = NativeHistoryJournalStore(tmp_path, p2, create_directories=writable)
    assert fresh.read_operation(after.operation_id) == after
    fresh._validate_recovery_evidence(after, policy)
    fresh.verify_metadata_candidate_tree(after.operation_id, operation.prepared_manifest)
    with pytest.raises(NativeHistoryError) as caught:
        fresh.verify_metadata_candidate_tree(after.operation_id, ())
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT and not fresh._poisoned
    assert fresh.read_operation(after.operation_id) == after
    entry = operation.prepared_manifest[0]
    (store._operations / after.operation_id / "metadata" / entry.relative_path).write_bytes(b"tampered")
    with pytest.raises(NativeHistoryError):
        fresh.verify_metadata_candidate_tree(after.operation_id, operation.prepared_manifest)
    assert fresh.read_operation(after.operation_id) == after


@pytest.mark.parametrize("layout", ["filings", "materials", "processed", "filings/.rejections"])
@pytest.mark.parametrize("cap", ["files", "bytes"])
def test_fix_r7_after_null_new_actions_still_min(tmp_path: Path, layout: str, cap: str) -> None:
    """相同 P2 对尚未冻结 after 的公开 verify/file/first-after 仍按 min 拒绝。

    Args:
        tmp_path: 独立根。
        layout: 四布局。
        cap: 当前收紧维度。
    Returns:
        无。
    Raises:
        AssertionError: 新候选或发行绕过 min。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, layout)
    assert operation.prepared_manifest is not None
    for entry in operation.prepared_manifest:
        store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    p2 = replace(
        policy,
        policy_id=uuid4(),
        max_metadata_files=1 if cap == "files" else policy.max_metadata_files,
        max_metadata_bytes=1 if cap == "bytes" else policy.max_metadata_bytes,
    )
    fresh = NativeHistoryJournalStore(tmp_path, p2, create_directories=True)
    fresh._validate_recovery_evidence(operation, policy)
    with pytest.raises(NativeHistoryError) as caught:
        fresh.verify_metadata_candidate_tree(operation.operation_id, operation.prepared_manifest)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not fresh._poisoned
    entry = operation.prepared_manifest[0]
    source = io.BytesIO(files[entry.relative_path])
    with pytest.raises(NativeHistoryError) as caught:
        fresh.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and source.closed and not fresh._poisoned
    with pytest.raises(NativeHistoryError) as caught:
        fresh.replace_operation(operation, replace(operation, after_manifest=operation.prepared_manifest))
    assert caught.value.code is NativeHistoryErrorCode.CAPACITY and not fresh._poisoned
    assert fresh.read_operation(operation.operation_id) == operation


def _fix_r8_fixture(tmp_path: Path, surface: str) -> tuple[
    NativeHistoryJournalStore,
    NativeHistoryPolicy,
    NativeHistoryOperationV1,
    dict[str, bytes],
    NativeHistoryOperationV1,
    tuple[NativeHistoryOperationV1, UUID, NativeReadBudget, NativeReadReservation],
]:
    """公开 metadata 流程加真实 reserve_read issuance；COPIED wire 仅为本地预算输入。

    Args:
        tmp_path: 独立根。
        surface: 真实受测入口。
    Returns:
        store、P1、operation、文件、另一合法 operation、真实预算 reservation 元组。
    Raises:
        NativeHistoryError: 真实本地建立或预留失败。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, "filings")
    assert operation.prepared_manifest is not None
    if surface != "new_writer":
        for entry in operation.prepared_manifest:
            store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    if surface in {"verify", "recovery_frozen"}:
        frozen = replace(operation, after_manifest=operation.prepared_manifest)
        store.replace_operation(operation, frozen)
        operation = frozen
    other = _initial(policy, before=False)
    store.create_operation_once(other)
    budget_operation = _initial(policy, before=False)
    store.create_operation_once(budget_operation)
    target = _target(policy, budget_operation.operation_id, state=NativeTargetState.COPIED)
    budget_operation = replace(budget_operation, targets_frozen=True, prepared_manifest=(), targets=(target,))
    _write_journal(tmp_path, policy, budget_operation)  # synthetic COPIED 不声称远端成功。
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(budget_operation, read_id, target.target_id, None, 3)
    assert len(store._read_issuance) == 1
    return store, policy, operation, files, other, (reserved, read_id, budget, token)


@pytest.mark.parametrize("surface", ["writer", "new_writer", "verify", "recovery_partial", "recovery_frozen"])
@pytest.mark.parametrize("damage", ["malformed", "unlink"])
def test_fix_r8_observed_journal_actual_damage(tmp_path: Path, surface: str, damage: str) -> None:
    """真实末次 helper call 边破坏/删除已观察 journal，清退真实 issuance 并阻断其它 operation。

    Args:
        tmp_path: 独立根。
        surface: 真实公开或私有恢复入口。
        damage: 实际持久破坏方式。
    Returns:
        无。
    Raises:
        AssertionError: ABI、关闭、poison 或后续实际写权限错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, files, other, reservation = _fix_r8_fixture(tmp_path, surface)
    assert operation.prepared_manifest is not None
    entry = operation.prepared_manifest[0]
    journal = store._operations / f"{operation.operation_id}.json"
    original = journal.read_bytes()
    corrupt = b"[" + original[1:]
    path = tmp_path / "owned-source"
    path.write_bytes(files[entry.relative_path])
    source = _FixR4bSource(path, None)
    changed = False
    target = NativeHistoryJournalStore._s4a_same_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """实际 helper 入体前真实变更 journal；参数为 trace 上下文，返回无，OS 错误传播。"""
        nonlocal changed
        if event == "call" and frame.f_code is target and not changed:
            changed = True
            if damage == "malformed":
                journal.write_bytes(corrupt)
            else:
                journal.unlink()

    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(NativeHistoryError) as caught:
            if surface in {"writer", "new_writer"}:
                store.write_metadata_candidate_file(operation.operation_id, entry, source)
            elif surface == "verify":
                assert operation.after_manifest is not None
                store.verify_metadata_candidate_tree(operation.operation_id, operation.after_manifest)
            else:
                store._validate_recovery_evidence(operation, policy)
    finally:
        sys.settrace(old_trace)
        if surface not in {"writer", "new_writer"}:
            io.BufferedReader.close(source)
    expected = NativeHistoryErrorCode.INVALID_RECORD if damage == "malformed" else NativeHistoryErrorCode.NOT_FOUND
    assert changed and caught.value.code is expected and store._poisoned and not store._read_issuance
    if surface in {"writer", "new_writer"}:
        assert source.closed and source.close_calls == 1
    assert (journal.read_bytes() if journal.exists() else None) == (corrupt if damage == "malformed" else None)
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(other, replace(other, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    reserved, read_id, budget, token = reservation
    with pytest.raises(NativeHistoryError) as blocked:
        store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    retry = io.BytesIO(files[entry.relative_path])
    with pytest.raises(NativeHistoryError) as blocked:
        store.write_metadata_candidate_file(other.operation_id, entry, retry)
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and retry.closed


@pytest.mark.parametrize(
    "primary_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "cleanup_type", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_fix_r8_actual_reread_io_cleanup_bp2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    primary_type: type[BaseException],
    cleanup_type: type[BaseException] | None,
) -> None:
    """末次 journal 真实 read 失败及真实 close 次错保持 BP2，所有已生 fd 均关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅代理真实 OS read/open/close。
        primary_type: 实际 journal read 的主错类型。
        cleanup_type: 首次实际 journal fd close 后的次错类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误对象、资源关闭、issuance 或 poison 错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, _, other, _ = _fix_r8_fixture(tmp_path, "verify")
    assert operation.after_manifest is not None
    journal = store._operations / f"{operation.operation_id}.json"
    info = journal.stat()
    original = journal.read_bytes()
    primary = primary_type("actual reread")
    secondary = cleanup_type("actual close") if cleanup_type is not None else None
    active = fired = cleaned = False
    failed_fd: int | None = None
    opened: list[int] = []
    real_open, real_read, real_close = os.open, os.read, os.close
    target = NativeHistoryJournalStore._s4a_same_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """只武装末次真实 helper；参数 trace 上下文，返回无，无新增异常。"""
        nonlocal active
        if event == "call" and frame.f_code is target:
            active = True

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录真实 fd；参数同 open，返回实际 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        return fd

    def read_fd(fd: int, count: int) -> bytes:
        """仅真实末次 journal inode read 抛主错；参数 fd/count，返回实际 bytes，错误传播。"""
        nonlocal fired, failed_fd
        current = os.fstat(fd)
        if active and not fired and (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
            fired, failed_fd = True, fd
            raise primary
        return real_read(fd, count)

    def close_fd(fd: int) -> None:
        """先实际 close 再抛一次次错；参数 fd，返回无，次错原样传播。"""
        nonlocal cleaned
        real_close(fd)
        if fired and fd == failed_fd and not cleaned:
            cleaned = True
            if secondary is not None:
                raise secondary

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(BaseException) as caught:
            store.verify_metadata_candidate_tree(operation.operation_id, operation.after_manifest)
    finally:
        sys.settrace(old_trace)
    assert fired and cleaned and store._poisoned and not store._read_issuance
    if native_history_journal._is_control_flow_error(primary):
        assert caught.value is primary
    elif secondary is not None and native_history_journal._is_control_flow_error(secondary):
        assert caught.value is secondary
    else:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is primary
    for fd in set(opened):
        with pytest.raises(OSError):
            os.fstat(fd)
    assert journal.read_bytes() == original
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(other, replace(other, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert policy == store._current_policy


@pytest.mark.parametrize("surface", ["writer", "verify", "recovery_partial", "recovery_frozen"])
def test_fix_r8_clean_canonical_stale_is_conflict(tmp_path: Path, surface: str) -> None:
    """末次成功读到合法 canonical stale 仍是干净 CONFLICT，真实 issuance 不清退。

    Args:
        tmp_path: 独立根。
        surface: 真实入口。
    Returns:
        无。
    Raises:
        AssertionError: 合法 stale 被误 poison。
    """
    import sys
    from types import FrameType

    store, policy, operation, files, _, _ = _fix_r8_fixture(tmp_path, surface)
    assert operation.prepared_manifest is not None
    journal = store._operations / f"{operation.operation_id}.json"
    stale = replace(operation, state=NativeOperationState.HALTED)
    stale_raw = encode_native_operation(stale, policy)
    changed = False
    target = NativeHistoryJournalStore._s4a_same_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """实际 helper 入体前写合法 stale；参数 trace 上下文，返回无，OS 错误传播。"""
        nonlocal changed
        if event == "call" and frame.f_code is target and not changed:
            changed = True
            journal.write_bytes(stale_raw)

    source = io.BytesIO(files[operation.prepared_manifest[0].relative_path])
    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(NativeHistoryError) as caught:
            if surface == "writer":
                store.write_metadata_candidate_file(operation.operation_id, operation.prepared_manifest[0], source)
            elif surface == "verify":
                assert operation.after_manifest is not None
                store.verify_metadata_candidate_tree(operation.operation_id, operation.after_manifest)
            else:
                store._validate_recovery_evidence(operation, policy)
    finally:
        sys.settrace(old_trace)
        if surface != "writer":
            source.close()
    assert changed and caught.value.code is NativeHistoryErrorCode.CONFLICT and not store._poisoned
    assert len(store._read_issuance) == 1 and source.closed and journal.read_bytes() == stale_raw


@pytest.mark.parametrize("surface", ["writer", "verify", "recovery"])
def test_fix_r8_initial_missing_is_clean_not_found(tmp_path: Path, surface: str) -> None:
    """从未存在的 operation 初始缺席不进入已观察复验 poison 语义。

    Args:
        tmp_path: 独立根。
        surface: 初始入口。
    Returns:
        无。
    Raises:
        AssertionError: 初始 NOT_FOUND 被放大成不确定性。
    """
    store, policy, _, raw, entry = _remaining_metadata_fixture(tmp_path)
    missing = _initial(policy, before=False)
    source = io.BytesIO(raw)
    with pytest.raises(NativeHistoryError) as caught:
        if surface == "writer":
            store.write_metadata_candidate_file(missing.operation_id, entry, source)
        elif surface == "verify":
            store.verify_metadata_candidate_tree(missing.operation_id, ())
        else:
            store._validate_recovery_evidence(missing, policy)
    if surface != "writer":
        source.close()
    assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND and not store._poisoned and source.closed


def _fix_r9_fixture(tmp_path: Path, transition: str) -> tuple[
    NativeHistoryJournalStore,
    NativeHistoryPolicy,
    NativeHistoryOperationV1,
    NativeHistoryOperationV1,
    tuple[NativeHistoryOperationV1, UUID, NativeReadBudget, NativeReadReservation],
]:
    """建立三根真实 G3 门及另一 ticker 的真实旧 ref reservation。

    Args:
        tmp_path: 独立根。
        transition: MC_DONE、MC_CP 或 CP_DONE。
    Returns:
        store、P1、synthetic 本地终态门输入、另一 operation 和真实旧 ref 预算。
    Raises:
        NativeHistoryError: 真实建立或 reserve 失败。
    """
    import shutil

    store, policy, operation, _ = _fix_metadata_layout_fixture(tmp_path, "filings")
    other = _initial(policy, before=False)
    store.create_operation_once(other)
    refop = replace(_initial(policy, before=False), ticker="XYZ")
    target = _target(policy, refop.operation_id, state=NativeTargetState.READ_VERIFIED)
    assert target.record_candidate is not None
    record = replace(target.record_candidate, final_key="XYZ/filings/doc_1/report.pdf")
    reference = store._records.publish_record_once(record)
    payload: dict[str, JsonValue] = {
        "files": [
            {
                "name": "report.pdf",
                "uri": f"s3://{policy.bucket}/{record.final_key}",
                "native_history": native_history_journal._reference_json(reference),
                "size": 3,
                "sha256": _BODY_HASH,
                "content_type": "application/pdf",
            }
        ]
    }
    manifest = _write_portfolio_files(
        tmp_path / "portfolio" / "XYZ", {"filings/doc_1/meta.json": _json_bytes(payload), "registry.json": b"[]"}
    )
    refop = replace(refop, before_target_exists=True, before_manifest=manifest)
    store.create_operation_once(refop)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(refop, read_id, None, reference, 3)
    assert len(store._read_issuance) == 1
    state = NativeOperationState.CLEANUP_PENDING if transition == "CP_DONE" else NativeOperationState.METADATA_COMMITTED
    operation = replace(operation, state=state, prepared_manifest=(), after_manifest=())
    _write_journal(tmp_path, policy, operation)  # synthetic MC/CP 仅测试本地 G3 门，不声称物理提交。
    roots = (
        store._operations / operation.operation_id,
        tmp_path / ".dayu" / "repo_batches" / operation.operation_id,
        tmp_path / ".dayu" / "repo_backups" / f"{operation.ticker}.bak.{operation.operation_id}",
    )
    for root in roots:
        root.parent.mkdir(parents=True, exist_ok=True)
        if root.exists():
            shutil.rmtree(root)
    if transition == "MC_CP":
        roots[0].mkdir(mode=0o700)
    return store, policy, operation, other, (reserved, read_id, budget, token)


@pytest.mark.parametrize("transition", ["MC_DONE", "MC_CP", "CP_DONE"])
@pytest.mark.parametrize("damage", ["malformed", "unlink", "stale"])
def test_fix_r9_g3_actual_reread_damage_and_clean_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transition: str, damage: str
) -> None:
    """三条真实 G3 CAS 重读损坏清退真实旧 ref；合法 stale 保留可用性。

    Args:
        tmp_path: 独立根。
        monkeypatch: 代理实际 open/close 记录资源。
        transition: 本地 G3 边。
        damage: 实际 malformed、unlink 或 canonical stale。
    Returns:
        无。
    Raises:
        AssertionError: ABI、写权、issuance、现场或实际 fd 关闭错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, other, reservation = _fix_r9_fixture(tmp_path, transition)
    journal = store._operations / f"{operation.operation_id}.json"
    original = journal.read_bytes()
    stale = encode_native_operation(replace(operation, state=NativeOperationState.DONE), policy)
    expected_raw = b"[" + original[1:] if damage == "malformed" else stale if damage == "stale" else None
    changed = False
    observed_parents: set[str] = set()
    opened: list[int] = []
    real_open, real_close = os.open, os.close
    target = NativeHistoryJournalStore._reread_observed_journal.__code__
    caller = NativeHistoryJournalStore._local_cleanup_absent.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """只在 G3 共享 reader 真实入体前改变现场；参数 trace 上下文，返回无，OS 错误传播。"""
        nonlocal changed
        if event == "call" and frame.f_code is target and frame.f_back is not None and frame.f_back.f_code is caller:
            assert not changed
            changed = True
            if expected_raw is None:
                journal.unlink()
            else:
                journal.write_bytes(expected_raw)

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录实际 fd 和固定父根；参数同 open，返回实际 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        observed_parents.add(str(name))
        return fd

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(NativeHistoryError) as caught:
            next_state = NativeOperationState.CLEANUP_PENDING if transition == "MC_CP" else NativeOperationState.DONE
            store.replace_operation(operation, replace(operation, state=next_state))
    finally:
        sys.settrace(old_trace)
    assert changed and {"operations", "repo_batches", "repo_backups"} <= observed_parents
    for fd in set(opened):
        with pytest.raises(OSError):
            os.fstat(fd)
    assert (journal.read_bytes() if journal.exists() else None) == expected_raw
    reserved, read_id, budget, token = reservation
    halted = replace(other, state=NativeOperationState.HALTED)
    if damage == "stale":
        assert caught.value.code is NativeHistoryErrorCode.CONFLICT and not store._poisoned
        assert len(store._read_issuance) == 1
        store.replace_operation(other, halted)
        assert store.read_operation(other.operation_id) == halted
        completed = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
        assert store.read_operation(reserved.operation_id) == completed and not store._read_issuance
    else:
        expected = NativeHistoryErrorCode.INVALID_RECORD if damage == "malformed" else NativeHistoryErrorCode.NOT_FOUND
        assert caught.value.code is expected and store._poisoned and not store._read_issuance
        with pytest.raises(NativeHistoryError) as blocked:
            store.replace_operation(other, halted)
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
        with pytest.raises(NativeHistoryError) as blocked:
            store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
        source = io.BytesIO(b"abc")
        with pytest.raises(NativeHistoryError) as blocked:
            store.write_metadata_candidate_file(other.operation_id, _manifest()[0], source)
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and source.closed
    assert real_close is os.close


@pytest.mark.parametrize("transition", ["MC_DONE", "MC_CP", "CP_DONE"])
@pytest.mark.parametrize(
    "primary_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "cleanup_type", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_fix_r9_g3_actual_reread_io_cleanup_bp2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    transition: str,
    primary_type: type[BaseException],
    cleanup_type: type[BaseException] | None,
) -> None:
    """末次 journal 真实 read 失败及真实 close 次错保持 BP2，所有已生 fd 均关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅代理真实 OS read/open/close。
        transition: 真实 G3 本地门。
        primary_type: 实际 journal read 的主错类型。
        cleanup_type: 首次实际 journal fd close 后的次错类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误对象、资源关闭、issuance 或 poison 错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, other, _ = _fix_r9_fixture(tmp_path, transition)
    assert operation.after_manifest is not None
    journal = store._operations / f"{operation.operation_id}.json"
    info = journal.stat()
    original = journal.read_bytes()
    primary = primary_type("actual reread")
    secondary = cleanup_type("actual close") if cleanup_type is not None else None
    active = fired = cleaned = False
    failed_fd: int | None = None
    opened: list[int] = []
    real_open, real_read, real_close = os.open, os.read, os.close
    target = NativeHistoryJournalStore._reread_observed_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """只武装末次真实 helper；参数 trace 上下文，返回无，无新增异常。"""
        nonlocal active
        if event == "call" and frame.f_code is target:
            active = True

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录真实 fd；参数同 open，返回实际 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        return fd

    def read_fd(fd: int, count: int) -> bytes:
        """仅真实末次 journal inode read 抛主错；参数 fd/count，返回实际 bytes，错误传播。"""
        nonlocal fired, failed_fd
        current = os.fstat(fd)
        if active and not fired and (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
            fired, failed_fd = True, fd
            raise primary
        return real_read(fd, count)

    def close_fd(fd: int) -> None:
        """先实际 close 再抛一次次错；参数 fd，返回无，次错原样传播。"""
        nonlocal cleaned
        real_close(fd)
        if fired and fd == failed_fd and not cleaned:
            cleaned = True
            if secondary is not None:
                raise secondary

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(BaseException) as caught:
            next_state = NativeOperationState.CLEANUP_PENDING if transition == "MC_CP" else NativeOperationState.DONE
            store.replace_operation(operation, replace(operation, state=next_state))
    finally:
        sys.settrace(old_trace)
    assert fired and cleaned and store._poisoned and not store._read_issuance
    if native_history_journal._is_control_flow_error(primary):
        assert caught.value is primary
    elif secondary is not None and native_history_journal._is_control_flow_error(secondary):
        assert caught.value is secondary
    else:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is primary
    for fd in set(opened):
        with pytest.raises(OSError):
            os.fstat(fd)
    assert journal.read_bytes() == original
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(other, replace(other, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert policy == store._current_policy


@pytest.mark.parametrize("transition", ["MC_DONE", "MC_CP", "CP_DONE"])
def test_fix_r9_g3_initial_missing_remains_clean(tmp_path: Path, transition: str) -> None:
    """G3 首读从未存在的 journal 仍为 NOT_FOUND，真实旧 ref issuance 可正常完成。

    Args:
        tmp_path: 独立根。
        transition: G3 本地门。
    Returns:
        无。
    Raises:
        AssertionError: 初始缺席误 poison 或误退役 issuance。
    """
    store, _, operation, other, reservation = _fix_r9_fixture(tmp_path, transition)
    missing = replace(operation, operation_id=uuid4().hex)
    next_state = NativeOperationState.CLEANUP_PENDING if transition == "MC_CP" else NativeOperationState.DONE
    with pytest.raises(NativeHistoryError) as caught:
        store.replace_operation(missing, replace(missing, state=next_state))
    assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND and not store._poisoned
    assert len(store._read_issuance) == 1
    halted = replace(other, state=NativeOperationState.HALTED)
    store.replace_operation(other, halted)
    assert store.read_operation(other.operation_id) == halted
    reserved, read_id, budget, token = reservation
    completed = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert store.read_operation(reserved.operation_id) == completed and not store._read_issuance


def _fix_r10_fixture(tmp_path: Path, surface: str) -> tuple[
    NativeHistoryJournalStore,
    NativeHistoryPolicy,
    NativeHistoryOperationV1,
    NativeHistoryOperationV1,
    dict[str, bytes],
    tuple[NativeHistoryOperationV1, UUID, NativeReadBudget, NativeReadReservation],
]:
    """建立真实 writer prepared/candidate 与独立 XYZ 旧 ref reservation。

    Args:
        tmp_path: 独立根。
        surface: existing、new 或 frozen writer。
    Returns:
        store、P1、prepared/after 快照、另一 operation、文件和真实旧 ref 预算。
    Raises:
        NativeHistoryError: 真实建立或 reserve 失败。
    """
    store, policy, operation, files = _fix_metadata_layout_fixture(tmp_path, "filings")
    other = _initial(policy, before=False)
    store.create_operation_once(other)
    refop = replace(_initial(policy, before=False), ticker="XYZ")
    target = _target(policy, refop.operation_id, state=NativeTargetState.READ_VERIFIED)
    assert target.record_candidate is not None
    record = replace(target.record_candidate, final_key="XYZ/filings/doc_1/report.pdf")
    reference = store._records.publish_record_once(record)
    payload: dict[str, JsonValue] = {
        "files": [
            {
                "name": "report.pdf",
                "uri": f"s3://{policy.bucket}/{record.final_key}",
                "native_history": native_history_journal._reference_json(reference),
                "size": 3,
                "sha256": _BODY_HASH,
                "content_type": "application/pdf",
            }
        ]
    }
    manifest = _write_portfolio_files(
        tmp_path / "portfolio" / "XYZ", {"filings/doc_1/meta.json": _json_bytes(payload), "registry.json": b"[]"}
    )
    refop = replace(refop, before_target_exists=True, before_manifest=manifest)
    store.create_operation_once(refop)
    read_id = uuid4()
    reserved, budget, token = store.reserve_read(refop, read_id, None, reference, 3)
    assert len(store._read_issuance) == 1
    assert operation.prepared_manifest is not None
    if surface != "new":
        for entry in operation.prepared_manifest:
            store.write_metadata_candidate_file(operation.operation_id, entry, io.BytesIO(files[entry.relative_path]))
    if surface == "frozen":
        frozen = replace(operation, after_manifest=operation.prepared_manifest)
        store.replace_operation(operation, frozen)
        operation = frozen
    return store, policy, operation, other, files, (reserved, read_id, budget, token)


@pytest.mark.parametrize(
    "surface,window", [("existing", "freeze"), ("new", "freeze"), ("frozen", "freeze"), ("frozen", "body")]
)
@pytest.mark.parametrize("damage", ["unlink", "malformed", "stale"])
def test_fix_r10_actual_first_read_then_damage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, surface: str, window: str, damage: str
) -> None:
    """首次真实读已返回后变更现场；保留的实际末次 reader 检出并清退写权。

    Args:
        tmp_path: 独立根。
        monkeypatch: 记录真实 open/close。
        surface: 已有、新文件或 after 已冻 writer。
        window: 首读返回或 snapshot 正文入体。
        damage: 实际缺席、malformed 或 canonical stale。
    Returns:
        无。
    Raises:
        AssertionError: 实际读取、ABI、ownership、发行或持久对照错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, other, files, reservation = _fix_r10_fixture(tmp_path, surface)
    assert operation.prepared_manifest is not None
    entry = operation.prepared_manifest[0]
    journal = store._operations / f"{operation.operation_id}.json"
    raw = journal.read_bytes()
    stale_raw = encode_native_operation(replace(operation, state=NativeOperationState.HALTED), policy)
    expected_raw = None if damage == "unlink" else b"[" + raw[1:] if damage == "malformed" else stale_raw
    path = tmp_path / "source"
    path.write_bytes(files[entry.relative_path])
    source = _FixR4bSource(path, None)
    first_return = changed = late_read = False
    opened: list[int] = []
    real_open = os.open
    first = NativeHistoryJournalStore._operation_with_original_policy.__code__
    caller = NativeHistoryJournalStore._write_metadata_candidate_file_locked.__code__
    body = NativeHistoryJournalStore._validate_recovery_snapshot.__code__
    shared = NativeHistoryJournalStore._reread_observed_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """实际首读正常 return 后才变更；参数 trace 上下文，返回无，OS 错误传播。"""
        nonlocal first_return, changed, late_read
        if event == "return" and frame.f_code is first and frame.f_back is not None and frame.f_back.f_code is caller:
            assert not first_return
            first_return = True
            if window != "freeze":
                return
        elif event == "call" and frame.f_code is body and window == "body":
            assert first_return
        elif event == "call" and frame.f_code is shared and changed:
            late_read = True
            return
        else:
            return
        assert not changed
        changed = True
        if expected_raw is None:
            journal.unlink()
        else:
            journal.write_bytes(expected_raw)

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录真实 fd；参数同 open，返回 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        return fd

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    old_trace = sys.getprofile()
    try:
        sys.setprofile(trace)
        with pytest.raises(NativeHistoryError) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
    finally:
        sys.setprofile(old_trace)
    assert first_return and changed and late_read and source.closed and source.close_calls == 1
    for fd in set(opened):
        with pytest.raises(OSError):
            os.fstat(fd)
    assert (journal.read_bytes() if journal.exists() else None) == expected_raw
    expected = {
        "unlink": NativeHistoryErrorCode.NOT_FOUND,
        "malformed": NativeHistoryErrorCode.INVALID_RECORD,
        "stale": NativeHistoryErrorCode.CONFLICT,
    }[damage]
    assert caught.value.code is expected
    # 新文件在发现 stale 前已开始真实写入，既有 uncertainty 规则不能放宽。
    poisoned = damage != "stale" or surface == "new"
    assert store._poisoned is poisoned and len(store._read_issuance) == (0 if poisoned else 1)
    reserved, read_id, budget, token = reservation
    halted = replace(other, state=NativeOperationState.HALTED)
    if poisoned:
        with pytest.raises(NativeHistoryError) as blocked:
            store.replace_operation(other, halted)
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
        with pytest.raises(NativeHistoryError) as blocked:
            store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
        retry = io.BytesIO(b"abc")
        with pytest.raises(NativeHistoryError) as blocked:
            store.write_metadata_candidate_file(other.operation_id, entry, retry)
        assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED and retry.closed
    else:
        store.replace_operation(other, halted)
        assert store.read_operation(other.operation_id) == halted
        completed = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
        assert store.read_operation(reserved.operation_id) == completed and not store._read_issuance


@pytest.mark.parametrize("surface", ["existing", "frozen"])
@pytest.mark.parametrize(
    "primary_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "cleanup_type", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_fix_r10_writer_actual_reread_io_cleanup_bp2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    surface: str,
    primary_type: type[BaseException],
    cleanup_type: type[BaseException] | None,
) -> None:
    """末次 journal 真实 read 失败及真实 close 次错保持 BP2，所有已生 fd 均关闭。

    Args:
        tmp_path: 独立根。
        monkeypatch: 仅代理真实 OS read/open/close。
        surface: 实际 writer 路由。
        primary_type: 实际 journal read 的主错类型。
        cleanup_type: 首次实际 journal fd close 后的次错类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误对象、资源关闭、issuance 或 poison 错误。
    """
    import sys
    from types import FrameType

    store, policy, operation, other, files, _ = _fix_r10_fixture(tmp_path, surface)
    assert operation.prepared_manifest is not None
    entry = operation.prepared_manifest[0]
    source_path = tmp_path / "source"
    source_path.write_bytes(files[entry.relative_path])
    source = _FixR4bSource(source_path, None)
    journal = store._operations / f"{operation.operation_id}.json"
    info = journal.stat()
    original = journal.read_bytes()
    primary = primary_type("actual reread")
    secondary = cleanup_type("actual close") if cleanup_type is not None else None
    active = fired = cleaned = False
    failed_fd: int | None = None
    opened: list[int] = []
    real_open, real_read, real_close = os.open, os.read, os.close
    target = NativeHistoryJournalStore._s4a_same_journal.__code__

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """只武装末次真实 helper；参数 trace 上下文，返回无，无新增异常。"""
        nonlocal active
        if event == "call" and frame.f_code is target:
            active = True

    def open_fd(name: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """记录真实 fd；参数同 open，返回实际 fd，OS 错误传播。"""
        fd = real_open(name, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        return fd

    def read_fd(fd: int, count: int) -> bytes:
        """仅真实末次 journal inode read 抛主错；参数 fd/count，返回实际 bytes，错误传播。"""
        nonlocal fired, failed_fd
        current = os.fstat(fd)
        if active and not fired and (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
            fired, failed_fd = True, fd
            raise primary
        return real_read(fd, count)

    def close_fd(fd: int) -> None:
        """先实际 close 再抛一次次错；参数 fd，返回无，次错原样传播。"""
        nonlocal cleaned
        real_close(fd)
        if fired and fd == failed_fd and not cleaned:
            cleaned = True
            if secondary is not None:
                raise secondary

    monkeypatch.setattr(native_history_journal.os, "open", open_fd)
    monkeypatch.setattr(native_history_journal.os, "read", read_fd)
    monkeypatch.setattr(native_history_journal.os, "close", close_fd)
    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(BaseException) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
    finally:
        sys.settrace(old_trace)
    assert fired and cleaned and store._poisoned and not store._read_issuance
    assert source.closed and source.close_calls == 1
    if native_history_journal._is_control_flow_error(primary):
        assert caught.value is primary
    elif secondary is not None and native_history_journal._is_control_flow_error(secondary):
        assert caught.value is secondary
    else:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is primary
    for fd in set(opened):
        with pytest.raises(OSError):
            os.fstat(fd)
    assert journal.read_bytes() == original
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(other, replace(other, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED
    assert policy == store._current_policy


@pytest.mark.parametrize("site", ["freeze", "body"])
@pytest.mark.parametrize(
    "primary_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "cleanup_type", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_fix_r10_helper_entry_continuous_source_bp2(
    tmp_path: Path, site: str, primary_type: type[BaseException], cleanup_type: type[BaseException] | None
) -> None:
    """两个真实新 callee 入体前抛主错，source 仍连续拥有并恰一次真实 close。

    Args:
        tmp_path: 独立根。
        site: 零 I/O freeze 或含实际证据 I/O 的 snapshot 正文。
        primary_type: 主错类型。
        cleanup_type: source 真实关闭后的次错。
    Returns:
        无。
    Raises:
        AssertionError: 错误对象、BP2、source 关闭或 poison 错误。
    """
    import sys
    from types import FrameType

    store, _, operation, other, files, _ = _fix_r10_fixture(tmp_path, "frozen" if site == "body" else "existing")
    assert operation.prepared_manifest is not None
    entry = operation.prepared_manifest[0]
    path = tmp_path / "source"
    path.write_bytes(files[entry.relative_path])
    primary = primary_type("callee entry")
    secondary = cleanup_type("source close") if cleanup_type is not None else None
    source = _FixR4bSource(path, secondary)
    target = (
        NativeHistoryJournalStore._freeze_observed_s4a_context
        if site == "freeze"
        else NativeHistoryJournalStore._validate_recovery_snapshot
    ).__code__
    fired = False

    def trace(frame: FrameType, event: str, argument: JsonValue) -> None:
        """在真实 call 事件抛原主错；参数 trace 上下文，返回无，主错原样传播。"""
        nonlocal fired
        if event == "call" and frame.f_code is target and not fired:
            fired = True
            raise primary

    old_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(BaseException) as caught:
            store.write_metadata_candidate_file(operation.operation_id, entry, source)
    finally:
        sys.settrace(old_trace)
    assert fired and source.closed and source.close_calls == 1 and store._poisoned and not store._read_issuance
    if native_history_journal._is_control_flow_error(primary):
        assert caught.value is primary
    elif secondary is not None and native_history_journal._is_control_flow_error(secondary):
        assert caught.value is secondary
    else:
        assert isinstance(caught.value, NativeHistoryError)
        assert caught.value.code is NativeHistoryErrorCode.OUTCOME_UNKNOWN and caught.value.__cause__ is primary
    with pytest.raises(NativeHistoryError) as blocked:
        store.replace_operation(other, replace(other, state=NativeOperationState.HALTED))
    assert blocked.value.code is NativeHistoryErrorCode.MIGRATION_REQUIRED


@pytest.mark.parametrize("surface", ["writer", "publish", "verify", "partial", "frozen"])
def test_fix_r10_initial_missing_remains_clean(tmp_path: Path, surface: str) -> None:
    """真正独立初始准入不存在时保持 clean NOT_FOUND，原真实旧 ref 可完成。

    Args:
        tmp_path: 独立根。
        surface: 公开入口或独立恢复诊断。
    Returns:
        无。
    Raises:
        AssertionError: 初始缺席被误 poison。
    """
    store, policy, operation, other, files, reservation = _fix_r10_fixture(
        tmp_path, "frozen" if surface == "frozen" else "existing"
    )
    assert operation.prepared_manifest is not None
    missing = replace(operation, operation_id=uuid4().hex)
    entry = operation.prepared_manifest[0]
    source = io.BytesIO(files[entry.relative_path])
    with pytest.raises(NativeHistoryError) as caught:
        if surface == "writer":
            store.write_metadata_candidate_file(missing.operation_id, entry, source)
        elif surface == "publish":
            store.publish_record_and_advance(missing, uuid4())
        elif surface == "verify":
            store.verify_metadata_candidate_tree(missing.operation_id, operation.prepared_manifest)
        else:
            store._validate_recovery_evidence(missing, policy)
    if surface != "writer":
        source.close()
    assert caught.value.code is NativeHistoryErrorCode.NOT_FOUND and not store._poisoned and source.closed
    assert len(store._read_issuance) == 1
    halted = replace(other, state=NativeOperationState.HALTED)
    store.replace_operation(other, halted)
    assert store.read_operation(other.operation_id) == halted
    reserved, read_id, budget, token = reservation
    completed = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert store.read_operation(reserved.operation_id) == completed and not store._read_issuance


@pytest.mark.parametrize("surface", ["existing", "frozen"])
def test_fix_r10_clean_wrong_source_preserves_real_issuance(tmp_path: Path, surface: str) -> None:
    """结构修复后已有 final 的纯 wrong source 仍 clean CONFLICT，原旧 ref 可真实完成。

    Args:
        tmp_path: 独立根。
        surface: after-null 或 after-frozen 的已有 final。
    Returns:
        无。
    Raises:
        AssertionError: 纯 source 冲突被误 poison 或持久内容变化。
    """
    store, _, operation, other, files, reservation = _fix_r10_fixture(tmp_path, surface)
    assert operation.prepared_manifest is not None
    entry = operation.prepared_manifest[0]
    journal = store._operations / f"{operation.operation_id}.json"
    original = journal.read_bytes()
    final = store._operations / operation.operation_id / "metadata" / entry.relative_path
    before = final.read_bytes()
    path = tmp_path / "source"
    path.write_bytes(b"Z" * len(files[entry.relative_path]))
    source = _FixR4bSource(path, None)
    with pytest.raises(NativeHistoryError) as caught:
        store.write_metadata_candidate_file(operation.operation_id, entry, source)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT and not store._poisoned
    assert source.closed and source.close_calls == 1 and len(store._read_issuance) == 1
    assert journal.read_bytes() == original and final.read_bytes() == before
    halted = replace(other, state=NativeOperationState.HALTED)
    store.replace_operation(other, halted)
    assert store.read_operation(other.operation_id) == halted
    reserved, read_id, budget, token = reservation
    completed = store.complete_read_after_success(reserved, read_id, budget, token, b"abc")
    assert store.read_operation(reserved.operation_id) == completed and not store._read_issuance


def test_s4b_fs_owner_constructor_is_zero_io(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """构造仅绑定workspace，尚未出生FD或目录。参数：独立根与替换器。返回：无。异常：断言失败。"""
    calls: list[str] = []

    def forbidden_open(path: Path | str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """拒绝构造阶段IO。参数：原open参数。返回：无。异常：断言错误。"""
        calls.append(str(path))
        raise AssertionError("constructor performed IO")

    monkeypatch.setattr(os, "open", forbidden_open)
    root = tmp_path / "not-created"
    owner = _NativeFsOwner(root)
    assert owner.workspace == root and owner.clean and not owner.blocked
    assert not calls and not root.exists()
    owner.finish()
    assert not calls


def test_s4b_fs_owner_actual_write_read_sync_and_unanchored_rename(tmp_path: Path) -> None:
    """实际相对FD写读同步和未扫描目录rename正常完成。参数：独立根。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "source").mkdir()
    (root / "source" / "before").write_bytes(b"before")
    owner = _NativeFsOwner(root)
    try:
        owner.rename(root / "source", root / "destination")
        owner.write(root / "destination" / "nested" / "meta.json", b'{"a":1}')
        assert owner.read(root / "destination" / "nested" / "meta.json", 7) == b'{"a":1}'
        owner.sync(root / "destination")
        assert not (root / "source").exists()
        assert (root / "destination" / "before").read_bytes() == b"before"
        assert not owner.clean
    finally:
        owner.finish()
    assert owner.clean and not owner.blocked
    owner.finish()


def test_s4b_fs_owner_manifest_then_rename_keeps_actual_directory_anchors(tmp_path: Path) -> None:
    """已扫描的真实树rename后仍以新名字验证固定目录。参数：独立根。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    source, destination = root / "source", root / "destination"
    (source / "nested").mkdir(parents=True)
    (source / "nested" / "meta.json").write_bytes(b"metadata")
    owner = _NativeFsOwner(root)
    try:
        before = _native_tree_manifest(source, max_files=8, max_bytes=100, owner=owner)
        owner.rename(source, destination)
        assert _native_tree_manifest(destination, max_files=8, max_bytes=100, owner=owner) == before
        owner.write(destination / "nested" / "next.json", b"next")
        assert owner.read(destination / "nested" / "next.json", 4) == b"next"
    finally:
        owner.finish()
    assert owner.clean and not source.exists()


@pytest.mark.parametrize("error_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_s4b_fs_owner_real_close_then_error_is_never_retried_and_other_fds_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException]
) -> None:
    """真实close成功后抛错只尝试一次，其余bornFD仍实际关闭。参数：根、替换器及错误。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    (root / "parent" / "child").mkdir(parents=True)
    owner = _NativeFsOwner(root)
    owner.directory(root / "parent" / "child")
    descriptors = tuple(slot.descriptor for slot in owner._slots if slot.descriptor is not None)
    calls: list[int] = []
    original_close = os.close
    failure = error_type("real close returned then failed")
    target = descriptors[-1]

    def close_then_fail(descriptor: int) -> None:
        """先真实close，目标FD再抛原错误。参数：实际FD。返回：无。异常：原注入对象。"""
        calls.append(descriptor)
        original_close(descriptor)
        if descriptor == target:
            raise failure

    with monkeypatch.context() as patcher:
        patcher.setattr(os, "close", close_then_fail)
        with pytest.raises(error_type) as caught:
            owner.finish()
        assert caught.value is failure and owner.blocked and not owner.clean
        assert set(calls) == set(descriptors) and len(calls) == len(descriptors)
        for descriptor in descriptors:
            with pytest.raises(OSError):
                os.fstat(descriptor)
        before = tuple(calls)
        with pytest.raises(NativeHistoryError):
            owner.finish()
        assert tuple(calls) == before
    assert all(slot.attempted for slot in owner._slots)


@pytest.mark.parametrize("error_type", [KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
def test_s4b_fs_owner_finish_preserves_first_control_and_closes_all_real_fds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException]
) -> None:
    """普通关闭错不能覆盖首个control原实例，后续FD继续收口。参数：根、替换器及control。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    (root / "parent" / "child").mkdir(parents=True)
    owner = _NativeFsOwner(root)
    owner.directory(root / "parent" / "child")
    descriptors = tuple(slot.descriptor for slot in owner._slots if slot.descriptor is not None)
    ordinary, control = OSError("first ordinary"), error_type("first control")
    original_close = os.close
    calls: list[int] = []

    def close_with_errors(descriptor: int) -> None:
        """实际close后按出生次序注入错误。参数：FD。返回：无。异常：普通或control原实例。"""
        calls.append(descriptor)
        original_close(descriptor)
        if descriptor == descriptors[-1]:
            raise ordinary
        if descriptor == descriptors[-2]:
            raise control
        raise OSError("later ordinary")

    with monkeypatch.context() as patcher:
        patcher.setattr(os, "close", close_with_errors)
        with pytest.raises(error_type) as caught:
            owner.finish()
        assert caught.value is control
    assert tuple(calls) == tuple(reversed(descriptors)) and owner.blocked and not owner.clean
    for descriptor in descriptors:
        with pytest.raises(OSError):
            os.fstat(descriptor)


@pytest.mark.parametrize("replacement", ["root", "ancestor"])
@pytest.mark.parametrize("action", ["read", "write", "sync", "rename"])
def test_s4b_fs_owner_rejects_root_or_ancestor_symlink_replacement_before_mutation(
    tmp_path: Path, replacement: str, action: str
) -> None:
    """已锚定根或祖先换成symlink时拒绝后续IO且不改外部树。参数：根、替换点和入口。返回：无。异常：断言失败。"""
    root, outside = tmp_path / "workspace", tmp_path / "outside"
    leaf = root / "ancestor" / "leaf"
    leaf.mkdir(parents=True)
    (outside / "ancestor" / "leaf").mkdir(parents=True)
    (leaf / "meta.json").write_bytes(b"original")
    (outside / "ancestor" / "leaf" / "meta.json").write_bytes(b"external")
    owner = _NativeFsOwner(root)
    owner.directory(leaf)
    moved = tmp_path / "moved"
    if replacement == "root":
        root.rename(moved)
        root.symlink_to(outside, target_is_directory=True)
        actual = moved / "ancestor" / "leaf"
    else:
        (root / "ancestor").rename(moved)
        (root / "ancestor").symlink_to(outside / "ancestor", target_is_directory=True)
        actual = moved / "leaf"
    try:
        with pytest.raises(NativeHistoryError):
            if action == "read":
                owner.read(leaf / "meta.json", 100)
            elif action == "write":
                owner.write(leaf / "meta.json", b"forbidden")
            elif action == "sync":
                owner.sync(leaf)
            else:
                owner.rename(leaf, leaf.parent / "renamed")
        assert (outside / "ancestor" / "leaf" / "meta.json").read_bytes() == b"external"
        assert (actual / "meta.json").read_bytes() == b"original"
        assert not (outside / "ancestor" / "renamed").exists()
        assert not list(actual.glob("*.tmp"))
    finally:
        owner.finish()
    assert owner.clean


@pytest.mark.parametrize("partial", [False, True])
def test_s4b_fs_owner_manifest_and_known_cleanup_full_or_partial(tmp_path: Path, partial: bool) -> None:
    """真实manifest确定排序hash，完整或已删子集的已知树安全清除。参数：根及子集许可。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    tree = root / "tree"
    (tree / "metadata" / "filings" / "doc").mkdir(parents=True)
    (tree / "processed").mkdir()
    first, second = tree / "metadata" / "filings" / "doc" / "a.json", tree / "z.json"
    first.write_bytes(b"a")
    second.write_bytes(b"zz")
    owner = _NativeFsOwner(root)
    try:
        expected = _native_tree_manifest(tree, max_files=12, max_bytes=10, owner=owner)
        assert expected == (
            NativeMetadataManifestEntry("metadata/filings/doc/a.json", 1, hashlib.sha256(b"a").hexdigest()),
            NativeMetadataManifestEntry("z.json", 2, hashlib.sha256(b"zz").hexdigest()),
        )
        if partial:
            first.unlink()
        _remove_native_tree(tree, expected, max_nodes=16, max_bytes=10, owner=owner, partial=partial)
        assert not tree.exists()
        _remove_native_tree(tree, expected, max_nodes=16, max_bytes=10, owner=owner, partial=partial)
    finally:
        owner.finish()
    assert owner.clean


@pytest.mark.parametrize("unknown", ["file", "directory", "symlink", "changed", "missing"])
@pytest.mark.parametrize("partial", [False, True])
def test_s4b_fs_owner_cleanup_unknown_nodes_or_bytes_are_rejected_before_any_delete(
    tmp_path: Path, unknown: str, partial: bool
) -> None:
    """清理先核整树，unknown节点或第三bytes均零删除拒绝。参数：根、未知形态及子集许可。返回：无。异常：断言失败。"""
    root, tree = tmp_path / "workspace", tmp_path / "workspace" / "tree"
    tree.mkdir(parents=True)
    known = tree / "meta.json"
    known.write_bytes(b"known")
    expected = (NativeMetadataManifestEntry("meta.json", 5, hashlib.sha256(b"known").hexdigest()),)
    if unknown == "file":
        (tree / "unexpected").write_bytes(b"new")
    elif unknown == "directory":
        (tree / "unexpected").mkdir()
    elif unknown == "symlink":
        (tree / "unexpected").symlink_to(tmp_path)
    elif unknown == "changed":
        known.write_bytes(b"other")
    else:
        known.unlink()
    owner = _NativeFsOwner(root)
    try:
        if unknown == "missing" and partial:
            _remove_native_tree(tree, expected, max_nodes=8, max_bytes=20, owner=owner, partial=True)
            assert not tree.exists()
        else:
            with pytest.raises(NativeHistoryError):
                _remove_native_tree(tree, expected, max_nodes=8, max_bytes=20, owner=owner, partial=partial)
            assert tree.is_dir()
            if unknown != "missing":
                assert known.read_bytes() == (b"other" if unknown == "changed" else b"known")
            if unknown in {"file", "directory", "symlink"}:
                assert (tree / "unexpected").lstat()
    finally:
        owner.finish()
    assert owner.clean


@pytest.mark.parametrize("bound", ["nodes", "bytes"])
def test_s4b_fs_owner_manifest_and_cleanup_capacity_reject_without_deletion(tmp_path: Path, bound: str) -> None:
    """实际manifest及清理容量不足均在删除前拒绝。参数：根与额度类别。返回：无。异常：断言失败。"""
    root, tree = tmp_path / "workspace", tmp_path / "workspace" / "tree"
    tree.mkdir(parents=True)
    (tree / "a").write_bytes(b"aa")
    (tree / "b").write_bytes(b"bb")
    expected = tuple(
        NativeMetadataManifestEntry(name, 2, hashlib.sha256(name.encode() * 2).hexdigest()) for name in ("a", "b")
    )
    owner = _NativeFsOwner(root)
    try:
        for operation in ("manifest", "cleanup"):
            with pytest.raises(NativeHistoryError) as caught:
                if operation == "manifest":
                    _native_tree_manifest(
                        tree,
                        max_files=1 if bound == "nodes" else 8,
                        max_bytes=3 if bound == "bytes" else 8,
                        owner=owner,
                    )
                else:
                    _remove_native_tree(
                        tree,
                        expected,
                        max_nodes=1 if bound == "nodes" else 8,
                        max_bytes=3 if bound == "bytes" else 8,
                        owner=owner,
                    )
            assert caught.value.code is NativeHistoryErrorCode.CAPACITY
            assert (tree / "a").read_bytes() == b"aa" and (tree / "b").read_bytes() == b"bb"
    finally:
        owner.finish()
    assert owner.clean


@pytest.mark.parametrize("error_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError])
@pytest.mark.parametrize("site", ["write", "sync", "rename"])
def test_s4b_fs_owner_mutation_fault_keeps_real_fds_until_finish_and_primary_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error_type: type[BaseException], site: str
) -> None:
    """真实FS效果后故障保留原对象和bornFD供唯一owner最终收口。参数：根、替换器、错误与窗口。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    (root / "source").mkdir(parents=True)
    owner = _NativeFsOwner(root)
    failure = error_type("after actual filesystem mutation")
    original_write, original_fsync, original_rename = os.write, os.fsync, os.rename

    def write_fault(descriptor: int, data: bytes) -> int:
        """真实write后抛原对象。参数：FD及bytes。返回：无。异常：注入对象。"""
        original_write(descriptor, data)
        raise failure

    def sync_fault(descriptor: int) -> None:
        """真实fsync后抛原对象。参数：FD。返回：无。异常：注入对象。"""
        original_fsync(descriptor)
        raise failure

    def rename_fault(
        source: str, destination: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        """真实rename后抛原对象。参数：原名字与parentFD。返回：无。异常：注入对象。"""
        original_rename(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        raise failure

    with monkeypatch.context() as patcher:
        patcher.setattr(
            os,
            site if site != "sync" else "fsync",
            write_fault if site == "write" else sync_fault if site == "sync" else rename_fault,
        )
        with pytest.raises(error_type) as caught:
            if site == "write":
                owner.write(root / "meta.json", b"bytes")
            elif site == "sync":
                owner.sync(root)
            else:
                owner.rename(root / "source", root / "destination")
        assert caught.value is failure
    descriptors = tuple(slot.descriptor for slot in owner._slots if slot.descriptor is not None and not slot.closed)
    assert descriptors and not owner.clean
    for descriptor in descriptors:
        assert os.fstat(descriptor).st_ino > 0
    owner.finish()
    assert owner.clean
    for descriptor in descriptors:
        with pytest.raises(OSError):
            os.fstat(descriptor)


@pytest.mark.parametrize(
    "primary_type", [None, OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
@pytest.mark.parametrize(
    "cleanup_type", [OSError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_s4b_fs_owner_actual_scandir_close_unknown_keeps_slot_and_preserves_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    primary_type: type[BaseException] | None,
    cleanup_type: type[BaseException],
) -> None:
    """实际scandir关闭后抛错强留原槽且不重试，主control身份保留。参数：根、替换器及两类错误。返回：无。异常：断言失败。"""
    from dayu.fins.storage._fs_native_history import _NativeFsIterator

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "meta.json").write_bytes(b"metadata")
    owner = _NativeFsOwner(root)
    descriptor = owner.directory(root)
    original_scan = os.scandir
    primary = primary_type("scan body") if primary_type is not None else None
    cleanup = cleanup_type("scan actual close returned")
    calls: list[str] = []

    class ActualScan:
        """仅包裹真实scandir以记录真实close后的异常。"""

        def __init__(self, iterator: _NativeFsIterator) -> None:
            """保存实际iterator。参数：真实资源。返回：无。异常：无。"""
            self.iterator = iterator

        def __iter__(self) -> Iterator[os.DirEntry[str]]:
            """遍历实际条目。参数：无。返回：原迭代器。异常：原错误。"""
            return iter(self.iterator)

        def close(self) -> None:
            """先真实close再抛固定对象。参数：无。返回：无。异常：原cleanup。"""
            calls.append("close")
            self.iterator.close()
            raise cleanup

    def scan_with_close_fault(fd: int) -> ActualScan:
        """出生真实scan后加入故障壳。参数：实际FD。返回：实际资源包装。异常：原错误。"""
        return ActualScan(original_scan(fd))

    with monkeypatch.context() as patcher:
        patcher.setattr(os, "scandir", scan_with_close_fault)
        with pytest.raises(BaseException) as caught:
            with owner.scan(descriptor) as scan:
                assert [entry.name for entry in scan] == ["meta.json"]
                if primary is not None:
                    raise primary
    controls = (KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError)
    expected = (
        primary
        if isinstance(primary, controls)
        else cleanup if primary is None or isinstance(cleanup, controls) else primary
    )
    assert caught.value is expected and calls == ["close"]
    assert owner.blocked and not owner.clean
    assert owner._scans[-1].iterator is not None and owner._scans[-1].attempted and not owner._scans[-1].closed
    with pytest.raises(NativeHistoryError):
        owner.finish()
    assert calls == ["close"] and all(slot.closed for slot in owner._slots)
    with pytest.raises(OSError):
        os.fstat(descriptor)
    with pytest.raises(NativeHistoryError):
        owner.directory(root)


@pytest.mark.parametrize(
    "invalid", ["outside", "parent_component", "oversize", "hardlink", "rename_file", "rename_existing", "write_zero"]
)
def test_s4b_fs_owner_invalid_path_file_or_zero_progress_is_rejected_with_real_fd_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    """实际路径、文件约束或write零进度失败后FD仍可唯一收口。参数：根、替换器及无效形态。返回：无。异常：断言失败。"""
    root = tmp_path / "workspace"
    (root / "source").mkdir(parents=True)
    (root / "existing").mkdir()
    path = root / "file"
    path.write_bytes(b"original")
    if invalid == "hardlink":
        os.link(path, root / "alias")
    owner = _NativeFsOwner(root)

    def zero_write(descriptor: int, raw: bytes) -> int:
        """明确零进度写入。参数：实际FD和待写bytes。返回：零。异常：无。"""
        assert os.fstat(descriptor).st_ino > 0 and raw == b"next"
        return 0

    try:
        with pytest.raises((NativeHistoryError, OSError)):
            if invalid == "outside":
                owner.directory(tmp_path)
            elif invalid == "parent_component":
                owner.directory(root / "source" / "..")
            elif invalid in {"oversize", "hardlink"}:
                owner.read(path, 1 if invalid == "oversize" else 100)
            elif invalid == "rename_file":
                owner.rename(path, root / "new")
            elif invalid == "rename_existing":
                owner.rename(root / "source", root / "existing")
            else:
                with monkeypatch.context() as patcher:
                    patcher.setattr(os, "write", zero_write)
                    owner.write(path, b"next")
        assert path.read_bytes() == b"original" and (root / "source").is_dir() and (root / "existing").is_dir()
    finally:
        owner.finish()
    assert owner.clean
