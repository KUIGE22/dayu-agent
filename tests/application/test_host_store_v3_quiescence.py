"""合成双样本合同、精确时序、外部故障优先级及续接重开的验收。"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
from dataclasses import MISSING, fields, replace
from pathlib import Path
from typing import Callable, cast

import pytest

import dayu.host.host_store_v3_quiescence as q
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1,
    OfficialLauncherEvidenceError,
    OfficialLauncherEvidenceErrorCodeV1,
    OfficialLauncherRegistrySnapshotV1,
    decode_official_launcher_registry_snapshot_v1,
)
from tests.contracts.test_official_launcher_evidence import (
    _JsonRecord, _JsonValue, _fixture_raw, _items, _json_bytes, _member_wire, _record,
    _refresh, _row_wire, _seal, _snapshot_wire,
)

pytestmark = pytest.mark.unit
_Record = (
    q.HostStoreLegacyWriterQuiescenceRequestV1 | q.HostStoreLegacyWriterQuiescenceBeginV1
    | q.HostStoreLegacyWriterQuiescenceSample1ContinuationV1 | q.HostStoreLegacyWriterQuiescenceSample2ContinuationV1
    | q.HostStoreLegacyWriterQuiescenceV1
)
_RecordDecoder = Callable[[bytes], _Record]
_CODECS: dict[str, _RecordDecoder] = {
    "quiescence_request": q.decode_host_store_legacy_writer_quiescence_request_v1,
    "nonempty_quiescence_request": q.decode_host_store_legacy_writer_quiescence_request_v1,
    "quiescence_readback": q.decode_host_store_legacy_writer_quiescence_v1,
    "nonempty_quiescence_readback": q.decode_host_store_legacy_writer_quiescence_v1,
    "begin": q.decode_host_store_legacy_writer_quiescence_begin_v1,
    "sample1_continuation": q.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1,
    "sample2_continuation": q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1,
}
_TIMES = (10_000_000_000, 10_250_000_000, 10_250_000_000, 10_500_000_000, 10_750_000_000)
_EPOCH = "12" * 32
_TARGET = 10_500_000_000
_SUCCESS = [
    "cancel1", "epoch1", "now1", "provider1", "cancel2", "epoch2", "now2", "cancel3", "epoch3", "now3",
    "wait", "cancel4", "epoch4", "now4", "provider2", "cancel5", "epoch5", "now5",
]
_CHECKPOINT_FIELDS = (
    ("CANCEL_BEFORE_START", "CANCELLATION_EXCEPTION_BEFORE_START", "MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL", "CLOCK_EXCEPTION_INITIAL", "CLOCK_NON_INTEGER_INITIAL", "CLOCK_NEGATIVE_INITIAL", "DEADLINE_BEFORE_START"),
    ("CANCEL_DURING_PROVIDER1", "CANCELLATION_EXCEPTION_POST_PROVIDER1", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER1", "CLOCK_EXCEPTION_POST_PROVIDER1", "CLOCK_NON_INTEGER_POST_PROVIDER1", "CLOCK_ROLLBACK_POST_PROVIDER1", "PROVIDER1_RETURN_AT_OR_AFTER_EXPIRY"),
    ("CANCEL_BEFORE_RESUME_WAIT", "CANCELLATION_EXCEPTION_BEFORE_RESUME_WAIT", "MONOTONIC_EPOCH_IDENTITY_DRIFT_BEFORE_RESUME_WAIT", "CLOCK_EXCEPTION_RESUME", "CLOCK_NON_INTEGER_RESUME", "CLOCK_ROLLBACK_RESUME", "RESUME_AT_OR_AFTER_EXPIRY"),
    ("CANCEL_DURING_WAIT", "CANCELLATION_EXCEPTION_POST_WAIT", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_WAIT", "CLOCK_EXCEPTION_POST_WAIT", "CLOCK_NON_INTEGER_POST_WAIT", "CLOCK_ROLLBACK_POST_WAIT", "WAIT_RETURN_AT_OR_AFTER_EXPIRY"),
    ("CANCEL_DURING_PROVIDER2", "CANCELLATION_EXCEPTION_POST_PROVIDER2", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER2", "CLOCK_EXCEPTION_POST_PROVIDER2", "CLOCK_NON_INTEGER_POST_PROVIDER2", "CLOCK_ROLLBACK_POST_PROVIDER2", "PROVIDER2_RETURN_AT_OR_AFTER_EXPIRY"),
)


def _encode(value: _Record) -> bytes:
    """只通过各确切公开 encoder 编码测试 DTO。

    Args:
        value: 五种公开记录之一。
    Returns:
        公开 encoder 的规范字节。
    Raises:
        ValueError: 输入语义不合法。
    """
    if type(value) is q.HostStoreLegacyWriterQuiescenceRequestV1:
        return q.encode_host_store_legacy_writer_quiescence_request_v1(value)
    if type(value) is q.HostStoreLegacyWriterQuiescenceBeginV1:
        return q.encode_host_store_legacy_writer_quiescence_begin_v1(value)
    if type(value) is q.HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
        return q.encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(value)
    if type(value) is q.HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
        return q.encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(value)
    if type(value) is q.HostStoreLegacyWriterQuiescenceV1:
        return q.encode_host_store_legacy_writer_quiescence_v1(value)
    raise ValueError("测试只接受五种精确 DTO")


def _request(*, nonempty: bool = True) -> q.HostStoreLegacyWriterQuiescenceRequestV1:
    """恢复冻结的独立请求。

    Args:
        nonempty: 是否使用含 PROCESS 的完整 snapshot。
    Returns:
        公开 decoder 恢复的原请求。
    Raises:
        ValueError: 冻结 fixture 与合同不符。
    """
    return q.decode_host_store_legacy_writer_quiescence_request_v1(_fixture_raw("nonempty_quiescence_request" if nonempty else "quiescence_request"))


def _resign(wire: _JsonRecord) -> bytes:
    """用独立 stdlib 重算某种 Host 记录的自排除摘要。

    Args:
        wire: 已变异的完整测试对象。
    Returns:
        只有自身摘要被重算的规范字节。
    Raises:
        AssertionError: 测试记录缺少指定摘要字段。
    """
    names = ("canonical_request_sha256", "begin_sha256", "continuation_sha256", "record_sha256")
    schema = wire["schema_name"]
    assert type(schema) is str
    name = "canonical_request_sha256" if "REQUEST_V1" in schema else "begin_sha256" if "BEGIN_V1" in schema else "continuation_sha256" if "CONTINUATION_V1" in schema else "record_sha256"
    assert name in names and name in wire
    body = {key: value for key, value in wire.items() if key != name}
    wire[name] = hashlib.sha256(_json_bytes(body)).hexdigest()
    return _json_bytes(wire)


def _patch_request(**changes: _JsonValue) -> q.HostStoreLegacyWriterQuiescenceRequestV1:
    """从独立 wire 变更请求并通过公开 decoder 重建。

    Args:
        changes: 明确测试字段的替代值。
    Returns:
        原 byte authority 语义上的新合成请求。
    Raises:
        ValueError: 变更不符合公开请求合同。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw("nonempty_quiescence_request")))
    wire.update(changes)
    return q.decode_host_store_legacy_writer_quiescence_request_v1(_resign(wire))


def _sample1() -> q.HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
    """从冻结字节恢复独立首样本。

    Args:
        无。
    Returns:
        完整首样本。
    Raises:
        ValueError: fixture 不合法。
    """
    return q.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(_fixture_raw("sample1_continuation"))


def _sample2() -> q.HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
    """从冻结字节恢复独立第二样本。

    Args:
        无。
    Returns:
        完整第二样本。
    Raises:
        ValueError: fixture 不合法。
    """
    return q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(_fixture_raw("sample2_continuation"))


class _Cancellation:
    """按明确调用序列返回固定取消错误的合成令牌。"""

    def __init__(self, events: list[str], faults: dict[int, Exception]) -> None:
        """保存独立事件记录和逐次故障。

        Args:
            events: 本测试事件列表。
            faults: 一基调用序号及其错误。
        Returns:
            无。
        Raises:
            无。
        """
        self.events = events
        self.faults = faults
        self.calls = 0

    def raise_if_cancelled(self) -> None:
        """消费一次明确取消检查。

        Args:
            无。
        Returns:
            无。
        Raises:
            Exception: 当前调用指定的固定合成错误。
        """
        self.calls += 1
        self.events.append(f"cancel{self.calls}")
        if self.calls in self.faults:
            raise self.faults[self.calls]


class _MonotonicClock:
    """只读取构造者传入序列，完整记录五个检查点和既定等待。"""

    def __init__(
        self, events: list[str], cancellation: HostStoreQuiescenceCancellationV1,
        times: tuple[int | float | Exception, ...], epochs: tuple[str | int | Exception, ...], wait_error: Exception | None,
    ) -> None:
        """保存精确序列和依赖身份。

        Args:
            events: 本测试事件列表。
            cancellation: 同一取消令牌。
            times: fresh clock 返回或错误序列。
            epochs: 时钟代返回或错误序列。
            wait_error: 明确等待错误。
        Returns:
            无。
        Raises:
            无。
        """
        self.events = events
        self.cancellation = cancellation
        self.times = times
        self.epochs = epochs
        self.wait_error = wait_error
        self.now_calls = 0
        self.epoch_calls = 0
        self.wait_targets: list[int] = []

    def now_monotonic_ns(self) -> int:
        """恰消费一个明确 clock 值，允许测试注入非法 runtime 类型。

        Args:
            无。
        Returns:
            构造时指定的返回值。
        Raises:
            Exception: 构造时指定的合成错误。
        """
        self.now_calls += 1
        self.events.append(f"now{self.now_calls}")
        value = self.times[self.now_calls - 1]
        if isinstance(value, Exception):
            raise value
        return cast(int, value)

    def monotonic_epoch_identity_sha256(self) -> str:
        """恰消费一个明确时钟代观察。

        Args:
            无。
        Returns:
            构造时指定的身份。
        Raises:
            Exception: 构造时指定的错误。
        """
        self.epoch_calls += 1
        self.events.append(f"epoch{self.epoch_calls}")
        value = self.epochs[self.epoch_calls - 1]
        if isinstance(value, Exception):
            raise value
        return cast(str, value)

    def wait_until_monotonic_ns(self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1) -> None:
        """记录实际目标且保留同一令牌，完全不等待真实时间。

        Args:
            target_monotonic_ns: 实际公开步骤传入的目标。
            cancellation: 实际传入令牌。
        Returns:
            无。
        Raises:
            AssertionError: 令牌身份不一致。
            Exception: 指定的等待错误。
        """
        assert cancellation is self.cancellation
        self.events.append("wait")
        self.wait_targets.append(target_monotonic_ns)
        if self.wait_error is not None:
            raise self.wait_error


class DeterministicOfficialLauncherRegistrySnapshotProviderV1:
    """唯一命名的确定 provider，按构造者提供的完整元组顺序消费。"""

    def __init__(
        self, events: list[str], cancellation: HostStoreQuiescenceCancellationV1,
        values: tuple[OfficialLauncherRegistrySnapshotV1 | BaseException | None, ...], deadline: int,
    ) -> None:
        """固定 provider 的观察、错误序列和调用身份。

        Args:
            events: 共享事件列表。
            cancellation: 唯一取消令牌。
            values: 明确给定的值或错误序列。
            deadline: 必须传入的原始 deadline。
        Returns:
            无。
        Raises:
            无。
        """
        self.events = events
        self.cancellation = cancellation
        self.values = values
        self.deadline = deadline
        self.calls = 0

    def build_snapshot_v1(
        self, *, deadline_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> OfficialLauncherRegistrySnapshotV1:
        """消费一次原始样本，验证公开入口传入的期限和令牌。

        Args:
            deadline_monotonic_ns: 实际期限。
            cancellation: 实际令牌。
        Returns:
            构造时指定的完整 snapshot。
        Raises:
            AssertionError: 期限、令牌或调用次数不符。
            Exception: 构造时指定的 provider 错误。
        """
        assert deadline_monotonic_ns == self.deadline
        assert cancellation is self.cancellation
        self.calls += 1
        self.events.append(f"provider{self.calls}")
        value = self.values[self.calls - 1]
        if isinstance(value, BaseException):
            raise value
        return cast(OfficialLauncherRegistrySnapshotV1, value)


def _runtime(
    request: q.HostStoreLegacyWriterQuiescenceRequestV1, *, times: tuple[int | float | Exception, ...] = _TIMES,
    epochs: tuple[str | int | Exception, ...] = (_EPOCH,) * 5, cancels: dict[int, Exception] | None = None,
    values: tuple[OfficialLauncherRegistrySnapshotV1 | BaseException | None, ...] | None = None,
    wait_error: Exception | None = None,
) -> tuple[_Cancellation, _MonotonicClock, DeterministicOfficialLauncherRegistrySnapshotProviderV1, list[str]]:
    """建立不使用环境时钟或进程观察的独立合成运行。

    Args:
        request: 当前真实公开请求。
        times: 精确 clock 序列。
        epochs: 精确时钟代序列。
        cancels: 指定取消故障。
        values: 指定 provider 序列。
        wait_error: 指定等待故障。
    Returns:
        令牌、时钟、唯一 provider 和事件列表。
    Raises:
        无。
    """
    events: list[str] = []
    cancellation = _Cancellation(events, {} if cancels is None else cancels)
    clock = _MonotonicClock(events, cancellation, times, epochs, wait_error)
    provider = DeterministicOfficialLauncherRegistrySnapshotProviderV1(
        events, cancellation, (request.official_launcher_registry,) * 2 if values is None else values,
        request.expires_monotonic_ns,
    )
    return cancellation, clock, provider, events


@pytest.mark.parametrize("name", tuple(_CODECS))
def test_all_seven_frozen_payloads_roundtrip_through_exact_public_codecs(name: str) -> None:
    """选定七个独立原载荷与公开 encoder/decoder 逐字匹配。

    Args:
        name: 原冻结向量名。
    Returns:
        无。
    Raises:
        AssertionError: 规范字节或任一原哈希漂移。
    """
    raw = _fixture_raw(name)
    assert _encode(_CODECS[name](raw)) == raw


@pytest.mark.parametrize("nonempty", (False, True))
def test_normal_entrypoint_matches_roots_only_golden_and_exact_external_call_order(nonempty: bool) -> None:
    """正常公开入口恰执行五次检查、两次 provider 和一次原目标等待。

    Args:
        nonempty: 空或非空 PROCESS snapshot。
    Returns:
        无。
    Raises:
        AssertionError: 计数、顺序、对象身份、投影或冻结字节不符。
    """
    request = _request(nonempty=nonempty)
    token, clock, provider, events = _runtime(request)
    result = q.attest_host_store_legacy_writer_quiescence(
        request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token,
    )
    assert _encode(result) == _fixture_raw("nonempty_quiescence_readback" if nonempty else "quiescence_readback")
    assert events == _SUCCESS
    assert (provider.calls, token.calls, clock.epoch_calls, clock.now_calls, clock.wait_targets) == (2, 5, 5, 5, [_TARGET])
    assert result.official_launcher_discovery_source_sha256 == request.official_launcher_registry.discovery_source_root_sha256
    assert result.official_launcher_root_sha256 == request.official_launcher_registry.member_root_sha256


def test_request_builder_and_four_public_steps_match_all_nonempty_frozen_records() -> None:
    """独立公开语义 builder 与四个公开步骤完整对应原字节链。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 任一步与独立 V9 载荷不匹配。
    """
    request = _request()
    rebuilt = q.build_host_store_legacy_writer_quiescence_request_v1(
        os_family=request.os_family, workspace_root=request.workspace_root, workspace_identity_sha256=request.workspace_identity_sha256,
        db_path=request.db_path, database_identity_sha256=request.database_identity_sha256, parent_path=request.parent_path,
        parent_identity_sha256=request.parent_identity_sha256, p0_accepted_implementation_sha256=request.p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=request.f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=request.f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=request.f0_deployment_install_receipt_sha256,
        outer_attempt_id=request.outer_attempt_id, admission_block_epoch=request.admission_block_epoch,
        official_launcher_registry=request.official_launcher_registry, nonce=request.nonce,
        issued_at_utc_us=request.issued_at_utc_us, expires_at_utc_us=request.expires_at_utc_us,
        issued_monotonic_ns=request.issued_monotonic_ns, expires_monotonic_ns=request.expires_monotonic_ns,
    )
    assert _encode(rebuilt) == _fixture_raw("nonempty_quiescence_request")
    token, clock, provider, events = _runtime(request)
    begin = q.begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=clock, cancellation=token)
    assert _encode(begin) == _fixture_raw("begin")
    first = q.capture_host_store_legacy_writer_quiescence_sample1_v1(
        request=request, begin=begin, registry_provider=provider, monotonic_clock=clock, cancellation=token,
    )
    assert _encode(first) == _fixture_raw("sample1_continuation")
    second = q.resume_host_store_legacy_writer_quiescence_sample2_v1(
        request=request, sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=token,
    )
    assert _encode(second) == _fixture_raw("sample2_continuation")
    assert _encode(q.finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=first, sample2=second)) == _fixture_raw("nonempty_quiescence_readback")
    assert events == _SUCCESS


def test_resume_uses_published_sample1_without_recapture_and_final_is_pure() -> None:
    """独立重开首样本只再调用一次 provider，重开第二样本只纯 finalize。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 已携样本被重采或既定等待目标被改写。
    """
    request, first = _request(), _sample1()
    token, clock, provider, events = _runtime(request, times=_TIMES[2:], epochs=(_EPOCH,) * 3, values=(request.official_launcher_registry,))
    second = q.resume_host_store_legacy_writer_quiescence_sample2_v1(
        request=request, sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=token,
    )
    assert _encode(second) == _fixture_raw("sample2_continuation")
    assert (provider.calls, token.calls, clock.epoch_calls, clock.now_calls, clock.wait_targets) == (1, 3, 3, 3, [_TARGET])
    before = events.copy()
    for _ in range(2):
        result = q.finalize_host_store_legacy_writer_quiescence_v1(request=_request(), sample1=_sample1(), sample2=_sample2())
        assert _encode(result) == _fixture_raw("nonempty_quiescence_readback")
    assert events == before


@pytest.mark.parametrize("point", range(5))
@pytest.mark.parametrize("fault", ("cancel", "cancel_exception", "epoch_bad", "epoch_exception", "clock_bool", "clock_float", "clock_exception", "clock_rollback", "expiry_equal", "expiry_after"))
def test_each_checkpoint_uses_closed_precedence_and_stops_later_calls(point: int, fault: str) -> None:
    """五检查点的全部外部故障均按冻结原因短路后续动作。

    Args:
        point: 零基检查点。
        fault: 当前故障类型。
    Returns:
        无。
    Raises:
        AssertionError: 错误配对或短路顺序不符。
    """
    request = _request()
    times: list[int | float | Exception] = list(_TIMES)
    epochs: list[str | int | Exception] = [_EPOCH] * 5
    cancels: dict[int, Exception] = {}
    expected_code = ""
    column = 0
    last = f"now{point + 1}"
    if fault == "cancel":
        cancels[point + 1] = OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="TOKEN_CANCELLED")
        expected_code, column, last = "HOST_STORE_QUIESCENCE_CANCELLED", 0, f"cancel{point + 1}"
    elif fault == "cancel_exception":
        cancels[point + 1] = RuntimeError("synthetic cancellation failure")
        expected_code, column, last = "HOST_STORE_QUIESCENCE_CANCELLATION_FAILED", 1, f"cancel{point + 1}"
    elif fault.startswith("epoch"):
        epochs[point] = RuntimeError("synthetic epoch failure") if fault.endswith("exception") else "3" * 64 if point else "invalid"
        expected_code, column, last = "HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID", 2, f"epoch{point + 1}"
    elif fault == "clock_exception":
        times[point] = RuntimeError("synthetic clock failure")
        expected_code, column = "HOST_STORE_QUIESCENCE_CLOCK_FAILED", 3
    elif fault in ("clock_bool", "clock_float"):
        times[point] = True if fault == "clock_bool" else 1.0
        expected_code, column = "HOST_STORE_QUIESCENCE_CLOCK_INVALID", 4
    elif fault == "clock_rollback":
        times[point] = request.issued_monotonic_ns - 1 if point == 0 else _TIMES[point - 1] - 1
        expected_code, column = "HOST_STORE_QUIESCENCE_CLOCK_INVALID", 5
    else:
        times[point] = request.expires_monotonic_ns + int(fault == "expiry_after")
        expected_code, column = "HOST_STORE_QUIESCENCE_TIMEOUT", 6
    token, clock, provider, events = _runtime(request, times=tuple(times), epochs=tuple(epochs), cancels=cancels)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.code == expected_code
    assert caught.value.detail_code == _CHECKPOINT_FIELDS[point][column]
    assert caught.value.observation_index is None
    assert events == _SUCCESS[:_SUCCESS.index(last) + 1]


@pytest.mark.parametrize("point", (1, 3, 4))
@pytest.mark.parametrize("dominant", ("cancel", "epoch", "clock", "expiry", "pending"))
def test_pending_external_exception_yields_to_postcheck_precedence(point: int, dominant: str) -> None:
    """provider 和 wait 错误先保留，返回后更高优先级检查能够覆盖它。

    Args:
        point: provider1、wait 或 provider2 后检查点。
        dominant: 本次实际主导失败。
    Returns:
        无。
    Raises:
        AssertionError: 提前抛出了被更高优先级覆盖的 pending error。
    """
    request = _request()
    values: list[OfficialLauncherRegistrySnapshotV1 | Exception | None] = [request.official_launcher_registry] * 2
    wait_error = RuntimeError("synthetic pending wait") if point == 3 else None
    if point != 3:
        values[0 if point == 1 else 1] = RuntimeError("synthetic pending provider")
    times: list[int | float | Exception] = list(_TIMES)
    epochs: list[str | int | Exception] = [_EPOCH] * 5
    cancels: dict[int, Exception] = {}
    if dominant == "cancel":
        cancels[point + 1] = OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="TOKEN_CANCELLED")
        code, detail = "HOST_STORE_QUIESCENCE_CANCELLED", _CHECKPOINT_FIELDS[point][0]
        epochs[point] = "bad epoch also present"
        times[point] = RuntimeError("clock failure also present")
    elif dominant == "epoch":
        epochs[point] = "3" * 64
        times[point] = RuntimeError("clock failure also present")
        code, detail = "HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID", _CHECKPOINT_FIELDS[point][2]
    elif dominant == "clock":
        times[point] = RuntimeError("clock failure also present")
        code, detail = "HOST_STORE_QUIESCENCE_CLOCK_FAILED", _CHECKPOINT_FIELDS[point][3]
    elif dominant == "expiry":
        times[point] = request.expires_monotonic_ns
        code, detail = "HOST_STORE_QUIESCENCE_TIMEOUT", _CHECKPOINT_FIELDS[point][6]
    else:
        if point == 3:
            times[point] = _TARGET - 1
            code, detail = "HOST_STORE_QUIESCENCE_WAIT_FAILED", "WAIT_EXCEPTION"
        else:
            code, detail = "HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED", "PROVIDER1_EXCEPTION" if point == 1 else "PROVIDER2_EXCEPTION"
    token, clock, provider, _ = _runtime(request, times=tuple(times), epochs=tuple(epochs), values=tuple(values), cancels=cancels, wait_error=wait_error)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == (code, detail)
    assert provider.calls == (2 if point == 4 else 1)


def test_provider_cannot_forge_token_cancellation_and_wait_cannot_return_early() -> None:
    """provider 的取消错误仍属 provider failure，正常 wait 必须达到原目标。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 外部错误被误当令牌取消或 early wait 通过。
    """
    request = _request()
    external_cancel = OfficialLauncherEvidenceError(OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="TOKEN_CANCELLED")
    token, clock, provider, events = _runtime(request, values=(external_cancel,))
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED", "PROVIDER1_EXCEPTION")
    assert events == _SUCCESS[:7]
    times = (*_TIMES[:3], _TARGET - 1, _TIMES[4])
    token, clock, provider, events = _runtime(request, times=times)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_QUIESCENCE_WAIT_EARLY_RETURN", "WAIT_RETURNED_BEFORE_TARGET")
    assert events == _SUCCESS[:14]


@pytest.mark.parametrize("case", ("before_issue", "at_issue", "target_overflow", "target_at_expiry"))
def test_controller_adjudicated_begin_boundary_pairs(case: str) -> None:
    """验证四个明确裁决的 BEGIN 时间边界及原等待目标。

    Args:
        case: 对应明确边界。
    Returns:
        无。
    Raises:
        AssertionError: 正数负相对偏移或目标溢出映射不符。
    """
    request = _request()
    times: tuple[int | float | Exception, ...] = _TIMES
    if case == "before_issue":
        times = (request.issued_monotonic_ns - 1, *_TIMES[1:])
    elif case == "target_overflow":
        maximum = (1 << 63) - 1
        request = _patch_request(issued_monotonic_ns=maximum - 100_000_000, expires_monotonic_ns=maximum)
        times = (maximum - 100_000_000,)
    elif case == "target_at_expiry":
        request = _patch_request(expires_monotonic_ns=_TARGET)
    token, clock, provider, events = _runtime(request, times=times)
    if case == "at_issue":
        begin = q.begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=clock, cancellation=token)
        assert begin.now0_monotonic_ns == request.issued_monotonic_ns
        assert begin.wait_target_monotonic_ns == _TARGET
    else:
        with pytest.raises(q.HostStoreQuiescenceError) as caught:
            q.begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=clock, cancellation=token)
        assert (caught.value.code, caught.value.detail_code) == (
            ("HOST_STORE_QUIESCENCE_CLOCK_INVALID", "CLOCK_NEGATIVE_INITIAL") if case == "before_issue"
            else ("HOST_STORE_QUIESCENCE_TIMEOUT", "DEADLINE_BEFORE_START")
        )
    assert events == _SUCCESS[:3]
    assert provider.calls == 0


@pytest.mark.parametrize("ordinal", (1, 2))
def test_derived_utc_overflow_is_checked_at_the_actual_sample(ordinal: int) -> None:
    """正常单调时钟路径中的 issue UTC 加法溢出按对应样本报告。

    Args:
        ordinal: 发生溢出的样本序号。
    Returns:
        无。
    Raises:
        AssertionError: UTC 整数溢出未按固定原因停止。
    """
    request = _patch_request(issued_at_utc_us=(1 << 63) - 1 - (100_000 if ordinal == 1 else 500_000), expires_at_utc_us=(1 << 63) - 1)
    token, clock, provider, _ = _runtime(request)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.code == "HOST_STORE_QUIESCENCE_CLOCK_INVALID"
    assert caught.value.detail_code == ("UTC_DERIVATION_OVERFLOW_SAMPLE1" if ordinal == 1 else "UTC_DERIVATION_OVERFLOW_SAMPLE2")
    assert provider.calls == ordinal


def test_resumed_wait_still_uses_persisted_target_when_it_has_already_passed() -> None:
    """重开时目标已过仍调用一次 wait，并使用 sample1 原目标。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 目标被重算成 resume_now 加间隔。
    """
    request = _request()
    token, clock, provider, _ = _runtime(request, times=(10_700_000_000, 10_700_000_000, 10_750_000_000), epochs=(_EPOCH,) * 3, values=(request.official_launcher_registry,))
    second = q.resume_host_store_legacy_writer_quiescence_sample2_v1(
        request=request, sample1=_sample1(), registry_provider=provider, monotonic_clock=clock, cancellation=token,
    )
    assert second.wait_target_monotonic_ns == _TARGET
    assert clock.wait_targets == [_TARGET]
    assert provider.calls == 1
    assert q.finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=_sample1(), sample2=second).sample2_utc_us == 1_750_000


def _fd_snapshot(role: str) -> _JsonRecord:
    """独立构造含真实 PROCESS 和同代 FD 身份的合成 snapshot。

    Args:
        role: SQLite、WAL 或 SHM 角色字面。
    Returns:
        所有根和排序均正确的 snapshot 对象。
    Raises:
        AssertionError: 测试 fixture 结构错误。
    """
    wire = _snapshot_wire()
    process = _row_wire(wire)
    fd: _JsonRecord = {**process, "kind": "HOST_STORE_FD", "fd": 3, "fd_role": role, "st_dev": 42, "st_ino": 123}
    _member_wire(wire)["observations"] = sorted([process, fd], key=_json_bytes)
    return cast(_JsonRecord, json.loads(_refresh(wire)))


@pytest.mark.parametrize("role", ("HOST_STORE_SQLITE", "HOST_STORE_WAL", "HOST_STORE_SHM"))
def test_exact_request_fd_snapshot_is_rejected_as_writer_at_sample1(role: str) -> None:
    """请求及 provider 的同一合法 FD snapshot 真实进入 writer 拒绝分支。

    Args:
        role: FD 角色。
    Returns:
        无。
    Raises:
        AssertionError: writer 被漏检或错误地先当漂移。
    """
    request = _patch_request(official_launcher_registry=_fd_snapshot(role))
    token, clock, provider, _ = _runtime(request)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT", "WRITER_PRESENT_SAMPLE1")
    assert caught.value.observation_index == 0
    assert provider.calls == 1


@pytest.mark.parametrize("ordinal", (1, 2))
def test_new_fd_snapshot_is_drift_before_writer_check(ordinal: int) -> None:
    """请求没有 FD 时，provider 新增 FD 先按完整 snapshot 漂移拒绝。

    Args:
        ordinal: 首样本或第二样本。
    Returns:
        无。
    Raises:
        AssertionError: writer 分支覆盖了冻结的完整字节比较优先级。
    """
    request = _request()
    writer = decode_official_launcher_registry_snapshot_v1(_json_bytes(_fd_snapshot("HOST_STORE_SQLITE")))
    values = (writer,) if ordinal == 1 else (request.official_launcher_registry, writer)
    token, clock, provider, _ = _runtime(request, values=values)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.code == "HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT"
    assert caught.value.detail_code == ("SNAPSHOT1_REQUEST_MISMATCH" if ordinal == 1 else "SNAPSHOT2_REQUEST_MISMATCH")
    assert caught.value.observation_index is None


@pytest.mark.parametrize("ordinal", (1, 2))
@pytest.mark.parametrize("mutation", ("unknown", "count", "root", "launcher", "pid_start", "missing", "wrong_type"))
def test_host_maps_public_neutral_validation_failures_without_private_reimplementation(ordinal: int, mutation: str) -> None:
    """provider 敌手值经 S1 公开 encoder 拒绝后映射固定 Host observation 错误。

    Args:
        ordinal: provider 序号。
        mutation: 运行时破坏的中立字段。
    Returns:
        无。
    Raises:
        AssertionError: 中立错误泄漏或 Host 另行宽松解释。
    """
    request = _request()
    candidate = decode_official_launcher_registry_snapshot_v1(_fixture_raw("nonempty_launcher_snapshot"))
    member = candidate.members[0]
    row = member.observations[0]
    if mutation == "unknown":
        object.__setattr__(member, "observed_state", "UNKNOWN")
    elif mutation == "count":
        object.__setattr__(member, "process_count", 0)
    elif mutation == "root":
        object.__setattr__(member, "evidence_root_sha256", "0" * 64)
    elif mutation == "launcher":
        object.__setattr__(row, "launcher_id", "invalid")
    elif mutation == "pid_start":
        object.__setattr__(row, "process_start_identity_sha256", "3" * 64)
    elif mutation == "missing":
        object.__setattr__(row, "pid", None)
    else:
        candidate = cast(OfficialLauncherRegistrySnapshotV1, None)
    values = (candidate,) if ordinal == 1 else (request.official_launcher_registry, candidate)
    token, clock, provider, _ = _runtime(request, values=values)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code, caught.value.observation_index) == (
        "HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID", None,
    )


_FIELD_CASES = tuple(
    (name, field)
    for name in ("nonempty_quiescence_request", "begin", "sample1_continuation", "sample2_continuation", "nonempty_quiescence_readback")
    for field in cast(_JsonRecord, json.loads(_fixture_raw(name)))
)


@pytest.mark.parametrize("name,field", _FIELD_CASES)
def test_every_codec_field_rejects_type_null_or_literal_tamper(name: str, field: str) -> None:
    """每个冻结字段单独变异，重算其余合法 self hash 后仍拒绝。

    Args:
        name: 对应冻结记录。
        field: 单一变异字段。
    Returns:
        无。
    Raises:
        AssertionError: 非法字段经 decoder 接受。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw(name)))
    original = wire[field]
    wire[field] = True if type(original) is int else None
    if field in ("schema_name", "canonical_request_sha256", "begin_sha256", "continuation_sha256", "record_sha256"):
        raw = _json_bytes(wire)
    else:
        raw = _resign(wire)
    with pytest.raises(ValueError):
        _CODECS[name](raw)


@pytest.mark.parametrize("name", tuple(_CODECS))
@pytest.mark.parametrize("mode", ("missing", "extra", "duplicate", "whitespace", "lf", "bom", "non_utf8", "truncated", "float", "nan"))
def test_all_record_codecs_reject_noncanonical_and_nonclosed_wire(name: str, mode: str) -> None:
    """五类 codec 的完整键集及原始规范字节均 fail closed。

    Args:
        name: 独立冻结记录名。
        mode: 当前键或字节变异。
    Returns:
        无。
    Raises:
        AssertionError: 非闭合或非规范原字节通过。
    """
    raw = _fixture_raw(name)
    wire = cast(_JsonRecord, json.loads(raw))
    if mode == "missing":
        del wire["schema_version"]
        raw = _json_bytes(wire)
    elif mode == "extra":
        wire["unexpected"] = None
        raw = _resign(wire)
    elif mode == "duplicate":
        raw = raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1', 1)
    elif mode == "whitespace":
        raw = raw.replace(b":", b": ", 1)
    elif mode == "lf":
        raw += b"\n"
    elif mode == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif mode == "non_utf8":
        raw = b"\xff" + raw
    elif mode == "truncated":
        raw = raw[:-1]
    else:
        raw = raw.replace(b'"schema_version":1', b'"schema_version":' + (b"1.0" if mode == "float" else b"NaN"))
    with pytest.raises(ValueError):
        _CODECS[name](raw)


@pytest.mark.parametrize("field", ("workspace_root", "db_path", "parent_path"))
@pytest.mark.parametrize("bad", ("relative/path", "/safe//leaf", "/safe/./leaf", "/safe/../leaf", "/safe/leaf/", "/safe/e\u0301", "/safe/\x00leaf", "/safe/\nleaf", "/safe/\u0085leaf"))
def test_request_path_decoder_checks_raw_text_before_constructing_path(field: str, bad: str) -> None:
    """原始别名、非 NFC 和控制字符不能被 Path 归一化后放过。

    Args:
        field: 原路径字段。
        bad: 非规范原始拼写。
    Returns:
        无。
    Raises:
        AssertionError: 纯 decoder 接受不规范路径。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw("nonempty_quiescence_request")))
    wire[field] = bad
    with pytest.raises(ValueError):
        q.decode_host_store_legacy_writer_quiescence_request_v1(_resign(wire))


@pytest.mark.parametrize("field,bad", (
    ("outer_attempt_id", "0" * 30), ("outer_attempt_id", "A" * 32), ("outer_attempt_id", "g" * 32),
    ("nonce", "0" * 62), ("nonce", "A" * 64), ("nonce", "g" * 64),
    ("admission_block_epoch", -1), ("admission_block_epoch", 1 << 63),
    ("issued_at_utc_us", -1), ("expires_at_utc_us", 1 << 63),
    ("expires_monotonic_ns", _TIMES[0]), ("expires_monotonic_ns", _TIMES[0] + 300_000_000_001),
    ("sample_interval_ns", 1), ("os_family", "MACOS"),
    ("p0_accepted_implementation_sha256", "A" * 64), ("database_identity_sha256", "0" * 63),
    ("parent_identity_sha256", "g" * 64), ("workspace_identity_sha256", "α" * 64),
))
def test_request_grammar_time_and_cross_snapshot_constraints_survive_rehash(field: str, bad: _JsonValue) -> None:
    """请求自身语法、边界和 nested OS 必须独立成立。

    Args:
        field: 变异字段。
        bad: 非法语义值。
    Returns:
        无。
    Raises:
        AssertionError: 重算 hash 后非法请求通过。
    """
    with pytest.raises(ValueError):
        _patch_request(**{field: bad})


def test_request_encoders_and_public_steps_reject_direct_hostile_dtos_before_external_calls() -> None:
    """直接 DTO 替换不能绕过 pure encoder 和真实公开入口的请求检查。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 请求错误发生前已经调用外部边界。
    """
    request = _request()
    candidates = (
        replace(request, nonce=b"short"), replace(request, admission_block_epoch=True),
        replace(request, workspace_root=Path("relative")), replace(request, canonical_request_sha256="0" * 64),
        replace(request, official_launcher_registry=cast(OfficialLauncherRegistrySnapshotV1, None)),
    )
    for invalid in candidates:
        token, clock, provider, events = _runtime(request)
        with pytest.raises(ValueError):
            _encode(invalid)
        with pytest.raises(ValueError):
            q.attest_host_store_legacy_writer_quiescence(request=invalid, registry_provider=provider, monotonic_clock=clock, cancellation=token)
        assert events == []
    for decoder in _CODECS.values():
        with pytest.raises(ValueError):
            decoder(cast(bytes, bytearray(b"{}")))


def _rehash_sample1(**changes: _JsonValue) -> q.HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
    """独立重建 BEGIN 指针并重算首样本 self hash。

    Args:
        changes: 指定的首样本字段变异。
    Returns:
        通过独立本地 codec 的完整续接记录。
    Raises:
        ValueError: 变异违反本地 codec。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw("sample1_continuation")))
    wire.update(changes)
    begin = cast(_JsonRecord, json.loads(_fixture_raw("begin")))
    for name in ("canonical_request_sha256", "admission_block_epoch", "monotonic_epoch_identity_sha256", "now0_monotonic_ns", "wait_target_monotonic_ns"):
        begin[name] = wire[name]
    begin = cast(_JsonRecord, json.loads(_resign(begin)))
    wire["begin_sha256"] = begin["begin_sha256"]
    return q.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(_resign(wire))


@pytest.mark.parametrize("field,bad,expected", (
    ("canonical_request_sha256", "3" * 64, "SAMPLE1_REQUEST_MISMATCH"),
    ("admission_block_epoch", 8, "SAMPLE1_REQUEST_MISMATCH"),
    ("sample1_utc_us", 1_250_001, "SAMPLE1_CONTINUATION_HASH_MISMATCH"),
))
def test_locally_valid_rehashed_sample1_cannot_splice_request_or_utc(field: str, bad: _JsonValue, expected: str) -> None:
    """本地 codec 和自hash正确的首样本仍须通过真实 request context。

    Args:
        field: 被拼接字段。
        bad: 单字段变异。
        expected: 冻结 context 原因。
    Returns:
        无。
    Raises:
        AssertionError: context 错误未在外部动作前拒绝。
    """
    request = _request()
    sample = _rehash_sample1(**{field: bad})
    assert _encode(sample)
    token, clock, provider, events = _runtime(request)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.resume_host_store_legacy_writer_quiescence_sample2_v1(request=request, sample1=sample, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", expected)
    assert events == []


@pytest.mark.parametrize("field,bad", (
    ("sample1_continuation_sha256", "3" * 64), ("monotonic_epoch_identity_sha256", "3" * 64),
    ("wait_target_monotonic_ns", _TARGET - 1), ("sample2_utc_us", 1_750_001),
))
def test_locally_valid_rehashed_sample2_cannot_splice_complete_prior_chain(field: str, bad: _JsonValue) -> None:
    """second continuation 的独立 codec 无法替代完整前驱关系核验。

    Args:
        field: 被拼接字段。
        bad: 本地合法、上下文不符的值。
    Returns:
        无。
    Raises:
        AssertionError: finalize 仅信任独立自hash。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw("sample2_continuation")))
    wire[field] = bad
    second = q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(_resign(wire))
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.finalize_host_store_legacy_writer_quiescence_v1(request=_request(), sample1=_sample1(), sample2=second)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE2_CONTINUATION_HASH_MISMATCH")


@pytest.mark.parametrize("sample", (1, 2))
@pytest.mark.parametrize("field,bad", (
    ("root", "3" * 64), ("count", 0), ("file", "3" * 64), ("self", "3" * 64),
))
def test_continuation_inventory_and_self_hash_tamper_fails_public_step(sample: int, field: str, bad: _JsonValue) -> None:
    """直接完整 DTO 的 inventory、文件摘要或自hash损坏均被调用入口重验。

    Args:
        sample: 首样本或第二样本。
        field: 被破坏派生字段。
        bad: 错误但类型合法的值。
    Returns:
        无。
    Raises:
        AssertionError: 入口信任未验证的 DTO。
    """
    names = {"root": f"sample{sample}_root_sha256", "count": f"sample{sample}_row_count", "file": f"sample{sample}_snapshot_file_sha256", "self": "continuation_sha256"}
    if sample == 1:
        first = replace(_sample1(), **{names[field]: bad})
        token, clock, provider, events = _runtime(_request())
        with pytest.raises(q.HostStoreQuiescenceError) as caught:
            q.resume_host_store_legacy_writer_quiescence_sample2_v1(request=_request(), sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=token)
        assert caught.value.detail_code == "SAMPLE1_CONTINUATION_HASH_MISMATCH"
        assert events == []
    else:
        second = replace(_sample2(), **{names[field]: bad})
        with pytest.raises(q.HostStoreQuiescenceError) as caught:
            q.finalize_host_store_legacy_writer_quiescence_v1(request=_request(), sample1=_sample1(), sample2=second)
        assert caught.value.detail_code == "SAMPLE2_CONTINUATION_HASH_MISMATCH"


def test_context_checks_request_epoch_begin_target_and_negative_relative_tamper_before_sampling() -> None:
    """跨请求、错代、目标和负相对时间篡改在真实采样前停止。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 续接上下文错误未按固定码提前拒绝。
    """
    request = _request()
    begin = q.decode_host_store_legacy_writer_quiescence_begin_v1(_fixture_raw("begin"))
    for invalid, expected in (
        (replace(begin, canonical_request_sha256="3" * 64), "BEGIN_REQUEST_MISMATCH"),
        (replace(begin, admission_block_epoch=8), "BEGIN_REQUEST_MISMATCH"),
        (replace(begin, wait_target_monotonic_ns=_TARGET + 1), "BEGIN_WAIT_TARGET_INVALID"),
        (replace(begin, begin_sha256="3" * 64), "BEGIN_REQUEST_MISMATCH"),
    ):
        token, clock, provider, events = _runtime(request)
        with pytest.raises(q.HostStoreQuiescenceError) as caught:
            q.capture_host_store_legacy_writer_quiescence_sample1_v1(request=request, begin=invalid, registry_provider=provider, monotonic_clock=clock, cancellation=token)
        assert caught.value.detail_code == expected
        assert events == []
    # 负 UTC 相对偏移已被更早的 BEGIN/request 时间不变量支配。
    first = _rehash_sample1(now0_monotonic_ns=0, wait_target_monotonic_ns=500_000_000, sample1_monotonic_ns=0)
    token, clock, provider, events = _runtime(request)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.resume_host_store_legacy_writer_quiescence_sample2_v1(request=request, sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.detail_code == "SAMPLE1_CONTINUATION_HASH_MISMATCH"
    assert events == []


@pytest.mark.parametrize("mutation", ("unknown", "count", "root", "launcher", "duplicate", "fd_without_process"))
def test_request_nested_neutral_semantics_cannot_be_repaired_by_rehash(mutation: str) -> None:
    """完整 nested snapshot 和 request hash 都重算后，坏中立语义仍非法。

    Args:
        mutation: 独立 nested 语义变异。
    Returns:
        无。
    Raises:
        AssertionError: Host 请求 decoder 吞掉了中立语义错误。
    """
    wire = _snapshot_wire()
    member, row = _member_wire(wire), _row_wire(wire)
    if mutation == "unknown":
        member["observed_state"] = "UNKNOWN"
    elif mutation == "count":
        member["process_count"] = 0
    elif mutation == "root":
        member["evidence_root_sha256"] = "3" * 64
    elif mutation == "launcher":
        row["launcher_id"] = "3" * 64
    elif mutation == "duplicate":
        _items(member["observations"]).append(row.copy())
    else:
        member["observations"] = [{**row, "kind": "HOST_STORE_FD", "fd": 3, "fd_role": "HOST_STORE_WAL", "st_dev": 0, "st_ino": 0}]
    # count/root 需要保留错误字段，其余敌手场景独立重算各层根。
    raw = _seal(wire) if mutation in ("count", "root") else _refresh(wire)
    with pytest.raises(ValueError):
        _patch_request(official_launcher_registry=_record(cast(_JsonValue, json.loads(raw))))


def test_locally_valid_snapshot_generation_change_is_context_drift_even_with_same_inventory() -> None:
    """只比较 inventory roots 无法替代完整 nested snapshot 字节关系。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 完整 snapshot 的 generation 漂移未被拒绝。
    """
    snapshot_wire = _snapshot_wire()
    snapshot_wire["generation"] = 8
    changed_raw = _seal(snapshot_wire)
    changed = decode_official_launcher_registry_snapshot_v1(changed_raw)
    request = _request()
    token, clock, provider, _ = _runtime(request, values=(changed,))
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.detail_code == "SNAPSHOT1_REQUEST_MISMATCH"
    wire = cast(_JsonRecord, json.loads(_fixture_raw("sample1_continuation")))
    wire["official_launcher_registry"] = cast(_JsonValue, json.loads(changed_raw))
    wire["sample1_snapshot_file_sha256"] = hashlib.sha256(changed_raw).hexdigest()
    first = q.decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(_resign(wire))
    assert first.sample1_root_sha256 == _sample1().sample1_root_sha256
    token, clock, provider, events = _runtime(request)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.resume_host_store_legacy_writer_quiescence_sample2_v1(request=request, sample1=first, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert caught.value.detail_code == "SNAPSHOT1_REQUEST_MISMATCH"
    assert events == []


def test_sample2_request_mismatch_and_complete_time_order_are_independently_checked() -> None:
    """第二样本本地合法还须匹配 request 和首样本完整时间序。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 跨对象请求或时间关系未核对。
    """
    for field, value in (("canonical_request_sha256", "3" * 64), ("admission_block_epoch", 8)):
        wire = cast(_JsonRecord, json.loads(_fixture_raw("sample2_continuation")))
        wire[field] = value
        second = q.decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(_resign(wire))
        with pytest.raises(q.HostStoreQuiescenceError) as caught:
            q.finalize_host_store_legacy_writer_quiescence_v1(request=_request(), sample1=_sample1(), sample2=second)
        assert caught.value.detail_code == "SAMPLE2_REQUEST_MISMATCH"
    first = _rehash_sample1(sample1_monotonic_ns=10_700_000_000, sample1_utc_us=1_700_000)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.finalize_host_store_legacy_writer_quiescence_v1(request=_request(), sample1=first, sample2=_sample2())
    assert caught.value.detail_code == "SAMPLE2_CONTINUATION_HASH_MISMATCH"


def test_runtime_error_is_read_only_and_enforces_closed_pairs_and_index_bounds() -> None:
    """闭集错误属性、配对和可定位索引保持冻结约束。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 错误合同被放宽或可改写。
    """
    error = q.HostStoreQuiescenceError("HOST_STORE_QUIESCENCE_TIMEOUT", detail_code="DEADLINE_BEFORE_START", observation_index=None)
    for name in ("code", "detail_code", "observation_index"):
        with pytest.raises(AttributeError):
            setattr(error, name, None)
    with pytest.raises(ValueError):
        q.HostStoreQuiescenceError("HOST_STORE_QUIESCENCE_TIMEOUT", detail_code="CANCEL_BEFORE_START", observation_index=None)
    for invalid in (-1, True, 65535):
        with pytest.raises(ValueError):
            q.HostStoreQuiescenceError("HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT", detail_code="WRITER_PRESENT_SAMPLE1", observation_index=invalid)
    assert str(error) == "HOST_STORE_QUIESCENCE_TIMEOUT DEADLINE_BEFORE_START"


def test_public_step_signatures_dto_order_and_sole_composition_are_exact() -> None:
    """公开 DTO 与四步组合保持冻结图，Host 只导入中立公开名字。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 字段、关键字签名、组合或依赖漂移。
    """
    request = _request()
    for value in (request, q.decode_host_store_legacy_writer_quiescence_begin_v1(_fixture_raw("begin")), _sample1(), _sample2(), q.decode_host_store_legacy_writer_quiescence_v1(_fixture_raw("nonempty_quiescence_readback"))):
        assert not hasattr(value, "__dict__")
        for parameter in inspect.signature(type(value)).parameters.values():
            assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
            assert parameter.default is inspect.Parameter.empty
        assert all(field.default is MISSING and field.default_factory is MISSING for field in fields(value))
        with pytest.raises(AttributeError):
            setattr(value, "schema_version", 2)
    assert tuple(inspect.signature(q.begin_host_store_legacy_writer_quiescence_v1).parameters) == ("request", "monotonic_clock", "cancellation")
    assert tuple(inspect.signature(q.capture_host_store_legacy_writer_quiescence_sample1_v1).parameters) == ("request", "begin", "registry_provider", "monotonic_clock", "cancellation")
    assert tuple(inspect.signature(q.resume_host_store_legacy_writer_quiescence_sample2_v1).parameters) == ("request", "sample1", "registry_provider", "monotonic_clock", "cancellation")
    assert tuple(inspect.signature(q.finalize_host_store_legacy_writer_quiescence_v1).parameters) == ("request", "sample1", "sample2")
    tree = ast.parse(Path(q.__file__).read_text())
    composition = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "attest_host_store_legacy_writer_quiescence")
    calls = [node.func.id for node in ast.walk(composition) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
    assert calls == [
        "begin_host_store_legacy_writer_quiescence_v1", "capture_host_store_legacy_writer_quiescence_sample1_v1",
        "resume_host_store_legacy_writer_quiescence_sample2_v1", "finalize_host_store_legacy_writer_quiescence_v1",
    ]
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not node.module or not node.module.startswith(("dayu.services", "dayu.wechat", "dayu.packaging", "dayu.workspace"))
            if node.module == "dayu.contracts.official_launcher_evidence":
                assert all(not name.name.startswith("_") for name in node.names)
        elif isinstance(node, ast.FunctionDef) and (node.name.startswith("_q_") or "legacy_writer_quiescence" in node.name):
            assert node.returns is not None
            assert all(arg.annotation is not None for arg in (*node.args.args, *node.args.kwonlyargs) if arg.arg != "self")


def test_complete_host_public_exports_match_v9_literal_graph() -> None:
    """完整Host公开图必须与V9的唯一字面闭集相等。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 公开名字新增、缺失或顺序漂移。
    """
    assert q.__all__ == (
        'HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1',
        'HostStoreConnectionAdmissionKindV1',
        'HostStoreMaintenanceStateV1',
        'HostStoreMaintenanceDatabaseStateV1',
        'HostStoreMaintenanceMarkerPublicationDispositionV1',
        'HostStoreMaintenanceMarkerRemovalDispositionV1',
        'HostStorePrivateCreationUmaskAuthorityV1',
        'HostStoreConnectionAdmissionRequestV1',
        'HostStoreConnectionAdmissionReadbackV1',
        'HostStoreTrustedInternalAdmissionReadbackV1',
        'HostStoreTrustedInternalAdmissionVerifierV1',
        'HostStoreTrustedAdmissionUtcClockV1',
        'HostStoreFilesystemLimitsV1',
        'HOST_STORE_FILESYSTEM_LIMITS_V1',
        'HostStoreMaintenanceScopeV1',
        'HostStoreMaintenanceMarkerV1',
        'HostStoreMaintenanceMarkerReadbackV1',
        'HostStoreMaintenanceMarkerRemovalIntentV1',
        'HostStoreMaintenanceMarkerRemovalReadbackV1',
        'HostStoreLegacyWriterQuiescenceRequestV1',
        'HostStoreLegacyWriterQuiescenceBeginV1',
        'HostStoreLegacyWriterQuiescenceSample1ContinuationV1',
        'HostStoreLegacyWriterQuiescenceSample2ContinuationV1',
        'HostStoreLegacyWriterQuiescenceV1',
        'HostStoreConnectionAdmissionDenied',
        'HostStoreMaintenancePersistenceError',
        'HostStoreQuiescenceError',
        'establish_host_store_private_creation_umask_authority_v1',
        'build_host_store_official_legacy_admission_request_v1',
        'build_host_store_trusted_internal_admission_request_v1',
        'encode_host_store_connection_admission_request_v1',
        'decode_host_store_connection_admission_request_v1',
        'encode_host_store_connection_admission_readback_v1',
        'decode_host_store_connection_admission_readback_v1',
        'build_host_store_maintenance_marker_v1',
        'encode_host_store_maintenance_marker_v1',
        'decode_host_store_maintenance_marker_v1',
        'encode_host_store_maintenance_marker_removal_intent_v1',
        'decode_host_store_maintenance_marker_removal_intent_v1',
        'encode_host_store_maintenance_marker_removal_readback_v1',
        'decode_host_store_maintenance_marker_removal_readback_v1',
        'publish_host_store_maintenance_marker_v1',
        'remove_host_store_maintenance_marker_v1',
        'build_host_store_legacy_writer_quiescence_request_v1',
        'encode_host_store_legacy_writer_quiescence_request_v1',
        'decode_host_store_legacy_writer_quiescence_request_v1',
        'encode_host_store_legacy_writer_quiescence_begin_v1',
        'decode_host_store_legacy_writer_quiescence_begin_v1',
        'encode_host_store_legacy_writer_quiescence_sample1_continuation_v1',
        'decode_host_store_legacy_writer_quiescence_sample1_continuation_v1',
        'encode_host_store_legacy_writer_quiescence_sample2_continuation_v1',
        'decode_host_store_legacy_writer_quiescence_sample2_continuation_v1',
        'encode_host_store_legacy_writer_quiescence_v1',
        'decode_host_store_legacy_writer_quiescence_v1',
        'resolve_host_store_maintenance_scope',
        'read_host_store_maintenance_marker',
        'decide_host_store_connection_admission',
        'require_host_store_connection_admission',
        'begin_host_store_legacy_writer_quiescence_v1',
        'capture_host_store_legacy_writer_quiescence_sample1_v1',
        'resume_host_store_legacy_writer_quiescence_sample2_v1',
        'finalize_host_store_legacy_writer_quiescence_v1',
        'attest_host_store_legacy_writer_quiescence',
    )


@pytest.mark.parametrize("signal", (KeyboardInterrupt, SystemExit))
def test_provider_process_control_exceptions_propagate_without_postcheck(signal: type[BaseException]) -> None:
    """进程控制 BaseException 继续终止，不被降格为 provider failure。

    Args:
        signal: 合成进程控制异常类型。
    Returns:
        无。
    Raises:
        AssertionError: 进程控制被吞掉或执行了冻结之外的 postcheck。
    """
    request = _request()
    token, clock, provider, events = _runtime(request, values=(signal(),))
    with pytest.raises(signal):
        q.attest_host_store_legacy_writer_quiescence(request=request, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert events == _SUCCESS[:4]


@pytest.mark.parametrize("name,field,bad", (
    ("sample1_continuation", "sample1_row_count", 65536),
    ("sample2_continuation", "sample2_row_count", 65536),
    ("nonempty_quiescence_readback", "official_launcher_count", 4097),
    ("nonempty_quiescence_readback", "sample1_row_count", 65536),
    ("nonempty_quiescence_readback", "sample2_row_count", 65536),
    ("begin", "now0_monotonic_ns", -1), ("begin", "wait_target_monotonic_ns", 1 << 63),
    ("sample1_continuation", "sample1_utc_us", -1), ("sample1_continuation", "sample1_monotonic_ns", 1 << 63),
    ("sample2_continuation", "sample2_utc_us", -1), ("sample2_continuation", "sample2_monotonic_ns", 1 << 63),
    ("nonempty_quiescence_readback", "sample2_monotonic_ns", 0),
    ("nonempty_quiescence_readback", "sample2_utc_us", 0),
))
def test_continuation_and_readback_bounds_apply_after_valid_hash_recomputation(name: str, field: str, bad: int) -> None:
    """continuation 和 roots-only 回执的冻结计数、时间边界不能只靠 hash 通过。

    Args:
        name: 原冻结记录。
        field: 边界字段。
        bad: 非法边界值。
    Returns:
        无。
    Raises:
        AssertionError: 计数、时间上界或完整时间序被放宽。
    """
    wire = cast(_JsonRecord, json.loads(_fixture_raw(name)))
    wire[field] = bad
    with pytest.raises(ValueError):
        _CODECS[name](_resign(wire))


_C1_FACTORY = "establish_host_store_private_creation_umask_authority_v1"
_C1_TOKEN = "_HostStorePrivateCreationUmaskFactoryTokenV1"
_C1_AUTHORITY = "HostStorePrivateCreationUmaskAuthorityV1"
_C1_TRANSITIONS = frozenset(("threading.Thread", "Thread", "subprocess.Popen", "Popen", "os.fork", "os.open", "os.mkdir", "os.makedirs", "open"))
_C1_PARAMETERIZED_TYPES = frozenset((
    "list", "dict", "tuple", "set", "frozenset", "type", "List", "Dict", "Tuple", "Set", "FrozenSet", "Type",
    "Mapping", "MutableMapping", "Sequence", "MutableSequence", "Iterable", "Iterator", "AsyncIterable",
    "AsyncIterator", "Generator", "AsyncGenerator", "Awaitable", "Coroutine", "Callable", "Collection",
    "Container", "Reversible", "AbstractSet", "MutableSet", "DefaultDict", "Deque", "Counter", "OrderedDict",
    "ChainMap", "ContextManager", "AsyncContextManager", "Pattern", "Match", "Literal", "Optional", "Union", "Annotated",
))


def _c1_call_name(node: ast.expr) -> str:
    """读取合成或真实AST中的静态调用名字。

    Args:
        node: 调用目标表达式。
    Returns:
        明确名字或表达式占位。
    Raises:
        无。
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _c1_call_name(node.value) + "." + node.attr
    return "<expression>"


def _c1_annotation_valid(annotation: ast.expr | None) -> bool:
    """核限定/前向annotation及参数化容器，保留Literal数据字符串。

    Args:
        annotation: 原annotation AST。
    Returns:
        类型语法是否满足静态边界。
    Raises:
        无。
    """
    if annotation is None:
        return False
    pending: list[tuple[ast.AST, bool, bool]] = [(annotation, False, True)]
    while pending:
        node, parameterized, type_position = pending.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and type_position:
            try:
                expression = ast.parse(node.value.strip(), mode="eval")
            except SyntaxError:
                return False
            pending.append((expression.body, False, True))
            continue
        if isinstance(node, ast.Subscript):
            name = _c1_call_name(node.value).rsplit(".", 1)[-1]
            pending.append((node.value, True, True))
            if name == "Annotated" and isinstance(node.slice, ast.Tuple) and node.slice.elts:
                pending.append((node.slice.elts[0], False, True))
            else:
                pending.append((node.slice, False, name != "Literal"))
            continue
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = _c1_call_name(node).rsplit(".", 1)[-1]
            if name in ("Any", "object"):
                return False
            if type_position and name in _C1_PARAMETERIZED_TYPES and not parameterized:
                return False
        pending.extend((child, False, type_position) for child in ast.iter_child_nodes(node))
    return True


class _C1PublisherAstOracle(ast.NodeVisitor):
    """只读AST的唯一owner、构造、参数类型和main先后顺序oracle。"""

    def __init__(self) -> None:
        """建立一个source graph的独立观察计数。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.owner: str | None = None
        self.errors: list[str] = []
        self.umask_calls = 0
        self.authority_calls = 0
        self.token_calls = 0
        self.token_classes = 0

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """逐函数核显式typing及组合main第一调用。

        Args:
            node: 原函数。
        Returns:
            无。
        Raises:
            无。
        """
        if not _c1_annotation_valid(node.returns):
            self.errors.append("UNTYPED_OR_OPAQUE_RETURN")
        arguments = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
        if any(argument.arg not in ("self", "cls") and not _c1_annotation_valid(argument.annotation) for argument in arguments):
            self.errors.append("UNTYPED_OR_OPAQUE_PARAMETER")
        for argument in (node.args.vararg, node.args.kwarg):
            if argument is not None and not _c1_annotation_valid(argument.annotation):
                self.errors.append("UNTYPED_VARIADIC")
        if node.name in ("main", "composition_main"):
            calls = sorted((call for call in ast.walk(node) if isinstance(call, ast.Call)), key=lambda call: (call.lineno, call.col_offset))
            if not calls or _c1_call_name(calls[0].func).rsplit(".", 1)[-1] != _C1_FACTORY:
                self.errors.append("FACTORY_NOT_FIRST_MAIN_ACTION")
        previous = self.owner
        self.owner = node.name
        self.generic_visit(node)
        self.owner = previous

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """该同步publisher图拒绝额外async owner。

        Args:
            node: 合成异步函数。
        Returns:
            无。
        Raises:
            无。
        """
        self.errors.append("UNEXPECTED_ASYNC_OWNER")
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """核唯一名义token class并拒绝其子类。

        Args:
            node: 原class。
        Returns:
            无。
        Raises:
            无。
        """
        if node.name == _C1_TOKEN:
            self.token_classes += 1
            if any(isinstance(item, ast.AnnAssign) for item in node.body):
                self.errors.append("TOKEN_NOT_ZERO_FIELD")
            dataclasses = [item for item in node.decorator_list if isinstance(item, ast.Call) and _c1_call_name(item.func) == "dataclass"]
            flags = {keyword.arg: keyword.value.value for item in dataclasses for keyword in item.keywords if isinstance(keyword.value, ast.Constant)}
            if flags.get("frozen") is not True or flags.get("slots") is not True:
                self.errors.append("TOKEN_NOT_FROZEN_SLOTTED")
        if node.name in (_C1_TOKEN, _C1_AUTHORITY) and not any(isinstance(item, ast.Name) and item.id == "final" for item in node.decorator_list):
            self.errors.append("NOMINAL_CLASS_NOT_FINAL")
        if any(_c1_call_name(base).rsplit(".", 1)[-1] in (_C1_TOKEN, _C1_AUTHORITY) for base in node.bases):
            self.errors.append("NOMINAL_SUBCLASS")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """拒绝跨模块私有token/authority导入和umask别名。

        Args:
            node: 原import。
        Returns:
            无。
        Raises:
            无。
        """
        if node.module == "dayu.host.host_store_v3_quiescence" and any(alias.name.startswith(("_HostStorePrivate", "_HOST_STORE_PRIVATE")) for alias in node.names):
            self.errors.append("PRIVATE_CROSS_MODULE_IMPORT")
        if node.module == "os" and any(alias.name == "umask" for alias in node.names):
            self.errors.append("UMASK_ALIAS_IMPORT")

    def visit_Call(self, node: ast.Call) -> None:
        """核syscall和名义constructor的唯一owner及carrier-only排除。

        Args:
            node: 原调用。
        Returns:
            无。
        Raises:
            无。
        """
        name = _c1_call_name(node.func)
        final_name = name.rsplit(".", 1)[-1]
        if final_name == "umask":
            self.umask_calls += 1
            if self.owner != _C1_FACTORY:
                self.errors.append("SECOND_UMASK_OWNER_OR_RESTORE")
        if final_name == _C1_AUTHORITY:
            self.authority_calls += 1
            if self.owner != _C1_FACTORY:
                self.errors.append("DIRECT_AUTHORITY_CONSTRUCTOR")
        if final_name == _C1_TOKEN:
            self.token_calls += 1
            if self.owner is not None:
                self.errors.append("TOKEN_CONSTRUCTOR_OUTSIDE_MODULE_INIT")
        if self.owner is None and (name in _C1_TRANSITIONS or name.endswith((".mkdir", ".touch", ".start"))):
            self.errors.append("GLOBAL_TRANSITION_BEFORE_FACTORY")
        if name == "HostStoreMaintenancePersistenceError" and any(keyword.arg == "detail_code" and isinstance(keyword.value, ast.Constant) and keyword.value.value == "REQUEST_ACCEPTANCE_SEQUENCE_INVALID" for keyword in node.keywords):
            self.errors.append("HOST_EMITS_CARRIER_ONLY_REASON")
        self.generic_visit(node)


def _c1_publisher_errors(sources: tuple[str, ...]) -> list[str]:
    """独立核一个完整source graph的owner/顺序/typing闭集。

    Args:
        sources: owner模块及固定caller源码。
    Returns:
        明确错误列表。
    Raises:
        SyntaxError: 合成输入语法错误。
    """
    oracle = _C1PublisherAstOracle()
    for source in sources:
        oracle.visit(ast.parse(source))
    if (oracle.umask_calls, oracle.authority_calls, oracle.token_calls, oracle.token_classes) != (1, 1, 1, 1):
        oracle.errors.append("OWNER_OR_CONSTRUCTOR_NOT_UNIQUE")
    return oracle.errors


def test_p0_single_owner_ast_and_valid_composition_first_action() -> None:
    """当前实际owner和正确synthetic composition main通过独立oracle。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 实际graph或正确首动作被误判。
    """
    source = Path(q.__file__).read_text()
    assert _c1_publisher_errors((source,)) == []
    caller = "def main() -> None:\n    establish_host_store_private_creation_umask_authority_v1()\n    os.open('protocol', 0)\n"
    assert _c1_publisher_errors((source, caller)) == []


@pytest.mark.parametrize("poison", (
    "def main() -> None:\n    threading.Thread()\n    establish_host_store_private_creation_umask_authority_v1()\n",
    "def main() -> None:\n    subprocess.Popen([])\n    establish_host_store_private_creation_umask_authority_v1()\n",
    "def main() -> None:\n    os.fork()\n    establish_host_store_private_creation_umask_authority_v1()\n",
    "def main() -> None:\n    os.open('protocol', 0)\n    establish_host_store_private_creation_umask_authority_v1()\n",
    "def main() -> None:\n    Path('/protocol').mkdir()\n    establish_host_store_private_creation_umask_authority_v1()\n",
    "def second_owner() -> None:\n    os.umask(63)\n",
    "def main() -> None:\n    establish_host_store_private_creation_umask_authority_v1()\n    os.umask(18)\n",
    "authority = HostStorePrivateCreationUmaskAuthorityV1()\n",
    "authority = q.HostStorePrivateCreationUmaskAuthorityV1()\n",
    "token = q._HostStorePrivateCreationUmaskFactoryTokenV1()\n",
    "def second_owner() -> None:\n    q.os.umask(63)\n",
    "def forged() -> None:\n    _HostStorePrivateCreationUmaskFactoryTokenV1()\n",
    "second_token = _HostStorePrivateCreationUmaskFactoryTokenV1()\n",
    "class Duplicate(_HostStorePrivateCreationUmaskFactoryTokenV1):\n    pass\n",
    "class _HostStorePrivateCreationUmaskFactoryTokenV1:\n    pass\n",
    "from dayu.host.host_store_v3_quiescence import _HostStorePrivateCreationUmaskFactoryTokenV1\n",
    "from os import umask as hidden_change\n",
    "def opaque(value: object) -> None:\n    pass\n",
    "def opaque(value: 'Any') -> None:\n    pass\n",
    "def untyped(value) -> None:\n    pass\n",
    "def untyped(value: int):\n    pass\n",
    "def carrier_only() -> None:\n    raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code='REQUEST_ACCEPTANCE_SEQUENCE_INVALID')\n",
))
def test_p0_ast_rejects_synthetic_transition_owner_nominal_and_typing_hostiles(poison: str) -> None:
    """所有negative源只解析不执行，不产生线程、子进程或协议文件。

    Args:
        poison: 明确合成的违规源码。
    Returns:
        无。
    Raises:
        AssertionError: 独立oracle未拒绝违规graph。
    """
    assert _c1_publisher_errors((Path(q.__file__).read_text(), poison))


def _c1_protocol_errors(source: str) -> list[str]:
    """独立核三个Host Protocol精确方法/参数/annotation形状。

    Args:
        source: owner或合成poison源码。
    Returns:
        形状不符的稳定原因。
    Raises:
        SyntaxError: 合成源码语法错误。
    """
    expected = {
        "HostStoreFilesystemLimitsV1": ("query", (("directory_fd", "int"), ("name", "_LimitName")), "int"),
        "HostStoreTrustedAdmissionUtcClockV1": ("now_utc_us", (), "int"),
        "HostStoreTrustedInternalAdmissionVerifierV1": (
            "verify", (("request", "HostStoreConnectionAdmissionRequestV1"), ("scope", "HostStoreMaintenanceScopeV1"), ("marker", "HostStoreMaintenanceMarkerV1")), "HostStoreTrustedInternalAdmissionReadbackV1",
        ),
    }
    classes = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.ClassDef)}
    errors: list[str] = []
    for name, (method, parameters, returns) in expected.items():
        if name not in classes:
            errors.append("PROTOCOL_MISSING")
            continue
        declaration = classes[name]
        methods = [node for node in declaration.body if isinstance(node, ast.FunctionDef)]
        if len(methods) != 1 or methods[0].name != method:
            errors.append("METHOD_SET_INVALID")
            continue
        function = methods[0]
        if [argument.arg for argument in function.args.args] != ["self"] or function.args.posonlyargs or function.args.vararg or function.args.kwarg:
            errors.append("POSITIONAL_SIGNATURE_INVALID")
        actual = tuple((arg.arg, ast.unparse(arg.annotation) if arg.annotation is not None else "") for arg in function.args.kwonlyargs)
        if actual != parameters or function.args.defaults or any(default is not None for default in function.args.kw_defaults):
            errors.append("KEYWORD_SIGNATURE_INVALID")
        if function.returns is None or ast.unparse(function.returns) != returns:
            errors.append("RETURN_SIGNATURE_INVALID")
        if not any(isinstance(decorator, ast.Name) and decorator.id == "runtime_checkable" for decorator in declaration.decorator_list):
            errors.append("NOT_RUNTIME_CHECKABLE")
    return errors


def test_protocol_ast_rejects_wrong_signature_beyond_runtime_structural_names() -> None:
    """runtime名字检查之外，用AST拒绝错参数、返回类型、方法或装饰器。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: exact Protocol形状被放宽。
    """
    source = Path(q.__file__).read_text()
    assert _c1_protocol_errors(source) == []
    mutations = (
        source.replace("def now_utc_us(self) -> int:", "def now_utc_us(self, extra: int) -> int:", 1),
        source.replace("def now_utc_us(self) -> int:", "def now_utc_us(self) -> str:", 1),
        source.replace("name: _LimitName", "name: str", 1),
        source.replace("class HostStoreFilesystemLimitsV1(Protocol):", "class MissingLimits(Protocol):", 1),
        source.replace("@runtime_checkable\nclass HostStoreTrustedAdmissionUtcClockV1", "class HostStoreTrustedAdmissionUtcClockV1", 1),
    )
    assert all(_c1_protocol_errors(poison) for poison in mutations)


_C1_EXPECTED_HOST_DTO_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    'HostStorePrivateCreationUmaskAuthorityV1': (
        ('publisher_pid', 'int'),
        ('fixed_umask', 'Literal[63]'),
        ('old_umask_audit', 'int'),
        ('factory_only_module_token_identity', '_HostStorePrivateCreationUmaskFactoryTokenV1'),
    ),
    'HostStoreMaintenanceScopeV1': (
        ('canonical_db_path', 'Path'),
        ('canonical_parent_path', 'Path'),
        ('database_state', 'HostStoreMaintenanceDatabaseStateV1'),
        ('expected_uid', 'int'),
        ('expected_gid', 'int'),
        ('parent_st_dev', 'int'),
        ('parent_st_ino', 'int'),
        ('parent_mode', 'int'),
        ('parent_identity_sha256', 'str'),
        ('leaf_name', 'str'),
        ('database_slot_identity_sha256', 'str'),
        ('database_observation_identity_sha256', 'str'),
        ('marker_basename', 'str'),
        ('marker_path', 'Path'),
        ('scope_sha256', 'str'),
    ),
    'HostStoreConnectionAdmissionRequestV1': (
        ('kind', 'HostStoreConnectionAdmissionKindV1'),
        ('operation_id', 'str | None'),
        ('cutover_request_id', 'bytes | None'),
        ('p0_accepted_implementation_sha256', 'str | None'),
        ('f0_core_accepted_implementation_sha256', 'str | None'),
        ('f0_deployment_accepted_implementation_sha256', 'str | None'),
        ('f0_deployment_install_receipt_sha256', 'str | None'),
        ('canonical_request_sha256', 'str'),
    ),
    'HostStoreConnectionAdmissionReadbackV1': (
        ('request_kind', 'HostStoreConnectionAdmissionKindV1'),
        ('canonical_request_sha256', 'str'),
        ('scope_sha256', 'str'),
        ('marker_state', 'HostStoreMaintenanceStateV1 | None'),
        ('marker_sha256', 'str | None'),
        ('decision', "Literal['LEGACY_ALLOWED', 'TRUSTED_INTERNAL_ALLOWED']"),
    ),
    'HostStoreTrustedInternalAdmissionReadbackV1': (
        ('request_kind', "Literal['CUTOVER_TRUSTED_INTERNAL']"),
        ('canonical_request_sha256', 'str'),
        ('scope_sha256', 'str'),
        ('marker_sha256', 'str'),
        ('verifier_build_sha256', 'str'),
        ('decision', "Literal['TRUSTED_INTERNAL_ACCEPTED']"),
    ),
    'HostStoreMaintenanceMarkerV1': (
        ('schema_name', "Literal['HOST_STORE_V3_MAINTENANCE_ACTIVE_V1']"),
        ('schema_version', 'Literal[1]'),
        ('state', "Literal['ACTIVE']"),
        ('scope_sha256', 'str'),
        ('cutover_execution_id', 'bytes'),
        ('request_nonce_sha256', 'str'),
        ('p0_accepted_implementation_sha256', 'str'),
        ('f0_core_accepted_implementation_sha256', 'str'),
        ('f0_deployment_accepted_implementation_sha256', 'str'),
        ('f0_deployment_install_receipt_sha256', 'str'),
        ('created_at_utc_us', 'int'),
        ('expires_at_utc_us', 'int'),
        ('marker_sha256', 'str'),
    ),
    'HostStoreMaintenanceMarkerReadbackV1': (
        ('scope_sha256', 'str'),
        ('marker_path', 'Path'),
        ('marker_sha256', 'str'),
        ('marker_size', 'int'),
        ('marker_st_dev', 'int'),
        ('marker_st_ino', 'int'),
        ('marker_uid', 'int'),
        ('marker_gid', 'int'),
        ('marker_mode', 'Literal[384]'),
        ('marker_nlink', 'Literal[1]'),
        ('disposition', 'HostStoreMaintenanceMarkerPublicationDispositionV1'),
    ),
    'HostStoreMaintenanceMarkerRemovalIntentV1': (
        ('scope_sha256', 'str'),
        ('expected_marker_sha256', 'str'),
        ('intent_sha256', 'str'),
    ),
    'HostStoreMaintenanceMarkerRemovalReadbackV1': (
        ('scope_sha256', 'str'),
        ('expected_marker_sha256', 'str'),
        ('intent_sha256', 'str'),
        ('disposition', 'HostStoreMaintenanceMarkerRemovalDispositionV1'),
        ('completion_sha256', 'str'),
    ),
    'HostStoreLegacyWriterQuiescenceRequestV1': (
        ('schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1']"),
        ('schema_version', 'Literal[1]'),
        ('outer_attempt_id', 'bytes'),
        ('os_family', "Literal['MACOS', 'LINUX']"),
        ('workspace_root', 'Path'),
        ('workspace_identity_sha256', 'str'),
        ('db_path', 'Path'),
        ('database_identity_sha256', 'str'),
        ('parent_path', 'Path'),
        ('parent_identity_sha256', 'str'),
        ('p0_accepted_implementation_sha256', 'str'),
        ('f0_core_accepted_implementation_sha256', 'str'),
        ('f0_deployment_accepted_implementation_sha256', 'str'),
        ('f0_deployment_install_receipt_sha256', 'str'),
        ('admission_block_epoch', 'int'),
        ('official_launcher_registry', 'OfficialLauncherRegistrySnapshotV1'),
        ('nonce', 'bytes'),
        ('issued_at_utc_us', 'int'),
        ('expires_at_utc_us', 'int'),
        ('issued_monotonic_ns', 'int'),
        ('expires_monotonic_ns', 'int'),
        ('sample_interval_ns', 'Literal[500000000]'),
        ('canonical_request_sha256', 'str'),
    ),
    'HostStoreLegacyWriterQuiescenceBeginV1': (
        ('schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1']"),
        ('schema_version', 'Literal[1]'),
        ('canonical_request_sha256', 'str'),
        ('admission_block_epoch', 'int'),
        ('monotonic_epoch_identity_sha256', 'str'),
        ('now0_monotonic_ns', 'int'),
        ('wait_target_monotonic_ns', 'int'),
        ('begin_sha256', 'str'),
    ),
    'HostStoreLegacyWriterQuiescenceSample1ContinuationV1': (
        ('schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1']"),
        ('schema_version', 'Literal[1]'),
        ('canonical_request_sha256', 'str'),
        ('admission_block_epoch', 'int'),
        ('monotonic_epoch_identity_sha256', 'str'),
        ('begin_sha256', 'str'),
        ('now0_monotonic_ns', 'int'),
        ('wait_target_monotonic_ns', 'int'),
        ('sample1_monotonic_ns', 'int'),
        ('sample1_utc_us', 'int'),
        ('official_launcher_registry', 'OfficialLauncherRegistrySnapshotV1'),
        ('sample1_snapshot_file_sha256', 'str'),
        ('sample1_row_count', 'int'),
        ('sample1_root_sha256', 'str'),
        ('sample1_writer_count', 'Literal[0]'),
        ('continuation_sha256', 'str'),
    ),
    'HostStoreLegacyWriterQuiescenceSample2ContinuationV1': (
        ('schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1']"),
        ('schema_version', 'Literal[1]'),
        ('canonical_request_sha256', 'str'),
        ('admission_block_epoch', 'int'),
        ('monotonic_epoch_identity_sha256', 'str'),
        ('sample1_continuation_sha256', 'str'),
        ('wait_target_monotonic_ns', 'int'),
        ('wait_return_monotonic_ns', 'int'),
        ('sample2_monotonic_ns', 'int'),
        ('sample2_utc_us', 'int'),
        ('official_launcher_registry', 'OfficialLauncherRegistrySnapshotV1'),
        ('sample2_snapshot_file_sha256', 'str'),
        ('sample2_row_count', 'int'),
        ('sample2_root_sha256', 'str'),
        ('sample2_writer_count', 'Literal[0]'),
        ('continuation_sha256', 'str'),
    ),
    'HostStoreLegacyWriterQuiescenceV1': (
        ('schema_name', "Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1']"),
        ('schema_version', 'Literal[1]'),
        ('canonical_request_sha256', 'str'),
        ('os_family', "Literal['MACOS', 'LINUX']"),
        ('official_launcher_registry_schema_name', "Literal['OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1']"),
        ('official_launcher_registry_schema_version', 'Literal[1]'),
        ('official_launcher_discovery_source_sha256', 'str'),
        ('official_launcher_count', 'int'),
        ('official_launcher_root_sha256', 'str'),
        ('sample1_utc_us', 'int'),
        ('sample1_monotonic_ns', 'int'),
        ('sample1_row_count', 'int'),
        ('sample1_root_sha256', 'str'),
        ('sample2_utc_us', 'int'),
        ('sample2_monotonic_ns', 'int'),
        ('sample2_row_count', 'int'),
        ('sample2_root_sha256', 'str'),
        ('admission_block_epoch', 'int'),
        ('writer_count', 'Literal[0]'),
        ('record_sha256', 'str'),
    ),
}


def _c1_annotation_shape(annotation: ast.expr) -> str:
    """把唯一受信Enum literal表达投影到冻结值字面，其余类型原样核对。

    Args:
        annotation: 当前字段annotation。
    Returns:
        与expected同样规范化的AST dump。
    Raises:
        SyntaxError: 内部类型文本不能解析。
    """
    text = ast.unparse(annotation)
    text = text.replace("HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL", "'CUTOVER_TRUSTED_INTERNAL'")
    return ast.dump(ast.parse(text, mode="eval"), include_attributes=False)


def _c1_dto_errors(source: str) -> list[str]:
    """核14个Host DTO的完整字段顺序、type/literal/nullability和冻结flags。

    Args:
        source: 实际或合成owner源。
    Returns:
        所有明确违反的类别。
    Raises:
        SyntaxError: 输入类型或source语法不合法。
    """
    classes = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.ClassDef)}
    errors: list[str] = []
    for name, expected in _C1_EXPECTED_HOST_DTO_FIELDS.items():
        if name not in classes:
            errors.append("DTO_MISSING")
            continue
        declaration = classes[name]
        actual = [node for node in declaration.body if isinstance(node, ast.AnnAssign)]
        names = tuple(node.target.id if isinstance(node.target, ast.Name) else "invalid" for node in actual)
        if names != tuple(field for field, _ in expected):
            errors.append("DTO_FIELD_ORDER_INVALID")
        if any(node.value is not None for node in actual):
            errors.append("DTO_DEFAULT_FORBIDDEN")
        for node, (_, annotation) in zip(actual, expected):
            if _c1_annotation_shape(node.annotation) != ast.dump(ast.parse(annotation, mode="eval"), include_attributes=False):
                errors.append("DTO_TYPE_LITERAL_NULLABILITY_INVALID")
        decorators = [node for node in declaration.decorator_list if isinstance(node, ast.Call) and _c1_call_name(node.func) == "dataclass"]
        if len(decorators) != 1:
            errors.append("DTO_DATACLASS_INVALID")
        else:
            flags = {keyword.arg: keyword.value.value for keyword in decorators[0].keywords if isinstance(keyword.value, ast.Constant)}
            if any(flags.get(flag) is not True for flag in ("frozen", "slots", "kw_only")):
                errors.append("DTO_FROZEN_FLAGS_INVALID")
    return errors


def test_complete_host_dto_fields_literals_nullability_order_and_negative_oracle() -> None:
    """真实14 DTO通过，合成变异的字段/默认/flags/type逐项拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 公共字段真源或negative oracle无效。
    """
    source = Path(q.__file__).read_text()
    assert _c1_dto_errors(source) == []
    poisons = (
        source.replace("publisher_pid: int", "publisher_pid: str", 1),
        source.replace("fixed_umask: Literal[63]", "fixed_umask: int", 1),
        source.replace("publisher_pid: int", "publisher_pid: int = 1", 1),
        source.replace("@dataclass(frozen=True, slots=True, kw_only=True)", "@dataclass(frozen=False, slots=True, kw_only=True)", 1),
        source.replace("class HostStoreMaintenanceScopeV1:", "class MissingScope:", 1),
        source.replace("    canonical_db_path: Path\n    canonical_parent_path: Path", "    canonical_parent_path: Path\n    canonical_db_path: Path", 1),
        source.replace("operation_id: str | None", "operation_id: str", 1),
    )
    assert all(_c1_dto_errors(poison) for poison in poisons)


def test_nominal_token_layout_and_final_flags_are_part_of_negative_oracle() -> None:
    """名义token加字段或去掉frozen/slots/final时独立oracle失败。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 名义布局或final约束没有实际检查。
    """
    source = Path(q.__file__).read_text()
    poisons = (
        source.replace("class _HostStorePrivateCreationUmaskFactoryTokenV1:", "class _HostStorePrivateCreationUmaskFactoryTokenV1:\n    extra: int = 1", 1),
        source.replace("@final\n@dataclass(frozen=True, slots=True)\nclass _HostStorePrivateCreationUmaskFactoryTokenV1", "@dataclass(frozen=True, slots=True)\nclass _HostStorePrivateCreationUmaskFactoryTokenV1", 1),
        source.replace("@dataclass(frozen=True, slots=True)\nclass _HostStorePrivateCreationUmaskFactoryTokenV1", "@dataclass(frozen=False, slots=True)\nclass _HostStorePrivateCreationUmaskFactoryTokenV1", 1),
    )
    assert all(_c1_publisher_errors((poison,)) for poison in poisons)


@pytest.mark.parametrize("annotation", (
    "typing.Any", "'typing.Any'", "' typing.Any '", "list", "typing.List", "dict", "typing.Dict",
    "tuple", "set", "type", "collections.abc.Iterator", "builtins.object", "'builtins.object'",
    "list[typing.Any]", "list['typing.Any']", "dict[str, 'list']", "'list'",
    "typing.Callable", "typing.Callable[[typing.Any], int]",
))
def test_c1_m1_qualified_quoted_and_unparameterized_annotations_fail_complete_owner_oracle(annotation: str) -> None:
    """M1复现及必要相邻负例经完整source graph oracle拒绝。

    Args:
        annotation: 仅被解析的敌手类型表达。
    Returns:
        无。
    Raises:
        AssertionError: Any/object或裸泛型逃逸未被拒绝。
    """
    source = Path(q.__file__).read_text()
    poison = f"import typing\nimport builtins\nimport collections.abc\ndef opaque(value: {annotation}) -> None:\n    pass\n"
    assert _c1_publisher_errors((source, poison))
    returns = f"import typing\ndef opaque(value: int) -> {annotation}:\n    pass\n"
    assert _c1_publisher_errors((source, returns))


@pytest.mark.parametrize("annotation", (
    "int | None", "Path", "HostStoreMaintenanceScopeV1", "HostStoreQuiescenceCancellationV1",
    "list[int]", "dict[str, list[int | None]]", "tuple[bytes, ...]", "type[BaseException]",
    "typing.Mapping[str, tuple[int, ...]]", "typing.Callable[[str, list[int]], tuple[bytes, ...]]",
    "Literal['Any', 'object', 'list']", "typing.Literal['typing.Any', 'builtins.object']",
    "typing.Annotated[list[int], 'Any metadata']", "'dict[str, list[int]]'", "' Path '",
))
def test_c1_m1_preserves_valid_literals_protocols_dtos_and_complex_annotations(annotation: str) -> None:
    """限定类型修复仍接受当前合法类型图及Literal值字符串。

    Args:
        annotation: 合法类型表达。
    Returns:
        无。
    Raises:
        AssertionError: 修复新增不必要的类型限制。
    """
    source = Path(q.__file__).read_text()
    positive = f"import typing\ndef typed(value: {annotation}) -> None:\n    pass\n"
    assert _c1_publisher_errors((source, positive)) == []


@pytest.mark.parametrize("role", ("HOST_STORE_SQLITE", "HOST_STORE_WAL", "HOST_STORE_SHM"))
def test_portable_registry_fd_goldens_reach_real_public_writer_guard(role: str) -> None:
    """新增可移植registry完整快照通过真实request和sample1公有链。

    Args:
        role: 固定三种FD角色。
    Returns:
        无。
    Raises:
        AssertionError: golden被错误当作无writer成功或仅hash失败。
    """
    path = Path(__file__).parents[1] / "fixtures/host_store_v3/official_launcher_registry_v1.json"
    fixture = _record(cast(_JsonValue, json.loads(path.read_text())))
    snapshot = _record(_record(fixture["snapshots"])[role])
    request = _patch_request(official_launcher_registry=snapshot)
    token, clock, provider, events = _runtime(request, values=(request.official_launcher_registry,))
    begin = q.begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=clock, cancellation=token)
    with pytest.raises(q.HostStoreQuiescenceError) as caught:
        q.capture_host_store_legacy_writer_quiescence_sample1_v1(request=request, begin=begin, registry_provider=provider, monotonic_clock=clock, cancellation=token)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT", "WRITER_PRESENT_SAMPLE1")
    assert events == _SUCCESS[:7]
