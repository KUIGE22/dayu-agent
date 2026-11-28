"""HostStore v3 维护路径、槽位帧和标记规范字节的回归。"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Iterator
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import pytest

from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceDatabaseStateV1,
    HostStoreMaintenanceMarkerV1,
    HostStoreMaintenancePersistenceError,
    _scope_from_stat,
    build_host_store_maintenance_marker_v1,
    decode_host_store_maintenance_marker_v1,
    encode_host_store_maintenance_marker_v1,
    resolve_host_store_maintenance_scope,
)

pytestmark = [pytest.mark.unit, pytest.mark.skipif(os.name != "posix", reason="需要 POSIX 目录 FD")]
_SCOPE_ERROR = "HOST_STORE_MAINTENANCE_SCOPE_INVALID"
_MARKER_ERROR = "HOST_STORE_MAINTENANCE_MARKER_CANONICAL_INVALID"
_LimitName = Literal["PC_PATH_MAX", "PC_NAME_MAX"]


@pytest.fixture
def safe_directory() -> Iterator[Path]:
    """通过受保护的真实目录测试 POSIX 无跟随遍历。

    Returns:
        位于私有 home 祖先链下的专属目录。

    Raises:
        OSError: 合成目录无法创建。
    """
    with TemporaryDirectory(prefix=".dayu-scope-test-", dir=Path.home().resolve()) as dirname:
        yield Path(dirname)


@pytest.mark.parametrize(
    ("raw", "detail_code"),
    (
        (b"/safe/db", "PATH_TYPE_INVALID"),
        ("safe/db", "PATH_NOT_ABSOLUTE"),
        ("//safe/db", "PATH_LEADING_DOUBLE_SLASH_INVALID"),
        ("/safe/e\u0301", "PATH_NOT_NFC"),
        ("/safe/\ud800", "PATH_UTF8_INVALID"),
        ("/", "PATH_LENGTH_INVALID"),
        ("/safe//db", "PATH_COMPONENT_INVALID"),
        ("/safe/./db", "PATH_COMPONENT_INVALID"),
        ("/safe/../db", "PATH_COMPONENT_INVALID"),
        ("/safe/db/", "PATH_COMPONENT_INVALID"),
        ("/safe/bad\x00db", "PATH_COMPONENT_INVALID"),
        ("/safe/bad\x7fdb", "PATH_COMPONENT_INVALID"),
        ("/safe/bad\\db", "PATH_COMPONENT_INVALID"),
    ),
)
def test_exact_raw_path_rejections(raw: str, detail_code: str) -> None:
    """原始路径在 pathlib 归一化之前被验证。

    Args:
        raw: 各类模拟传入的路径文本。
        detail_code: 冻结原因。

    Returns:
        无。

    Raises:
        AssertionError: 非法路径未稳定拒绝。
    """
    with pytest.raises(HostStoreMaintenancePersistenceError, match=_SCOPE_ERROR) as rejection:
        resolve_host_store_maintenance_scope(raw, filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    assert rejection.value.detail_code == detail_code


def test_scope_hash_matches_independent_frozen_golden() -> None:
    """从相同 inode 数据计算被冻结的缺席和已有槽位向量。

    Returns:
        无。

    Raises:
        AssertionError: 各身份或规范字段的完整向量不匹配。
    """
    raw = "/safe/custom-a/host.sqlite3"
    parent = os.stat_result((stat.S_IFDIR | 0o700, 1001, 42, 1, 501, 20, 0, 0, 0, 0))
    leaf = os.stat_result((stat.S_IFREG | 0o600, 2001, 42, 1, 501, 20, 0, 0, 0, 0))
    absent = _scope_from_stat(raw, parent, None, 501, 20)
    existing = _scope_from_stat(raw, parent, leaf, 501, 20)
    assert absent.scope_sha256 == existing.scope_sha256 == (
        "ffa89c7ea619c001639b876a261adc43d10e3719a7efc22f1812bb0c722eff04"
    )
    assert existing.database_observation_identity_sha256 == (
        "4c3d46c9e43eee24776932803814bfd598b5b9154c123487dcd8d46ec35836c4"
    )
    for scope, expected_length, expected_sha in (
        (absent, 874, "68c6f1dd6f8b483a006290045ba7e0bbf347ead661ceb2d306eb43eabe89db32"),
        (existing, 876, "b4d4c7f5b118f5616d3b7aadcbe2718516fcb6ae84ed29a5659d29bb2b3ee13e"),
    ):
        fields = {key: str(value) if isinstance(value, Path) else value for key, value in asdict(scope).items()}
        wire = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
        assert len(wire) == expected_length
        assert hashlib.sha256(wire).hexdigest() == expected_sha


class _Limits:
    """预设的坐标极限与 FD 查询轨迹。"""

    def __init__(self, path_max: int, name_max: int = 255) -> None:
        """设定路径和单个名字边界。

        Args:
            path_max: 路径总长上限，包含终止符。
            name_max: 组件长度上限。

        Returns:
            无。

        Raises:
            无。
        """
        self.path_max = path_max
        self.name_max = name_max
        self.calls: list[tuple[int, _LimitName]] = []

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """用真实打开的目录 inode 记录固定查询顺序。

        Args:
            directory_fd: 生产 resolver 持有的真实描述符。
            name: 目标限制。

        Returns:
            合成限制值。

        Raises:
            OSError: 描述符未正确保持打开。
        """
        self.calls.append((os.fstat(directory_fd).st_ino, name))
        return self.path_max if name == "PC_PATH_MAX" else self.name_max


class _RejectedQuery:
    """模拟 POSIX 限制查询失败。"""

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """提供不会返回值的合成 POSIX 查询。

        Args:
            directory_fd: 已打开的真实目录描述符。
            name: 查询名称。

        Returns:
            无。

        Raises:
            OSError: 合成查询失败。
        """
        raise OSError(f"{name} query probe at fd {directory_fd}")


def test_file_system_limits_use_held_fds_and_count_utf8(safe_directory: Path) -> None:
    """核对系统查询位置和包括 NUL 的实际多字节长度。

    Args:
        safe_directory: POSIX 已信任祖先下的合成父目录。

    Returns:
        无。

    Raises:
        AssertionError: 没有按 UTF-8 字节或实际查询顺序执行。
    """
    path = safe_directory / ("界" * 42)
    boundary = len(str(path).encode("utf-8")) + 1
    limits = _Limits(boundary)
    scope = resolve_host_store_maintenance_scope(str(path), filesystem_limits=limits)
    assert scope.database_state is HostStoreMaintenanceDatabaseStateV1.ABSENT
    assert not path.exists()
    assert len(scope.marker_basename.encode("ascii")) == 101
    assert limits.calls[0] == (Path("/").stat().st_ino, "PC_PATH_MAX")
    assert limits.calls[-3:] == [
        (safe_directory.stat().st_ino, "PC_NAME_MAX"),
        (safe_directory.stat().st_ino, "PC_PATH_MAX"),
        (safe_directory.stat().st_ino, "PC_NAME_MAX"),
    ]
    with pytest.raises(HostStoreMaintenancePersistenceError, match="PATH_LIMIT_QUERY_FAILED"):
        resolve_host_store_maintenance_scope(str(path), filesystem_limits=_RejectedQuery())
    for strict_limits, detail in (
        (_Limits(boundary - 1), "PATH_FULL_LENGTH_EXCEEDED"),
        (_Limits(boundary, 125), "PATH_COMPONENT_OVERLONG"),
        (_Limits(True), "PATH_LIMIT_NON_INTEGER"),
        (_Limits(-1), "PATH_LIMIT_UNLIMITED"),
        (_Limits(0), "PATH_LIMIT_NON_POSITIVE"),
        (_Limits(4096, 100), "MARKER_BASENAME_COLLISION"),
    ):
        tested_path = safe_directory / "db" if detail == "MARKER_BASENAME_COLLISION" else path
        with pytest.raises(HostStoreMaintenancePersistenceError, match=detail):
            resolve_host_store_maintenance_scope(str(tested_path), filesystem_limits=strict_limits)


def _marker(scope_sha256: str = "1" * 64) -> HostStoreMaintenanceMarkerV1:
    """构建完整的冻结合成标记。

    Args:
        scope_sha256: 此标记绑定的工作区范围。

    Returns:
        封闭的合成标记。

    Raises:
        ValueError: 输入范围哈希不符合规范。
    """
    return build_host_store_maintenance_marker_v1(
        scope_sha256=scope_sha256, cutover_execution_id=b"\x22" * 16, request_nonce_sha256="3" * 64,
        p0_accepted_implementation_sha256="4" * 64, f0_core_accepted_implementation_sha256="6" * 64,
        f0_deployment_accepted_implementation_sha256="7" * 64,
        f0_deployment_install_receipt_sha256="8" * 64, created_at_utc_us=1000000, expires_at_utc_us=2000000,
    )


def test_marker_codec_reproduces_current_golden_and_rejects_splices() -> None:
    """复算当前 889 字节版本及其业务摘要，并拒绝键、哈希与类型漂移。

    Returns:
        无。

    Raises:
        AssertionError: 字节拼接或类型错误被接纳。
    """
    marker = _marker()
    payload = encode_host_store_maintenance_marker_v1(marker)
    assert len(payload) == 889
    assert hashlib.sha256(payload).hexdigest() == "9b1db8223438bd696e46f542a721d8434e2ba4d62c71ad8de368ee33016881c3"
    assert marker.marker_sha256 == "caa76c2c926c120cc8d8b6627c205f1c5b4615f6304dc308dba82882b1bf5614"
    assert decode_host_store_maintenance_marker_v1(payload) == marker
    for malformed in (
        payload + b"\n",
        payload.replace(b'"schema_version":1', b'"schema_version":true'),
        payload.replace(b'"state":"ACTIVE"', b'"extra":0,"state":"ACTIVE"'),
        payload.replace(b'"state":"ACTIVE"', b'"state":"ACTIVE","state":"ACTIVE"'),
        payload.replace(b'"expires_at_utc_us":2000000', b'"expires_at_utc_us":0'),
        payload.replace(b'"marker_sha256":"caa', b'"marker_sha256":"faa'),
    ):
        with pytest.raises(ValueError, match=_MARKER_ERROR):
            decode_host_store_maintenance_marker_v1(malformed)
    with pytest.raises(ValueError, match=_MARKER_ERROR):
        encode_host_store_maintenance_marker_v1(replace(marker, marker_sha256="a" * 64))


def test_scope_uses_exact_file_observation_and_rejects_aliases(safe_directory: Path) -> None:
    """实测槽位稳定、叶类型/权限和先前不存在的标记绑定。

    Args:
        safe_directory: 合成数据库直接父目录。

    Returns:
        无。

    Raises:
        AssertionError: 不安全或跨槽位对象通过。
    """
    path = safe_directory / "主机.sqlite3"
    absent = resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    path.touch(mode=0o600)
    present = resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    assert present.database_state is HostStoreMaintenanceDatabaseStateV1.EXISTING
    assert present.scope_sha256 == absent.scope_sha256
    assert present.database_observation_identity_sha256 != absent.database_observation_identity_sha256
    link = safe_directory / "hardlink"
    link.hardlink_to(path)
    with pytest.raises(HostStoreMaintenancePersistenceError, match="LEAF_NLINK_INVALID"):
        resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    link.unlink()
    link.symlink_to(path)
    with pytest.raises(HostStoreMaintenancePersistenceError, match="LEAF_SYMLINK"):
        resolve_host_store_maintenance_scope(str(link), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    path.chmod(0o620)
    with pytest.raises(HostStoreMaintenancePersistenceError, match="LEAF_MODE_INVALID"):
        resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    path.chmod(0o600)
    present.marker_path.touch(mode=0o600)
    wrong = encode_host_store_maintenance_marker_v1(_marker("a" * 64))
    present.marker_path.write_bytes(wrong)
    with pytest.raises(HostStoreMaintenancePersistenceError, match="MARKER_BASENAME_COLLISION"):
        resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1)
    assert present.marker_path.read_bytes() == wrong
    present.marker_path.write_bytes(encode_host_store_maintenance_marker_v1(_marker(present.scope_sha256)))
    assert resolve_host_store_maintenance_scope(str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1) == present


class _ParentSwitchLimits(_Limits):
    """在最终标记限额查询期间替换当前目录入口。"""

    def __init__(self, directory: Path) -> None:
        """记录待替换合成目录的位置与 inode。

        Args:
            directory: 真实测试父目录。

        Returns:
            无。

        Raises:
            OSError: 合成父目录无法 stat。
        """
        super().__init__(4096)
        self.directory = directory
        self.inode = directory.stat().st_ino
        self.queries = 0

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """在进入最终校验前模拟父目录绑定发生变化。

        Args:
            directory_fd: resolver 正在持有的描述符。
            name: 查询的系统限制。

        Returns:
            合成系统限制。

        Raises:
            OSError: 合成目录无法替换。
        """
        limit = super().query(directory_fd=directory_fd, name=name)
        if self.calls[-1] == (self.inode, "PC_NAME_MAX"):
            self.queries += 1
            if self.queries == 2:
                self.directory.rename(self.directory.with_name("previous-parent"))
                self.directory.mkdir(mode=0o700)
        return limit


def test_parent_replacement_during_resolution_is_detected(safe_directory: Path) -> None:
    """持有的 FD 仍可读时，也拒绝同名目录替换。

    Args:
        safe_directory: 合成父目录树。

    Returns:
        无。

    Raises:
        AssertionError: 旧 inode 仍可读时忽略了外部路径漂移。
    """
    parent = safe_directory / "parent"
    parent.mkdir(mode=0o700)
    limits = _ParentSwitchLimits(parent)
    with pytest.raises(HostStoreMaintenancePersistenceError, match="PARENT_IDENTITY_DRIFT"):
        resolve_host_store_maintenance_scope(str(parent / "host.sqlite3"), filesystem_limits=limits)
