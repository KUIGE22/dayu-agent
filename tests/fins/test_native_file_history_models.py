"""Fins原生文件历史纯模型、codec、预算与环境策略测试。"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from types import MappingProxyType
from uuid import UUID

import pytest

from dayu.fins.domain.file_history import (
    NativeFileVersionRecordV1,
    NativeFileVersionReference,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryPolicy,
    NativeFileLocationKind,
    NativeHistoryOperationV1,
    NativeMetadataAssignment,
    NativeMetadataManifestEntry,
    NativeOperationState,
    NativePublishIntent,
    NativeReadAttempt,
    NativeReadBudget,
    NativeReadLimits,
    NativeReadOutcome,
    NativeTargetState,
    NativeVersionReadSpec,
    StagedNativeObject,
    CopiedNativeObject,
    decode_native_policy,
    decode_native_record,
    encode_native_policy,
    encode_native_record,
    native_policy_sha256,
    native_record_sha256,
    has_bounded_json_depth,
)
from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.storage.native_history_settings import load_native_history_policy
from dayu.fins.storage.s3_settings import S3SettingsError, S3StorageSettings

_REPOSITORY_ID = UUID("11111111-1111-4111-8111-111111111111")
_STORE_ID = UUID("22222222-2222-4222-8222-222222222222")
_POLICY_ID = UUID("33333333-3333-4333-8333-333333333333")
_FILE_ID = UUID("44444444-4444-4444-8444-444444444444")
_RAW_SHA = "a" * 64
_POLICY_SHA = "b" * 64
_S3 = S3StorageSettings(
    backend="s3",
    endpoint_url="https://objects.example.test",
    region="us-east-1",
    bucket="fins-history-test",
    access_key_env="ACCESS_KEY",
    secret_key_env="SECRET_KEY",
)


def _limits() -> NativeReadLimits:
    """创建测试读取上限。

    Args:
        无。

    Returns:
        合法的读取上限。

    Raises:
        无。
    """

    return NativeReadLimits(100, 1000, 10, 16)


def _policy() -> NativeHistoryPolicy:
    """创建合法的测试策略。

    Args:
        无。

    Returns:
        合法的策略值。

    Raises:
        无。
    """

    return NativeHistoryPolicy(
        repository_id=_REPOSITORY_ID,
        store_id=_STORE_ID,
        policy_id=_POLICY_ID,
        endpoint_url=_S3.endpoint_url,
        region=_S3.region,
        bucket=_S3.bucket,
        retention_seconds=3600,
        connect_timeout_seconds=2.0,
        read_timeout_seconds=5.0,
        max_operation_targets=5,
        max_metadata_files=20,
        max_metadata_bytes=10000,
        read_limits=_limits(),
    )


def _record() -> NativeFileVersionRecordV1:
    """创建合法、带Unicode MIME值的测试版本记录。

    Args:
        无。

    Returns:
        测试版本记录。

    Raises:
        无。
    """

    return NativeFileVersionRecordV1(
        repository_id=_REPOSITORY_ID,
        store_id=_STORE_ID,
        policy_id=_POLICY_ID,
        policy_sha256=_POLICY_SHA,
        file_version_id=_FILE_ID,
        operation_id="0123456789abcdef0123456789abcdef",
        final_key="AAPL/filings/doc-1/报告.pdf",
        staging_key=f".dayu-staging/native/0123456789abcdef0123456789abcdef/{_FILE_ID}/{_RAW_SHA}",
        staging_version_id="opaque-stage-版本-1",
        final_version_id="opaque-final-版本-2",
        raw_sha256=_RAW_SHA,
        byte_length=12,
        content_type="application/报告",
        recorded_at=datetime(2026, 10, 21, 1, 2, 3, 123456, timezone.utc),
        retain_until=datetime(2026, 10, 21, 2, 2, 4, 0, timezone.utc),
    )


def _intent(
    state: NativeTargetState = NativeTargetState.PREPARED,
) -> NativePublishIntent:
    """创建与测试记录相绑定的发布意图。

    Args:
        state: 目标状态。

    Returns:
        状态字段闭合的发布意图。

    Raises:
        NativeHistoryError: 内部测试值不满足模型时抛出。
    """

    record = _record()
    stage_version = (
        record.staging_version_id
        if state
        in {
            NativeTargetState.STAGED,
            NativeTargetState.COPY_DISPATCHED,
            NativeTargetState.COPIED,
            NativeTargetState.READ_VERIFIED,
            NativeTargetState.RECORD_DURABLE,
        }
        else None
    )
    final_version = (
        record.final_version_id
        if state
        in {
            NativeTargetState.COPIED,
            NativeTargetState.READ_VERIFIED,
            NativeTargetState.RECORD_DURABLE,
        }
        else None
    )
    candidate = record if state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE} else None
    return NativePublishIntent(
        target_id=_FILE_ID,
        file_version_id=_FILE_ID,
        final_key=record.final_key,
        staging_key=record.staging_key,
        raw_sha256=record.raw_sha256,
        byte_length=record.byte_length,
        content_type=record.content_type,
        metadata={"source": "sec"},
        recorded_at=record.recorded_at,
        retain_until=record.retain_until,
        location_kind=NativeFileLocationKind.SOURCE,
        target_state=state,
        staging_version_id=stage_version,
        final_version_id=final_version,
        record_candidate=candidate,
    )


def _operation(
    *,
    frozen: bool = False,
    targets: tuple[NativePublishIntent, ...] = (),
    prepared: tuple[NativeMetadataManifestEntry, ...] | None = None,
    after: tuple[NativeMetadataManifestEntry, ...] | None = None,
    assignments: tuple[NativeMetadataAssignment, ...] = (),
    state: NativeOperationState = NativeOperationState.OPEN,
) -> NativeHistoryOperationV1:
    """创建测试operation纯数据值。

    Args:
        frozen: 是否冻结target集合。
        targets: 发布目标元组。
        prepared: 冻结的prepared manifest。
        after: 冻结的after manifest。
        assignments: 新文件引用位置。

    Returns:
        测试operation值。

    Raises:
        NativeHistoryError: 参数组合违反operation闭合规则时抛出。
    """

    return NativeHistoryOperationV1(
        operation_id="0123456789abcdef0123456789abcdef",
        ticker="AAPL",
        repository_id=_REPOSITORY_ID,
        store_id=_STORE_ID,
        policy_id=_POLICY_ID,
        policy_sha256=_POLICY_SHA,
        created_at=datetime(2026, 10, 21, 1, 0, tzinfo=timezone.utc),
        state=state,
        targets_frozen=frozen,
        targets=targets,
        delete_targets=(),
        read_attempts=(),
        before_target_exists=False,
        before_manifest=(),
        prepared_manifest=prepared,
        after_manifest=after,
        assignments=assignments,
    )


def _env_payload() -> dict[str, JsonValue]:
    """创建环境策略JSON payload。

    Args:
        无。

    Returns:
        可由环境解析器读取的typed JSON对象。

    Raises:
        无。
    """

    return {
        "repository_id": str(_REPOSITORY_ID),
        "store_id": str(_STORE_ID),
        "policy_id": str(_POLICY_ID),
        "retention_seconds": 3600,
        "connect_timeout_seconds": 2,
        "read_timeout_seconds": 5.0,
        "max_operation_targets": 5,
        "max_metadata_files": 20,
        "max_metadata_bytes": 10000,
        "read_limits": {
            "max_object_bytes": 100,
            "max_native_read_reservation_bytes": 1000,
            "max_backend_attempts": 10,
            "max_read_chunk_bytes": 16,
        },
    }


def _remove_bucket(payload: dict[str, JsonValue]) -> None:
    """移除策略必需桶字段。

    Args:
        payload: 策略JSON对象。

    Returns:
        无。

    Raises:
        KeyError: 测试数据缺少bucket时抛出。
    """

    del payload["bucket"]


def test_policy_codec_round_trip_and_domain_hash() -> None:
    """策略编码满足精确canonical格式并产生域分隔hash。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 编码、解码或摘要违反合同。
    """

    policy = _policy()
    encoded = encode_native_policy(policy)
    assert b"\\u" not in encoded
    assert encoded == json.dumps(
        json.loads(encoded), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    assert decode_native_policy(encoded) == policy
    assert len(native_policy_sha256(policy)) == 64


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload.update(extra="x"),
        _remove_bucket,
        lambda payload: payload.update(version=True),
        lambda payload: payload.update(connect_timeout_seconds=2),
        lambda payload: payload.update(region="UPPER"),
        lambda payload: payload.update(repository_id="00000000-0000-0000-0000-000000000000"),
    ],
)
def test_policy_decoder_rejects_invalid_contract(
    mutation: Callable[[dict[str, JsonValue]], None],
) -> None:
    """策略decoder拒绝非精确键、类型和identity。

    Args:
        mutation: 破坏一个策略字段的测试变换。

    Returns:
        无。

    Raises:
        AssertionError: decoder未拒绝非法输入。
    """

    payload: dict[str, JsonValue] = json.loads(encode_native_policy(_policy()))
    mutation(payload)
    with pytest.raises(NativeHistoryError) as raised:
        decode_native_policy(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    assert raised.value.code is NativeHistoryErrorCode.INVALID_RECORD


@pytest.mark.parametrize(
    "raw",
    [
        b'{"x":1,"x":2}',
        b'{"schema":"dayu.fins.native-history-policy","version":NaN}',
        b"[]",
        b"\xff",
        b"{} trailing",
    ],
)
def test_policy_decoder_rejects_duplicate_nonfinite_and_bad_json(raw: bytes) -> None:
    """策略decoder拒绝重复键、扩展常量、非法UTF8及尾随数据。

    Args:
        raw: 非法策略JSON字节。

    Returns:
        无。

    Raises:
        AssertionError: decoder未拒绝非法输入。
    """

    with pytest.raises(NativeHistoryError):
        decode_native_policy(raw)


def test_policy_validation_rejects_caps_and_s3_identity() -> None:
    """策略拒绝不兼容attempt cap、bool数字与不安全端点。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 非法配置未被拒绝。
    """

    with pytest.raises(NativeHistoryError):
        NativeHistoryPolicy(
            _REPOSITORY_ID,
            _STORE_ID,
            _POLICY_ID,
            _S3.endpoint_url,
            _S3.region,
            _S3.bucket,
            1,
            1.0,
            1.0,
            11,
            1,
            1,
            _limits(),
        )
    with pytest.raises(NativeHistoryError):
        NativeHistoryPolicy(
            _REPOSITORY_ID,
            _STORE_ID,
            _POLICY_ID,
            "http://remote.example",
            _S3.region,
            _S3.bucket,
            1,
            1.0,
            1.0,
            1,
            1,
            1,
            _limits(),
        )
    with pytest.raises(NativeHistoryError):
        NativeReadLimits(True, 10, 2, 1)
    with pytest.raises(NativeHistoryError) as raised:
        NativeHistoryPolicy(
            _REPOSITORY_ID,
            _STORE_ID,
            _POLICY_ID,
            _S3.endpoint_url,
            _S3.region,
            _S3.bucket,
            1,
            1.0,
            1.0,
            1,
            1,
            1,
            NativeReadLimits(1, 1, (1 << 63) - 1, 1),
        )
    assert raised.value.code is NativeHistoryErrorCode.CAPACITY
    for endpoint, bucket in (("http://127.0.0.1", "fins..history"), (_S3.endpoint_url, "127.0.0.1")):
        with pytest.raises(NativeHistoryError):
            NativeHistoryPolicy(
                _REPOSITORY_ID,
                _STORE_ID,
                _POLICY_ID,
                endpoint,
                _S3.region,
                bucket,
                1,
                1.0,
                1.0,
                1,
                1,
                1,
                _limits(),
            )


def test_record_codec_round_trip_keeps_native_version_opaque() -> None:
    """记录codec保持Unicode与版本号原样并生成canonical摘要。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: canonical bytes、opaque版本或摘要错误。
    """

    record = _record()
    encoded = encode_native_record(record)
    assert "opaque-stage-版本-1".encode() in encoded
    assert "application/报告".encode() in encoded
    assert decode_native_record(encoded) == record
    assert len(native_record_sha256(record)) == 64
    assert (
        NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(record)).file_version_id == _FILE_ID
    )


@pytest.mark.parametrize(
    "patch",
    [
        lambda payload: payload.update(extra="x"),
        lambda payload: payload.update(byte_length=True),
        lambda payload: payload.update(retention_mode="GOVERNANCE"),
        lambda payload: payload.update(final_version_id="null"),
        lambda payload: payload.update(raw_sha256="A" * 64),
        lambda payload: payload.update(recorded_at="2026-10-21T01:02:03Z"),
    ],
)
def test_record_decoder_rejects_invalid_exact_fields(
    patch: Callable[[dict[str, JsonValue]], None],
) -> None:
    """记录decoder拒绝未知字段、bool-as-int及错误版本或时间格式。

    Args:
        patch: 破坏记录字段的测试变换。

    Returns:
        无。

    Raises:
        AssertionError: decoder未拒绝非法记录。
    """

    payload: dict[str, JsonValue] = json.loads(encode_native_record(_record()))
    patch(payload)
    with pytest.raises(NativeHistoryError):
        decode_native_record(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())


def test_record_decoder_rejects_noncanonical_bytes_and_oversized_input() -> None:
    """记录decoder要求Unicode、时间戳和大小满足canonical规则。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: decoder未拒绝非canonical或超限输入。
    """

    canonical = encode_native_record(_record())
    with pytest.raises(NativeHistoryError):
        decode_native_record(canonical.replace("报告".encode(), b"\\u62a5\\u544a"))
    with pytest.raises(NativeHistoryError) as raised:
        decode_native_record(b" " * 65537)
    assert raised.value.code is NativeHistoryErrorCode.CAPACITY
    payload: dict[str, JsonValue] = json.loads(canonical)
    payload["recorded_at"] = "2026-10-21T01:02:03.1Z"
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(NativeHistoryError):
        decode_native_record(raw)


@pytest.mark.parametrize("version", ["", "null", "x" * 1025, "bad\ud800"])
def test_record_model_rejects_invalid_version_tokens(version: str) -> None:
    """记录模型拒绝空、literal null、超长与非法Unicode版本号。

    Args:
        version: 非法opaque版本号。

    Returns:
        无。

    Raises:
        AssertionError: 记录模型接受非法版本号。
    """

    with pytest.raises(NativeHistoryError):
        _record_with_versions(version, "final")


def test_record_model_rejects_bad_key_and_timezone() -> None:
    """记录模型拒绝不允许的key布局与无时区时间。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 记录模型接受非法路径或时间。
    """

    with pytest.raises(NativeHistoryError):
        replace(_record(), final_key="AAPL/unknown/doc/file.pdf")
    with pytest.raises(NativeHistoryError):
        replace(_record(), recorded_at=datetime(2026, 10, 21, 1, 2, 3))


def _record_with_versions(stage: str, final: str) -> NativeFileVersionRecordV1:
    """以替换版本号构造测试记录。

    Args:
        stage: 暂存版本值。
        final: 最终版本值。

    Returns:
        替换版本号后的记录。

    Raises:
        NativeHistoryError: 提供的版本值无效时抛出。
    """

    base = _record()
    return NativeFileVersionRecordV1(
        base.repository_id,
        base.store_id,
        base.policy_id,
        base.policy_sha256,
        base.file_version_id,
        base.operation_id,
        base.final_key,
        base.staging_key,
        stage,
        final,
        base.raw_sha256,
        base.byte_length,
        base.content_type,
        base.recorded_at,
        base.retain_until,
    )


def test_reference_conflict_and_error_abi_are_fixed() -> None:
    """固定错误代码与conflict无参构造不泄漏自定义消息。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    error = NativeHistoryConflict()
    assert error.code is NativeHistoryErrorCode.CONFLICT
    assert str(error) == "native_history:CONFLICT"
    with pytest.raises(NativeHistoryError):
        NativeFileVersionReference(UUID(int=0), _FILE_ID, _RAW_SHA)


def test_budget_pre_reserves_probe_never_refunds_and_binds_identity() -> None:
    """预算先收取L+1，拒绝冒用、复用、超出与退款。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    budget = NativeReadBudget(_limits())
    reservation = budget.reserve(12)
    assert reservation.reserved_bytes == 13
    assert budget.reserved_bytes == 13
    with pytest.raises(NativeHistoryError):
        budget.start(type(reservation)(reservation.ordinal, reservation.reserved_bytes, reservation.byte_length))
    budget.start(reservation)
    budget.observe(reservation, 13)
    with pytest.raises(NativeHistoryError):
        budget.observe(reservation, 1)
    with pytest.raises(NativeHistoryError):
        budget.start(reservation)
    assert budget.reserved_bytes == 13
    with pytest.raises(NativeHistoryError):
        budget.reserve(101)


def test_budget_reserve_is_atomic_under_concurrency() -> None:
    """多个线程竞争时不会超出预留次数与累计字节上限。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    budget = NativeReadBudget(NativeReadLimits(10, 22, 2, 10))
    accepted: list[int] = []
    rejected: list[int] = []

    def reserve_one(index: int) -> None:
        """reserve_one测试辅助函数。

        Args:
            index: 测试输入值。

        Returns:
            无。

        Raises:
            AssertionError: 测试断言发现合同回归时抛出。
        """
        try:
            budget.reserve(10)
            accepted.append(index)
        except NativeHistoryError:
            rejected.append(index)

    threads = [threading.Thread(target=reserve_one, args=(index,)) for index in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(accepted) == 2
    assert len(rejected) == 4
    assert budget.reserved_bytes == 22


@pytest.mark.parametrize("length", [-1, True, 101, (1 << 63) - 1])
def test_budget_rejects_invalid_or_overflowing_lengths(length: int) -> None:
    """预算拒绝负值、bool、对象超限和L+1整数溢出。

    Args:
        length: 测试输入值。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    with pytest.raises(NativeHistoryError) as raised:
        NativeReadBudget(_limits()).reserve(length)
    assert raised.value.code is NativeHistoryErrorCode.CAPACITY


def test_budget_rejects_unstarted_observe_and_non_integer_counts() -> None:
    """预算要求先start并拒绝bool计数。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    budget = NativeReadBudget(_limits())
    reservation = budget.reserve(1)
    with pytest.raises(NativeHistoryError):
        budget.observe(reservation, 1)
    budget.start(reservation)
    with pytest.raises(NativeHistoryError):
        budget.observe(reservation, True)


def test_native_read_models_validate_selection_and_accounting() -> None:
    """读取attempt与version spec校验互斥目标和精确预留关系。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, _POLICY_SHA)
    attempt = NativeReadAttempt(
        ordinal=1,
        read_id=UUID("55555555-5555-4555-8555-555555555555"),
        target_id=None,
        file_reference=reference,
        reserved_bytes=13,
        outcome=NativeReadOutcome.COMPLETE,
        actual_received_bytes=13,
    )
    assert attempt.file_reference == reference
    with pytest.raises(NativeHistoryError):
        NativeReadAttempt(
            1, UUID("55555555-5555-4555-8555-555555555555"), _FILE_ID, reference, 13, NativeReadOutcome.RESERVED, None
        )
    with pytest.raises(NativeHistoryError):
        NativeReadAttempt(
            1, UUID("55555555-5555-4555-8555-555555555555"), _FILE_ID, None, 12, NativeReadOutcome.COMPLETE, 13
        )
    spec = NativeVersionReadSpec(
        final_key=_record().final_key,
        final_version_id="version-1",
        raw_sha256=_RAW_SHA,
        byte_length=12,
        retain_until=_record().retain_until,
    )
    assert spec.final_version_id == "version-1"
    with pytest.raises(NativeHistoryError):
        replace(spec, retain_until=datetime(2026, 10, 21, 2, 2, 4))


def test_native_operation_rejects_assignment_mismatch_and_bad_manifest() -> None:
    """operation拒绝引用摘要冲突与重复metadata manifest路径。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    complete_target = _intent(NativeTargetState.RECORD_DURABLE)
    wrong_reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, _POLICY_SHA)
    wrong_assignment = NativeMetadataAssignment(_FILE_ID, "meta/source.json", "报告.pdf", wrong_reference)
    with pytest.raises(NativeHistoryError):
        _operation(
            frozen=True,
            targets=(complete_target,),
            prepared=(),
            after=(),
            assignments=(wrong_assignment,),
        )
    entry = NativeMetadataManifestEntry("meta.json", 1, _RAW_SHA)
    with pytest.raises(NativeHistoryError):
        replace(
            _operation(),
            before_target_exists=True,
            before_manifest=(entry, entry),
        )


def test_publish_intent_enforces_state_version_closure_and_metadata() -> None:
    """发布意图冻结metadata并校验每个target状态所需版本字段。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    intent = _intent()
    assert dict(intent.metadata) == {"source": "sec"}
    assert isinstance(intent.metadata, type(MappingProxyType({})))
    assert _intent(NativeTargetState.STAGED).staging_version_id is not None
    assert _intent(NativeTargetState.COPIED).final_version_id is not None
    assert _intent(NativeTargetState.RECORD_DURABLE).record_candidate == _record()
    with pytest.raises(NativeHistoryError):
        NativePublishIntent(
            target_id=_FILE_ID,
            file_version_id=_FILE_ID,
            final_key=_record().final_key,
            staging_key=_record().staging_key,
            raw_sha256=_RAW_SHA,
            byte_length=12,
            content_type=None,
            metadata={"dayu-sha256": "override"},
            recorded_at=_record().recorded_at,
            retain_until=_record().retain_until,
            location_kind=NativeFileLocationKind.SOURCE,
        )


def test_native_publish_intent_binds_candidate_times_and_scalar_fields() -> None:
    """发布意图拒绝非UTC时间、非法MIME及candidate时间漂移。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    valid = _intent(NativeTargetState.RECORD_DURABLE)
    assert valid.record_candidate == _record()
    invalid_intents = (
        {"recorded_at": datetime(2026, 10, 21, 1, 2, 3, 123456)},
        {"recorded_at": datetime(2026, 10, 21, 9, 2, 3, 123456, timezone.utc)},
        {"retain_until": datetime(2026, 10, 21, 1, 2, 3, 0, timezone.utc)},
        {"content_type": ""},
        {"content_type": "x" * 1025},
        {"content_type": 12},
    )
    for changes in invalid_intents:
        with pytest.raises(NativeHistoryError):
            replace(valid, **changes)

    for changed_record in (
        replace(_record(), recorded_at=datetime(2026, 10, 21, 1, 2, 4, 123456, timezone.utc)),
        replace(_record(), retain_until=datetime(2026, 10, 21, 2, 2, 5, 0, timezone.utc)),
        replace(_record(), content_type="application/pdf"),
    ):
        with pytest.raises(NativeHistoryError):
            replace(valid, record_candidate=changed_record)


def test_native_operation_closes_state_context_and_candidate_identity() -> None:
    """operation状态、冻结边界及candidate仓储身份彼此一致。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    safe_aborted = _operation(state=NativeOperationState.ABORTED, targets=(_intent(NativeTargetState.STAGED),))
    assert not safe_aborted.targets_frozen
    frozen_known = _operation(
        frozen=True,
        targets=(_intent(NativeTargetState.STAGED),),
        prepared=(),
    )
    assert frozen_known.targets_frozen and frozen_known.targets[0].target_state is NativeTargetState.STAGED

    complete_target = _intent(NativeTargetState.RECORD_DURABLE)
    reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(_record()))
    assignment = NativeMetadataAssignment(_FILE_ID, "meta/source.json", "报告.pdf", reference)
    done = _operation(
        frozen=True,
        targets=(complete_target,),
        prepared=(),
        after=(),
        assignments=(assignment,),
        state=NativeOperationState.DONE,
    )
    assert done.state is NativeOperationState.DONE

    for invalid in (
        {"state": NativeOperationState.DONE},
        {"state": NativeOperationState.METADATA_COMMITTED},
        {"state": NativeOperationState.ABORTED, "targets_frozen": True, "prepared_manifest": ()},
        {"state": NativeOperationState.ABORTED, "targets": (_intent(NativeTargetState.COPIED),)},
        {"ticker": "MSFT"},
        {"repository_id": UUID("55555555-5555-4555-8555-555555555555")},
        {"store_id": UUID("55555555-5555-4555-8555-555555555555")},
        {"policy_id": UUID("55555555-5555-4555-8555-555555555555")},
        {"policy_sha256": "c" * 64},
    ):
        with pytest.raises(NativeHistoryError):
            replace(_operation(frozen=True, targets=(complete_target,), prepared=()), **invalid)
    for state in (NativeTargetState.COPY_DISPATCHED, NativeTargetState.COPIED):
        with pytest.raises(NativeHistoryError):
            replace(_operation(), targets=(_intent(state),))
    with pytest.raises(NativeHistoryError):
        NativePublishIntent(
            target_id=_FILE_ID,
            file_version_id=_FILE_ID,
            final_key=_record().final_key,
            staging_key=_record().staging_key,
            raw_sha256=_RAW_SHA,
            byte_length=12,
            content_type=None,
            metadata={},
            recorded_at=_record().recorded_at,
            retain_until=_record().retain_until,
            location_kind=NativeFileLocationKind.PROCESSED,
        )


def test_rpc_result_and_manifest_models_reject_malformed_values() -> None:
    """RPC、manifest、assignment模型拒绝错误版本和穿越路径。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    assert StagedNativeObject(_record().staging_key, "v1", _RAW_SHA, 12).version_id == "v1"
    assert CopiedNativeObject(_record().final_key, "v2", "v1").copy_source_version_id == "v1"
    entry = NativeMetadataManifestEntry("meta/source.json", 2, _RAW_SHA)
    assert entry.byte_length == 2
    with pytest.raises(NativeHistoryError):
        NativeMetadataManifestEntry("../escape", 2, _RAW_SHA)
    reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(_record()))
    assignment = NativeMetadataAssignment(_FILE_ID, "meta/source.json", "source.html", reference)
    assert assignment.filename == "source.html"
    with pytest.raises(NativeHistoryError):
        NativeMetadataAssignment(_FILE_ID, "../escape", "source.html", reference)
    with pytest.raises(NativeHistoryError):
        StagedNativeObject(_record().staging_key, "null", _RAW_SHA, 12)


def test_operation_model_supports_metadata_only_and_closed_after_assignment() -> None:
    """operation允许metadata-only冻结并要求所有发布target完成后才写after。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    open_operation = _operation()
    assert open_operation.prepared_manifest is None
    prepared_empty = _operation(frozen=True, prepared=(), after=None)
    assert prepared_empty.targets_frozen
    complete_target = _intent(NativeTargetState.RECORD_DURABLE)
    reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(_record()))
    assignment = NativeMetadataAssignment(_FILE_ID, "meta/source.json", "报告.pdf", reference)
    complete = _operation(
        frozen=True,
        targets=(complete_target,),
        prepared=(),
        after=(),
        assignments=(assignment,),
    )
    assert complete.after_manifest == ()
    with pytest.raises(NativeHistoryError):
        _operation(frozen=False, prepared=())
    with pytest.raises(NativeHistoryError):
        _operation(frozen=True, targets=(_intent(),), prepared=(), after=())


def test_native_history_policy_environment_parser_is_strict_and_secret_free() -> None:
    """环境策略只读固定变量、从S3 typed settings复制位置且错误固定。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    assert load_native_history_policy({}, _S3) is None
    env = {"DAYU_FINS_NATIVE_HISTORY": json.dumps(_env_payload())}
    parsed = load_native_history_policy(env, _S3)
    assert parsed is not None
    assert parsed.endpoint_url == _S3.endpoint_url
    assert parsed.bucket == _S3.bucket
    assert parsed.connect_timeout_seconds == 2.0
    for raw in (
        '{"repository_id":"x","repository_id":"y"}',
        json.dumps({**_env_payload(), "unknown": "secret-value"}),
        json.dumps({**_env_payload(), "retention_seconds": True}),
        json.dumps({**_env_payload(), "connect_timeout_seconds": float("inf")}),
        "[]",
    ):
        with pytest.raises(S3SettingsError) as raised:
            load_native_history_policy({"DAYU_FINS_NATIVE_HISTORY": raw}, _S3)
        assert str(raised.value) == "native history settings invalid"
    with pytest.raises(S3SettingsError):
        load_native_history_policy(env, S3StorageSettings("local", "", "", "", "", ""))


def test_native_history_settings_empty_and_byte_cap() -> None:
    """空白配置关闭模式，超65536 UTF8字节拒绝。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    assert load_native_history_policy({"DAYU_FINS_NATIVE_HISTORY": "  "}, _S3) is None
    with pytest.raises(S3SettingsError):
        load_native_history_policy({"DAYU_FINS_NATIVE_HISTORY": " " + "x" * 65536}, _S3)


def test_native_json_nested_inputs_keep_fixed_error_abi() -> None:
    """解析器在递归建树前拒绝深嵌套并忽略字符串内括号。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    assert has_bounded_json_depth('{"value":"brackets [] {} and escaped \\" quote"}')
    assert has_bounded_json_depth('{"read_limits":{"max_object_bytes":1}}')
    assert not has_bounded_json_depth('{"x":' + "[" * 100 + "0" + "]" * 100 + "}")
    assert not has_bounded_json_depth('{"x":1}}')

    nested_array = b'{"unknown":' + b"[" * 1000 + b"0" + b"]" * 1000 + b"}"
    assert len(nested_array) < 65536
    with pytest.raises(NativeHistoryError) as record_error:
        decode_native_record(nested_array)
    assert record_error.value.code is NativeHistoryErrorCode.INVALID_RECORD

    nested_object = '{"unknown":' + '{"x":' * 1000 + "0" + "}" * 1000 + "}"
    with pytest.raises(NativeHistoryError) as policy_error:
        decode_native_policy(nested_object.encode("utf-8"))
    assert policy_error.value.code is NativeHistoryErrorCode.INVALID_RECORD

    with pytest.raises(S3SettingsError) as settings_error:
        load_native_history_policy({"DAYU_FINS_NATIVE_HISTORY": nested_object}, _S3)
    assert str(settings_error.value) == "native history settings invalid"

    punctuated_record = replace(_record(), final_version_id="version-[]-{}-opaque")
    assert decode_native_record(encode_native_record(punctuated_record)) == punctuated_record


def test_native_key_models_reject_layout_and_encoding_edges() -> None:
    """记录、read spec与assignment拒绝路径布局及UTF8边界错误。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    rejected_record = replace(_record(), final_key="AAPL/filings/.rejections/doc-2/rejected.pdf")
    assert rejected_record.final_key.endswith("rejected.pdf")
    for key in (
        "AAPL/other/doc-1/report.pdf",
        "AAPL/filings/.wrong/doc-1/report.pdf",
        "AAPL/filings//report.pdf",
        "AAPL/filings/doc-1/ report.pdf",
        "AAPL/filings/doc-1/../report.pdf",
        "AAPL/filings/doc-1/" + "x" * 1025,
        "AAPL/filings/doc-1/\ud800.pdf",
    ):
        with pytest.raises(NativeHistoryError):
            replace(_record(), final_key=key)
    for staging_key in (
        ".dayu-staging/native/short/44444444-4444-4444-8444-444444444444/" + _RAW_SHA,
        ".dayu-staging/native/0123456789abcdef0123456789abcdef/not-a-uuid/" + _RAW_SHA,
        ".dayu-staging/native/0123456789abcdef0123456789abcdef/44444444-4444-4444-8444-44444444444A/" + _RAW_SHA,
    ):
        with pytest.raises(NativeHistoryError):
            replace(_record(), staging_key=staging_key)

    for key in ("AAPL/other/doc-1/a.pdf", "AAPL/filings/.wrong/doc-1/a.pdf", "AAPL/filings/doc-1/a.pdf/"):
        with pytest.raises(NativeHistoryError):
            NativeVersionReadSpec(key, "v1", _RAW_SHA, 0, _record().retain_until)
    reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(_record()))
    for path in ("/absolute", "a//b", "a/../b", "a\\b", "a\x7fb", "a/" + "x" * 4097):
        with pytest.raises(NativeHistoryError):
            NativeMetadataAssignment(_FILE_ID, path, "ok.pdf", reference)
    with pytest.raises(NativeHistoryError):
        NativeMetadataAssignment(_FILE_ID, "meta/source.json", "bad\ud800.pdf", reference)


def test_native_operation_and_budget_boundary_states_are_closed() -> None:
    """journal拒绝重复身份并且预算关闭尝试数和EOF预留边界。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现合同回归时抛出。
    """

    first = _intent(NativeTargetState.PREPARED)
    second_id = UUID("55555555-5555-4555-8555-555555555555")
    second = replace(
        first,
        target_id=second_id,
        staging_key=f".dayu-staging/native/0123456789abcdef0123456789abcdef/{second_id}/{_RAW_SHA}",
    )
    for targets in ((first, second), (first, first)):
        with pytest.raises(NativeHistoryError):
            _operation(targets=targets)

    with pytest.raises(NativeHistoryError) as capacity:
        NativeHistoryPolicy(
            _REPOSITORY_ID,
            _STORE_ID,
            _POLICY_ID,
            _S3.endpoint_url,
            _S3.region,
            _S3.bucket,
            315537897600,
            1.0,
            1.0,
            1,
            1,
            1,
            NativeReadLimits(1, 10, 1, 1),
        )
    assert capacity.value.code is NativeHistoryErrorCode.INVALID_RECORD

    budget = NativeReadBudget(NativeReadLimits(1, 4, 1, 1))
    zero_length = budget.reserve(0)
    assert zero_length.reserved_bytes == 1
    with pytest.raises(NativeHistoryError) as attempts:
        budget.reserve(0)
    assert attempts.value.code is NativeHistoryErrorCode.CAPACITY
    budget.start(zero_length)
    budget.observe(zero_length, 1)
    with pytest.raises(NativeHistoryError):
        budget.observe(zero_length, 1)


def test_operation_requires_unique_file_version_identity_per_target() -> None:
    """同一operation禁止重复file version身份，且接受不同UUID的双目标。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 测试断言发现版本身份唯一性回归时抛出。
    """

    second_target_id = UUID("55555555-5555-4555-8555-555555555555")
    second_key = "AAPL/filings/doc-2/report.pdf"
    second_staging = f".dayu-staging/native/0123456789abcdef0123456789abcdef/{second_target_id}/{_RAW_SHA}"
    staged_first = _intent(NativeTargetState.STAGED)
    staged_duplicate = replace(
        staged_first,
        target_id=second_target_id,
        final_key=second_key,
        staging_key=second_staging,
    )
    with pytest.raises(NativeHistoryError) as staged_error:
        _operation(frozen=True, targets=(staged_first, staged_duplicate), prepared=())
    assert staged_error.value.code is NativeHistoryErrorCode.INVALID_RECORD

    staged_distinct = replace(staged_duplicate, file_version_id=second_target_id)
    distinct_staged_operation = _operation(
        frozen=True,
        targets=(staged_first, staged_distinct),
        prepared=(),
    )
    assert tuple(target.file_version_id for target in distinct_staged_operation.targets) == (_FILE_ID, second_target_id)

    first_durable = _intent(NativeTargetState.RECORD_DURABLE)
    first_record = first_durable.record_candidate
    assert first_record is not None
    second_record = replace(
        first_record,
        file_version_id=second_target_id,
        final_key=second_key,
        staging_key=second_staging,
    )
    second_durable = replace(
        first_durable,
        target_id=second_target_id,
        file_version_id=second_target_id,
        final_key=second_key,
        staging_key=second_staging,
        record_candidate=second_record,
    )
    first_reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(first_record))
    second_reference = NativeFileVersionReference(_REPOSITORY_ID, second_target_id, native_record_sha256(second_record))
    assignments = (
        NativeMetadataAssignment(_FILE_ID, "meta/source.json", "one.pdf", first_reference),
        NativeMetadataAssignment(second_target_id, "meta/source.json", "two.pdf", second_reference),
    )
    complete_distinct = _operation(
        frozen=True,
        targets=(first_durable, second_durable),
        prepared=(),
        after=(),
        assignments=assignments,
        state=NativeOperationState.DONE,
    )
    assert len(complete_distinct.targets) == 2

    duplicate_record = replace(second_record, file_version_id=_FILE_ID)
    duplicate_durable = replace(second_durable, file_version_id=_FILE_ID, record_candidate=duplicate_record)
    duplicate_reference = NativeFileVersionReference(_REPOSITORY_ID, _FILE_ID, native_record_sha256(duplicate_record))
    duplicate_assignments = (
        assignments[0],
        NativeMetadataAssignment(second_target_id, "meta/source.json", "two.pdf", duplicate_reference),
    )
    with pytest.raises(NativeHistoryError) as done_error:
        _operation(
            frozen=True,
            targets=(first_durable, duplicate_durable),
            prepared=(),
            after=(),
            assignments=duplicate_assignments,
            state=NativeOperationState.DONE,
        )
    assert done_error.value.code is NativeHistoryErrorCode.INVALID_RECORD
