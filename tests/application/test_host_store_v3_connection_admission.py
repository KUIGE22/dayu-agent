"""HostStore 正式连接入口和 P0 规范准入矩阵。"""

from __future__ import annotations

import hashlib
import base64
import io
import stat
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, cast, get_args, get_type_hints
from unittest.mock import Mock

import pytest

import dayu.host.host_store_v3_quiescence as q
import dayu.host.host_store as store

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


@dataclass(slots=True)
class _MemoryNode:
    """仅保存在 Python 内存中的同一 inode、元数据和字节。"""

    inode: int
    mode: int
    data: bytes
    links: int
    uid: int = 1000
    gid: int = 1000
    version: int = 1


@dataclass(slots=True)
class _MemoryFd:
    """同一打开描述符的 inode、打开名、能力及写偏移。"""

    node: _MemoryNode
    name: str
    flags: int
    offset: int = 0


class _MemoryStream(io.StringIO):
    """为发布锁提供 fileno 的内存文本流。"""

    def __init__(self, fd: int) -> None:
        """绑定内存描述符。

        Args:
            fd: 已分配的内存 FD。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__()
        self.fd = fd

    def fileno(self) -> int:
        """读取内存 FD。

        Args:
            无。
        Returns:
            同一 FD。
        Raises:
            无。
        """
        return self.fd


class _MemoryThreads:
    """只返回显式状态的单线程观察替身。"""

    def __init__(self, count: int | float = 1) -> None:
        """保存线程计数。

        Args:
            count: 受测返回值。
        Returns:
            无。
        Raises:
            无。
        """
        self.count = count

    def active_count(self) -> int | float:
        """返回构造者指定的计数。

        Args:
            无。
        Returns:
            当前合成计数。
        Raises:
            无。
        """
        return self.count


class _MemorySystem:
    """固定受测分支，完全不观察真实进程。"""

    platform = "darwin"


class _MemoryPosix:
    """供真实 public marker API 调用的 typed 内存 POSIX syscall 状态机。"""

    name = "posix"
    O_RDONLY = os.O_RDONLY
    O_WRONLY = os.O_WRONLY
    O_RDWR = os.O_RDWR
    O_ACCMODE = os.O_ACCMODE
    O_CREAT = os.O_CREAT
    O_EXCL = os.O_EXCL
    O_NOFOLLOW = os.O_NOFOLLOW
    O_CLOEXEC = os.O_CLOEXEC
    O_DIRECTORY = os.O_DIRECTORY
    O_NONBLOCK = os.O_NONBLOCK
    O_APPEND = os.O_APPEND

    def __init__(self) -> None:
        """建立三层受控内存目录及空 FD 表。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.paths: dict[str, _MemoryNode] = {}
        self.fds: dict[int, _MemoryFd] = {}
        self.events: list[tuple[str, int, str]] = []
        self.next_inode = 1
        self.next_fd = 100
        self.pid: int | float = 1000
        self.current_umask = 0o022
        self.old_umask_result: int | float | str | Exception | None = None
        self.umask_calls: list[int] = []
        self.fault: str | None = None
        self.fault_consumed = False
        self.last_link = ""
        self.locked = False
        for directory in ("/", "/memory", "/memory/workspace"):
            self.paths[directory] = self._new_node(stat.S_IFDIR | 0o700, b"", 2)

    def _new_node(self, mode: int, data: bytes, links: int) -> _MemoryNode:
        """分配新 inode，不进行任何文件操作。

        Args:
            mode: 完整类型和模式。
            data: 初始字节。
            links: 初始链接数。
        Returns:
            独立内存 inode。
        Raises:
            无。
        """
        node = _MemoryNode(self.next_inode, mode, data, links)
        self.next_inode += 1
        return node

    def _path(self, path: str, directory_fd: int | None) -> str:
        """从已打开内存目录绑定一个名字。

        Args:
            path: 原名字或绝对路径。
            directory_fd: 已持有目录。
        Returns:
            内存绝对路径。
        Raises:
            KeyError: 未知内存 FD。
        """
        if path.startswith("/"):
            return path
        if directory_fd is None:
            raise AssertionError("纯 fake 不使用进程 cwd")
        return str(Path(self.fds[directory_fd].name) / path)

    def _stat(self, node: _MemoryNode, *, inode: int | None = None) -> os.stat_result:
        """把内存元数据投影为原生只读 stat DTO。

        Args:
            node: 同一内存 inode。
            inode: 指定漂移时的路径观察值。
        Returns:
            有精确整数纳秒字段的 stat 结果。
        Raises:
            无。
        """
        return os.stat_result(
            (node.mode, node.inode if inode is None else inode, 42, node.links, node.uid, node.gid, len(node.data), 0, 1, 1),
            {"st_atime_ns": 0, "st_mtime_ns": node.version, "st_ctime_ns": node.version},
        )

    def seed(self, name: str, data: bytes, *, mode: int = 0o600, links: int = 1) -> _MemoryNode:
        """在明确前态中放置一个内存协议 inode。

        Args:
            name: 相对于合成工作区的名字。
            data: 原始前态字节。
            mode: 权限。
            links: 声明的物理链接数。
        Returns:
            新前态 inode。
        Raises:
            无。
        """
        node = self._new_node(stat.S_IFREG | mode, data, links)
        self.paths["/memory/workspace/" + name] = node
        return node

    def alias(self, existing: str, new_name: str) -> None:
        """在指定前态给同一 inode 增加硬链接。

        Args:
            existing: 已存在的相对名字。
            new_name: 新前态名字。
        Returns:
            无。
        Raises:
            KeyError: 前态缺席。
        """
        node = self.paths["/memory/workspace/" + existing]
        node.links += 1
        self.paths["/memory/workspace/" + new_name] = node

    def fspath(self, value: Path) -> str:
        """读取 typed 路径的文本。

        Args:
            value: 合成 Path。
        Returns:
            原可观察文本。
        Raises:
            无。
        """
        return str(value)

    def geteuid(self) -> int:
        """返回固定合成 UID。

        Args:
            无。
        Returns:
            1000。
        Raises:
            无。
        """
        return 1000

    def getegid(self) -> int:
        """返回固定合成 GID。

        Args:
            无。
        Returns:
            1000。
        Raises:
            无。
        """
        return 1000

    def getpid(self) -> int | float:
        """返回明确设置的进程身份。

        Args:
            无。
        Returns:
            当前合成身份。
        Raises:
            无。
        """
        return self.pid

    def umask(self, value: int) -> int | float | str:
        """只更新内存掩码并保留每一次调用证据。

        Args:
            value: 受测 factory 设置值。
        Returns:
            旧内存掩码或指定 hostile 返回。
        Raises:
            Exception: 指定合成 syscall 错误。
        """
        self.umask_calls.append(value)
        self.events.append(("umask", -1, str(value)))
        previous = self.current_umask
        self.current_umask = value
        result = previous if self.old_umask_result is None else self.old_umask_result
        if isinstance(result, Exception):
            raise result
        return result

    def fpathconf(self, directory_fd: int, name: str) -> int:
        """仅为持有内存目录返回固定 POSIX 上界。

        Args:
            directory_fd: 真实公开代码持有的内存 FD。
            name: 固定限制名称。
        Returns:
            路径或名字上界。
        Raises:
            AssertionError: 目录或限制名字错误。
        """
        assert stat.S_ISDIR(self.fds[directory_fd].node.mode)
        assert name in ("PC_PATH_MAX", "PC_NAME_MAX")
        return 4096 if name == "PC_PATH_MAX" else 255

    def open(self, path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        """按原 flags 操作内存目录项并持有同一 inode。

        Args:
            path: 绝对路径或目录项名字。
            flags: 原调用 flags。
            mode: 原创建模式。
            dir_fd: 同一内存父 FD。
        Returns:
            新内存 FD。
        Raises:
            OSError: 指定故障或 POSIX 名字/创建条件失败。
        """
        name = self._path(path, dir_fd)
        if self.fault == "scope_open" and name == "/":
            raise OSError("synthetic scope open failure")
        if self.fault == "lock_open_error" and name.endswith(".publication-lock-v1"):
            raise OSError("synthetic lock open failure")
        node = self.paths.get(name)
        created = node is None
        if node is not None and flags & self.O_NOFOLLOW and stat.S_ISLNK(node.mode):
            raise OSError("synthetic symlink no-follow")
        if node is not None and flags & self.O_CREAT and flags & self.O_EXCL:
            raise FileExistsError(name)
        if node is None:
            if not flags & self.O_CREAT:
                raise FileNotFoundError(name)
            node = self._new_node(stat.S_IFREG | (mode & ~self.current_umask), b"", 1)
            if name.endswith(".pending-v1") and self.fault and self.fault.startswith("initial_mode_"):
                node.mode = stat.S_IFREG | int(self.fault.removeprefix("initial_mode_"), 8)
            self.paths[name] = node
        fd = self.next_fd
        self.next_fd += 1
        self.fds[fd] = _MemoryFd(node, name, flags)
        self.events.append(("open", fd, name))
        if created:
            self.events.append(("create", fd, name))
        return fd

    def close(self, fd: int) -> None:
        """只关闭内存 FD。

        Args:
            fd: 原 FD。
        Returns:
            无。
        Raises:
            KeyError: FD 已关闭。
        """
        item = self.fds.pop(fd)
        self.events.append(("close", fd, item.name))
        if self.fault == "scope_close" and item.name == "/":
            raise OSError("synthetic scope close failure")

    def stat(self, path: str, *, dir_fd: int | None = None, follow_symlinks: bool = False) -> os.stat_result:
        """观察同一内存目录项，可在指定路径注入身份漂移。

        Args:
            path: 目录项名字。
            dir_fd: 已持有父 FD。
            follow_symlinks: 原调用的 no-follow 选择。
        Returns:
            当前完整 stat。
        Raises:
            FileNotFoundError: 目录项缺席。
        """
        assert not follow_symlinks
        name = self._path(path, dir_fd)
        if name not in self.paths:
            raise FileNotFoundError(name)
        node = self.paths[name]
        drift = (
            self.fault == "private_path_drift" and name.endswith(".pending-v1")
            or self.fault == "target_path_drift" and name.endswith(".json")
            or self.fault == "lock_path_drift" and name.endswith(".publication-lock-v1")
        )
        self.events.append(("stat", -1, name))
        return self._stat(node, inode=node.inode + 10000 if drift else None)

    def fstat(self, fd: int) -> os.stat_result:
        """从同一内存 FD 观察元数据。

        Args:
            fd: 原 FD。
        Returns:
            原 inode 的 metadata。
        Raises:
            KeyError: FD 不存在。
        """
        item = self.fds[fd]
        self.events.append(("fstat", fd, item.name))
        return self._stat(item.node)

    def fdopen(self, fd: int, mode: str, *, encoding: str, newline: str, closefd: bool) -> _MemoryStream:
        """为同一锁 FD 创建纯内存流。

        Args:
            fd: 原 FD。
            mode: 原文本访问模式。
            encoding: 原编码。
            newline: 原换行选择。
            closefd: 原所有权选择。
        Returns:
            内存流。
        Raises:
            AssertionError: 流访问与所有权不符。
        """
        assert fd in self.fds and mode == "r+" and encoding == "ascii" and newline == "" and not closefd
        return _MemoryStream(fd)

    def fsync(self, fd: int) -> None:
        """记录当前 FD 持久化点并可抛出指定合成错误。

        Args:
            fd: 原 FD。
        Returns:
            无。
        Raises:
            OSError: 指定 fsync 故障。
        """
        item = self.fds[fd]
        self.events.append(("fsync", fd, item.name))
        if self.fault == "private_fsync" and item.name.endswith(".pending-v1"):
            raise OSError("synthetic private fsync")
        if self.fault == "lock_fsync" and item.name.endswith(".publication-lock-v1"):
            raise OSError("synthetic lock fsync")
        if self.fault == "parent_fsync" and item.name == "/memory/workspace":
            raise OSError("synthetic parent fsync")
        if self.fault == "after_target_link" and self.last_link.endswith(".json") and item.name == "/memory/workspace" and not self.fault_consumed:
            self.fault_consumed = True
            raise OSError("synthetic target directory fsync")

    def fchmod(self, fd: int, mode: int) -> None:
        """只在同一内存 FD 重申权限。

        Args:
            fd: 原 FD。
            mode: 原请求模式。
        Returns:
            无。
        Raises:
            KeyError: FD 不存在。
        """
        item = self.fds[fd]
        self.events.append(("fchmod", fd, item.name))
        item.node.mode = stat.S_IFMT(item.node.mode) | mode
        item.node.version += 1

    def write(self, fd: int, data: bytes | bytearray | memoryview) -> int:
        """在同一内存可写 FD 消费完整待写字节。

        Args:
            fd: 原 FD。
            data: 原待写数据。
        Returns:
            写入长度。
        Raises:
            AssertionError: 可写能力或调用顺序不符。
        """
        item = self.fds[fd]
        assert item.flags & self.O_ACCMODE == self.O_RDWR
        raw = bytes(data)
        self.events.append(("write", fd, item.name))
        item.node.data = item.node.data[:item.offset] + raw + item.node.data[item.offset + len(raw):]
        item.offset += len(raw)
        item.node.version += 1
        return len(raw)

    def pread(self, fd: int, count: int, offset: int) -> bytes:
        """从同一内存 FD 读取原字节，模拟短读或错误 EOF。

        Args:
            fd: 原 FD。
            count: 原请求长度。
            offset: 原偏移。
        Returns:
            当前 inode 原始字节。
        Raises:
            OSError: 指定读故障。
        """
        item = self.fds[fd]
        self.events.append(("eof" if offset == len(item.node.data) else "pread", fd, item.name))
        if item.name.endswith(".pending-v1"):
            if self.fault == "private_pread_error":
                raise OSError("synthetic pread failure")
            if self.fault == "private_short_pread":
                count = min(count, 17)
            if self.fault == "private_missing_eof" and offset == len(item.node.data):
                return b"x"
        return item.node.data[offset:offset + count]

    def link(self, source: str, target: str, *, src_dir_fd: int, dst_dir_fd: int, follow_symlinks: bool) -> None:
        """以同一父 FD 为同一 inode 增加 no-replace 链接。

        Args:
            source: 原 private 名字。
            target: 原目标名字。
            src_dir_fd: 原父 FD。
            dst_dir_fd: 同一父 FD。
            follow_symlinks: no-follow 选择。
        Returns:
            无。
        Raises:
            FileExistsError: 目标已有目录项。
        """
        assert src_dir_fd == dst_dir_fd and not follow_symlinks
        source_path, target_path = self._path(source, src_dir_fd), self._path(target, dst_dir_fd)
        if target_path in self.paths:
            raise FileExistsError(target)
        node = self.paths[source_path]
        self.paths[target_path] = node
        node.links += 1
        self.last_link = target_path
        self.events.append(("link", src_dir_fd, target_path))

    def unlink(self, path: str, *, dir_fd: int) -> None:
        """只解除指定内存目录项，保持已打开 inode 可观察。

        Args:
            path: 原目录项名字。
            dir_fd: 原父 FD。
        Returns:
            无。
        Raises:
            KeyError: 目标目录项缺席。
        """
        name = self._path(path, dir_fd)
        node = self.paths.pop(name)
        node.links -= 1
        self.events.append(("unlink", dir_fd, name))

    def listdir(self, fd: int) -> list[str]:
        """列出当前内存父目录的直接子项。

        Args:
            fd: 原父目录。
        Returns:
            排序后的名字。
        Raises:
            KeyError: FD 不存在。
        """
        parent = self.fds[fd].name.rstrip("/") + "/"
        return sorted(name[len(parent):] for name in self.paths if name.startswith(parent) and "/" not in name[len(parent):] and name != parent)

    def acquire(self, stream: io.TextIOBase, *, blocking: bool, lock_name: str) -> None:
        """记录同一内存流的独占加锁。

        Args:
            stream: 原发布锁流。
            blocking: 原阻塞选择。
            lock_name: 稳定锁标签。
        Returns:
            无。
        Raises:
            AssertionError: 重复持锁或能力不符。
        """
        assert blocking and not self.locked
        if self.fault == "lock_acquire_error":
            raise OSError("synthetic lock acquire failure")
        if self.fault == "lock_interrupted_once" and not self.fault_consumed:
            self.fault_consumed = True
            self.events.append(("lock_eintr", stream.fileno(), lock_name))
            raise InterruptedError("synthetic flock interruption")
        fd = stream.fileno()
        assert fd in self.fds and lock_name
        self.locked = True
        self.events.append(("lock", fd, self.fds[fd].name))

    def release(self, stream: io.TextIOBase, *, lock_name: str) -> None:
        """记录解锁，测试可核其先于任何公开 ACK。

        Args:
            stream: 原发布锁流。
            lock_name: 稳定锁标签。
        Returns:
            无。
        Raises:
            AssertionError: 未持有相应锁。
        """
        fd = stream.fileno()
        assert self.locked and lock_name
        self.locked = False
        self.events.append(("unlock", fd, self.fds[fd].name))
        if self.fault == "lock_release_error":
            raise OSError("synthetic lock release failure")


class _MemoryFcntl:
    """只读取内存 FD 能力的 fcntl 替身。"""

    F_GETFL = q.fcntl.F_GETFL
    F_GETFD = q.fcntl.F_GETFD
    FD_CLOEXEC = q.fcntl.FD_CLOEXEC

    def __init__(self, filesystem: _MemoryPosix) -> None:
        """保存同一内存 syscall owner。

        Args:
            filesystem: 内存 POSIX 状态。
        Returns:
            无。
        Raises:
            无。
        """
        self.filesystem = filesystem

    def fcntl(self, fd: int, command: int) -> int | float:
        """记录同一 FD 能力读取并注入指定坏值。

        Args:
            fd: 原 FD。
            command: F_GETFL 或 F_GETFD。
        Returns:
            合成能力或故障值。
        Raises:
            OSError: 指定能力查询失败。
        """
        filesystem = self.filesystem
        item = filesystem.fds[fd]
        op = "getfl" if command == self.F_GETFL else "getfd"
        filesystem.events.append((op, fd, item.name))
        if item.name.endswith(".publication-lock-v1"):
            if filesystem.fault == "lock_capability_error":
                raise OSError("synthetic lock capability failure")
            if filesystem.fault == "lock_access":
                return os.O_RDONLY
        if item.name.endswith(".pending-v1"):
            if filesystem.fault == "private_fgetfl_error":
                raise OSError("synthetic capability failure")
            if command == self.F_GETFL:
                if filesystem.fault == "private_fgetfl_bool":
                    return True
                if filesystem.fault == "private_fgetfl_float":
                    return 1.0
                if filesystem.fault == "private_access":
                    return os.O_WRONLY
                if filesystem.fault == "private_readonly":
                    return os.O_RDONLY
                if filesystem.fault == "private_status":
                    return os.O_RDWR | os.O_APPEND
            elif filesystem.fault == "private_getfd_bool":
                return True
            elif filesystem.fault == "private_getfd_missing":
                return 0
            elif filesystem.fault == "private_getfd_error":
                raise OSError("synthetic getfd failure")
        return item.flags & os.O_ACCMODE if command == self.F_GETFL else self.FD_CLOEXEC


@pytest.fixture
def memory_posix(monkeypatch: pytest.MonkeyPatch) -> _MemoryPosix:
    """仅替换 Host owner 的依赖，真实进程 umask 和文件系统完全不调用。

    Args:
        monkeypatch: pytest 独立恢复上下文。
    Returns:
        typed 内存 POSIX 状态。
    Raises:
        无。
    """
    filesystem = _MemoryPosix()
    _install_memory_posix(monkeypatch, filesystem)
    return filesystem


def _install_memory_posix(monkeypatch: pytest.MonkeyPatch, filesystem: _MemoryPosix) -> None:
    """绑定一次独立合成进程的 owner 依赖。

    Args:
        monkeypatch: 独立恢复边界。
        filesystem: 该进程的内存 POSIX。
    Returns:
        无。
    Raises:
        无。
    """
    monkeypatch.setattr(q, "os", filesystem)
    monkeypatch.setattr(q, "sys", _MemorySystem())
    monkeypatch.setattr(q, "threading", _MemoryThreads())
    monkeypatch.setattr(q, "fcntl", _MemoryFcntl(filesystem))
    monkeypatch.setattr(q, "acquire_text_file_lock", filesystem.acquire)
    monkeypatch.setattr(q, "release_text_file_lock", filesystem.release)
    monkeypatch.setattr(q, "_HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1", None)


def _memory_scope() -> HostStoreMaintenanceScopeV1:
    """通过正常 public resolver 读取仅在内存存在的范围。

    Args:
        无。
    Returns:
        完整公开 scope。
    Raises:
        HostStoreMaintenancePersistenceError: 内存 POSIX 状态与合同不符。
    """
    return q.resolve_host_store_maintenance_scope("/memory/workspace/host.sqlite", filesystem_limits=q.HOST_STORE_FILESYSTEM_LIMITS_V1)


def test_memory_posix_public_publish_replay_remove_and_unlock_before_ack(memory_posix: _MemoryPosix) -> None:
    """真实公有协议在纯内存 POSIX 上完成发布、重放和持久移除顺序。

    Args:
        memory_posix: 完全合成的 syscall owner。
    Returns:
        无。
    Raises:
        AssertionError: 状态、同 inode、顺序或解锁先于 ACK 不符。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    marker = _marker(scope)
    published = q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    memory_posix.events.append(("ack", -1, "published"))
    assert published.disposition is q.HostStoreMaintenanceMarkerPublicationDispositionV1.PUBLISHED
    assert memory_posix.events[-1][0] == "ack" and any(event[0] == "unlock" for event in memory_posix.events[:-1])
    path = str(scope.marker_path)
    first_node = memory_posix.paths[path]
    assert first_node.mode == stat.S_IFREG | 0o600 and first_node.links == 1
    replay = q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert replay.disposition is q.HostStoreMaintenanceMarkerPublicationDispositionV1.EXACT_ALREADY_PUBLISHED
    memory_posix.events.clear()
    result = q.remove_host_store_maintenance_marker_v1(scope=scope, expected_marker_sha256=marker.marker_sha256, private_creation_umask_authority=authority)
    memory_posix.events.append(("ack", -1, "removed"))
    assert result.disposition is q.HostStoreMaintenanceMarkerRemovalDispositionV1.REMOVED
    assert path not in memory_posix.paths
    transitions = [event for event in memory_posix.events if event[0] in ("link", "unlink")]
    intent_at = next(index for index, event in enumerate(transitions) if event[0] == "link" and event[2].endswith(".intent-v1"))
    marker_at = next(index for index, event in enumerate(transitions) if event[0] == "unlink" and event[2] == path)
    completion_at = next(index for index, event in enumerate(transitions) if event[0] == "link" and event[2].endswith(".completion-v1"))
    assert intent_at < marker_at < completion_at
    assert any(event[0] == "unlock" for event in memory_posix.events[:-1]) and not memory_posix.locked
    assert q.remove_host_store_maintenance_marker_v1(scope=scope, expected_marker_sha256=marker.marker_sha256, private_creation_umask_authority=authority).disposition is q.HostStoreMaintenanceMarkerRemovalDispositionV1.EXACT_ALREADY_REMOVED
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="MARKER_BYTES_CONFLICT"):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert memory_posix.umask_calls == [0o077]


_C1_MAINTENANCE_PAIRS: tuple[tuple[q._MaintenanceErrorCodeV1, q._MaintenanceErrorDetailV1], ...] = (
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_TYPE_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_FSPATH_NON_STRING'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_NOT_ABSOLUTE'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LEADING_DOUBLE_SLASH_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_NOT_NFC'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_UTF8_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LENGTH_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LIMIT_QUERY_FAILED'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LIMIT_NON_INTEGER'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LIMIT_NON_POSITIVE'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_LIMIT_UNLIMITED'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_FULL_LENGTH_EXCEEDED'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_OVERLONG'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_UNSAFE'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_OWNER_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_MODE_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PATH_COMPONENT_TYPE_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'PARENT_IDENTITY_DRIFT'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_SYMLINK'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_TYPE_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_OWNER_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_MODE_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_NLINK_INVALID'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'LEAF_IDENTITY_DRIFT'),
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'MARKER_BASENAME_COLLISION'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_ESTABLISHMENT_FAILED'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_OLD_VALUE_INVALID'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_ALREADY_ESTABLISHED'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_ESTABLISHMENT_LATE'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_PROCESS_IDENTITY_MISMATCH'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_CAPABILITY_REQUIRED'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_FIXED_VALUE_INVALID'),
    ('HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID', 'UMASK_CHANGED_OR_RESTORED'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_OPEN_FAILED'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_CAPABILITY_INVALID'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_METADATA_INVALID'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_PATH_FD_IDENTITY_MISMATCH'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_FSYNC_FAILED'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_ACQUIRE_FAILED'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_LIFETIME_INVALID'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'TARGET_LOCK_RELEASE_FAILED'),
    ('HOST_STORE_PUBLICATION_LOCK_INVALID', 'REQUEST_ACCEPTANCE_SEQUENCE_INVALID'),
    ('HOST_STORE_PUBLICATION_INODE_BINDING_INVALID', 'PRIVATE_PATH_FD_IDENTITY_MISMATCH'),
    ('HOST_STORE_PUBLICATION_INODE_BINDING_INVALID', 'TARGET_PATH_FD_IDENTITY_MISMATCH'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_INITIAL_MODE_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_STATE_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_PREFIX_RECOVERY_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_F_GETFL_FAILED'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_F_GETFL_UNSUPPORTED'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_ACCESS_MODE_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'PRIVATE_STATUS_FLAGS_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'TARGET_STATE_INVALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'TARGET_PRIVATE_DIFFERENT_INODE'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID', 'EXTRA_LINK_OR_PATH'),
    ('HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_CONFLICT', 'MARKER_BYTES_CONFLICT'),
    ('HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID', 'REMOVE_ABSENT_WITHOUT_INTENT'),
    ('HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT', 'REMOVE_EXPECTED_MARKER_MISMATCH'),
    ('HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT', 'REMOVE_INTENT_CONFLICT'),
    ('HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT', 'REMOVE_COMPLETION_CONFLICT'),
)


@pytest.mark.parametrize("code,detail", _C1_MAINTENANCE_PAIRS)
def test_all_maintenance_pairs_and_read_only_optional_context_match_frozen_mapping(
    code: q._MaintenanceErrorCodeV1, detail: q._MaintenanceErrorDetailV1,
) -> None:
    """冻结映射每一对有只读上下文，错代码组合严格拒绝。

    Args:
        code: 冻结合法代码。
        detail: 与该代码唯一配对的冻结原因。
    Returns:
        无。
    Raises:
        AssertionError: 合法配对、可选字段或只读性不符。
    """
    without = q.HostStoreMaintenancePersistenceError(code, detail_code=detail)
    assert (without.code, without.detail_code, without.scope_sha256, without.path) == (code, detail, None, None)
    path = Path("/memory/workspace/host.sqlite")
    with_context = q.HostStoreMaintenancePersistenceError(code, detail_code=detail, scope_sha256="a" * 64, path=path)
    assert with_context.scope_sha256 == "a" * 64 and with_context.path == path
    for name in ("code", "detail_code", "scope_sha256", "path"):
        with pytest.raises(AttributeError):
            setattr(with_context, name, None)
    for other in get_args(q._MaintenanceErrorCodeV1):
        if other != code:
            with pytest.raises(ValueError):
                q.HostStoreMaintenancePersistenceError(other, detail_code=detail)


@dataclass(slots=True)
class _HostileMaintenanceErrorInput:
    """测试在声明有限类型之后被外部破坏的输入，不做类型强转。"""

    code: q._MaintenanceErrorCodeV1 = "HOST_STORE_MAINTENANCE_SCOPE_INVALID"
    detail: q._MaintenanceErrorDetailV1 = "PATH_TYPE_INVALID"
    scope: str | None = None
    path: Path | None = None


@pytest.mark.parametrize("field,value", (("code", "UNKNOWN"), ("detail", "UNKNOWN"), ("code", True), ("detail", 1), ("scope", "A" * 64), ("scope", True), ("path", "untyped-path")))
def test_unknown_or_wrong_type_runtime_error_input_is_rejected_without_cast(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str | int,
) -> None:
    """真实 constructor 拒绝运行时未知 code/detail/context。

    Args:
        monkeypatch: 仅测试中模拟声明之后的外部破坏。
        field: 被破坏字段。
        value: 运行时敌手值。
    Returns:
        无。
    Raises:
        AssertionError: runtime 类型或闭集被绕过。
    """
    incoming = _HostileMaintenanceErrorInput()
    monkeypatch.setattr(incoming, field, value)
    with pytest.raises(ValueError):
        q.HostStoreMaintenancePersistenceError(incoming.code, detail_code=incoming.detail, scope_sha256=incoming.scope, path=incoming.path)


@pytest.mark.parametrize("old", (0o000, 0o022, 0o077, 0o777))
def test_private_creation_factory_audits_each_old_mask_once_without_real_umask(memory_posix: _MemoryPosix, old: int) -> None:
    """四种旧掩码只作为审计值，一次固定0077且不恢复。

    Args:
        memory_posix: 内存进程及 syscall。
        old: 初始内存掩码。
    Returns:
        无。
    Raises:
        AssertionError: 分支选择、重复调用或创建模式不符。
    """
    memory_posix.current_umask = old
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    assert authority.old_umask_audit == old and authority.fixed_umask == 0o077
    assert memory_posix.umask_calls == [0o077] and memory_posix.current_umask == 0o077
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="UMASK_ALREADY_ESTABLISHED"):
        q.establish_host_store_private_creation_umask_authority_v1()
    assert memory_posix.umask_calls == [0o077]
    scope = _memory_scope()
    q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    assert memory_posix.paths[str(scope.marker_path)].mode == stat.S_IFREG | 0o600
    assert memory_posix.umask_calls == [0o077]


@pytest.mark.parametrize("old,expected", (
    (True, "UMASK_OLD_VALUE_INVALID"), (1.0, "UMASK_OLD_VALUE_INVALID"), ("0077", "UMASK_OLD_VALUE_INVALID"),
    (-1, "UMASK_OLD_VALUE_INVALID"), (0o1000, "UMASK_OLD_VALUE_INVALID"), (OSError("synthetic umask"), "UMASK_ESTABLISHMENT_FAILED"),
))
def test_private_creation_factory_rejects_syscall_hostiles_without_protocol_creation(
    memory_posix: _MemoryPosix, old: int | float | str | Exception, expected: str,
) -> None:
    """syscall 异常及旧掩码坏值在任何协议持久变更前拒绝。

    Args:
        memory_posix: 合成进程。
        old: 指定 syscall 结果或错误。
        expected: 冻结错误原因。
    Returns:
        无。
    Raises:
        AssertionError: 坏值通过或已产生协议创建。
    """
    memory_posix.old_umask_result = old
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.establish_host_store_private_creation_umask_authority_v1()
    assert caught.value.detail_code == expected
    assert memory_posix.umask_calls == [0o077]
    assert set(memory_posix.paths) == {"/", "/memory", "/memory/workspace"}
    assert all(event[0] == "umask" for event in memory_posix.events)


@pytest.mark.parametrize("threads,pid,detail", (
    (0, 1000, "UMASK_ESTABLISHMENT_LATE"), (2, 1000, "UMASK_ESTABLISHMENT_LATE"),
    (True, 1000, "UMASK_ESTABLISHMENT_LATE"), (1.0, 1000, "UMASK_ESTABLISHMENT_LATE"),
    (1, True, "UMASK_PROCESS_IDENTITY_MISMATCH"), (1, 0, "UMASK_PROCESS_IDENTITY_MISMATCH"),
    (1, -1, "UMASK_PROCESS_IDENTITY_MISMATCH"), (1, 1.0, "UMASK_PROCESS_IDENTITY_MISMATCH"),
))
def test_private_creation_factory_checks_exact_single_thread_and_pid_before_syscall(
    memory_posix: _MemoryPosix, monkeypatch: pytest.MonkeyPatch, threads: int | float, pid: int | float, detail: str,
) -> None:
    """精确线程数和PID不符时 umask fake 都不调用。

    Args:
        memory_posix: 合成进程。
        monkeypatch: 显式替身边界。
        threads: 合成线程计数。
        pid: 合成进程身份。
        detail: 冻结错误原因。
    Returns:
        无。
    Raises:
        AssertionError: syscall 早于约束检查。
    """
    memory_posix.pid = pid
    monkeypatch.setattr(q, "threading", _MemoryThreads(threads))
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.establish_host_store_private_creation_umask_authority_v1()
    assert caught.value.detail_code == detail
    assert memory_posix.umask_calls == []


@pytest.mark.parametrize("field,value,detail", (
    ("publisher_pid", 1001, "UMASK_PROCESS_IDENTITY_MISMATCH"),
    ("publisher_pid", True, "UMASK_PROCESS_IDENTITY_MISMATCH"),
    ("fixed_umask", 63.0, "UMASK_FIXED_VALUE_INVALID"),
    ("fixed_umask", 0o022, "UMASK_FIXED_VALUE_INVALID"),
    ("factory_only_module_token_identity", None, "UMASK_CAPABILITY_REQUIRED"),
))
def test_public_publish_rejects_forged_authority_field_without_state_io(
    memory_posix: _MemoryPosix, field: str, value: int | float | None, detail: str,
) -> None:
    """同一 singleton 被运行时破坏后，public boundary 仍先核名义权限。

    Args:
        memory_posix: 合成进程。
        field: 被破坏字段。
        value: 明确敌手值。
        detail: 固定错误原因。
    Returns:
        无。
    Raises:
        AssertionError: 权限失败发生前已进入持久状态。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    # frozen 是正常调用约束，这里有意用底层测试操作模拟 hostile runtime。
    object.__setattr__(authority, field, value)
    memory_posix.events.clear()
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    assert caught.value.detail_code == detail
    assert memory_posix.events == []


def test_nominal_token_unique_authority_and_after_fork_pid_require_new_factory(
    memory_posix: _MemoryPosix, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """纯状态证明复制authority和继承到新PID都不能持久变更。

    Args:
        memory_posix: 合成进程。
        monkeypatch: 清理合成 factory 状态。
    Returns:
        无。
    Raises:
        AssertionError: 名义token或singleton/PID约束被绕过。
    """
    import copy

    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    clone = copy.copy(authority)
    assert clone is not authority
    assert get_type_hints(q.HostStorePrivateCreationUmaskAuthorityV1)["factory_only_module_token_identity"] is q._HostStorePrivateCreationUmaskFactoryTokenV1
    assert not hasattr(q._HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1, "__dict__")
    assert "_HostStorePrivateCreationUmaskFactoryTokenV1" not in q.__all__
    memory_posix.events.clear()
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="UMASK_CAPABILITY_REQUIRED"):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=clone)
    assert memory_posix.events == []
    memory_posix.pid = 1001
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="UMASK_PROCESS_IDENTITY_MISMATCH"):
        q.remove_host_store_maintenance_marker_v1(scope=scope, expected_marker_sha256=_marker(scope).marker_sha256, private_creation_umask_authority=authority)
    assert memory_posix.events == []
    monkeypatch.setattr(q, "_HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1", None)
    fresh = q.establish_host_store_private_creation_umask_authority_v1()
    assert fresh.publisher_pid == 1001 and memory_posix.umask_calls == [0o077, 0o077]


def _memory_private_name(scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1) -> str:
    """给测试前态构造冻结 private 名字。

    Args:
        scope: 合成范围。
        marker: 同代合成 marker。
    Returns:
        原 private 相对名。
    Raises:
        无。
    """
    return scope.marker_basename + ".publish-" + marker.marker_sha256 + ".pending-v1"


def _assert_memory_fd_order(events: list[tuple[str, int, str]]) -> None:
    """独立核每个协议 FD 的能力、初始元数据、写后fsync和完整读回顺序。

    Args:
        events: 公开协议实际产生的完整 syscall 观察。
    Returns:
        无。
    Raises:
        AssertionError: 能力、写入或发布顺序非法。
    """
    for index, (operation, fd, name) in enumerate(events):
        if operation not in ("write", "pread", "eof") or not name.endswith(".pending-v1"):
            continue
        previous = [item[0] for item in events[:index] if item[1] == fd]
        assert "getfl" in previous and "getfd" in previous and "fstat" in previous
        assert previous.index("getfl") < previous.index("getfd") < previous.index("fstat")
        if operation in ("pread", "eof") and "write" in previous:
            assert "fsync" in previous and previous.index("write") < previous.index("fsync")
    for index, (operation, _, _) in enumerate(events):
        if operation == "link":
            previous = [item[0] for item in events[:index]]
            assert "fsync" in previous and "pread" in previous and "eof" in previous


def test_memory_posix_recovers_every_proper_marker_prefix_without_real_process(
    memory_posix: _MemoryPosix,
) -> None:
    """每个proper prefix都在独立fake进程状态上经public API恢复。

    Args:
        memory_posix: 基础隔离fake依赖。
    Returns:
        无。
    Raises:
        AssertionError: 任一前缀、旧inode解除或完整发布不符。
    """
    scope = _memory_scope()
    marker = _marker(scope)
    payload = q.encode_host_store_maintenance_marker_v1(marker)
    for length in range(len(payload)):
        filesystem = _MemoryPosix()
        filesystem.pid = 2000 + length
        with pytest.MonkeyPatch.context() as patch:
            _install_memory_posix(patch, filesystem)
            authority = q.establish_host_store_private_creation_umask_authority_v1()
            scope = _memory_scope()
            old = filesystem.seed(_memory_private_name(scope, marker), payload[:length])
            result = q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
            assert result.disposition is q.HostStoreMaintenanceMarkerPublicationDispositionV1.PUBLISHED
            assert old.links == 0
            assert filesystem.paths[str(scope.marker_path)].data == payload
            assert filesystem.paths[str(scope.marker_path)].inode != old.inode
            assert not filesystem.fds and not filesystem.locked
            _assert_memory_fd_order(filesystem.events)


def test_memory_posix_same_inode_pair_recovers_but_different_inode_is_preserved(memory_posix: _MemoryPosix) -> None:
    """同inode pair只清理private；相同bytes不同inode保持冲突原状。

    Args:
        memory_posix: 合成POSIX。
    Returns:
        无。
    Raises:
        AssertionError: 正确pair无法恢复或foreign inode被覆盖。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope, marker = _memory_scope(), _marker(_memory_scope())
    payload = q.encode_host_store_maintenance_marker_v1(marker)
    private = _memory_private_name(scope, marker)
    node = memory_posix.seed(private, payload)
    memory_posix.alias(private, scope.marker_basename)
    result = q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert result.disposition is q.HostStoreMaintenanceMarkerPublicationDispositionV1.EXACT_ALREADY_PUBLISHED
    assert node.links == 1 and "/memory/workspace/" + private not in memory_posix.paths
    other = memory_posix.seed(private, payload)
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="TARGET_PRIVATE_DIFFERENT_INODE") as caught:
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert memory_posix.paths[str(scope.marker_path)] is node
    assert memory_posix.paths["/memory/workspace/" + private] is other
    assert caught.value.scope_sha256 == scope.scope_sha256 and caught.value.path == scope.canonical_db_path


@pytest.mark.parametrize("fault,detail", (
    ("private_fgetfl_error", "PRIVATE_F_GETFL_FAILED"), ("private_getfd_error", "PRIVATE_F_GETFL_FAILED"),
    ("private_fgetfl_bool", "PRIVATE_F_GETFL_UNSUPPORTED"), ("private_fgetfl_float", "PRIVATE_F_GETFL_UNSUPPORTED"),
    ("private_access", "PRIVATE_ACCESS_MODE_INVALID"), ("private_status", "PRIVATE_STATUS_FLAGS_INVALID"),
    ("private_readonly", "PRIVATE_ACCESS_MODE_INVALID"),
    ("private_getfd_bool", "PRIVATE_STATUS_FLAGS_INVALID"), ("private_getfd_missing", "PRIVATE_STATUS_FLAGS_INVALID"),
    ("private_fsync", "PRIVATE_STATE_INVALID"), ("private_pread_error", "PRIVATE_STATE_INVALID"),
    ("private_short_pread", "PRIVATE_STATE_INVALID"), ("private_missing_eof", "PRIVATE_STATE_INVALID"),
    ("private_path_drift", "PRIVATE_PATH_FD_IDENTITY_MISMATCH"), ("target_path_drift", "TARGET_PATH_FD_IDENTITY_MISMATCH"),
    ("parent_fsync", "TARGET_LOCK_FSYNC_FAILED"), ("lock_open_error", "TARGET_LOCK_OPEN_FAILED"),
    ("lock_capability_error", "TARGET_LOCK_CAPABILITY_INVALID"), ("lock_access", "TARGET_LOCK_CAPABILITY_INVALID"),
    ("lock_path_drift", "TARGET_LOCK_PATH_FD_IDENTITY_MISMATCH"), ("lock_fsync", "TARGET_LOCK_FSYNC_FAILED"),
    ("lock_acquire_error", "TARGET_LOCK_ACQUIRE_FAILED"), ("lock_release_error", "TARGET_LOCK_RELEASE_FAILED"),
))
def test_memory_posix_public_publish_fault_matrix_has_exact_pair_context_and_no_ack(
    memory_posix: _MemoryPosix, fault: str, detail: str,
) -> None:
    """持有scope后的真实public故障返回闭集pair与实际context。

    Args:
        memory_posix: 合成POSIX。
        fault: 指定能力、持久性或身份故障。
        detail: 期望冻结原因。
    Returns:
        无。
    Raises:
        AssertionError: fault被接受、属性缺失或pair不符合V9。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    marker = _marker(scope)
    memory_posix.fault = fault
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert caught.value.detail_code == detail
    assert (caught.value.code, caught.value.detail_code) in _C1_MAINTENANCE_PAIRS
    assert caught.value.scope_sha256 == scope.scope_sha256 and caught.value.path == scope.canonical_db_path
    assert not memory_posix.fds
    assert not any(event[0] == "ack" for event in memory_posix.events)


@pytest.mark.parametrize("mode", ("0000", "0200", "0400", "0640", "4600"))
def test_memory_posix_wrong_initial_mode_is_never_repaired_or_written(memory_posix: _MemoryPosix, mode: str) -> None:
    """错误初始模式在任何write/fchmod前保留原态拒绝。

    Args:
        memory_posix: 合成POSIX。
        mode: 错误初始模式。
    Returns:
        无。
    Raises:
        AssertionError: 以fchmod授权了错误初始inode。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    memory_posix.fault = "initial_mode_" + mode
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="PRIVATE_INITIAL_MODE_INVALID"):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    assert not any(event[0] in ("write", "fchmod", "link") for event in memory_posix.events)
    assert str(scope.marker_path) not in memory_posix.paths


@pytest.mark.parametrize("field", ("owner", "mode", "nlink", "extra_path"))
def test_memory_posix_foreign_marker_namespace_is_preserved(memory_posix: _MemoryPosix, field: str) -> None:
    """未知owner、mode、额外链接或reserved目录项不被接管。

    Args:
        memory_posix: 合成POSIX。
        field: 受损前态类别。
    Returns:
        无。
    Raises:
        AssertionError: foreign前态被修改或公布。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    marker = _marker(scope)
    payload = q.encode_host_store_maintenance_marker_v1(marker)
    if field == "extra_path":
        node = memory_posix.seed(scope.marker_basename + ".publish-foreign.pending-v1", b"foreign")
    else:
        node = memory_posix.seed(scope.marker_basename, payload)
        if field == "owner":
            node.uid = 1001
        elif field == "mode":
            node.mode = stat.S_IFREG | 0o640
        else:
            node.links = 3
    original = (node.inode, node.mode, node.uid, node.links, node.data)
    with pytest.raises(q.HostStoreMaintenancePersistenceError):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert (node.inode, node.mode, node.uid, node.links, node.data) == original


def test_memory_posix_link_cutpoint_replays_and_remove_oserror_uses_correct_frozen_pair(memory_posix: _MemoryPosix) -> None:
    """链接后故障恢复保留同inode，remove外层OS错误服从唯一pair映射。

    Args:
        memory_posix: 合成POSIX。
    Returns:
        无。
    Raises:
        AssertionError: 重放新建inode、错误pair或已知context丢失。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    marker = _marker(scope)
    memory_posix.fault = "after_target_link"
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="TARGET_STATE_INVALID"):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    node = memory_posix.paths[str(scope.marker_path)]
    assert node.links == 2
    memory_posix.fault = None
    result = q.publish_host_store_maintenance_marker_v1(scope=scope, marker=marker, private_creation_umask_authority=authority)
    assert result.disposition is q.HostStoreMaintenanceMarkerPublicationDispositionV1.EXACT_ALREADY_PUBLISHED
    assert node.links == 1 and memory_posix.paths[str(scope.marker_path)] is node
    memory_posix.fault = "scope_close"
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.remove_host_store_maintenance_marker_v1(scope=scope, expected_marker_sha256=marker.marker_sha256, private_creation_umask_authority=authority)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID", "TARGET_STATE_INVALID")
    assert caught.value.scope_sha256 == scope.scope_sha256 and caught.value.path == scope.canonical_db_path
    assert str(scope.marker_path) not in memory_posix.paths and node.links == 0
    memory_posix.fault = None
    recovered = q.remove_host_store_maintenance_marker_v1(
        scope=scope, expected_marker_sha256=marker.marker_sha256, private_creation_umask_authority=authority,
    )
    assert recovered.disposition is q.HostStoreMaintenanceMarkerRemovalDispositionV1.EXACT_ALREADY_REMOVED


def test_memory_posix_remove_absent_without_intent_preserves_scope(memory_posix: _MemoryPosix) -> None:
    """缺席且无intent不能冒充已移除，错误含实际scope/path。

    Args:
        memory_posix: 合成POSIX。
    Returns:
        无。
    Raises:
        AssertionError: 缺少移除证据的成功被伪造。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.remove_host_store_maintenance_marker_v1(scope=scope, expected_marker_sha256=_marker(scope).marker_sha256, private_creation_umask_authority=authority)
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID", "REMOVE_ABSENT_WITHOUT_INTENT")
    assert caught.value.scope_sha256 == scope.scope_sha256 and caught.value.path == scope.canonical_db_path


_C1_ADMISSION_PAIRS: tuple[tuple[q._AdmissionErrorCodeV1, q._AdmissionErrorDetailV1], ...] = (
    ('HOST_STORE_MAINTENANCE_SCOPE_INVALID', 'SCOPE_INVALID'),
    ('HOST_STORE_CONNECTION_ADMISSION_DENIED', 'REQUEST_KIND_MATRIX_INVALID'),
    ('HOST_STORE_CONNECTION_ADMISSION_DENIED', 'LEGACY_MARKER_PRESENT'),
    ('HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID', 'LEGACY_VERIFIER_MUST_BE_NULL'),
    ('HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID', 'READBACK_KIND_DECISION_MISMATCH'),
    ('HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID', 'READBACK_REQUEST_HASH_MISMATCH'),
    ('HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID', 'READBACK_MARKER_PAIR_INVALID'),
    ('HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID', 'READBACK_MARKER_SCOPE_MISMATCH'),
    ('HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID', 'TRUSTED_CLOCK_REQUIRED'),
    ('HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID', 'TRUSTED_CLOCK_EXCEPTION'),
    ('HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID', 'TRUSTED_CLOCK_NON_INTEGER'),
    ('HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID', 'TRUSTED_CLOCK_NEGATIVE'),
    ('HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID', 'TRUSTED_CLOCK_OUT_OF_RANGE'),
    ('HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID', 'TRUSTED_MARKER_NOT_YET_VALID'),
    ('HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID', 'TRUSTED_MARKER_EXPIRED'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_REQUIRED'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_NOT_ACTIVE'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_SCOPE_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_CUTOVER_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_MARKER_HASH_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_REQUIRED'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_EXCEPTION'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_KIND_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_SCOPE_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_MARKER_HASH_MISMATCH'),
    ('HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID', 'TRUSTED_VERIFIER_DECISION_MISMATCH'),
)


@pytest.mark.parametrize("code,detail", _C1_ADMISSION_PAIRS)
def test_all_admission_pairs_and_readonly_scope_are_exact(code: q._AdmissionErrorCodeV1, detail: q._AdmissionErrorDetailV1) -> None:
    """准入每个固定pair均可构造，所有其它code组合拒绝。

    Args:
        code: 冻结代码。
        detail: 正确冻结原因。
    Returns:
        无。
    Raises:
        AssertionError: 闭集配对或scope只读性不符。
    """
    error = q.HostStoreConnectionAdmissionDenied(code, detail_code=detail, scope_sha256=None)
    assert (error.code, error.detail_code, error.scope_sha256) == (code, detail, None)
    bound = q.HostStoreConnectionAdmissionDenied(code, detail_code=detail, scope_sha256="a" * 64)
    assert bound.scope_sha256 == "a" * 64
    for field in ("code", "detail_code", "scope_sha256"):
        with pytest.raises(AttributeError):
            setattr(bound, field, None)
    for other in get_args(q._AdmissionErrorCodeV1):
        if other != code:
            with pytest.raises(ValueError):
                q.HostStoreConnectionAdmissionDenied(other, detail_code=detail, scope_sha256=None)


def test_closed_aliases_constructor_context_defaults_and_protocol_runtime_graph() -> None:
    """所有有限别名、显式None属性和三个Host Protocol与冻结接口相同。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: typealias闭集、context默认或runtime结构不符。
    """
    import inspect

    assert set(get_args(q._MaintenanceErrorCodeV1)) == {code for code, _ in _C1_MAINTENANCE_PAIRS}
    assert set(get_args(q._MaintenanceErrorDetailV1)) == {detail for _, detail in _C1_MAINTENANCE_PAIRS}
    assert set(get_args(q._AdmissionErrorCodeV1)) == {code for code, _ in _C1_ADMISSION_PAIRS}
    assert set(get_args(q._AdmissionErrorDetailV1)) == {detail for _, detail in _C1_ADMISSION_PAIRS}
    hints = get_type_hints(q.HostStoreMaintenancePersistenceError.__init__)
    assert hints["code"] == q._MaintenanceErrorCodeV1 and hints["detail_code"] == q._MaintenanceErrorDetailV1
    signature = inspect.signature(q.HostStoreMaintenancePersistenceError)
    assert signature.parameters["scope_sha256"].default is None and signature.parameters["path"].default is None
    hints = get_type_hints(q.HostStoreConnectionAdmissionDenied.__init__)
    assert hints["code"] == q._AdmissionErrorCodeV1 and hints["detail_code"] == q._AdmissionErrorDetailV1
    calls: list[str] = []
    assert isinstance(q.HOST_STORE_FILESYSTEM_LIMITS_V1, q.HostStoreFilesystemLimitsV1)
    assert isinstance(_Clock(1, calls), q.HostStoreTrustedAdmissionUtcClockV1)
    assert isinstance(_Verifier(calls), q.HostStoreTrustedInternalAdmissionVerifierV1)
    assert not isinstance(_MemoryThreads(), q.HostStoreFilesystemLimitsV1)
    assert not isinstance(_MemorySystem(), q.HostStoreTrustedAdmissionUtcClockV1)
    assert not isinstance(_Clock(1, calls), q.HostStoreTrustedInternalAdmissionVerifierV1)
    assert calls == []
    assert get_type_hints(q.HostStoreFilesystemLimitsV1.query) == {"directory_fd": int, "name": Literal["PC_PATH_MAX", "PC_NAME_MAX"], "return": int}
    assert get_type_hints(q.HostStoreTrustedAdmissionUtcClockV1.now_utc_us) == {"return": int}
    assert get_type_hints(q.HostStoreTrustedInternalAdmissionVerifierV1.verify) == {
        "request": q.HostStoreConnectionAdmissionRequestV1, "scope": q.HostStoreMaintenanceScopeV1,
        "marker": q.HostStoreMaintenanceMarkerV1, "return": q.HostStoreTrustedInternalAdmissionReadbackV1,
    }


def test_private_token_copy_and_corrupt_pid_return_are_rejected_before_state_io(memory_posix: _MemoryPosix) -> None:
    """同class第二token和runtime非整型PID无法复用已持有authority。

    Args:
        memory_posix: 合成进程。
    Returns:
        无。
    Raises:
        AssertionError: token单例或精确PID类型校验可绕过。
    """
    import copy

    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    memory_posix.pid = 1000.0
    memory_posix.events.clear()
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="UMASK_PROCESS_IDENTITY_MISMATCH"):
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    assert memory_posix.events == []
    memory_posix.pid = 1000
    copied_token = copy.copy(q._HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1)
    assert type(copied_token) is type(q._HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1)
    assert copied_token is not q._HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1
    with pytest.raises(q.HostStoreMaintenancePersistenceError, match="UMASK_CAPABILITY_REQUIRED"):
        replace(authority, factory_only_module_token_identity=copied_token)
    assert memory_posix.events == []


@pytest.mark.parametrize("field,detail", (("mode", "TARGET_LOCK_METADATA_INVALID"), ("owner", "TARGET_LOCK_METADATA_INVALID"), ("nlink", "TARGET_LOCK_METADATA_INVALID"), ("size", "TARGET_LOCK_METADATA_INVALID"), ("symlink", "TARGET_LOCK_OPEN_FAILED")))
def test_memory_posix_invalid_permanent_lock_is_preserved(
    memory_posix: _MemoryPosix, field: str, detail: str,
) -> None:
    """永久锁的wrong owner/type/mode/link/size在协议数据写入前拒绝。

    Args:
        memory_posix: 合成POSIX。
        field: 错误元数据类别。
        detail: 期望冻结原因。
    Returns:
        无。
    Raises:
        AssertionError: 错锁被修补、替换或已公布marker。
    """
    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    lock_name = scope.marker_basename + ".publication-lock-v1"
    node = memory_posix.seed(lock_name, b"")
    if field == "mode":
        node.mode = stat.S_IFREG | 0o640
    elif field == "owner":
        node.gid = 1001
    elif field == "nlink":
        node.links = 2
    elif field == "size":
        node.data = b"foreign"
    else:
        node.mode = stat.S_IFLNK | 0o600
    previous = (node.inode, node.mode, node.uid, node.gid, node.links, node.data)
    with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
        q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    assert caught.value.detail_code == detail
    assert memory_posix.paths["/memory/workspace/" + lock_name] is node
    assert (node.inode, node.mode, node.uid, node.gid, node.links, node.data) == previous
    assert not any(event[0] in ("write", "fchmod", "link") for event in memory_posix.events)


def test_memory_posix_interrupted_lock_retries_same_fd_and_nominal_token_is_zero_field(memory_posix: _MemoryPosix) -> None:
    """EINTR保留同一锁FD，名义token保持final/frozen/slotted且零字段。

    Args:
        memory_posix: 合成POSIX。
    Returns:
        无。
    Raises:
        AssertionError: 重开锁、二次umask或名义布局改变。
    """
    from dataclasses import fields

    authority = q.establish_host_store_private_creation_umask_authority_v1()
    scope = _memory_scope()
    memory_posix.fault = "lock_interrupted_once"
    q.publish_host_store_maintenance_marker_v1(scope=scope, marker=_marker(scope), private_creation_umask_authority=authority)
    lock_events = [event for event in memory_posix.events if event[0] in ("lock_eintr", "lock")]
    assert len(lock_events) == 2 and lock_events[0][1] == lock_events[1][1]
    assert memory_posix.umask_calls == [0o077]
    assert fields(q._HostStorePrivateCreationUmaskFactoryTokenV1) == ()
    assert q._HostStorePrivateCreationUmaskFactoryTokenV1.__slots__ == ()
    with pytest.raises((AttributeError, TypeError)):
        setattr(q._HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1, "unexpected", 1)
    assert vars(q._HostStorePrivateCreationUmaskFactoryTokenV1)["__final__"] is True


def test_error_helper_signatures_preserve_finite_aliases_instead_of_string_fallback() -> None:
    """所有转发固定error配对的helper都以同一有限alias签名承担边界。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: helper参数重新放宽为str或其它opaque类型。
    """
    assert get_type_hints(q._scope_error)["detail_code"] == q._ScopeErrorDetailV1
    assert get_type_hints(q._open_exact)["error"] == q._ScopeErrorDetailV1
    assert get_type_hints(q._revalidate_entry)["error"] == q._ScopeErrorDetailV1
    assert get_type_hints(q._readback_error)["detail"] == q._AdmissionErrorDetailV1
    admission = get_type_hints(q._admission_error)
    assert admission["code"] == q._AdmissionErrorCodeV1 and admission["detail"] == q._AdmissionErrorDetailV1
    publication = get_type_hints(q._publish_create_once)
    assert publication["conflict_code"] == q._MaintenanceErrorCodeV1 and publication["conflict_detail"] == q._MaintenanceErrorDetailV1
    assert get_type_hints(q._MaintenancePublicationLock._check_binding)["detail"] == q._MaintenanceErrorDetailV1


def test_admission_wrap_preserves_known_scope_context_from_marker_validation(memory_posix: _MemoryPosix) -> None:
    """公开require包装维护错误时保留已观测的同一实际scope。

    Args:
        memory_posix: 合成POSIX。
    Returns:
        无。
    Raises:
        AssertionError: 已知实际scope被包装边界丢失。
    """
    scope = _memory_scope()
    memory_posix.seed(scope.marker_basename, b"foreign marker bytes")
    with pytest.raises(q.HostStoreConnectionAdmissionDenied) as caught:
        q.require_host_store_connection_admission(
            scope=scope, request=q.HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1,
            trusted_admission_clock=None, trusted_internal_verifier=None,
        )
    assert (caught.value.code, caught.value.detail_code) == ("HOST_STORE_MAINTENANCE_SCOPE_INVALID", "SCOPE_INVALID")
    assert caught.value.scope_sha256 == scope.scope_sha256


class _CartesianVerifier:
    """用明确 case 构造可信回执，复合错误保留前置关系。"""

    def __init__(self, case: str, calls: list[str]) -> None:
        """保存合成行为。

        Args:
            case: 冻结 verifier case。
            calls: 外部调用顺序。
        Returns:
            无。
        Raises:
            无。
        """
        self.case = case
        self.calls = calls

    def verify(self, *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
               marker: HostStoreMaintenanceMarkerV1) -> HostStoreTrustedInternalAdmissionReadbackV1:
        """返回实际运行时需要的合法或单/复合错误回执。

        Args:
            request: 当前请求。
            scope: 当前范围。
            marker: 当前完整标记。
        Returns:
            带精确身份的合成回执。
        Raises:
            RuntimeError: 固定 EXCEPTION 行。
        """
        self.calls.append("verifier")
        if self.case == "EXCEPTION":
            raise RuntimeError("synthetic Cartesian verifier")
        answer = HostStoreTrustedInternalAdmissionReadbackV1(
            request_kind=_TRUSTED, canonical_request_sha256=request.canonical_request_sha256,
            scope_sha256=scope.scope_sha256, marker_sha256=marker.marker_sha256,
            verifier_build_sha256="b" * 64, decision="TRUSTED_INTERNAL_ACCEPTED",
        )
        if self.case in ("WRONG_KIND", "WRONG_KIND_AND_HASH"):
            answer = replace(answer, request_kind=_OFFICIAL)
        if self.case in ("WRONG_REQUEST_HASH", "WRONG_KIND_AND_HASH"):
            answer = replace(answer, canonical_request_sha256="a" * 64)
        if self.case == "WRONG_SCOPE":
            answer = replace(answer, scope_sha256="a" * 64)
        if self.case == "WRONG_MARKER_HASH":
            answer = replace(answer, marker_sha256="a" * 64)
        if self.case == "WRONG_DECISION":
            answer = replace(answer, decision="WRONG")
        return answer


class _CartesianMarkerObservation:
    """只替代文件观察依赖，decide/require 仍执行真实生产代码。"""

    def __init__(self, marker: HostStoreMaintenanceMarkerV1 | None) -> None:
        """保存一次合成物理观察。

        Args:
            marker: 当前标记或缺席。
        Returns:
            无。
        Raises:
            无。
        """
        self.marker = marker
        self.calls = 0

    def __call__(self, scope: HostStoreMaintenanceScopeV1) -> HostStoreMaintenanceMarkerV1 | None:
        """返回稳定的同一观察。

        Args:
            scope: require 的同一 synthetic 范围。
        Returns:
            稳定标记。
        Raises:
            AssertionError: 调用未带精确范围。
        """
        assert scope.scope_sha256 == "6" * 64
        self.calls += 1
        return self.marker


def _cartesian_scope() -> HostStoreMaintenanceScopeV1:
    """构造不观察真实 OS 的已解析范围 DTO。

    Args:
        无。
    Returns:
        明确字段的 synthetic 范围。
    Raises:
        无。
    """
    return HostStoreMaintenanceScopeV1(
        canonical_db_path=Path("/synthetic/host.sqlite"), canonical_parent_path=Path("/synthetic"),
        database_state=q.HostStoreMaintenanceDatabaseStateV1.ABSENT, expected_uid=501, expected_gid=20,
        parent_st_dev=42, parent_st_ino=1001, parent_mode=0o700,
        parent_identity_sha256="a" * 64, leaf_name="host.sqlite", database_slot_identity_sha256="b" * 64,
        database_observation_identity_sha256="c" * 64, marker_basename="marker.json",
        marker_path=Path("/synthetic/marker.json"), scope_sha256="6" * 64,
    )


def _cartesian_marker(scope: HostStoreMaintenanceScopeV1, case: str) -> HostStoreMaintenanceMarkerV1 | None:
    """独立合法基准再注入固定结构错误，不伪造hash成功。

    Args:
        scope: 当前范围。
        case: 冻结 marker case。
    Returns:
        完整合法或定向变异标记。
    Raises:
        AssertionError: 合法基准自哈希不符。
    """
    if case == "ABSENT":
        return None
    marker = _marker(scope)
    wire = json.loads(encode_host_store_maintenance_marker_v1(marker))
    assert hashlib.sha256(json.dumps({key: value for key, value in wire.items() if key != "marker_sha256"}, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == marker.marker_sha256
    if case.startswith("INACTIVE"):
        marker = replace(marker, state="INACTIVE")
    if "SCOPE" in case:
        marker = replace(marker, scope_sha256="a" * 64)
    if "CUTOVER" in case:
        marker = replace(marker, cutover_execution_id=b"x" * 16)
    if "PHASE" in case:
        marker = replace(marker, f0_core_accepted_implementation_sha256="e" * 64)
    if case == "ACTIVE_HASH_MISMATCH":
        marker = replace(marker, marker_sha256="f" * 64)
    return marker


def test_all_1944_rows_execute_actual_public_decide_and_require(monkeypatch: pytest.MonkeyPatch) -> None:
    """逐原JSONL行执行真实两入口，错误与计数来自独立冻结预期。

    Args:
        monkeypatch: 只替代物理 marker 观察。
    Returns:
        无。
    Raises:
        AssertionError: 任一 precedence、计数、返回完整preimage不符。
    """
    rows = [json.loads(line) for line in (Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_readback_cartesian_v1.jsonl").read_bytes().splitlines()]
    scope = _cartesian_scope()
    for row in rows:
        request = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1 if row["request_kind"] == "OFFICIAL_LEGACY" else _trusted_request()
        marker = _cartesian_marker(scope, row["marker_case"])
        for seam in ("decide", "require"):
            calls: list[str] = []
            verifier = None if row["verifier_case"] == "NULL" else _CartesianVerifier(row["verifier_case"], calls)
            observation = _CartesianMarkerObservation(marker)
            monkeypatch.setattr(q, "read_host_store_maintenance_marker", observation)
            answer: HostStoreConnectionAdmissionReadbackV1 | None = None
            error: HostStoreConnectionAdmissionDenied | None = None
            try:
                if seam == "decide":
                    answer = decide_host_store_connection_admission(request=request, scope=scope, marker=marker, trusted_admission_clock=_Clock(1500000, calls, fail=request.kind is _OFFICIAL), trusted_internal_verifier=verifier)
                else:
                    answer = require_host_store_connection_admission(scope=scope, request=request, trusted_admission_clock=_Clock(1500000, calls, fail=request.kind is _OFFICIAL), trusted_internal_verifier=verifier)
            except HostStoreConnectionAdmissionDenied as caught:
                error = caught
            assert calls.count("clock") == row["expected_decide_clock_calls"], (row["row_id"], seam)
            assert calls.count("verifier") == row["expected_decide_verifier_calls"], (row["row_id"], seam)
            assert calls == ["clock"] * calls.count("clock") + ["verifier"] * calls.count("verifier")
            if row["expected_decide_status"] == "ERROR":
                assert error is not None and (error.code, error.detail_code) == (row["expected_decide_code"], row["expected_decide_detail"]), (row["row_id"], seam, error)
                assert answer is None
            else:
                assert error is None and answer is not None
                expected = {
                    "request_kind": row["request_kind"], "canonical_request_sha256": request.canonical_request_sha256,
                    "scope_sha256": scope.scope_sha256, "marker_state": None if marker is None else "ACTIVE",
                    "marker_sha256": None if marker is None else marker.marker_sha256, "decision": row["expected_decide_decision"],
                }
                preimage = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
                assert encode_host_store_connection_admission_readback_v1(answer) == preimage
                assert decode_host_store_connection_admission_readback_v1(preimage) == answer
                assert hashlib.sha256(preimage).hexdigest() == hashlib.sha256(encode_host_store_connection_admission_readback_v1(answer)).hexdigest()
            if seam == "require":
                assert observation.calls == (2 if error is None and marker is not None else 1)


def test_all_ten_frozen_temporal_rows_execute_actual_public_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    """固定10时间分区逐行过实际入口，成功仅created等值及within。

    Args:
        monkeypatch: 合成 marker 物理观察。
    Returns:
        无。
    Raises:
        AssertionError: 时间半开区间、错误优先级或调用次数漂移。
    """
    fixture = json.loads((Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_quiescence_v1.json").read_text())
    encoded = fixture["trusted_admission_temporal_partition_b64u"]
    rows = [json.loads(line) for line in base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).splitlines()]
    assert [row["trusted_time_case"] for row in rows] == ["BEFORE_CREATED", "AT_CREATED", "WITHIN", "AT_EXPIRES", "AFTER_EXPIRES", "BOOL", "NON_INT", "NEGATIVE", "OVERFLOW", "EXCEPTION"]
    scope = _cartesian_scope()
    marker = _marker(scope)
    for row in rows:
        for seam in ("decide", "require"):
            calls: list[str] = []
            # cast 只构造声明故意错误的合成clock值，受测实现必须真实拒绝。
            clock = _Clock(cast(int, row["clock_value"]), calls, fail=row["clock_behavior"] == "RAISE")
            monkeypatch.setattr(q, "read_host_store_maintenance_marker", _CartesianMarkerObservation(marker))
            error: HostStoreConnectionAdmissionDenied | None = None
            try:
                if seam == "decide":
                    answer = decide_host_store_connection_admission(request=_trusted_request(), scope=scope, marker=marker, trusted_admission_clock=clock, trusted_internal_verifier=_CartesianVerifier("EXACT", calls))
                else:
                    answer = require_host_store_connection_admission(request=_trusted_request(), scope=scope, trusted_admission_clock=clock, trusted_internal_verifier=_CartesianVerifier("EXACT", calls))
                assert answer.decision == "TRUSTED_INTERNAL_ALLOWED"
            except HostStoreConnectionAdmissionDenied as caught:
                error = caught
            assert (error is None) == (row["row_id"] in (1, 2))
            if error is not None:
                assert (error.code, error.detail_code) == (row["expected_code"], row["expected_detail"])
            assert calls == ["clock"] + ["verifier"] * row["expected_verifier_calls"]


def test_1944_frozen_pipeline_uses_actual_codec_then_actual_require(monkeypatch: pytest.MonkeyPatch) -> None:
    """固定载荷先过真实codec，再运行合法marker下的真实require。

    Args:
        monkeypatch: 当前合成marker的物理观察。
    Returns:
        无。
    Raises:
        AssertionError: 固定pipeline precedence、计数或输入载荷摘要漂移。
    """
    fixture_path = Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_readback_cartesian_v1.jsonl"
    scope = _cartesian_scope()
    for line in fixture_path.read_bytes().splitlines():
        row = json.loads(line)
        marker_present = row["marker_case"] != "ABSENT"
        state = None if not marker_present else "INACTIVE" if row["marker_case"].startswith("INACTIVE") else "ACTIVE"
        # 合法lowerhex反例保留context关系，standalone codec没有外部request/scope。
        wire = json.dumps({
            "request_kind": row["request_kind"], "decision": row["decision"],
            "canonical_request_sha256": {"OFFICIAL_HASH": _OFFICIAL_HASH, "TRUSTED_HASH": _TRUSTED_HASH, "OTHER_HASH": "a" * 64}[row["request_hash_relation"]],
            "scope_sha256": "6" * 64 if row["scope_relation"] == "MATCH" else "a" * 64,
            "marker_state": state, "marker_sha256": "7" * 64 if marker_present else None,
        }, sort_keys=True, separators=(",", ":")).encode()
        calls: list[str] = []
        # 独立caller-context oracle不是生产入口：先核kind，再核外部request/scope关系。
        valid_kind_decision = (row["request_kind"], row["decision"]) in (("OFFICIAL_LEGACY", "LEGACY_ALLOWED"), ("CUTOVER_TRUSTED_INTERNAL", "TRUSTED_INTERNAL_ALLOWED"))
        matching_hash = row["request_hash_relation"] == ("OFFICIAL_HASH" if row["request_kind"] == "OFFICIAL_LEGACY" else "TRUSTED_HASH")
        context_detail = "READBACK_REQUEST_HASH_MISMATCH" if valid_kind_decision and not matching_hash else "READBACK_MARKER_SCOPE_MISMATCH" if valid_kind_decision and row["scope_relation"] != "MATCH" else None
        # 每行的standalone codec也实际运行；其预期独立于外部context oracle。
        standalone_detail = "READBACK_KIND_DECISION_MISMATCH" if not valid_kind_decision else "READBACK_REQUEST_HASH_MISMATCH" if (row["request_kind"] == "OFFICIAL_LEGACY" and row["request_hash_relation"] != "OFFICIAL_HASH") or (row["request_kind"] != "OFFICIAL_LEGACY" and row["request_hash_relation"] == "OFFICIAL_HASH") else "READBACK_MARKER_PAIR_INVALID" if (row["request_kind"] == "OFFICIAL_LEGACY" and marker_present) or (row["request_kind"] != "OFFICIAL_LEGACY" and state != "ACTIVE") else None
        if standalone_detail is not None:
            with pytest.raises(HostStoreConnectionAdmissionDenied) as standalone:
                decode_host_store_connection_admission_readback_v1(wire)
            assert standalone.value.detail_code == standalone_detail, row["row_id"]
        else:
            assert encode_host_store_connection_admission_readback_v1(decode_host_store_connection_admission_readback_v1(wire)) == wire
        if context_detail is not None:
            assert row["expected_pipeline_status"] == "ERROR"
            assert (row["expected_pipeline_code"], row["expected_pipeline_detail"]) == ("HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID", context_detail), row["row_id"]
            assert row["expected_pipeline_clock_calls"] == row["expected_pipeline_verifier_calls"] == 0
            continue
        error: HostStoreConnectionAdmissionDenied | None = None
        candidate: HostStoreConnectionAdmissionReadbackV1 | None = None
        try:
            candidate = decode_host_store_connection_admission_readback_v1(wire)
            assert encode_host_store_connection_admission_readback_v1(candidate) == wire
            request = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1 if row["request_kind"] == "OFFICIAL_LEGACY" else _trusted_request()
            marker = _cartesian_marker(scope, row["marker_case"])
            monkeypatch.setattr(q, "read_host_store_maintenance_marker", _CartesianMarkerObservation(marker))
            verifier = None if row["verifier_case"] == "NULL" else _CartesianVerifier(row["verifier_case"], calls)
            admitted = require_host_store_connection_admission(scope=scope, request=request, trusted_admission_clock=_Clock(1500000, calls, fail=request.kind is _OFFICIAL), trusted_internal_verifier=verifier)
            assert admitted.decision == candidate.decision
        except HostStoreConnectionAdmissionDenied as caught:
            error = caught
        assert calls.count("clock") == row["expected_pipeline_clock_calls"], row["row_id"]
        assert calls.count("verifier") == row["expected_pipeline_verifier_calls"], row["row_id"]
        if row["expected_pipeline_status"] == "ERROR":
            assert error is not None and (error.code, error.detail_code) == (row["expected_pipeline_code"], row["expected_pipeline_detail"]), (row["row_id"], error)
        else:
            assert error is None and candidate is not None
            expected_hash = "a1012a726355aab50814cd91383d9b16a67708ff50965006019ece07b3c30e08" if row["row_id"] == 0 else row["expected_pipeline_readback_sha256"]
            assert hashlib.sha256(encode_host_store_connection_admission_readback_v1(candidate)).hexdigest() == expected_hash


class _GoldenMemoryPosix(_MemoryPosix):
    """独立固定UID/GID及范围身份的纯内存POSIX。"""

    def geteuid(self) -> int:
        """返回冻结UID。

        Args:
            无。
        Returns:
            501。
        Raises:
            无。
        """
        return 501

    def getegid(self) -> int:
        """返回冻结GID。

        Args:
            无。
        Returns:
            20。
        Raises:
            无。
        """
        return 20

    def directory(self, path: str, inode: int = 1001) -> None:
        """放置synthetic目录和全部祖先。

        Args:
            path: 精确绝对目录。
            inode: 最终父身份。
        Returns:
            无。
        Raises:
            无。
        """
        for parent in (*reversed(Path(path).parents), Path(path)):
            name = str(parent)
            if name not in self.paths:
                self.paths[name] = self._new_node(stat.S_IFDIR | 0o700, b"", 2)
            node = self.paths[name]
            node.uid, node.gid = 501, 20
        self.paths[path].inode = inode


def _scope_wire(scope: HostStoreMaintenanceScopeV1) -> bytes:
    """独立逐字段投影scope，不使用生产编码helper。

    Args:
        scope: 实际public resolver结果。
    Returns:
        冻结规范字节。
    Raises:
        ValueError: 投影不能编码。
    """
    return json.dumps({
        "canonical_db_path": str(scope.canonical_db_path), "canonical_parent_path": str(scope.canonical_parent_path),
        "database_state": scope.database_state.value, "expected_uid": scope.expected_uid, "expected_gid": scope.expected_gid,
        "parent_st_dev": scope.parent_st_dev, "parent_st_ino": scope.parent_st_ino, "parent_mode": scope.parent_mode,
        "parent_identity_sha256": scope.parent_identity_sha256, "leaf_name": scope.leaf_name,
        "database_slot_identity_sha256": scope.database_slot_identity_sha256,
        "database_observation_identity_sha256": scope.database_observation_identity_sha256,
        "marker_basename": scope.marker_basename, "marker_path": str(scope.marker_path), "scope_sha256": scope.scope_sha256,
    }, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("name", ("scope_custom_a", "scope_custom_b", "scope_custom_a_existing"))
def test_three_full_scope_goldens_use_actual_public_resolver_with_fake_posix(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """三scope完整golden直接比真实resolver输出及精确槽位稳定性。

    Args:
        name: 冻结scope。
        monkeypatch: 仅替代OS依赖。
    Returns:
        无。
    Raises:
        AssertionError: 任何身份或原字节不同。
    """
    fixture = json.loads((Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_quiescence_v1.json").read_text())
    encoded = fixture[name + "_b64u"]
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    expected = json.loads(raw)
    filesystem = _GoldenMemoryPosix()
    parent = expected["canonical_parent_path"]
    filesystem.directory(parent, 1002 if name == "scope_custom_b" else 1001)
    if name.endswith("existing"):
        filesystem.paths[expected["canonical_db_path"]] = _MemoryNode(2001, stat.S_IFREG | 0o600, b"", 1, uid=501, gid=20)
    _install_memory_posix(monkeypatch, filesystem)
    result = q.resolve_host_store_maintenance_scope(expected["canonical_db_path"], filesystem_limits=q.HOST_STORE_FILESYSTEM_LIMITS_V1)
    assert _scope_wire(result) == raw
    assert filesystem.fds == {}


class _MatrixLimits:
    """从完整path-limit行返回明确的fake限制及故障。"""

    def __init__(self, row: dict[str, str | int | bool | None], filesystem: _GoldenMemoryPosix) -> None:
        """绑定一行，不观察任何真实OS限制。

        Args:
            row: 冻结字段。
            filesystem: FD身份owner。
        Returns:
            无。
        Raises:
            无。
        """
        self.row = row
        self.filesystem = filesystem
        self.calls: list[tuple[str, str]] = []

    def query(self, *, directory_fd: int, name: Literal["PC_PATH_MAX", "PC_NAME_MAX"]) -> int:
        """按已持有目录和固定name返回冻结值。

        Args:
            directory_fd: 实际resolver持有FD。
            name: 固定查询名。
        Returns:
            该行明确数值（包含故意错误bool）。
        Raises:
            OSError: 冻结查询故障。
            AssertionError: fixture输入错误。
        """
        path = self.filesystem.fds[directory_fd].name
        self.calls.append((path, name))
        if self.row["query_behavior"] == "RAISE":
            raise OSError("synthetic limit query")
        value = self.row["component_name_max"] if name == "PC_NAME_MAX" else self.row["root_pc_path_max"] if path == "/" else self.row["parent_pc_path_max"]
        assert isinstance(value, int)
        return value


def _matrix_path(size: int, component_size: int, *, multibyte: bool) -> str:
    """构造固定UTF8总长度与最大component的synthetic路径。

    Args:
        size: 不含NUL总字节。
        component_size: 第一个component字节。
        multibyte: 是否用双字节字符达到边界。
    Returns:
        精确绝对路径。
    Raises:
        AssertionError: 测试边界构造错误。
    """
    first = "é" * (component_size // 2) + "a" * (component_size % 2) if multibyte else "a" * component_size
    if size <= component_size + 1:
        return "/" + "a" * (size - 1)
    components = [first]
    remaining = size - component_size - 2
    while remaining > 200:
        chunk = min(200, remaining - 102)
        components.append("b" * chunk)
        remaining -= chunk + 1
    components.append("c" * remaining)
    path = "/" + "/".join(components)
    assert len(path.encode()) == size
    return path


def test_all_eleven_path_limit_rows_use_real_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """固定OS与多字节/NUL/component边界都经真实resolver。

    Args:
        monkeypatch: 纯fake依赖边界。
    Returns:
        无。
    Raises:
        AssertionError: 成功分区或固定详情不符。
    """
    fixture = json.loads((Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_quiescence_v1.json").read_text())
    encoded = fixture["scope_path_limit_matrix_b64u"]
    rows = [json.loads(line) for line in base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).splitlines()]
    assert len(rows) == 11
    for row in rows:
        filesystem = _GoldenMemoryPosix()
        path = _matrix_path(row["path_utf8_bytes"], row["component_utf8_bytes"], multibyte=row["case_id"].startswith("MULTIBYTE"))
        filesystem.directory(str(Path(path).parent))
        _install_memory_posix(monkeypatch, filesystem)
        limits = _MatrixLimits(row, filesystem)
        if row["expected_status"] == "SUCCESS":
            result = q.resolve_host_store_maintenance_scope(path, filesystem_limits=limits)
            assert str(result.canonical_db_path) == path
        else:
            with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
                q.resolve_host_store_maintenance_scope(path, filesystem_limits=limits)
            assert caught.value.detail_code == row["expected_error"], row["case_id"]
        assert limits.calls[0] == ("/", "PC_PATH_MAX")
        assert filesystem.fds == {}


class _LexicalFactoryOs:
    """分别观察原始Path转换和canonical Path交付SQLite的转换。"""

    name = "posix"

    def __init__(self) -> None:
        """建立明确的对象身份记录。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self.converted: list[Path] = []

    def fspath(self, value: Path) -> str:
        """保留传入对象身份并调用真正stdlib转换。

        Args:
            value: 本阶段的Path。
        Returns:
            确切builtin str。
        Raises:
            TypeError: Path无法转换。
        """
        self.converted.append(value)
        return os.fspath(value)


class _LexicalCustomPathLike:
    """必须在factory前被拒绝，不能以PathLike代替Path。"""

    def __fspath__(self) -> str:
        """只提供合成路径文本。

        Args:
            无。
        Returns:
            固定路径。
        Raises:
            无。
        """
        return "/safe/custom/host.sqlite3"


def test_all_twelve_lexical_rows_distinguish_input_and_canonical_fspath(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实factory/raw边界逐行核输入转换、resolver与SQLite精确文本。

    Args:
        monkeypatch: 内存POSIX和合成SQLite连接。
    Returns:
        无。
    Raises:
        AssertionError: row语义或两种对象阶段混同。
    """
    fixture = json.loads((Path(__file__).parents[1] / "fixtures/host_store_v3/p0_admission_quiescence_v1.json").read_text())
    encoded = fixture["scope_factory_raw_lexical_matrix_b64u"]
    rows = [json.loads(line) for line in base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).splitlines()]
    assert len(rows) == 12
    for row in rows:
        filesystem = _GoldenMemoryPosix()
        filesystem.directory("/safe/custom")
        _install_memory_posix(monkeypatch, filesystem)
        factory_os = _LexicalFactoryOs()
        monkeypatch.setattr(store, "os", factory_os)
        resolve = Mock(wraps=q.resolve_host_store_maintenance_scope)
        monkeypatch.setattr(store, "resolve_host_store_maintenance_scope", resolve)
        connection = Mock()
        connection.execute.return_value.fetchone.return_value = (0,)
        connect = Mock(return_value=connection)
        monkeypatch.setattr(store.sqlite3, "connect", connect)
        input_value: Path | bytes | _LexicalCustomPathLike | str
        if row["seam"] == "FACTORY_PATH":
            input_value = b"/safe/custom/host.sqlite3" if row["input_form"] == "bytes" else _LexicalCustomPathLike() if row["input_form"] == "custom_PathLike" else Path(row["input_form"].split("(", 1)[1][:-1])
            if row["expected_status"] == "SUCCESS":
                assert store.create_host_store_connection(cast(Path, input_value)) is connection
                assert len(factory_os.converted) == 2
                assert factory_os.converted[0] is input_value
                assert factory_os.converted[1] is not input_value
                assert str(factory_os.converted[1]) == row["expected_canonical_db_path"]
                assert type(connect.call_args.args[0]) is str
                assert connect.call_args.args[0] == row["sqlite_argument"]
            else:
                with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
                    store.create_host_store_connection(cast(Path, input_value))
                assert caught.value.detail_code == row["expected_error"]
            assert sum(item is input_value for item in factory_os.converted) == row["os_fspath_calls"]
            assert resolve.call_count == row["resolver_calls"]
            if resolve.call_count:
                assert resolve.call_args.args[0] == row["observed_text"]
        else:
            input_value = b"/safe/custom/host.sqlite3" if row["input_form"] == "bytes" else row["input_form"]
            if row["expected_status"] == "SUCCESS":
                result = q.resolve_host_store_maintenance_scope(cast(str, input_value), filesystem_limits=q.HOST_STORE_FILESYSTEM_LIMITS_V1)
                assert str(result.canonical_db_path) == row["expected_canonical_db_path"]
            else:
                with pytest.raises(q.HostStoreMaintenancePersistenceError) as caught:
                    q.resolve_host_store_maintenance_scope(cast(str, input_value), filesystem_limits=q.HOST_STORE_FILESYSTEM_LIMITS_V1)
                assert caught.value.detail_code == row["expected_error"]
            assert factory_os.converted == [] and row["os_fspath_calls"] == 0
        assert connect.call_count == row["sqlite_connect_calls"]
        assert filesystem.fds == {}
