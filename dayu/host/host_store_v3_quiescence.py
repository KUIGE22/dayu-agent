"""HostStore v3 维护范围的文件身份与维护标记的规范字节。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import unicodedata
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol, final

_SCOPE_INVALID = "HOST_STORE_MAINTENANCE_SCOPE_INVALID"
_MARKER_INVALID = "HOST_STORE_MAINTENANCE_MARKER_CANONICAL_INVALID"
_CONNECTION_DENIED = "HOST_STORE_CONNECTION_ADMISSION_DENIED"
_TRUSTED_ADMISSION_INVALID = "HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID"
_READBACK_INVALID = "HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID"
_TRUSTED_CLOCK_INVALID = "HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID"
_MARKER_TEMPORAL_INVALID = "HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID"
_CUTOVER_OPERATION = "HOST_STORE_V3_CUTOVER_V1"
_PATH_CAP_WITH_NUL = 4096
_MARKER_NAME_BYTES = 101
_MARKER_CONTENT_CAP = 4096
_INT64_MAX = (1 << 63) - 1
_MARKER_SCHEMA = "HOST_STORE_V3_MAINTENANCE_ACTIVE_V1"
_HEX64 = re.compile("[0-9a-f]{64}")
_HEX32 = re.compile("[0-9a-f]{32}")
_U32BE = struct.Struct(">I")
_RESTRICTED_MODE = stat.S_IWGRP | stat.S_IWOTH
_LimitName = Literal["PC_PATH_MAX", "PC_NAME_MAX"]
_MarkerValue = str | int


class HostStoreMaintenanceDatabaseStateV1(StrEnum):
    """数据库槽位的现时文件状态。"""

    ABSENT = "ABSENT"
    EXISTING = "EXISTING"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceScopeV1:
    """绑定规范路径、持有的父目录身份和数据库槽位。"""

    canonical_db_path: Path
    canonical_parent_path: Path
    database_state: HostStoreMaintenanceDatabaseStateV1
    expected_uid: int
    expected_gid: int
    parent_st_dev: int
    parent_st_ino: int
    parent_mode: int
    parent_identity_sha256: str
    leaf_name: str
    database_slot_identity_sha256: str
    database_observation_identity_sha256: str
    marker_basename: str
    marker_path: Path
    scope_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceMarkerV1:
    """与一次维护和安装代绑定的规范活跃标记。"""

    schema_name: Literal["HOST_STORE_V3_MAINTENANCE_ACTIVE_V1"]
    schema_version: Literal[1]
    state: Literal["ACTIVE"]
    scope_sha256: str
    cutover_execution_id: bytes
    request_nonce_sha256: str
    p0_accepted_implementation_sha256: str
    f0_core_accepted_implementation_sha256: str
    f0_deployment_accepted_implementation_sha256: str
    f0_deployment_install_receipt_sha256: str
    created_at_utc_us: int
    expires_at_utc_us: int
    marker_sha256: str


@final
class HostStoreMaintenancePersistenceError(RuntimeError):
    """维护范围或持久证据错误，公开属性为只读。"""

    def __init__(self, code: str, *, detail_code: str) -> None:
        """构造固定代码和详细原因。

        Args:
            code: 维护错误代码。
            detail_code: 固定细分原因。

        Returns:
            无。

        Raises:
            无。
        """
        super().__init__(f"{code} {detail_code}")
        self._code = code
        self._detail_code = detail_code

    @property
    def code(self) -> str:
        """返回固定维护错误代码。"""
        return self._code

    @property
    def detail_code(self) -> str:
        """返回固定细分原因。"""
        return self._detail_code


class HostStoreFilesystemLimitsV1(Protocol):
    """只通过持有的目录 FD 查询文件系统边界。"""

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """查询指定已打开目录的文件系统限制。

        Args:
            directory_fd: 已持有的目录描述符。
            name: POSIX 路径或文件名限制。

        Returns:
            文件系统报告的字节上界。

        Raises:
            OSError: 文件系统查询失败。
        """
        ...


class _PosixFilesystemLimits:
    """生产的 POSIX fpathconf 适配器。"""

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """读取目录描述符的实际限制。

        Args:
            directory_fd: 已绑定的目录描述符。
            name: 需要查询的限制。

        Returns:
            操作系统报告的限制。

        Raises:
            OSError: 无法读取限制。
        """
        return os.fpathconf(directory_fd, name)


HOST_STORE_FILESYSTEM_LIMITS_V1: HostStoreFilesystemLimitsV1 = _PosixFilesystemLimits()


def _scope_error(detail_code: str) -> HostStoreMaintenancePersistenceError:
    """返回不含路径原始值的固定错误。

    Args:
        detail_code: 冻结的作用域细分原因。

    Returns:
        固定范围错误。

    Raises:
        无。
    """
    return HostStoreMaintenancePersistenceError(_SCOPE_INVALID, detail_code=detail_code)


def _query_limit(limits: HostStoreFilesystemLimitsV1, fd: int, name: _LimitName) -> int:
    """读取且校验一个目录 FD 的上界。

    Args:
        limits: 明确传入的限制来源。
        fd: 当前持有的目录描述符。
        name: POSIX 限制名。

    Returns:
        正整数的已观察上界。

    Raises:
        HostStoreMaintenancePersistenceError: 查询失败或上界非法。
    """
    try:
        value = limits.query(directory_fd=fd, name=name)
    except Exception:
        raise _scope_error("PATH_LIMIT_QUERY_FAILED") from None
    if type(value) is not int:
        raise _scope_error("PATH_LIMIT_NON_INTEGER")
    if value == -1:
        raise _scope_error("PATH_LIMIT_UNLIMITED")
    if value <= 0:
        raise _scope_error("PATH_LIMIT_NON_POSITIVE")
    return value


def _path_bytes(db_path_text: str) -> bytes:
    """检查原始文本的绝对 UTF-8 NFC 表示。

    Args:
        db_path_text: 构造 Path 以前的原始文本。

    Returns:
        完整路径的 UTF-8 字节。

    Raises:
        HostStoreMaintenancePersistenceError: 原始词法非法。
    """
    if type(db_path_text) is not str:
        raise _scope_error("PATH_TYPE_INVALID")
    if not db_path_text.startswith("/"):
        raise _scope_error("PATH_NOT_ABSOLUTE")
    if db_path_text.startswith("//"):
        raise _scope_error("PATH_LEADING_DOUBLE_SLASH_INVALID")
    if not unicodedata.is_normalized("NFC", db_path_text):
        raise _scope_error("PATH_NOT_NFC")
    try:
        encoded = db_path_text.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise _scope_error("PATH_UTF8_INVALID") from None
    if len(encoded) == 1:
        raise _scope_error("PATH_LENGTH_INVALID")
    return encoded


def _framed_sha256(domain: bytes, *members: bytes) -> str:
    """编码精确域分隔和 u32be 长度。

    Args:
        domain: 固定身份域。
        members: 依顺序传入的身份字段。

    Returns:
        小写十六进制摘要。

    Raises:
        struct.error: 输入字段超出可编码上界。
    """
    digest = hashlib.sha256(domain + b"\x00")
    for member in members:
        digest.update(_U32BE.pack(len(member)))
        digest.update(member)
    return digest.hexdigest()


def _stat_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """取比较路径与已打开对象所需的完整身份字段。

    Args:
        info: 文件系统的 stat 结果。

    Returns:
        设备、inode、类型与权限、拥有者、组及文件链接数。

    Raises:
        无。
    """
    links = 0 if stat.S_ISDIR(info.st_mode) else info.st_nlink
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, links


def _validate_parent(info: os.stat_result, *, uid: int, gid: int, final_parent: bool) -> None:
    """拒绝不属于维护拥有者的祖先或最终父目录。

    Args:
        info: 不跟随链接读回的目录候选。
        uid: 当前有效用户。
        gid: 当前有效组。
        final_parent: 是否是数据库的直接父目录。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 路径内容或目录元数据不符合要求。
    """
    if stat.S_ISLNK(info.st_mode):
        raise _scope_error("PATH_COMPONENT_UNSAFE")
    if info.st_uid not in (0, uid) or (final_parent and (info.st_uid != uid or info.st_gid != gid)):
        raise _scope_error("PATH_COMPONENT_OWNER_INVALID")
    if info.st_mode & _RESTRICTED_MODE:
        raise _scope_error("PATH_COMPONENT_MODE_INVALID")
    if not stat.S_ISDIR(info.st_mode):
        raise _scope_error("PATH_COMPONENT_TYPE_INVALID")


def _read_child(parent_fd: int, name: str) -> os.stat_result | None:
    """通过当前目录 FD 观察一个子项，保留缺席语义。

    Args:
        parent_fd: 子项的持有父目录。
        name: 单个冻结组件。

    Returns:
        不跟随链接的元数据，缺席返回 None。

    Raises:
        OSError: 其他文件系统错误。
    """
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _open_exact(
    stack: ExitStack, parent_fd: int, name: str, expected: os.stat_result, *, flags: int, error: str
) -> int:
    """打开同一条目录项并保持描述符直到整段解析完成。

    Args:
        stack: 描述符生命周期。
        parent_fd: 目录项的实际父 FD。
        name: 已校验词法的单个目录项。
        expected: 打开前不跟随链接的元数据。
        flags: 区分目录和普通文件的附加标志。
        error: 身份发生漂移时的固定诊断。

    Returns:
        已绑定目录项和 inode 的描述符。

    Raises:
        HostStoreMaintenancePersistenceError: 打开对象与先前观察不一致。
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | flags, dir_fd=parent_fd)
        stack.callback(os.close, fd)
        if _stat_identity(os.fstat(fd)) != _stat_identity(expected):
            raise _scope_error(error)
        return fd
    except OSError:
        raise _scope_error(error) from None


def _validate_leaf(info: os.stat_result, uid: int, gid: int) -> None:
    """验证已存在数据库必须是当前拥有者的单链接普通文件。

    Args:
        info: 目录项元数据。
        uid: 当前有效用户。
        gid: 当前有效组。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 数据库叶节点元数据不合法。
    """
    if stat.S_ISLNK(info.st_mode):
        raise _scope_error("LEAF_SYMLINK")
    if not stat.S_ISREG(info.st_mode):
        raise _scope_error("LEAF_TYPE_INVALID")
    if (info.st_uid, info.st_gid) != (uid, gid):
        raise _scope_error("LEAF_OWNER_INVALID")
    if info.st_mode & _RESTRICTED_MODE:
        raise _scope_error("LEAF_MODE_INVALID")
    if info.st_nlink != 1:
        raise _scope_error("LEAF_NLINK_INVALID")


def _revalidate_entry(parent_fd: int, name: str, expected: os.stat_result | None, *, error: str) -> None:
    """在所有 FD 保持打开时重新核对路径到对象的绑定。

    Args:
        parent_fd: 目录项的持有父目录。
        name: 目录项名。
        expected: 初次观察，None 表示缺席。
        error: 发现漂移时的细分原因。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 目录项出现、消失或身份变化。
    """
    try:
        observed = _read_child(parent_fd, name)
    except OSError:
        raise _scope_error(error) from None
    if expected is None or observed is None:
        if expected is not observed:
            raise _scope_error(error)
    elif _stat_identity(expected) != _stat_identity(observed):
        raise _scope_error(error)


def _scope_from_stat(
    db_path_text: str, parent: os.stat_result, leaf: os.stat_result | None, uid: int, gid: int
) -> HostStoreMaintenanceScopeV1:
    """从实际 FD 身份构造冻结域分隔的父、槽位、观察和范围。

    Args:
        db_path_text: 已验证的完整 UTF-8 路径文本。
        parent: 经过 FD 绑定的最终父目录。
        leaf: 已验证数据库叶，缺席用 None。
        uid: 当前有效用户。
        gid: 当前有效组。

    Returns:
        按冻结字段顺序创建的作用域。

    Raises:
        无。
    """
    db_path = Path(db_path_text)
    parent_path = db_path.parent
    parent_bytes = str(parent_path).encode("utf-8")
    uid_bytes, gid_bytes = str(uid).encode("ascii"), str(gid).encode("ascii")
    parent_mode = stat.S_IMODE(parent.st_mode)
    parent_sha = _framed_sha256(
        b"DAYU_HOST_STORE_PARENT_IDENTITY_V1",
        parent_bytes, uid_bytes, gid_bytes, str(parent.st_dev).encode("ascii"),
        str(parent.st_ino).encode("ascii"), b"DIRECTORY", f"{parent_mode:04o}".encode("ascii"),
    )
    slot_sha = _framed_sha256(
        b"DAYU_HOST_STORE_DATABASE_SLOT_V1",
        parent_sha.encode("ascii"), parent_bytes, db_path.name.encode("utf-8"), uid_bytes, gid_bytes,
    )
    slot_bytes = slot_sha.encode("ascii")
    if leaf is None:
        state = HostStoreMaintenanceDatabaseStateV1.ABSENT
        observation = _framed_sha256(b"DAYU_HOST_STORE_DATABASE_ABSENT_V1", slot_bytes)
    else:
        state = HostStoreMaintenanceDatabaseStateV1.EXISTING
        observation = _framed_sha256(
            b"DAYU_HOST_STORE_DATABASE_EXISTING_V1", slot_bytes,
            str(leaf.st_dev).encode("ascii"), str(leaf.st_ino).encode("ascii"),
            str(leaf.st_uid).encode("ascii"), str(leaf.st_gid).encode("ascii"),
            f"{stat.S_IMODE(leaf.st_mode):04o}".encode("ascii"),
            str(leaf.st_nlink).encode("ascii"), b"REGULAR",
        )
    scope_sha = _framed_sha256(b"DAYU_HOST_STORE_MAINTENANCE_SCOPE_V2", slot_bytes)
    basename = f".dayu-host-store-v3-maintenance-{scope_sha}.json"
    return HostStoreMaintenanceScopeV1(
        canonical_db_path=db_path, canonical_parent_path=parent_path, database_state=state,
        expected_uid=uid, expected_gid=gid, parent_st_dev=parent.st_dev, parent_st_ino=parent.st_ino,
        parent_mode=parent_mode, parent_identity_sha256=parent_sha, leaf_name=db_path.name,
        database_slot_identity_sha256=slot_sha, database_observation_identity_sha256=observation,
        marker_basename=basename, marker_path=parent_path / basename, scope_sha256=scope_sha,
    )


def resolve_host_store_maintenance_scope(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1
) -> HostStoreMaintenanceScopeV1:
    """解析和核验维护范围。解析只读取目录及文件身份。

    Args:
        db_path_text: 构造 Path 以前的绝对 UTF-8 NFC 路径。
        filesystem_limits: 对持有的目录 FD 查询实际限制的实现。

    Returns:
        绑定父目录、槽位、当前观察及标记名的范围。

    Raises:
        HostStoreMaintenancePersistenceError: 路径、文件系统限制或身份不符合冻结约束。
    """
    scope, _ = _resolve_scope_and_marker(db_path_text, filesystem_limits=filesystem_limits)
    return scope


def _resolve_scope_and_marker(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1
) -> tuple[HostStoreMaintenanceScopeV1, HostStoreMaintenanceMarkerV1 | None]:
    """在同一组描述符上核对数据库路径及当前维护标记。

    Args:
        db_path_text: 未经 Path 归一化的绝对路径文本。
        filesystem_limits: 查询持有目录的限制的实现。

    Returns:
        路径范围及同槽位的现时维护标记。

    Raises:
        HostStoreMaintenancePersistenceError: 路径、身份或标记无效。
    """
    path_bytes = _path_bytes(db_path_text)
    uid, gid = os.geteuid(), os.getegid()
    if type(uid) is not int or type(gid) is not int or uid < 0 or gid < 0:
        raise _scope_error("PATH_COMPONENT_OWNER_INVALID")
    components = db_path_text[1:].split("/")
    parent_bindings: list[tuple[int, str, os.stat_result]] = []
    with ExitStack() as stack:
        try:
            parent_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, parent_fd)
            parent_stat = os.fstat(parent_fd)
        except OSError:
            raise _scope_error("PATH_COMPONENT_UNSAFE") from None

        root_path_max = _query_limit(filesystem_limits, parent_fd, "PC_PATH_MAX")
        if len(path_bytes) + 1 > min(_PATH_CAP_WITH_NUL, root_path_max):
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        if any(
            component in ("", ".", "..") or "\\" in component
            or any(ord(char) < 32 or ord(char) == 127 for char in component)
            for component in components
        ):
            raise _scope_error("PATH_COMPONENT_INVALID")
        _validate_parent(parent_stat, uid=uid, gid=gid, final_parent=len(components) == 1)
        for index, component in enumerate(components[:-1]):
            name_max = _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX")
            if len(component.encode("utf-8")) > name_max:
                raise _scope_error("PATH_COMPONENT_OVERLONG")
            try:
                entry = _read_child(parent_fd, component)
            except OSError:
                raise _scope_error("PATH_COMPONENT_UNSAFE") from None
            if entry is None:
                raise _scope_error("PATH_COMPONENT_UNSAFE")
            _validate_parent(entry, uid=uid, gid=gid, final_parent=index == len(components) - 2)
            parent_bindings.append((parent_fd, component, entry))
            parent_fd = _open_exact(
                stack, parent_fd, component, entry, flags=os.O_DIRECTORY, error="PARENT_IDENTITY_DRIFT",
            )
            parent_stat = entry

        leaf_name = components[-1]
        leaf_name_max = _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX")
        parent_path_max = _query_limit(filesystem_limits, parent_fd, "PC_PATH_MAX")
        path_max = min(_PATH_CAP_WITH_NUL, root_path_max, parent_path_max)
        if len(path_bytes) + 1 > path_max:
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        if len(leaf_name.encode("utf-8")) > leaf_name_max:
            raise _scope_error("PATH_COMPONENT_OVERLONG")
        try:
            leaf = _read_child(parent_fd, leaf_name)
        except OSError:
            raise _scope_error("LEAF_IDENTITY_DRIFT") from None
        if leaf is not None:
            _validate_leaf(leaf, uid, gid)
            _open_exact(stack, parent_fd, leaf_name, leaf, flags=0, error="LEAF_IDENTITY_DRIFT")

        scope = _scope_from_stat(db_path_text, parent_stat, leaf, uid, gid)
        if _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX") < _MARKER_NAME_BYTES:
            raise _scope_error("MARKER_BASENAME_COLLISION")
        if len(str(scope.marker_path).encode("utf-8")) + 1 > path_max:
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        marker = _verify_marker_slot(stack, parent_fd, scope)
        for ancestor_fd, component, entry in parent_bindings:
            _revalidate_entry(ancestor_fd, component, entry, error="PARENT_IDENTITY_DRIFT")
        _revalidate_entry(parent_fd, leaf_name, leaf, error="LEAF_IDENTITY_DRIFT")
        return scope, marker


def _canonical_host_json(values: Mapping[str, _MarkerValue | None]) -> bytes:
    """生成不附加换行的严格排序 JSON。

    Args:
        values: 已类型化的维护协议字段。

    Returns:
        规范协议字节。

    Raises:
        ValueError: 数据无法编码。
    """
    return json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _hex_field(text: str | int, *, pattern: re.Pattern[str] = _HEX64) -> str:
    """确保标记身份字段是确切小写十六进制。

    Args:
        text: 待验证的输入。
        pattern: 允许的固定宽度。

    Returns:
        已验证的标记文本。

    Raises:
        ValueError: 类型、长度或编码不符。
    """
    if type(text) is not str or pattern.fullmatch(text) is None:
        raise ValueError(_MARKER_INVALID)
    return text


def _marker_time(value: str | int) -> int:
    """验证标记时间的 int64 边界。

    Args:
        value: 需要验证的 UTC 微秒。

    Returns:
        精确整数时间。

    Raises:
        ValueError: 时间超出标记支持范围。
    """
    if type(value) is not int or not 0 <= value <= _INT64_MAX:
        raise ValueError(_MARKER_INVALID)
    return value


def build_host_store_maintenance_marker_v1(
    *, scope_sha256: str, cutover_execution_id: bytes, request_nonce_sha256: str,
    p0_accepted_implementation_sha256: str, f0_core_accepted_implementation_sha256: str,
    f0_deployment_accepted_implementation_sha256: str, f0_deployment_install_receipt_sha256: str,
    created_at_utc_us: int, expires_at_utc_us: int,
) -> HostStoreMaintenanceMarkerV1:
    """构建规范维护标记并计算不包含自身字段的业务哈希。

    Args:
        scope_sha256: 维护范围哈希。
        cutover_execution_id: 16 字节切换身份。
        request_nonce_sha256: 请求 nonce 的摘要。
        p0_accepted_implementation_sha256: 已批准的 P0 实现身份。
        f0_core_accepted_implementation_sha256: 已批准的 F0 核心实现身份。
        f0_deployment_accepted_implementation_sha256: 已批准的 F0 部署实现身份。
        f0_deployment_install_receipt_sha256: F0 安装回执身份。
        created_at_utc_us: 标记开始 UTC 时间。
        expires_at_utc_us: 排他失效 UTC 时间。

    Returns:
        绑定全部字段的不可变标记。

    Raises:
        ValueError: 身份或离散时间窗口不合法。
    """
    if type(cutover_execution_id) is not bytes or len(cutover_execution_id) != 16:
        raise ValueError(_MARKER_INVALID)
    if _marker_time(created_at_utc_us) >= _marker_time(expires_at_utc_us):
        raise ValueError(_MARKER_INVALID)
    body: dict[str, _MarkerValue] = {
        "schema_name": _MARKER_SCHEMA,
        "schema_version": 1,
        "state": "ACTIVE",
        "scope_sha256": _hex_field(scope_sha256),
        "cutover_execution_id": cutover_execution_id.hex(),
        "request_nonce_sha256": _hex_field(request_nonce_sha256),
        "p0_accepted_implementation_sha256": _hex_field(p0_accepted_implementation_sha256),
        "f0_core_accepted_implementation_sha256": _hex_field(f0_core_accepted_implementation_sha256),
        "f0_deployment_accepted_implementation_sha256": _hex_field(f0_deployment_accepted_implementation_sha256),
        "f0_deployment_install_receipt_sha256": _hex_field(f0_deployment_install_receipt_sha256),
        "created_at_utc_us": created_at_utc_us,
        "expires_at_utc_us": expires_at_utc_us,
    }
    return HostStoreMaintenanceMarkerV1(
        schema_name=_MARKER_SCHEMA, schema_version=1, state="ACTIVE", scope_sha256=scope_sha256,
        cutover_execution_id=cutover_execution_id, request_nonce_sha256=request_nonce_sha256,
        p0_accepted_implementation_sha256=p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=f0_deployment_install_receipt_sha256,
        created_at_utc_us=created_at_utc_us, expires_at_utc_us=expires_at_utc_us,
        marker_sha256=hashlib.sha256(_canonical_host_json(body)).hexdigest(),
    )


def _marker_payload(marker: HostStoreMaintenanceMarkerV1) -> dict[str, _MarkerValue]:
    """获取规范标记的全量 wire 字段。

    Args:
        marker: 标记 DTO。

    Returns:
        字段值，执行身份按 lowerhex32 表示。

    Raises:
        ValueError: 标记并非该精确 DTO。
    """
    if type(marker) is not HostStoreMaintenanceMarkerV1 or type(marker.cutover_execution_id) is not bytes:
        raise ValueError(_MARKER_INVALID)
    return {
        "schema_name": marker.schema_name,
        "schema_version": marker.schema_version,
        "state": marker.state,
        "scope_sha256": marker.scope_sha256,
        "cutover_execution_id": marker.cutover_execution_id.hex(),
        "request_nonce_sha256": marker.request_nonce_sha256,
        "p0_accepted_implementation_sha256": marker.p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": marker.f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": marker.f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": marker.f0_deployment_install_receipt_sha256,
        "created_at_utc_us": marker.created_at_utc_us,
        "expires_at_utc_us": marker.expires_at_utc_us,
        "marker_sha256": marker.marker_sha256,
    }


def _marker_from_fields(values: dict[str, _MarkerValue]) -> HostStoreMaintenanceMarkerV1:
    """按封闭字段集复建并校验标记业务哈希。

    Args:
        values: wire 字段。

    Returns:
        与这些字段完全一致的标记。

    Raises:
        ValueError: 字段、类型或摘要不合法。
    """
    if (
        set(values) != {field.name for field in fields(HostStoreMaintenanceMarkerV1)}
        or values["schema_name"] != _MARKER_SCHEMA
        or type(values["schema_version"]) is not int
        or values["schema_version"] != 1
        or values["state"] != "ACTIVE"
    ):
        raise ValueError(_MARKER_INVALID)
    marker = build_host_store_maintenance_marker_v1(
        scope_sha256=_hex_field(values["scope_sha256"]),
        cutover_execution_id=bytes.fromhex(_hex_field(values["cutover_execution_id"], pattern=_HEX32)),
        request_nonce_sha256=_hex_field(values["request_nonce_sha256"]),
        p0_accepted_implementation_sha256=_hex_field(values["p0_accepted_implementation_sha256"]),
        f0_core_accepted_implementation_sha256=_hex_field(values["f0_core_accepted_implementation_sha256"]),
        f0_deployment_accepted_implementation_sha256=_hex_field(values["f0_deployment_accepted_implementation_sha256"]),
        f0_deployment_install_receipt_sha256=_hex_field(values["f0_deployment_install_receipt_sha256"]),
        created_at_utc_us=_marker_time(values["created_at_utc_us"]),
        expires_at_utc_us=_marker_time(values["expires_at_utc_us"]),
    )
    if marker.marker_sha256 != _hex_field(values["marker_sha256"]):
        raise ValueError(_MARKER_INVALID)
    return marker


def encode_host_store_maintenance_marker_v1(marker: HostStoreMaintenanceMarkerV1) -> bytes:
    """将完整验证后的标记编码为无尾部换行的规范 JSON。

    Args:
        marker: 标记 DTO。

    Returns:
        规范标记字节。

    Raises:
        ValueError: 非法字段或业务摘要漂移。
    """
    values = _marker_payload(marker)
    _marker_from_fields(values)
    return _canonical_host_json(values)


def decode_host_store_maintenance_marker_v1(payload: bytes) -> HostStoreMaintenanceMarkerV1:
    """严格读取冻结标记格式。重复键或非规范字节均失败。

    Args:
        payload: 完整当前标记文件字节。

    Returns:
        已重新验证的标记。

    Raises:
        ValueError: 非规范数据或摘要漂移。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise ValueError(_MARKER_INVALID)
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise ValueError(_MARKER_INVALID)
        marker = _marker_from_fields(values)
        if _canonical_host_json(values) != payload:
            raise ValueError(_MARKER_INVALID)
        return marker
    except (ValueError, RecursionError):
        raise ValueError(_MARKER_INVALID) from None


def _verify_marker_slot(
    stack: ExitStack, parent_fd: int, scope: HostStoreMaintenanceScopeV1
) -> HostStoreMaintenanceMarkerV1 | None:
    """检查已存在的标记名确实属于同一个数据库槽位。

    Args:
        stack: 读取期间持有的父和叶描述符。
        parent_fd: 已绑定的最终父目录。
        scope: 刚计算的范围。

    Returns:
        当前标记。文件缺席返回 None。

    Raises:
        HostStoreMaintenancePersistenceError: 标记存在但身份或内容无法绑定。
    """
    error = "MARKER_BASENAME_COLLISION"
    try:
        info = _read_child(parent_fd, scope.marker_basename)
        if info is None:
            return None
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
            or (info.st_uid, info.st_gid) != (scope.expected_uid, scope.expected_gid)
        ):
            raise _scope_error(error)
        fd = _open_exact(stack, parent_fd, scope.marker_basename, info, flags=os.O_NONBLOCK, error=error)
        marker = decode_host_store_maintenance_marker_v1(os.pread(fd, _MARKER_CONTENT_CAP + 1, 0))
        if marker.scope_sha256 != scope.scope_sha256:
            raise _scope_error(error)
        _revalidate_entry(parent_fd, scope.marker_basename, info, error=error)
        return marker
    except (OSError, ValueError):
        raise _scope_error(error) from None


class HostStoreConnectionAdmissionKindV1(StrEnum):
    """Host SQLite 连接准入的封闭入口。"""

    OFFICIAL_LEGACY = "OFFICIAL_LEGACY"
    CUTOVER_TRUSTED_INTERNAL = "CUTOVER_TRUSTED_INTERNAL"


class HostStoreMaintenanceStateV1(StrEnum):
    """维护标记在准入协议中的状态。"""

    INACTIVE = "INACTIVE"
    ACTIVE = "ACTIVE"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreConnectionAdmissionRequestV1:
    """绑定连接入口及受控切换授权的固定请求。"""

    kind: HostStoreConnectionAdmissionKindV1
    operation_id: str | None
    cutover_request_id: bytes | None
    p0_accepted_implementation_sha256: str | None
    f0_core_accepted_implementation_sha256: str | None
    f0_deployment_accepted_implementation_sha256: str | None
    f0_deployment_install_receipt_sha256: str | None
    canonical_request_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreConnectionAdmissionReadbackV1:
    """将连接许可绑定到请求、槽位和有条件维护标记。"""

    request_kind: HostStoreConnectionAdmissionKindV1
    canonical_request_sha256: str
    scope_sha256: str
    marker_state: HostStoreMaintenanceStateV1 | None
    marker_sha256: str | None
    decision: Literal["LEGACY_ALLOWED", "TRUSTED_INTERNAL_ALLOWED"]


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreTrustedInternalAdmissionReadbackV1:
    """外部可信准入核验器的封闭回执。"""

    request_kind: Literal[HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL]
    canonical_request_sha256: str
    scope_sha256: str
    marker_sha256: str
    verifier_build_sha256: str
    decision: Literal["TRUSTED_INTERNAL_ACCEPTED"]


class HostStoreTrustedAdmissionUtcClockV1(Protocol):
    """受信切换专用 UTC 时间来源。"""

    def now_utc_us(self) -> int:
        """读取一次可信 UTC 微秒。

        Returns:
            UTC 微秒。

        Raises:
            RuntimeError: 授权时钟读取失败。
        """
        ...


class HostStoreTrustedInternalAdmissionVerifierV1(Protocol):
    """维护所有者注入的验证器。"""

    def verify(
        self, *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
        marker: HostStoreMaintenanceMarkerV1,
    ) -> HostStoreTrustedInternalAdmissionReadbackV1:
        """核对受控操作及其部署授权。

        Args:
            request: 已固定哈希的维护请求。
            scope: 已复核的数据库槽位。
            marker: 同一次切换持久标记。

        Returns:
            精确绑定三项凭据的回执。

        Raises:
            RuntimeError: 受信校验失败。
        """
        ...


@final
class HostStoreConnectionAdmissionDenied(RuntimeError):
    """连接准入拒绝，同时提供可用的槽位身份。"""

    def __init__(self, code: str, *, detail_code: str, scope_sha256: str | None) -> None:
        """绑定固定错误和可用槽位。

        Args:
            code: 准入错误码。
            detail_code: 细分原因。
            scope_sha256: 已验证的范围摘要，未取得时为 None。

        Returns:
            无。

        Raises:
            无。
        """
        super().__init__(f"{code} {detail_code}")
        self._code = code
        self._detail_code = detail_code
        self._scope_sha256 = scope_sha256

    @property
    def code(self) -> str:
        """返回固定准入错误码。"""
        return self._code

    @property
    def detail_code(self) -> str:
        """返回固定准入细分原因。"""
        return self._detail_code

    @property
    def scope_sha256(self) -> str | None:
        """返回可用的槽位身份。"""
        return self._scope_sha256


def _request_error(scope_sha256: str | None = None) -> HostStoreConnectionAdmissionDenied:
    """返回请求不满足严格字段矩阵的错误。

    Args:
        scope_sha256: 可用槽位身份。

    Returns:
        固定请求错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(
        _CONNECTION_DENIED, detail_code="REQUEST_KIND_MATRIX_INVALID", scope_sha256=scope_sha256,
    )


def _readback_error(detail: str, scope_sha256: str | None = None) -> HostStoreConnectionAdmissionDenied:
    """返回许可回执不一致的错误。

    Args:
        detail: 固定回执拒绝原因。
        scope_sha256: 可用槽位身份。

    Returns:
        固定回执错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(_READBACK_INVALID, detail_code=detail, scope_sha256=scope_sha256)


def _is_sha256(value: str | int | None) -> bool:
    """判断身份字段是否是准确的小写哈希。

    Args:
        value: 待检查字段。

    Returns:
        严格 lowerhex64 时为真。

    Raises:
        无。
    """
    return type(value) is str and _HEX64.fullmatch(value) is not None


def _request_body(request: HostStoreConnectionAdmissionRequestV1) -> dict[str, str | None]:
    """生成严格请求的自排除哈希前像字段。

    Args:
        request: 当前请求。

    Returns:
        固定 wire 字段及 cutover 身份的小写表示。

    Raises:
        无。
    """
    return {
        "kind": request.kind,
        "operation_id": request.operation_id,
        "cutover_request_id": request.cutover_request_id.hex() if request.cutover_request_id is not None else None,
        "p0_accepted_implementation_sha256": request.p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": request.f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": request.f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": request.f0_deployment_install_receipt_sha256,
    }


def build_host_store_official_legacy_admission_request_v1() -> HostStoreConnectionAdmissionRequestV1:
    """构造普通入口的固定请求和自排除哈希。

    Returns:
        完全确定的普通连接请求。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionRequestV1(
        kind=HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY, operation_id=None, cutover_request_id=None,
        p0_accepted_implementation_sha256=None, f0_core_accepted_implementation_sha256=None,
        f0_deployment_accepted_implementation_sha256=None, f0_deployment_install_receipt_sha256=None,
        canonical_request_sha256="14b6e7640ae175dbfca470c650f5defa49828cbfe747745c75153a14288541a8",
    )


HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1 = build_host_store_official_legacy_admission_request_v1()


def build_host_store_trusted_internal_admission_request_v1(
    *, cutover_request_id: bytes, p0_accepted_implementation_sha256: str, f0_core_accepted_implementation_sha256: str,
    f0_deployment_accepted_implementation_sha256: str, f0_deployment_install_receipt_sha256: str,
) -> HostStoreConnectionAdmissionRequestV1:
    """构造严格绑定部署身份的受控切换请求。

    Args:
        cutover_request_id: 固定 16 字节切换身份。
        p0_accepted_implementation_sha256: 已验收 P0 实现摘要。
        f0_core_accepted_implementation_sha256: 已验收 F0 核心摘要。
        f0_deployment_accepted_implementation_sha256: 已验收部署实现摘要。
        f0_deployment_install_receipt_sha256: 部署安装回执。

    Returns:
        确定的、带自排除哈希的受控切换请求。

    Raises:
        HostStoreConnectionAdmissionDenied: 身份不符合固定矩阵。
    """
    if type(cutover_request_id) is not bytes or len(cutover_request_id) != 16 or not all(map(_is_sha256, (
        p0_accepted_implementation_sha256, f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256, f0_deployment_install_receipt_sha256,
    ))):
        raise _request_error()
    body = {
        "kind": HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL,
        "operation_id": _CUTOVER_OPERATION,
        "cutover_request_id": cutover_request_id.hex(),
        "p0_accepted_implementation_sha256": p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": f0_deployment_install_receipt_sha256,
    }
    return HostStoreConnectionAdmissionRequestV1(
        kind=HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL, operation_id=_CUTOVER_OPERATION,
        cutover_request_id=cutover_request_id,
        p0_accepted_implementation_sha256=p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=f0_deployment_install_receipt_sha256,
        canonical_request_sha256=hashlib.sha256(_canonical_host_json(body)).hexdigest(),
    )


def encode_host_store_connection_admission_request_v1(request: HostStoreConnectionAdmissionRequestV1) -> bytes:
    """按请求类型核对精确字段、自排除哈希并编码。

    Args:
        request: 当前普通或受信维护请求。

    Returns:
        规范 JSON。

    Raises:
        HostStoreConnectionAdmissionDenied: 请求不满足固定字段矩阵。
    """
    if type(request) is not HostStoreConnectionAdmissionRequestV1:
        raise _request_error()
    if request.kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
        if request != HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1:
            raise _request_error()
    elif request.kind is HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL:
        if (
            request.operation_id != _CUTOVER_OPERATION
            or type(request.cutover_request_id) is not bytes
            or len(request.cutover_request_id) != 16
            or not all(map(_is_sha256, (
                request.p0_accepted_implementation_sha256, request.f0_core_accepted_implementation_sha256,
                request.f0_deployment_accepted_implementation_sha256, request.f0_deployment_install_receipt_sha256,
            )))
            or hashlib.sha256(_canonical_host_json(_request_body(request))).hexdigest() != request.canonical_request_sha256
        ):
            raise _request_error()
    else:
        raise _request_error()
    return _canonical_host_json({**_request_body(request), "canonical_request_sha256": request.canonical_request_sha256})


def decode_host_store_connection_admission_request_v1(payload: bytes) -> HostStoreConnectionAdmissionRequestV1:
    """严格解码并要求重编码后字节完全一致。

    Args:
        payload: 有界请求 JSON。

    Returns:
        已通过请求字段、哈希和规范字节校验的请求。

    Raises:
        HostStoreConnectionAdmissionDenied: 字段、类型、哈希或字节不规范。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise _request_error()
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise _request_error()
        if values["kind"] == HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
            request = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1
        else:
            request = build_host_store_trusted_internal_admission_request_v1(
                cutover_request_id=bytes.fromhex(_hex_field(values["cutover_request_id"], pattern=_HEX32)),
                p0_accepted_implementation_sha256=_hex_field(values["p0_accepted_implementation_sha256"]),
                f0_core_accepted_implementation_sha256=_hex_field(values["f0_core_accepted_implementation_sha256"]),
                f0_deployment_accepted_implementation_sha256=_hex_field(values["f0_deployment_accepted_implementation_sha256"]),
                f0_deployment_install_receipt_sha256=_hex_field(values["f0_deployment_install_receipt_sha256"]),
            )
    except (ValueError, KeyError, RecursionError):
        raise _request_error() from None
    if encode_host_store_connection_admission_request_v1(request) != payload:
        raise _request_error()
    return request


def encode_host_store_connection_admission_readback_v1(readback: HostStoreConnectionAdmissionReadbackV1) -> bytes:
    """验证准入回执交叉字段后编码。

    Args:
        readback: 普通或受控连接的准入回执。

    Returns:
        无尾部换行的规范 JSON。

    Raises:
        HostStoreConnectionAdmissionDenied: 回执的绑定字段不合法。
    """
    if type(readback) is not HostStoreConnectionAdmissionReadbackV1:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    kind = readback.request_kind
    legacy = kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY
    trusted = kind is HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL
    if not ((legacy and readback.decision == "LEGACY_ALLOWED")
            or (trusted and readback.decision == "TRUSTED_INTERNAL_ALLOWED")):
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    legacy_hash = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1.canonical_request_sha256
    if not _is_sha256(readback.canonical_request_sha256) or (legacy != (readback.canonical_request_sha256 == legacy_hash)):
        raise _readback_error("READBACK_REQUEST_HASH_MISMATCH")
    if not _is_sha256(readback.scope_sha256):
        raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH")
    if not (
        (legacy and readback.marker_state is None and readback.marker_sha256 is None)
        or (trusted and readback.marker_state is HostStoreMaintenanceStateV1.ACTIVE and _is_sha256(readback.marker_sha256))
    ):
        raise _readback_error("READBACK_MARKER_PAIR_INVALID", readback.scope_sha256)
    return _canonical_host_json({
        "request_kind": kind, "canonical_request_sha256": readback.canonical_request_sha256,
        "scope_sha256": readback.scope_sha256, "marker_state": readback.marker_state,
        "marker_sha256": readback.marker_sha256, "decision": readback.decision,
    })


def decode_host_store_connection_admission_readback_v1(payload: bytes) -> HostStoreConnectionAdmissionReadbackV1:
    """解码回执并调用同一编码校验器核对规范字节。

    Args:
        payload: 有界准入回执 JSON。

    Returns:
        精确匹配回执字段矩阵的 DTO。

    Raises:
        HostStoreConnectionAdmissionDenied: 回执字段、类型或规范字节失败。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict) or set(values) != {
            field.name for field in fields(HostStoreConnectionAdmissionReadbackV1)
        }:
            raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
        kind = HostStoreConnectionAdmissionKindV1(values["request_kind"])
    except (ValueError, RecursionError):
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH") from None
    marker_state = values["marker_state"]
    # 未知状态交给同一矩阵拒绝，保留请求哈希与范围的错误顺序。
    state = None if marker_state is None else (
        HostStoreMaintenanceStateV1.ACTIVE if marker_state == "ACTIVE" else HostStoreMaintenanceStateV1.INACTIVE
    )
    decoded = HostStoreConnectionAdmissionReadbackV1(
        request_kind=kind, canonical_request_sha256=values["canonical_request_sha256"],
        scope_sha256=values["scope_sha256"], marker_state=state, marker_sha256=values["marker_sha256"],
        decision=values["decision"],
    )
    if encode_host_store_connection_admission_readback_v1(decoded) != payload:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH", decoded.scope_sha256)
    return decoded


def _admission_error(
    scope: HostStoreMaintenanceScopeV1, detail: str, *, code: str = _TRUSTED_ADMISSION_INVALID
) -> HostStoreConnectionAdmissionDenied:
    """返回绑定已观察槽位的准入拒绝。

    Args:
        scope: 已观察的范围。
        detail: 固定拒绝原因。
        code: 对应阶段的稳定错误码。

    Returns:
        含范围的准入错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(code, detail_code=detail, scope_sha256=scope.scope_sha256)


def _validate_trusted_time(
    scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1,
    clock: HostStoreTrustedAdmissionUtcClockV1 | None,
) -> None:
    """在标记身份完整后只读取一次可信 UTC。

    Args:
        scope: 已观察槽位。
        marker: 已复核标记。
        clock: 仅受信入口需要的 UTC 时钟。

    Returns:
        无。

    Raises:
        HostStoreConnectionAdmissionDenied: 时钟不可用或超出标记时间窗口。
    """
    if clock is None:
        raise _admission_error(scope, "TRUSTED_CLOCK_REQUIRED", code=_TRUSTED_CLOCK_INVALID)
    try:
        current = clock.now_utc_us()
    except Exception:
        raise _admission_error(scope, "TRUSTED_CLOCK_EXCEPTION", code=_TRUSTED_CLOCK_INVALID) from None
    if type(current) is not int:
        raise _admission_error(scope, "TRUSTED_CLOCK_NON_INTEGER", code=_TRUSTED_CLOCK_INVALID)
    if current < 0:
        raise _admission_error(scope, "TRUSTED_CLOCK_NEGATIVE", code=_TRUSTED_CLOCK_INVALID)
    if current > _INT64_MAX:
        raise _admission_error(scope, "TRUSTED_CLOCK_OUT_OF_RANGE", code=_TRUSTED_CLOCK_INVALID)
    if current < marker.created_at_utc_us:
        raise _admission_error(scope, "TRUSTED_MARKER_NOT_YET_VALID", code=_MARKER_TEMPORAL_INVALID)
    if current >= marker.expires_at_utc_us:
        raise _admission_error(scope, "TRUSTED_MARKER_EXPIRED", code=_MARKER_TEMPORAL_INVALID)


def _validate_trusted_verifier(
    request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
    marker: HostStoreMaintenanceMarkerV1, verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> None:
    """校验外部受信回执明确绑定同一请求、槽位和标记。

    Args:
        request: 已核对的受控切换请求。
        scope: 已观察槽位。
        marker: 处于有效窗口的标记。
        verifier: 与切换操作匹配的受信外部核验器。

    Returns:
        无。

    Raises:
        HostStoreConnectionAdmissionDenied: 外部核验失败或返回不匹配的凭据。
    """
    if verifier is None:
        raise _admission_error(scope, "TRUSTED_VERIFIER_REQUIRED")
    try:
        answer = verifier.verify(request=request, scope=scope, marker=marker)
    except Exception:
        raise _admission_error(scope, "TRUSTED_VERIFIER_EXCEPTION") from None
    if (type(answer) is not HostStoreTrustedInternalAdmissionReadbackV1
            or answer.request_kind is not HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL):
        raise _admission_error(scope, "TRUSTED_VERIFIER_KIND_MISMATCH")
    if answer.canonical_request_sha256 != request.canonical_request_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH")
    if answer.scope_sha256 != scope.scope_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_SCOPE_MISMATCH")
    if answer.marker_sha256 != marker.marker_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_MARKER_HASH_MISMATCH")
    if answer.decision != "TRUSTED_INTERNAL_ACCEPTED" or not _is_sha256(answer.verifier_build_sha256):
        raise _admission_error(scope, "TRUSTED_VERIFIER_DECISION_MISMATCH")


def decide_host_store_connection_admission(
    *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
    marker: HostStoreMaintenanceMarkerV1 | None,
    trusted_admission_clock: HostStoreTrustedAdmissionUtcClockV1 | None,
    trusted_internal_verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> HostStoreConnectionAdmissionReadbackV1:
    """依次校验当前范围、维护标记、可信时间和回执。

    Args:
        request: 被签入连接上下文的规范请求。
        scope: 已从系统路径观察的范围。
        marker: 现时维护标记。
        trusted_admission_clock: 受信分支的明确时钟注入。
        trusted_internal_verifier: 受信分支的外部核验器。

    Returns:
        已绑定的准入许可。

    Raises:
        HostStoreConnectionAdmissionDenied: 请求或任一阶段的证据失败。
    """
    if type(scope) is not HostStoreMaintenanceScopeV1 or not _is_sha256(scope.scope_sha256):
        raise HostStoreConnectionAdmissionDenied(_SCOPE_INVALID, detail_code="SCOPE_INVALID", scope_sha256=None)
    try:
        encode_host_store_connection_admission_request_v1(request)
    except HostStoreConnectionAdmissionDenied:
        raise _request_error(scope.scope_sha256) from None
    if request.kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
        if marker is not None:
            raise _admission_error(scope, "LEGACY_MARKER_PRESENT", code=_CONNECTION_DENIED)
        if trusted_internal_verifier is not None:
            raise _admission_error(scope, "LEGACY_VERIFIER_MUST_BE_NULL", code=_READBACK_INVALID)
        return HostStoreConnectionAdmissionReadbackV1(
            request_kind=request.kind, canonical_request_sha256=request.canonical_request_sha256,
            scope_sha256=scope.scope_sha256, marker_state=None, marker_sha256=None, decision="LEGACY_ALLOWED",
        )
    if marker is None:
        raise _admission_error(scope, "TRUSTED_MARKER_REQUIRED")
    if type(marker) is not HostStoreMaintenanceMarkerV1 or marker.state != "ACTIVE":
        raise _admission_error(scope, "TRUSTED_MARKER_NOT_ACTIVE")
    if marker.scope_sha256 != scope.scope_sha256:
        raise _admission_error(scope, "TRUSTED_MARKER_SCOPE_MISMATCH")
    if marker.cutover_execution_id != request.cutover_request_id:
        raise _admission_error(scope, "TRUSTED_MARKER_CUTOVER_MISMATCH")
    if (
        marker.p0_accepted_implementation_sha256 != request.p0_accepted_implementation_sha256
        or marker.f0_core_accepted_implementation_sha256 != request.f0_core_accepted_implementation_sha256
        or marker.f0_deployment_accepted_implementation_sha256 != request.f0_deployment_accepted_implementation_sha256
        or marker.f0_deployment_install_receipt_sha256 != request.f0_deployment_install_receipt_sha256
    ):
        raise _admission_error(scope, "TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH")
    try:
        encode_host_store_maintenance_marker_v1(marker)
    except ValueError:
        raise _admission_error(scope, "TRUSTED_MARKER_HASH_MISMATCH") from None
    _validate_trusted_time(scope, marker, trusted_admission_clock)
    _validate_trusted_verifier(request, scope, marker, trusted_internal_verifier)
    return HostStoreConnectionAdmissionReadbackV1(
        request_kind=request.kind, canonical_request_sha256=request.canonical_request_sha256,
        scope_sha256=scope.scope_sha256, marker_state=HostStoreMaintenanceStateV1.ACTIVE,
        marker_sha256=marker.marker_sha256, decision="TRUSTED_INTERNAL_ALLOWED",
    )


def read_host_store_maintenance_marker(scope: HostStoreMaintenanceScopeV1) -> HostStoreMaintenanceMarkerV1 | None:
    """重新绑定同一物理槽位，在持有目录 FD 时读取标记。

    Args:
        scope: 先前解析的范围。

    Returns:
        同槽位的持久标记，缺席返回 None。

    Raises:
        HostStoreMaintenancePersistenceError: 槽位或数据库观察身份已漂移。
    """
    if type(scope) is not HostStoreMaintenanceScopeV1 or not isinstance(scope.canonical_db_path, Path):
        raise _scope_error("PATH_TYPE_INVALID")
    observed, marker = _resolve_scope_and_marker(
        os.fspath(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
    )
    if observed != scope:
        detail = "PARENT_IDENTITY_DRIFT" if observed.scope_sha256 != scope.scope_sha256 else "LEAF_IDENTITY_DRIFT"
        raise _scope_error(detail)
    return marker


def require_host_store_connection_admission(
    *, scope: HostStoreMaintenanceScopeV1, request: HostStoreConnectionAdmissionRequestV1,
    trusted_admission_clock: HostStoreTrustedAdmissionUtcClockV1 | None,
    trusted_internal_verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> HostStoreConnectionAdmissionReadbackV1:
    """读取当前实物，完成准入并核对将交给 SQLite 的上下文。

    Args:
        scope: 已解析范围。
        request: 当前官方或受信请求。
        trusted_admission_clock: 受信入口时钟，普通入口不读取。
        trusted_internal_verifier: 受信入口的证据验证器。

    Returns:
        可交给连接所有者的许可。

    Raises:
        HostStoreConnectionAdmissionDenied: 当前范围、请求、标记或回执不匹配。
    """
    try:
        marker = read_host_store_maintenance_marker(scope)
    except HostStoreMaintenancePersistenceError:
        raise HostStoreConnectionAdmissionDenied(_SCOPE_INVALID, detail_code="SCOPE_INVALID", scope_sha256=None) from None
    readback = decide_host_store_connection_admission(
        request=request, scope=scope, marker=marker, trusted_admission_clock=trusted_admission_clock,
        trusted_internal_verifier=trusted_internal_verifier,
    )
    encode_host_store_connection_admission_readback_v1(readback)
    if readback.canonical_request_sha256 != request.canonical_request_sha256:
        raise _readback_error("READBACK_REQUEST_HASH_MISMATCH", scope.scope_sha256)
    if (
        readback.scope_sha256 != scope.scope_sha256
        or readback.marker_sha256 != (None if marker is None else marker.marker_sha256)
    ):
        raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256)
    if marker is not None:
        # 可信回调返回后，路径和标记必须仍属于同一次授权。
        try:
            latest = read_host_store_maintenance_marker(scope)
        except HostStoreMaintenancePersistenceError:
            raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256) from None
        if latest != marker:
            raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256)
    return readback
