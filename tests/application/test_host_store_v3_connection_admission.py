"""HostStore 正式连接入口和 P0 规范准入矩阵。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from unittest.mock import Mock

import pytest

from dayu.host.host_store import check_legacy_host_store_path, create_host_store_connection
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1,
    HostStoreConnectionAdmissionDenied,
    HostStoreConnectionAdmissionKindV1,
    HostStoreConnectionAdmissionReadbackV1,
    HostStoreConnectionAdmissionRequestV1,
    HostStoreMaintenanceMarkerV1,
    HostStoreMaintenanceScopeV1,
    HostStoreMaintenanceStateV1,
    HostStoreTrustedInternalAdmissionReadbackV1,
    build_host_store_maintenance_marker_v1,
    build_host_store_trusted_internal_admission_request_v1,
    decide_host_store_connection_admission,
    decode_host_store_connection_admission_readback_v1,
    decode_host_store_connection_admission_request_v1,
    encode_host_store_connection_admission_readback_v1,
    encode_host_store_connection_admission_request_v1,
    encode_host_store_maintenance_marker_v1,
    require_host_store_connection_admission,
    resolve_host_store_maintenance_scope,
)

pytestmark = [pytest.mark.unit, pytest.mark.skipif(os.name != "posix", reason="需要 POSIX 目录 FD")]
_OFFICIAL = HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY
_TRUSTED = HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL
_CREATED = 1000000
_EXPIRES = 2000000
_TRUSTED_HASH = "1d597262eb8d34f257d0473acc83d9a13fdda3ebaa1954c2e0c12e1e15c9ebdf"
_OFFICIAL_HASH = "14b6e7640ae175dbfca470c650f5defa49828cbfe747745c75153a14288541a8"


@pytest.fixture
def scope() -> Iterator[HostStoreMaintenanceScopeV1]:
    """构造缺席到新建可验证的真实私有数据库槽位。

    Returns:
        POSIX 上的不写入范围。

    Raises:
        OSError: 无法建立合成私有目录。
    """
    with TemporaryDirectory(prefix=".dayu-admission-test-", dir=Path.home().resolve()) as directory:
        yield resolve_host_store_maintenance_scope(
            str(Path(directory) / "host.sqlite"), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
        )


def _trusted_request() -> HostStoreConnectionAdmissionRequestV1:
    """返回冻结的独立准入黄金请求。

    Returns:
        合成可信请求。

    Raises:
        HostStoreConnectionAdmissionDenied: 固定字段已经无法对应规范。
    """
    return build_host_store_trusted_internal_admission_request_v1(
        cutover_request_id=b"\x11" * 16,
        p0_accepted_implementation_sha256="2" * 64,
        f0_core_accepted_implementation_sha256="3" * 64,
        f0_deployment_accepted_implementation_sha256="4" * 64,
        f0_deployment_install_receipt_sha256="5" * 64,
    )


def _marker(scope: HostStoreMaintenanceScopeV1) -> HostStoreMaintenanceMarkerV1:
    """构造完全匹配可信请求的合成标记。

    Args:
        scope: 正在测试的槽位。

    Returns:
        带真实业务哈希的合成标记。

    Raises:
        ValueError: 固定字段不合法。
    """
    return build_host_store_maintenance_marker_v1(
        scope_sha256=scope.scope_sha256, cutover_execution_id=b"\x11" * 16, request_nonce_sha256="9" * 64,
        p0_accepted_implementation_sha256="2" * 64, f0_core_accepted_implementation_sha256="3" * 64,
        f0_deployment_accepted_implementation_sha256="4" * 64,
        f0_deployment_install_receipt_sha256="5" * 64, created_at_utc_us=_CREATED, expires_at_utc_us=_EXPIRES,
    )


def test_frozen_request_and_readback_bytes() -> None:
    """核对四个冻结 JSON 向量并拒绝重复键及尾部空白。

    Returns:
        无。

    Raises:
        AssertionError: 字节大小、完整哈希或拒绝行为不一致。
    """
    for request, digest, size in (
        (HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1, "df46c76d48a55a925927971edee2f75e5db59c88d7e128d095e95c807c21babf", 349),
        (_trusted_request(), "5fa05ea51e7d3ffa42e155ccd7552295ac09ebc3c2387818f150eab7ffd9ead9", 658),
    ):
        payload = encode_host_store_connection_admission_request_v1(request)
        assert len(payload) == size and hashlib.sha256(payload).hexdigest() == digest
        assert decode_host_store_connection_admission_request_v1(payload) == request
        with pytest.raises(HostStoreConnectionAdmissionDenied, match="REQUEST_KIND_MATRIX_INVALID"):
            decode_host_store_connection_admission_request_v1(payload + b"\n")
    official = HostStoreConnectionAdmissionReadbackV1(
        request_kind=_OFFICIAL, canonical_request_sha256=_OFFICIAL_HASH, scope_sha256="6" * 64,
        marker_state=None, marker_sha256=None, decision="LEGACY_ALLOWED",
    )
    trusted = HostStoreConnectionAdmissionReadbackV1(
        request_kind=_TRUSTED, canonical_request_sha256=_TRUSTED_HASH, scope_sha256="6" * 64,
        marker_state=HostStoreMaintenanceStateV1.ACTIVE, marker_sha256="7" * 64,
        decision="TRUSTED_INTERNAL_ALLOWED",
    )
    for readback, digest, size in (
        (official, "a1012a726355aab50814cd91383d9b16a67708ff50965006019ece07b3c30e08", 279),
        (trusted, "9dea2e24413b49c56a60d60f6a194905441c22059797616b14a5dbc8d3c99c5e", 364),
    ):
        payload = encode_host_store_connection_admission_readback_v1(readback)
        assert len(payload) == size and hashlib.sha256(payload).hexdigest() == digest
        assert decode_host_store_connection_admission_readback_v1(payload) == readback
    # 冻结样本在范围哈希中有 67 个字符，须作为严格解码的反例。
    frozen_invalid = encode_host_store_connection_admission_readback_v1(official).replace(b"6" * 64, b"6" * 67)
    assert hashlib.sha256(frozen_invalid).hexdigest() == "8a6f75389850646456cdeea5d4e47b72c975cb478bc21bc48964c8d7624e6e10"
    with pytest.raises(HostStoreConnectionAdmissionDenied, match="READBACK_MARKER_SCOPE_MISMATCH"):
        decode_host_store_connection_admission_readback_v1(frozen_invalid)


def test_readback_codec_rejects_the_cross_product_with_consistent_precedence() -> None:
    """以独立字段预期覆盖编码和解码的交叉拒绝。

    Returns:
        无。

    Raises:
        AssertionError: 编解码校验顺序、类型或绑定错误。
    """
    decisions: tuple[Literal["LEGACY_ALLOWED"], Literal["TRUSTED_INTERNAL_ALLOWED"]] = (
        "LEGACY_ALLOWED", "TRUSTED_INTERNAL_ALLOWED",
    )
    for kind, decision, request_sha, scope_sha, marker_state, marker_sha in product(
        (_OFFICIAL, _TRUSTED), decisions, (_OFFICIAL_HASH, _TRUSTED_HASH), ("6" * 64, "bad"),
        (None, HostStoreMaintenanceStateV1.ACTIVE, HostStoreMaintenanceStateV1.INACTIVE), (None, "7" * 64),
    ):
        official = kind == _OFFICIAL
        readback = HostStoreConnectionAdmissionReadbackV1(
            request_kind=kind, decision=decision, canonical_request_sha256=request_sha, scope_sha256=scope_sha,
            marker_state=marker_state, marker_sha256=marker_sha,
        )
        raw = json.dumps({
            "request_kind": kind, "decision": decision, "canonical_request_sha256": request_sha,
            "scope_sha256": scope_sha, "marker_state": marker_state, "marker_sha256": marker_sha,
        }, sort_keys=True, separators=(",", ":")).encode()
        if official != (decision == "LEGACY_ALLOWED"):
            detail = "READBACK_KIND_DECISION_MISMATCH"
        elif official != (request_sha == _OFFICIAL_HASH):
            detail = "READBACK_REQUEST_HASH_MISMATCH"
        elif scope_sha == "bad":
            detail = "READBACK_MARKER_SCOPE_MISMATCH"
        elif (marker_state, marker_sha) != ((None, None) if official else (HostStoreMaintenanceStateV1.ACTIVE, "7" * 64)):
            detail = "READBACK_MARKER_PAIR_INVALID"
        else:
            assert decode_host_store_connection_admission_readback_v1(raw) == readback
            assert encode_host_store_connection_admission_readback_v1(readback) == raw
            continue
        with pytest.raises(HostStoreConnectionAdmissionDenied, match=detail):
            decode_host_store_connection_admission_readback_v1(raw)
        with pytest.raises(HostStoreConnectionAdmissionDenied, match=detail):
            encode_host_store_connection_admission_readback_v1(readback)


class _Clock:
    """记录可信时钟读取次数的合成时钟。"""

    def __init__(self, now: int, calls: list[str], *, fail: bool = False) -> None:
        """绑定固定当前时间、调用记录及可选故障。

        Args:
            now: 待返回的合成时间。
            calls: 调用顺序记录表。
            fail: 是否抛出注入错误。

        Returns:
            无。

        Raises:
            无。
        """
        self.now = now
        self.calls = calls
        self.fail = fail

    def now_utc_us(self) -> int:
        """返回一次合成 UTC 时间。

        Returns:
            固定测试时间。

        Raises:
            RuntimeError: 注入的时钟错误。
        """
        self.calls.append("clock")
        if self.fail:
            raise RuntimeError("synthetic clock")
        return self.now


class _Verifier:
    """从当前请求创建精确回执并按需模拟不匹配字段。"""

    def __init__(self, calls: list[str], *, tamper: str = "") -> None:
        """设置调用记录和失败位置。

        Args:
            calls: 调用顺序记录表。
            tamper: 需要模拟漂移的字段。

        Returns:
            无。

        Raises:
            无。
        """
        self.calls = calls
        self.tamper = tamper

    def verify(
        self, *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
        marker: HostStoreMaintenanceMarkerV1,
    ) -> HostStoreTrustedInternalAdmissionReadbackV1:
        """构造绑定全量身份的外部回执。

        Args:
            request: 当前请求。
            scope: 当前维护槽位。
            marker: 当前标记。

        Returns:
            合成受信核验回执。

        Raises:
            RuntimeError: 注入的核验错误。
            OSError: 注入文件变化失败。
        """
        self.calls.append("verifier")
        if self.tamper == "exception":
            raise RuntimeError("synthetic verifier")
        if self.tamper == "remove":
            scope.marker_path.unlink()
        return HostStoreTrustedInternalAdmissionReadbackV1(
            request_kind=_TRUSTED, decision="TRUSTED_INTERNAL_ACCEPTED",
            canonical_request_sha256="a" * 64 if self.tamper == "request" else request.canonical_request_sha256,
            scope_sha256="a" * 64 if self.tamper == "scope" else scope.scope_sha256,
            marker_sha256="a" * 64 if self.tamper == "marker" else marker.marker_sha256,
            verifier_build_sha256="wrong" if self.tamper == "build" else "b" * 64,
        )


def test_marker_validation_precedes_clock_and_verifier(scope: HostStoreMaintenanceScopeV1) -> None:
    """依次拒绝缺席、跨槽位、跨操作、部署身份和哈希漂移。

    Args:
        scope: 真实合成槽位。

    Returns:
        无。

    Raises:
        AssertionError: 结构无效时触发了外部读。
    """
    marker = _marker(scope)
    calls: list[str] = []
    for candidate, detail in (
        (None, "TRUSTED_MARKER_REQUIRED"),
        (replace(marker, scope_sha256="a" * 64), "TRUSTED_MARKER_SCOPE_MISMATCH"),
        (replace(marker, cutover_execution_id=b"x" * 16), "TRUSTED_MARKER_CUTOVER_MISMATCH"),
        (replace(marker, f0_core_accepted_implementation_sha256="f" * 64), "TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH"),
        (replace(marker, marker_sha256="f" * 64), "TRUSTED_MARKER_HASH_MISMATCH"),
    ):
        with pytest.raises(HostStoreConnectionAdmissionDenied, match=detail):
            decide_host_store_connection_admission(
                request=_trusted_request(), scope=scope, marker=candidate,
                trusted_admission_clock=_Clock(_CREATED, calls), trusted_internal_verifier=_Verifier(calls),
            )
    assert calls == []
    result = decide_host_store_connection_admission(
        request=HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1, scope=scope, marker=None,
        trusted_admission_clock=_Clock(_CREATED, calls, fail=True), trusted_internal_verifier=None,
    )
    assert result.decision == "LEGACY_ALLOWED" and calls == []


def test_trusted_time_and_receipt_order(scope: HostStoreMaintenanceScopeV1) -> None:
    """通过真实边界时钟和可变回执验证可信分支只执行必要调用。

    Args:
        scope: 真实合成槽位。

    Returns:
        无。

    Raises:
        AssertionError: 调用顺序或拒绝详情不一致。
    """
    marker = _marker(scope)
    calls: list[str] = []
    for clock, detail in (
        (None, "TRUSTED_CLOCK_REQUIRED"),
        (_Clock(0, calls, fail=True), "TRUSTED_CLOCK_EXCEPTION"),
        (_Clock(True, calls), "TRUSTED_CLOCK_NON_INTEGER"),
        (_Clock(-1, calls), "TRUSTED_CLOCK_NEGATIVE"),
        (_Clock(1 << 63, calls), "TRUSTED_CLOCK_OUT_OF_RANGE"),
        (_Clock(_CREATED - 1, calls), "TRUSTED_MARKER_NOT_YET_VALID"),
        (_Clock(_EXPIRES, calls), "TRUSTED_MARKER_EXPIRED"),
    ):
        calls.clear()
        with pytest.raises(HostStoreConnectionAdmissionDenied, match=detail):
            decide_host_store_connection_admission(
                request=_trusted_request(), scope=scope, marker=marker,
                trusted_admission_clock=clock, trusted_internal_verifier=_Verifier(calls),
            )
        assert calls == ([] if clock is None else ["clock"])
    for verify, detail in (
        (None, "TRUSTED_VERIFIER_REQUIRED"),
        (_Verifier(calls, tamper="exception"), "TRUSTED_VERIFIER_EXCEPTION"),
        (_Verifier(calls, tamper="request"), "TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH"),
        (_Verifier(calls, tamper="scope"), "TRUSTED_VERIFIER_SCOPE_MISMATCH"),
        (_Verifier(calls, tamper="marker"), "TRUSTED_VERIFIER_MARKER_HASH_MISMATCH"),
        (_Verifier(calls, tamper="build"), "TRUSTED_VERIFIER_DECISION_MISMATCH"),
    ):
        calls.clear()
        with pytest.raises(HostStoreConnectionAdmissionDenied, match=detail):
            decide_host_store_connection_admission(
                request=_trusted_request(), scope=scope, marker=marker,
                trusted_admission_clock=_Clock(_CREATED, calls), trusted_internal_verifier=verify,
            )
        assert calls == (["clock"] if verify is None else ["clock", "verifier"])
    calls.clear()
    readback = decide_host_store_connection_admission(
        request=_trusted_request(), scope=scope, marker=marker,
        trusted_admission_clock=_Clock(_CREATED, calls), trusted_internal_verifier=_Verifier(calls),
    )
    assert calls == ["clock", "verifier"]
    assert readback.marker_sha256 == marker.marker_sha256


def test_connection_factory_rejects_marker_before_open_and_then_opens_exact_path(
    scope: HostStoreMaintenanceScopeV1, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实入口只打开规范路径，存在标记时没有 SQLite 调用。

    Args:
        scope: 真实合成槽位。
        monkeypatch: 记录底层 SQLite 调用。

    Returns:
        无。

    Raises:
        AssertionError: 存在准入旁路或非规范路径。
    """
    scope.marker_path.touch(mode=0o600)
    scope.marker_path.write_bytes(encode_host_store_maintenance_marker_v1(_marker(scope)))
    connect = Mock(wraps=sqlite3.connect)
    monkeypatch.setattr(sqlite3, "connect", connect)
    with pytest.raises(HostStoreConnectionAdmissionDenied, match="LEGACY_MARKER_PRESENT"):
        check_legacy_host_store_path(scope.canonical_db_path)
    with pytest.raises(HostStoreConnectionAdmissionDenied, match="LEGACY_MARKER_PRESENT"):
        create_host_store_connection(scope.canonical_db_path)
    assert connect.call_count == 0 and not scope.canonical_db_path.exists()
    scope.marker_path.unlink()
    alias = Path(str(scope.canonical_parent_path) + "//./" + scope.leaf_name + "/")
    with closing(create_host_store_connection(alias)):
        assert connect.call_count == 1
        assert connect.call_args.args[0] == os.fspath(scope.canonical_db_path)


def test_trusted_verifier_cannot_race_marker_removal(scope: HostStoreMaintenanceScopeV1) -> None:
    """外部可信核验返回后重新观察标记，拒绝已撤销的准入。

    Args:
        scope: 真实合成槽位。

    Returns:
        无。

    Raises:
        AssertionError: 标记已消失时仍返回许可。
    """
    scope.marker_path.touch(mode=0o600)
    scope.marker_path.write_bytes(encode_host_store_maintenance_marker_v1(_marker(scope)))
    calls: list[str] = []
    admitted = require_host_store_connection_admission(
        scope=scope, request=_trusted_request(), trusted_admission_clock=_Clock(_CREATED, calls),
        trusted_internal_verifier=_Verifier(calls),
    )
    assert admitted.decision == "TRUSTED_INTERNAL_ALLOWED"
    assert calls == ["clock", "verifier"]
    calls.clear()
    with pytest.raises(HostStoreConnectionAdmissionDenied, match="READBACK_MARKER_SCOPE_MISMATCH"):
        require_host_store_connection_admission(
            scope=scope, request=_trusted_request(), trusted_admission_clock=_Clock(_CREATED, calls),
            trusted_internal_verifier=_Verifier(calls, tamper="remove"),
        )
    assert calls == ["clock", "verifier"]
    assert not scope.canonical_db_path.exists()
