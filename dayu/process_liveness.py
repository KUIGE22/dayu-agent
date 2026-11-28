"""跨平台进程判活与进程身份采集辅助。

`os.kill(pid, 0)` 仅在 POSIX 上是一个「发送 0 号信号」的存在性探测；
在 Windows 上 CPython 将 signal=0 路由到 `TerminateProcess`，无法用于判活，
对不存在的 PID 也不会稳定抛出 `ProcessLookupError`，可能阻塞或误判。

本模块提供两类稳定入口：

判活：
    - `is_pid_alive(pid)`：仅基于 PID 的存活判定，保持向后语义。

进程身份（OwnerIdentity，#106）：
    - `OwnerIdentity`：`pid + process_start_time + boot_id` 三元组。
    - `current_owner_identity()`：采集当前进程的完整身份。
    - `is_owner_identity_alive(identity)`：完整身份等值 + PID 判活；
      任一字段为 NULL 时退化为其余非 NULL 字段比对，最差等价于 `is_pid_alive`。

所有平台细节（私有 `_get_*` helper）一律封装在本模块内部，**禁止上层模块**
（`run_registry` / `concurrency` / `host` / 其它）直接 import 私有 helper，
统一通过上述四个公开入口与 `OwnerIdentity` 数据类进行交互。

F0 P2 另提供闭集 manager 只读 probe：显式账户、同代期限及取消，
只清理本次创建的工具子进程组，不用于业务 PID 判活或严格进程清单。
"""

from __future__ import annotations

import os
import ctypes
import errno
import hashlib
import math
import re
import selectors
import select
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata

if os.name == "posix":
    import pwd
from _thread import LockType
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache, partial
from struct import Struct
from pathlib import Path
from typing import Literal, NoReturn, Self, SupportsIndex, TypeAlias, Protocol, TypeVar, get_args
from uuid import UUID

from dayu.contracts.agent_canonical_json import CanonicalInteger, CanonicalRecord, encode_canonical_json
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, HostStoreQuiescenceMonotonicClockV1,
    OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
)

# Windows Win32 API 常量
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_ERROR_INVALID_PARAMETER = 87


def _is_pid_alive_posix(pid: int) -> bool:
    """POSIX 平台下基于 `os.kill(pid, 0)` 的存在性探测。

    Args:
        pid: 目标进程 ID。

    Returns:
        `True` 表示进程存活；`False` 表示进程已退出。

    Raises:
        OSError: 底层非预期错误原样抛出。
    """

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 进程存在但无权限发信号。
        return True
    return True


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _is_pid_alive_windows(pid: int) -> bool:
        """Windows 平台下基于 Win32 `OpenProcess` + `GetExitCodeProcess` 的存活判定。

        Args:
            pid: 目标进程 ID。

        Returns:
            `True` 表示进程仍在运行；`False` 表示 PID 不存在或进程已退出。

        Raises:
            OSError: 底层 Win32 调用发生非预期错误时抛出。
        """

        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            last_error = ctypes.get_last_error()
            if last_error == _ERROR_INVALID_PARAMETER:
                # 对应不存在或已回收的 PID。
                return False
            if last_error == _ERROR_ACCESS_DENIED:
                # 进程存在但当前令牌无权限查询。
                return True
            raise OSError(last_error, f"OpenProcess 失败：winerror={last_error}")
        try:
            exit_code = wintypes.DWORD()
            if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                last_error = ctypes.get_last_error()
                raise OSError(last_error, f"GetExitCodeProcess 失败：winerror={last_error}")
            return exit_code.value == _STILL_ACTIVE
        finally:
            _kernel32.CloseHandle(handle)


def is_pid_alive(pid: int) -> bool:
    """跨平台判断指定 PID 对应的进程是否存活。

    Args:
        pid: 目标进程 ID。

    Returns:
        `True` 表示进程仍在运行；`False` 表示进程已退出或 PID 不存在。

    Raises:
        OSError: 底层系统调用发生非预期错误时抛出。
    """

    if sys.platform == "win32":
        return _is_pid_alive_windows(pid)
    return _is_pid_alive_posix(pid)


# ---------------------------------------------------------------------------
# OwnerIdentity（#106）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OwnerIdentity:
    """进程身份三元组，用于跨进程持久化记录的 owner 等值匹配。

    Attributes:
        pid: 操作系统进程 ID。
        process_start_time: 进程创建时间（epoch 秒）；若采集失败为 `None`。
        boot_id: 系统 boot 标识（Linux 取 `/proc/sys/kernel/random/boot_id`；
            macOS / Windows 取 `psutil.boot_time()` 序列化字符串）；若采集失败为 `None`。
    """

    pid: int
    process_start_time: float | None
    boot_id: str | None

    def matches(self, other: "OwnerIdentity") -> bool:
        """判断两个 ``OwnerIdentity`` 是否指向同一个 owner。

        判定规则（与 :func:`is_owner_identity_alive` 共用退化策略）：
          * PID 必须严格相等；不等直接返回 ``False``。
          * ``process_start_time`` / ``boot_id`` 若双方均非 ``None`` 则参与
            等值校验；任一方为 ``None`` 时视为「未采集到」，不参与比对，
            自动退化为剩余非 NULL 字段比对，最差等价于仅 PID 比对。

        ``process_start_time`` 用 ``!=`` 直接比较 ``float`` 是安全的：
        SQLite ``REAL`` 类型是 IEEE 754 binary64，与 Python ``float``
        位等价，写入再读出 round-trip 不引入精度漂移；``psutil``
        在同一平台同一 PID 下也保证读到同一个 ``create_time()`` 值。

        Args:
            other: 待比对的另一个 owner 身份。

        Returns:
            ``True`` 表示两者指向同一个 owner；``False`` 表示明确不匹配。
        """

        if self.pid != other.pid:
            return False
        if (
            self.process_start_time is not None
            and other.process_start_time is not None
            and self.process_start_time != other.process_start_time
        ):
            return False
        if (
            self.boot_id is not None
            and other.boot_id is not None
            and self.boot_id != other.boot_id
        ):
            return False
        return True


def _get_process_start_time(pid: int) -> float | None:
    """跨平台采集指定 PID 的进程创建时间（epoch 秒）。

    使用 `psutil.Process(pid).create_time()`，封装所有平台差异。
    任意 `psutil` 异常或解析错误一律返回 `None`，由上层等值校验自动退化。

    Args:
        pid: 目标进程 ID。

    Returns:
        进程创建时间（epoch 秒）；采集失败返回 `None`。
    """

    try:
        import psutil

        return float(psutil.Process(pid).create_time())
    except Exception:  # pragma: no cover - 平台兜底，psutil 可能抛多种异常
        return None


def _get_boot_id_linux() -> str | None:
    """Linux 平台读 `/proc/sys/kernel/random/boot_id`。

    Returns:
        boot_id 字符串；读取失败返回 `None`。
    """

    try:
        with open("/proc/sys/kernel/random/boot_id", "r", encoding="ascii") as fp:
            value = fp.read().strip()
        return value or None
    except OSError:
        return None


def _get_boot_id_via_boot_time() -> str | None:
    """macOS / Windows 平台基于 `psutil.boot_time()` 推导 boot 标识。

    boot_time 返回系统启动时间（epoch 秒），将其序列化为字符串作为 boot_id。
    精度为秒级；进程创建必然晚于 boot，且重启会改变 boot_time，足以区分重启窗口。

    Returns:
        boot 时间序列化字符串；采集失败返回 `None`。
    """

    try:
        import psutil

        return f"{psutil.boot_time():.0f}"
    except Exception:  # pragma: no cover - 平台兜底
        return None


def _get_current_boot_id() -> str | None:
    """按平台分派，采集当前系统的 boot 标识。

    Returns:
        boot_id 字符串；采集失败返回 `None`。
    """

    if sys.platform.startswith("linux"):
        return _get_boot_id_linux()
    return _get_boot_id_via_boot_time()


def current_owner_identity() -> OwnerIdentity:
    """采集当前进程的 `OwnerIdentity`。

    任一平台采集失败的字段以 `None` 返回；不会抛错向上层污染。

    Returns:
        当前进程身份。
    """

    pid = os.getpid()
    return OwnerIdentity(
        pid=pid,
        process_start_time=_get_process_start_time(pid),
        boot_id=_get_current_boot_id(),
    )


def is_owner_identity_alive(identity: OwnerIdentity) -> bool:
    """判断给定 `OwnerIdentity` 对应的 owner 进程是否仍是「同一个」活进程。

    判定规则：
      1. PID 必须仍然活着（`is_pid_alive`）；否则直接 `False`。
      2. 重新采集当前 PID 的身份，与给定 identity 调用 :meth:`OwnerIdentity.matches`
         做按字段等值；任一字段为 `None`（无论是给定值还是当前采集值）则该字段
         不参与比对，最差等价于仅 PID 判活。

    Args:
        identity: 持久化记录里保存的 owner 身份。

    Returns:
        `True` 表示该 identity 仍指向同一个活进程；`False` 表示进程已退出
        或 PID 已被复用为其它进程。
    """

    if not is_pid_alive(identity.pid):
        return False

    current_at_pid = OwnerIdentity(
        pid=identity.pid,
        process_start_time=_get_process_start_time(identity.pid),
        boot_id=_get_current_boot_id(),
    )
    return identity.matches(current_at_pid)


__all__ = [
    "OwnerIdentity",
    "current_owner_identity",
    "is_owner_identity_alive",
    "is_pid_alive",
]

# F0 P2：只拥有本次创建的只读观察命令，绝不观察/发信号给业务进程。
ManagerProbeOperationV1: TypeAlias = Literal[
    "MAC_GUI_PRINT",
    "MAC_GUI_DISABLED",
    "MAC_SERVICE_PRINT",
    "LINUX_MANAGER_ENV",
    "LINUX_UNIT_PATHS",
    "LINUX_UNIT_FILES",
    "LINUX_LOADED_UNITS",
    "LINUX_SERVICE_SHOW",
]
_ProbeDetailV1: TypeAlias = Literal[
    "INPUT_INVALID",
    "ACCOUNT_MISMATCH",
    "TOOL_INVALID",
    "TOOL_DRIFT",
    "CANCELLED",
    "CONTROL_FAILED",
    "CLOCK_INVALID",
    "CLOCK_EPOCH_DRIFT",
    "DEADLINE_EXCEEDED",
    "SPAWN_FAILED",
    "OUTPUT_LIMIT",
    "OUTPUT_ENCODING_INVALID",
    "PROCESS_EXIT_UNKNOWN",
    "GROUP_NOT_EMPTY",
    "FD_CLOSE_FAILED",
]
_PROBE_DETAILS: tuple[_ProbeDetailV1, ...] = (
    "INPUT_INVALID",
    "ACCOUNT_MISMATCH",
    "TOOL_INVALID",
    "TOOL_DRIFT",
    "CANCELLED",
    "CONTROL_FAILED",
    "CLOCK_INVALID",
    "CLOCK_EPOCH_DRIFT",
    "DEADLINE_EXCEEDED",
    "SPAWN_FAILED",
    "OUTPUT_LIMIT",
    "OUTPUT_ENCODING_INVALID",
    "PROCESS_EXIT_UNKNOWN",
    "GROUP_NOT_EMPTY",
    "FD_CLOSE_FAILED",
)
_PROBE_OPERATIONS: tuple[ManagerProbeOperationV1, ...] = (
    "MAC_GUI_PRINT",
    "MAC_GUI_DISABLED",
    "MAC_SERVICE_PRINT",
    "LINUX_MANAGER_ENV",
    "LINUX_UNIT_PATHS",
    "LINUX_UNIT_FILES",
    "LINUX_LOADED_UNITS",
    "LINUX_SERVICE_SHOW",
)
_PROBE_ROOT_ENV = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS", "SYSTEMD_UNIT_PATH")
_PROBE_INT_MAX = (1 << 63) - 1
_PROBE_ID_MAX = (1 << 31) - 1
_PROBE_NS = 1_000_000_000
_PROBE_LIMIT = 1 << 20
_PROBE_CHUNK = 65536
_PROBE_TIMEOUT_NS = 5 * _PROBE_NS
_PROBE_CLEANUP_SECONDS = 2.0
_PROBE_SELECT_SECONDS = 0.05


def _probe_integer(value: int, maximum: int = _PROBE_INT_MAX) -> None:
    """核验非bool整数。参数为值/上界；返回无；异常ValueError表示非法。"""
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("INPUT_INVALID")


def _probe_hash(value: str) -> None:
    """核验SHA字串。参数为摘要；返回无；异常ValueError表示非法。"""
    if type(value) is not str or re.fullmatch("[0-9a-f]{64}", value) is None:
        raise ValueError("INPUT_INVALID")


def _probe_path_text(text: str) -> None:
    """参数为未归一化路径文本；纯校验无返回；非法词法抛ValueError。"""
    if type(text) is not str or not text.startswith("/") or text == "/" or "\\" in text:
        raise ValueError("INPUT_INVALID")
    if text != unicodedata.normalize("NFC", text) or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("INPUT_INVALID")
    if any(part in ("", ".", "..") for part in text[1:].split("/")):
        raise ValueError("INPUT_INVALID")
    text.encode("utf-8", errors="strict")


def _probe_path(value: Path) -> None:
    """核验绝对词法路径。参数为路径；返回无；异常ValueError表示非法。"""
    if not isinstance(value, Path):
        raise ValueError("INPUT_INVALID")
    _probe_path_text(str(value))


class OfficialLauncherManagerProbeErrorV1(RuntimeError):
    """固定码观察失败，不把工具/环境的原始文本带进异常。"""

    __slots__ = ("_detail_code",)

    def __init__(self, *, detail_code: _ProbeDetailV1) -> None:
        """参数为闭集码；返回异常实例；异常ValueError表示非法码。"""
        if detail_code not in _PROBE_DETAILS:
            raise ValueError("INPUT_INVALID")
        self._detail_code: _ProbeDetailV1 = detail_code
        super().__init__(detail_code)

    @property
    def detail_code(self) -> _ProbeDetailV1:
        """无参数；返回只读固定码；不抛异常。"""
        return self._detail_code


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherProbeFileIdentityV1:
    """受持有FD核验的普通文件身份，不宣称atomic exec。"""

    path: Path
    st_dev: int
    st_ino: int
    uid: int
    gid: int
    mode: int
    nlink: int
    size: int
    mtime_ns: int
    ctime_ns: int
    file_sha256: str

    def __post_init__(self) -> None:
        """无参数；纯校验所有字段；非法值抛ValueError。"""
        _probe_path(self.path)
        for value in (self.st_dev, self.st_ino, self.nlink, self.size, self.mtime_ns, self.ctime_ns):
            _probe_integer(value)
        _probe_integer(self.uid, _PROBE_ID_MAX)
        _probe_integer(self.gid, _PROBE_ID_MAX)
        _probe_integer(self.mode, 0o7777)
        _probe_hash(self.file_sha256)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerProbeRequestV1:
    """固定operation及账户/环境绑定；没有任意argv。"""

    operation: ManagerProbeOperationV1
    expected_uid: int
    expected_gid: int
    account_home: Path
    unit_name: str | None
    root_environment: tuple[tuple[str, str], ...]
    expected_monotonic_epoch_identity_sha256: str

    def __post_init__(self) -> None:
        """无参数；纯校验闭集输入；非法值抛ValueError。"""
        if self.operation not in _PROBE_OPERATIONS:
            raise ValueError("INPUT_INVALID")
        _probe_integer(self.expected_uid, _PROBE_ID_MAX)
        _probe_integer(self.expected_gid, _PROBE_ID_MAX)
        _probe_path(self.account_home)
        _probe_hash(self.expected_monotonic_epoch_identity_sha256)
        per_unit = self.operation in ("MAC_SERVICE_PRINT", "LINUX_SERVICE_SHOW")
        pattern = r"[A-Za-z0-9_.:@-]+\.service" if self.operation == "LINUX_SERVICE_SHOW" else r"[A-Za-z0-9_.:-]+"
        if per_unit:
            if (
                type(self.unit_name) is not str
                or (self.unit_name.startswith("-") or self.unit_name in (".", ".."))
                or re.fullmatch(pattern, self.unit_name) is None
            ):
                raise ValueError("INPUT_INVALID")
            if self.operation == "LINUX_SERVICE_SHOW" and self.unit_name.count(".service") != 1:
                raise ValueError("INPUT_INVALID")
        elif self.unit_name is not None:
            raise ValueError("INPUT_INVALID")
        if type(self.root_environment) is not tuple or (self.root_environment and self.operation != "LINUX_UNIT_PATHS"):
            raise ValueError("INPUT_INVALID")
        names: list[str] = []
        for pair in self.root_environment:
            if type(pair) is not tuple or len(pair) != 2:
                raise ValueError("INPUT_INVALID")
            name, value = pair
            if name not in _PROBE_ROOT_ENV or type(value) is not str or not value:
                raise ValueError("INPUT_INVALID")
            parts = value.split(":")
            if name == "SYSTEMD_UNIT_PATH" and parts[-1] == "":
                parts.pop()
            if name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME") and len(parts) != 1:
                raise ValueError("INPUT_INVALID")
            for part in parts:
                _probe_path_text(part)
            names.append(name)
        if names != sorted(set(names)):
            raise ValueError("INPUT_INVALID")


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerProbeOutputV1:
    """仅在同进程解析的有界输出；repr不泄漏原环境内容。"""

    operation: ManagerProbeOperationV1
    executable: OfficialLauncherProbeFileIdentityV1
    argv: tuple[str, ...]
    returncode: int
    stdout: bytes = field(repr=False)
    stderr: bytes = field(repr=False)
    stdout_sha256: str
    stderr_sha256: str
    owned_process_group_empty: Literal[True]

    def __post_init__(self) -> None:
        """无参数；校验输出及hash/资源终态；非法值抛ValueError。"""
        if self.operation not in _PROBE_OPERATIONS or not isinstance(
            self.executable, OfficialLauncherProbeFileIdentityV1
        ):
            raise ValueError("INPUT_INVALID")
        if type(self.argv) is not tuple or not self.argv or any(type(s) is not str for s in self.argv):
            raise ValueError("INPUT_INVALID")
        if type(self.returncode) is not int or not -_PROBE_ID_MAX <= self.returncode <= _PROBE_ID_MAX:
            raise ValueError("INPUT_INVALID")
        for data, digest in ((self.stdout, self.stdout_sha256), (self.stderr, self.stderr_sha256)):
            if type(data) is not bytes or len(data) > _PROBE_LIMIT or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("INPUT_INVALID")
        if self.argv[0] != str(self.executable.path):
            raise ValueError("INPUT_INVALID")
        if self.owned_process_group_empty is not True:
            raise ValueError("INPUT_INVALID")


def _probe_checkpoint(
    *,
    deadline: int,
    epoch: str,
    clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> int:
    """按取消/代/时间/期限顺序检查；返回当前ns；失败抛固定probe异常。"""
    try:
        cancellation.raise_if_cancelled()
    except OfficialLauncherEvidenceError as exc:
        detail: _ProbeDetailV1 = (
            "CANCELLED" if exc.code == OfficialLauncherEvidenceErrorCodeV1.CANCELLED else "CONTROL_FAILED"
        )
        raise OfficialLauncherManagerProbeErrorV1(detail_code=detail) from None
    except Exception:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="CONTROL_FAILED") from None
    try:
        actual_epoch = clock.monotonic_epoch_identity_sha256()
        _probe_hash(actual_epoch)
        if actual_epoch != epoch:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="CLOCK_EPOCH_DRIFT")
        now = clock.now_monotonic_ns()
        _probe_integer(now)
    except OfficialLauncherManagerProbeErrorV1:
        raise
    except Exception:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="CLOCK_INVALID") from None
    if now >= deadline:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="DEADLINE_EXCEEDED")
    return now


def _probe_command(request: OfficialLauncherManagerProbeRequestV1) -> tuple[tuple[str, ...], dict[str, str]]:
    """参数为闭集请求；返回固定argv/env；非法平台或账户抛固定异常。"""
    mac = request.operation.startswith("MAC_")
    if (mac and sys.platform != "darwin") or (not mac and not sys.platform.startswith("linux")):
        raise OfficialLauncherManagerProbeErrorV1(detail_code="INPUT_INVALID")
    if request.expected_uid != os.getuid() or request.expected_gid != os.getgid():
        raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
    env = {"HOME": str(request.account_home), "LANG": "C", "LC_ALL": "C", "PATH": ""}
    domain = f"gui/{request.expected_uid}"
    if mac:
        argv = (
            "/bin/launchctl",
            "print-disabled" if request.operation == "MAC_GUI_DISABLED" else "print",
            domain if request.operation != "MAC_SERVICE_PRINT" else f"{domain}/{request.unit_name}",
        )
    else:
        env.update(
            DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{request.expected_uid}/bus",
            XDG_RUNTIME_DIR=f"/run/user/{request.expected_uid}",
        )
        prefix = ("/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password")
        if request.operation == "LINUX_UNIT_PATHS":
            env.update(request.root_environment)
            argv = ("/usr/bin/systemd-analyze", "--user", "unit-paths")
        elif request.operation == "LINUX_MANAGER_ENV":
            argv = (*prefix, "show-environment")
        elif request.operation == "LINUX_UNIT_FILES":
            argv = (*prefix, "list-unit-files", "--all", "--type=service", "--no-legend", "--plain")
        elif request.operation == "LINUX_LOADED_UNITS":
            argv = (*prefix, "list-units", "--all", "--type=service", "--no-legend", "--plain")
        else:
            properties = (
                "Id",
                "Names",
                "LoadState",
                "ActiveState",
                "SubState",
                "MainPID",
                "FragmentPath",
                "DropInPaths",
                "UnitFileState",
                "ExecStart",
            )
            assert request.unit_name is not None
            argv = (*prefix, "show", request.unit_name, *(f"--property={p}" for p in properties))
    return argv, dict(sorted(env.items()))


def _probe_account_home(
    request: OfficialLauncherManagerProbeRequestV1,
    *,
    deadline: int,
    clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> tuple[int, ...]:
    """参数为账户和同代预算；核passwd/held home链；返回身份，未知/控制失败抛固定码。"""
    held: list[int] = []
    links: list[tuple[int, str, int, os.stat_result]] = []
    try:
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        password = pwd.getpwuid(request.expected_uid)
        _probe_path_text(password.pw_dir)
        if (password.pw_uid, password.pw_gid, password.pw_dir) != (
            request.expected_uid,
            request.expected_gid,
            str(request.account_home),
        ):
            raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        current = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        held.append(current)
        for name in request.account_home.parts[1:]:
            _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            before = os.stat(name, dir_fd=current, follow_symlinks=False)
            if not stat.S_ISDIR(before.st_mode) or before.st_uid not in (0, request.expected_uid):
                raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
            if before.st_mode & 0o022 and not (before.st_uid == 0 and before.st_mode & stat.S_ISVTX):
                raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=current)
            held.append(child)
            if _probe_stat_key(before) != _probe_stat_key(os.fstat(child)):
                raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
            links.append((current, name, child, before))
            current = child
            _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
        home = os.fstat(current)
        if (home.st_uid, home.st_gid) != (request.expected_uid, request.expected_gid) or home.st_mode & 0o022:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
        for parent, name, child, before in links:
            _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            if (
                _probe_stat_key(os.fstat(child))[:5] != _probe_stat_key(before)[:5]
                or _probe_stat_key(os.stat(name, dir_fd=parent, follow_symlinks=False))[:5]
                != _probe_stat_key(before)[:5]
            ):
                raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
        return _probe_stat_key(home)
    except OfficialLauncherManagerProbeErrorV1:
        raise
    except Exception:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH") from None
    finally:
        failed = False
        for fd in reversed(held):
            try:
                os.close(fd)
            except OSError:
                failed = True
        if failed:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="FD_CLOSE_FAILED")


def _probe_stat_key(info: os.stat_result) -> tuple[int, ...]:
    """参数为stat；返回稳定身份元组；不抛异常。"""
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_gid,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _probe_open_executable(
    path: Path,
    *,
    deadline: int,
    request: OfficialLauncherManagerProbeRequestV1,
    clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> int:
    """参数为固定工具及同代预算；held整条nofollow目录链；返回文件FD，失败全链关闭。"""
    held: list[int] = []
    result: int | None = None
    try:
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        current = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        held.append(current)
        for component in path.parts[1:-1]:
            _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            current = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=current)
            held.append(current)
            _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            info = os.fstat(current)
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_INVALID")
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        result = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=current)
        return result
    finally:
        failed = False
        for directory in reversed(held):
            try:
                os.close(directory)
            except OSError:
                failed = True
        if failed:
            if result is not None:
                try:
                    os.close(result)
                except OSError:
                    pass
            raise OfficialLauncherManagerProbeErrorV1(detail_code="FD_CLOSE_FAILED")


def _probe_executable_identity(
    fd: int,
    path: Path,
    *,
    deadline: int,
    request: OfficialLauncherManagerProbeRequestV1,
    clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> OfficialLauncherProbeFileIdentityV1:
    """参数为持有文件及控制预算；返回fullhash身份；不安全/漂移抛固定异常。"""
    _probe_checkpoint(
        deadline=deadline,
        epoch=request.expected_monotonic_epoch_identity_sha256,
        clock=clock,
        cancellation=cancellation,
    )
    before = os.fstat(fd)
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_uid != 0 or before.st_mode & 0o022:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_INVALID")
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    count = 0
    while True:
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        chunk = os.read(fd, _PROBE_CHUNK)
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=clock,
            cancellation=cancellation,
        )
        if not chunk:
            break
        count += len(chunk)
        if count > before.st_size:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_DRIFT")
        digest.update(chunk)
    if count != before.st_size or _probe_stat_key(before) != _probe_stat_key(os.fstat(fd)):
        raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_DRIFT")
    return OfficialLauncherProbeFileIdentityV1(
        path=path,
        st_dev=before.st_dev,
        st_ino=before.st_ino,
        uid=before.st_uid,
        gid=before.st_gid,
        mode=stat.S_IMODE(before.st_mode),
        nlink=before.st_nlink,
        size=before.st_size,
        mtime_ns=before.st_mtime_ns,
        ctime_ns=before.st_ctime_ns,
        file_sha256=digest.hexdigest(),
    )


def _probe_wait_owned_exit(process: subprocess.Popen[bytes], timeout: float) -> bool:
    """参数为未reap的owned leader/相对清理上限；只观察终态不wait；原生异常交owner。"""
    if sys.platform == "darwin":
        watcher = select.kqueue()
        try:
            try:
                watcher.control(
                    [
                        select.kevent(
                            process.pid,
                            filter=select.KQ_FILTER_PROC,
                            flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                            fflags=select.KQ_NOTE_EXIT,
                        )
                    ],
                    0,
                    0,
                )
            except ProcessLookupError:
                return True
            events = watcher.control(None, 1, timeout)
            return bool(events) and all(e.fflags & select.KQ_NOTE_EXIT for e in events)
        finally:
            watcher.close()
    else:
        # 固定数量的相对wait不创造第二观察时钟域，也不重置外部业务deadline。
        rounds = max(1, int(timeout / _PROBE_SELECT_SECONDS))
        for _ in range(rounds):
            if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                return True
            select.select([], [], [], timeout / rounds)
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _probe_group_empty(pid: int) -> bool:
    """参数为owned group编号；只发0信号核presence；权限/其它错误原样交owner。"""
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _probe_finish_owned(process: subprocess.Popen[bytes]) -> None:
    """参数为未reap session leader；两轮各2秒清理、wait及双次空组确认；不明终态抛固定码。"""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except OSError:
        # Darwin对只剩zombie的owned group可能EPERM；最终wait+双空组才作终态裁决。
        pass
    try:
        _probe_wait_owned_exit(process, _PROBE_CLEANUP_SECONDS)
    except Exception:
        # grace watch失败不省略强制清理；后面的KILL/wait/双确认独立决定是否已回收。
        pass
    try:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
        process.wait(timeout=_PROBE_CLEANUP_SECONDS / 2)
        # 第二轮2秒分为wait至多1秒、两次presence确认合计至多1秒。
        rounds = max(2, int((_PROBE_CLEANUP_SECONDS / 2) / _PROBE_SELECT_SECONDS))
        empty_checks = 0
        for _ in range(rounds):
            empty_checks = empty_checks + 1 if _probe_group_empty(process.pid) else 0
            if empty_checks == 2:
                return
            select.select([], [], [], (_PROBE_CLEANUP_SECONDS / 2) / rounds)
        raise OfficialLauncherManagerProbeErrorV1(detail_code="GROUP_NOT_EMPTY")
    except subprocess.TimeoutExpired:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN") from None
    except OSError:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="GROUP_NOT_EMPTY") from None


class _ProbeClosable(Protocol):
    """只描述finally需要的关闭能力，不把Darwin-only类型泄漏到跨平台签名。"""

    def close(self) -> None:
        """无参数；关闭owned资源；原生关闭错误交owner统一处理。"""
        ...


def _probe_close_capture(
    selector: selectors.BaseSelector | None, watcher: _ProbeClosable | None, process: subprocess.Popen[bytes]
) -> None:
    """参数为本次可选资源；逐一关闭全部资源；任一失败最后抛固定码。"""
    failed = False
    if selector is not None:
        try:
            selector.close()
        except Exception:
            failed = True
    if watcher is not None:
        try:
            watcher.close()
        except Exception:
            failed = True
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                failed = True
    if failed:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="FD_CLOSE_FAILED")


def _probe_capture(
    process: subprocess.Popen[bytes],
    *,
    deadline: int,
    request: OfficialLauncherManagerProbeRequestV1,
    clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> tuple[bytes, bytes, int]:
    """在postspawn外层finally下有界读取；返回双流和exit；错误亦整组清理。"""
    selector: selectors.BaseSelector | None = None
    watcher: _ProbeClosable | None = None
    exited = False
    try:
        captures = (bytearray(), bytearray())
        streams = (process.stdout, process.stderr)
        if any(stream is None for stream in streams):
            raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN")
        selector = selectors.DefaultSelector()
        if sys.platform == "darwin":
            watcher = select.kqueue()
            try:
                watcher.control(
                    [
                        select.kevent(
                            process.pid,
                            filter=select.KQ_FILTER_PROC,
                            flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                            fflags=select.KQ_NOTE_EXIT,
                        )
                    ],
                    0,
                    0,
                )
            except ProcessLookupError:
                # 尚未wait的owned PID不会复用；ESRCH表示spawn后的该child已终止。
                exited = True
        for index, stream in enumerate(streams):
            assert stream is not None
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, index)
        while selector.get_map():
            now = _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            for key, _ in selector.select(min(_PROBE_SELECT_SECONDS, (deadline - now) / _PROBE_NS)):
                index = 0 if key.data == 0 else 1
                chunk = os.read(key.fd, _PROBE_CHUNK)
                if not chunk:
                    selector.unregister(key.fileobj)
                else:
                    captures[index].extend(chunk)
                    if len(captures[index]) > _PROBE_LIMIT:
                        raise OfficialLauncherManagerProbeErrorV1(detail_code="OUTPUT_LIMIT")
                _probe_checkpoint(
                    deadline=deadline,
                    epoch=request.expected_monotonic_epoch_identity_sha256,
                    clock=clock,
                    cancellation=cancellation,
                )
        # 不reap地核终态；原生wait始终保留leader锚点给finally清理。
        while True:
            if sys.platform == "darwin":
                assert watcher is not None
                events = watcher.control(None, 1, 0)
                if exited or (events and all(e.fflags & select.KQ_NOTE_EXIT for e in events)):
                    break
                if events:
                    raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN")
            else:
                if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                    break
            now = _probe_checkpoint(
                deadline=deadline,
                epoch=request.expected_monotonic_epoch_identity_sha256,
                clock=clock,
                cancellation=cancellation,
            )
            selector.select(min(_PROBE_SELECT_SECONDS, (deadline - now) / _PROBE_NS))
        return bytes(captures[0]), bytes(captures[1]), 0
    finally:
        try:
            _probe_finish_owned(process)
        finally:
            _probe_close_capture(selector, watcher, process)


def run_official_launcher_manager_probe_v1(
    *,
    request: OfficialLauncherManagerProbeRequestV1,
    deadline_monotonic_ns: int,
    monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> OfficialLauncherManagerProbeOutputV1:
    """执行一个固定只读operation。参数为typed请求/绝对预算；返回有界终态；失败抛固定probe异常。"""
    try:
        _probe_integer(deadline_monotonic_ns)
        if not isinstance(request, OfficialLauncherManagerProbeRequestV1):
            raise ValueError("INPUT_INVALID")
    except ValueError:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="INPUT_INVALID") from None
    argv, env = _probe_command(request)
    now = _probe_checkpoint(
        deadline=deadline_monotonic_ns,
        epoch=request.expected_monotonic_epoch_identity_sha256,
        clock=monotonic_clock,
        cancellation=cancellation,
    )
    if now > _PROBE_INT_MAX - _PROBE_TIMEOUT_NS:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="CLOCK_INVALID")
    deadline = min(deadline_monotonic_ns, now + _PROBE_TIMEOUT_NS)
    home_before = _probe_account_home(request, deadline=deadline, clock=monotonic_clock, cancellation=cancellation)
    fd: int | None = None
    result: OfficialLauncherManagerProbeOutputV1 | None = None
    try:
        fd = _probe_open_executable(
            Path(argv[0]), deadline=deadline, request=request, clock=monotonic_clock, cancellation=cancellation
        )
        before = _probe_executable_identity(
            fd, Path(argv[0]), deadline=deadline, request=request, clock=monotonic_clock, cancellation=cancellation
        )
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=monotonic_clock,
            cancellation=cancellation,
        )
        try:
            process = subprocess.Popen(
                argv,
                env=env,
                cwd="/",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                close_fds=True,
                start_new_session=True,
            )
        except OSError:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="SPAWN_FAILED") from None
        try:
            stdout, stderr, _ = _probe_capture(
                process, deadline=deadline, request=request, clock=monotonic_clock, cancellation=cancellation
            )
        except OfficialLauncherManagerProbeErrorV1:
            raise
        except Exception:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN") from None
        if process.returncode is None:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN")
        after = _probe_executable_identity(
            fd, Path(argv[0]), deadline=deadline, request=request, clock=monotonic_clock, cancellation=cancellation
        )
        check_fd = _probe_open_executable(
            Path(argv[0]), deadline=deadline, request=request, clock=monotonic_clock, cancellation=cancellation
        )
        try:
            path_after = _probe_executable_identity(
                check_fd,
                Path(argv[0]),
                deadline=deadline,
                request=request,
                clock=monotonic_clock,
                cancellation=cancellation,
            )
        finally:
            os.close(check_fd)
        if home_before != _probe_account_home(
            request, deadline=deadline, clock=monotonic_clock, cancellation=cancellation
        ):
            raise OfficialLauncherManagerProbeErrorV1(detail_code="ACCOUNT_MISMATCH")
        if before != after or before != path_after:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_DRIFT")
        try:
            stdout.decode("utf-8", errors="strict")
            stderr.decode("utf-8", errors="strict")
        except UnicodeError:
            raise OfficialLauncherManagerProbeErrorV1(detail_code="OUTPUT_ENCODING_INVALID") from None
        _probe_checkpoint(
            deadline=deadline,
            epoch=request.expected_monotonic_epoch_identity_sha256,
            clock=monotonic_clock,
            cancellation=cancellation,
        )
        result = OfficialLauncherManagerProbeOutputV1(
            operation=request.operation,
            executable=before,
            argv=argv,
            returncode=process.returncode,
            stdout=stdout,
            stderr=stderr,
            stdout_sha256=hashlib.sha256(stdout).hexdigest(),
            stderr_sha256=hashlib.sha256(stderr).hexdigest(),
            owned_process_group_empty=True,
        )
    except OfficialLauncherManagerProbeErrorV1:
        raise
    except (OSError, ValueError, UnicodeError):
        raise OfficialLauncherManagerProbeErrorV1(detail_code="TOOL_INVALID") from None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                raise OfficialLauncherManagerProbeErrorV1(detail_code="FD_CLOSE_FAILED") from None

    if result is None:
        raise OfficialLauncherManagerProbeErrorV1(detail_code="PROCESS_EXIT_UNKNOWN")
    _probe_checkpoint(
        deadline=deadline,
        epoch=request.expected_monotonic_epoch_identity_sha256,
        clock=monotonic_clock,
        cancellation=cancellation,
    )
    return result


__all__ += [
    "ManagerProbeOperationV1",
    "OfficialLauncherProbeFileIdentityV1",
    "OfficialLauncherManagerProbeRequestV1",
    "OfficialLauncherManagerProbeOutputV1",
    "OfficialLauncherManagerProbeErrorV1",
    "run_official_launcher_manager_probe_v1",
]


# F0 P3 的 Linux 单目标任务与文件描述符源。
_LinuxTaskCode = Literal[
    "ABI_UNSUPPORTED", "PROCFS_UNVERIFIED", "PROCFS_DRIFT", "RESOURCE_LIMIT",
    "TASK_ROSTER_UNPROVEN", "TASK_ROSTER_DRIFT", "CREDENTIALS_UNPROVEN",
    "TASK_CREDENTIALS_DIVERGENT", "TASK_FD_TABLE_DIVERGENT", "FD_FORMAT_INVALID",
    "FD_UNREADABLE", "FD_GONE", "FD_DRIFT", "RESOURCE_CLOSE_FAILED",
    "INPUT_INVALID", "SELF_UNPROVEN", "CANCELLED", "CONTROL_FAILED", "CLOCK_INVALID",
    "CLOCK_EPOCH_DRIFT", "DEADLINE_EXCEEDED",
    "PROCFS_DOMAIN_UNPROVEN", "BOOT_UNPROVEN", "BOOT_DRIFT", "PARENT_UNPROVEN",
    "PROCESS_DRIFT", "CWD_UNPROVEN", "EXE_UNPROVEN", "EXE_SOURCE_MISMATCH", "EXE_UNSAFE", "EXE_LIMIT",
]
_LinuxTaskIdentity = tuple[int, ...]
_LinuxTaskIds = tuple[int, int, int, int]

_LINUX_TASK_DIRENT = Struct("<QqHB")
_LINUX_TASK_FS_TYPE = Struct("<q")
_LINUX_TASK_ALIGNMENT = 8
_LINUX_TASK_MIN_DIRENT = 24
_LINUX_TASK_DT_UNKNOWN, _LINUX_TASK_DT_DIR, _LINUX_TASK_DT_LNK = 0, 4, 10
_LINUX_TASK_DOT_SLOTS = {b".": -1, b"..": -2}
_LINUX_TASK_PROC_SUPER_MAGIC = 0x9FA0
_LINUX_TASK_MAX_I31 = (1 << 31) - 1
_LINUX_TASK_MAX_U32 = (1 << 32) - 1
_LINUX_TASK_MAX_U64 = (1 << 64) - 1
_LINUX_TASK_BATCH_BYTES = 4096
_LINUX_TASK_STATFS_BYTES = 256
_LINUX_TASK_METADATA_LIMIT = 65536
_LINUX_TASK_TASK_LIMIT = 4096
_LINUX_TASK_FD_LIMIT = 65535
_LINUX_TASK_STAT_LIMIT = 131070
_LINUX_TASK_START_INDEX = 19
_LINUX_TASK_STATES = frozenset(bytes((state,)) for state in b"RSDTtXZPI")
_LINUX_TASK_DEAD = {b"X", b"Z"}
_LINUX_TASK_VANISHED = {errno.ENOENT, errno.ESRCH}
_LINUX_TASK_READ_FIELDS = frozenset({b"Pid", b"Tgid", b"PPid", b"State", b"Uid", b"Gid"})
_LINUX_TASK_KERNEL = "6.8.0-117-generic"
_LINUX_TASK_ARCH = "aarch64"
_LINUX_TASK_LIBC_VERSION = "glibc 2.39"


@dataclass(frozen=True, slots=True)
class _LinuxTaskRow:
    """同一 held 任务目录中核对过的身份和凭据。"""

    tid: int
    tgid: int
    ppid: int
    start_ticks: int
    uids: _LinuxTaskIds
    gids: _LinuxTaskIds
    dead: bool


@dataclass(frozen=True, slots=True)
class _LinuxFdRow:
    """数字槽和从目标对象直接取得的 stat 身份。"""

    number: int
    stat_identity: _LinuxTaskIdentity


class _LinuxTaskSourceError(RuntimeError):
    """局部观察失败的固定错误类别。"""

    def __init__(self, code: _LinuxTaskCode) -> None:
        """存储固定码 code，无返回值，不转换底层错误文本。"""
        super().__init__(code)
        self.code: _LinuxTaskCode = code


@dataclass(frozen=True, slots=True)
class _LinuxTaskSample:
    """局部成功观测中的排序任务和核对结果一致的文件表。"""

    tasks: tuple[_LinuxTaskRow, ...]
    table: tuple[_LinuxFdRow, ...]


def _linux_decimal(raw: bytes, minimum: int, maximum: int, code: _LinuxTaskCode) -> int:
    """校验 raw 的规范十进制和范围，返回整数，失配抛出 code。"""
    if (
        not raw.isdigit() or len(raw) > len(str(maximum))
        or (len(raw) > 1 and raw.startswith(b"0"))
    ):
        raise _LinuxTaskSourceError(code)
    value = int(raw)
    if not minimum <= value <= maximum:
        raise _LinuxTaskSourceError(code)
    return value


def _linux_decode_dirents(packet: bytes, *, allow_zero: bool) -> tuple[int, ...]:
    """解析 packet，保留点记录用于跨批查重，畸形记录抛固定错误。"""
    names: set[bytes] = set()
    slots: list[int] = []
    offset = 0
    while offset < len(packet):
        remaining = len(packet) - offset
        if remaining < _LINUX_TASK_MIN_DIRENT:
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        _, _, length, kind = _LINUX_TASK_DIRENT.unpack_from(packet, offset)
        if not _LINUX_TASK_MIN_DIRENT <= length <= remaining or length % _LINUX_TASK_ALIGNMENT:
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        name, nul, _ = packet[offset + _LINUX_TASK_DIRENT.size:offset + length].partition(b"\0")
        raw_length = _LINUX_TASK_DIRENT.size + len(name) + 1
        aligned_length = (raw_length + _LINUX_TASK_ALIGNMENT - 1) // _LINUX_TASK_ALIGNMENT * _LINUX_TASK_ALIGNMENT
        if not nul or length != aligned_length or name in names:
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        offset += length
        names.add(name)
        if name in _LINUX_TASK_DOT_SLOTS:
            if kind != _LINUX_TASK_DT_DIR:
                raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
            slots.append(_LINUX_TASK_DOT_SLOTS[name])
            continue
        if kind not in {_LINUX_TASK_DT_UNKNOWN, _LINUX_TASK_DT_LNK if allow_zero else _LINUX_TASK_DT_DIR}:
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        slots.append(_linux_decimal(name, 0 if allow_zero else 1, _LINUX_TASK_MAX_I31, "FD_FORMAT_INVALID"))
    return tuple(slots)


def _linux_fields(data: bytes, keys: frozenset[bytes], code: _LinuxTaskCode) -> dict[bytes, tuple[bytes, ...]]:
    """返回 data 中指定 keys 的单值记录，缺失或重复抛出 code。"""
    fields: dict[bytes, tuple[bytes, ...]] = {}
    for line in data.split(b"\n"):
        key, separator, values = line.partition(b":")
        if key in keys:
            if not separator or key in fields:
                raise _LinuxTaskSourceError(code)
            fields[key] = tuple(values.split())
    if fields.keys() != keys:
        raise _LinuxTaskSourceError(code)
    return fields


def _linux_one_number(fields: tuple[bytes, ...], minimum: int, maximum: int, code: _LinuxTaskCode) -> int:
    """将单个字段解析为指定范围内整数，字段缺失或额外时抛出 code。"""
    if len(fields) != 1:
        raise _LinuxTaskSourceError(code)
    return _linux_decimal(fields[0], minimum, maximum, code)


def _linux_credentials(values: tuple[bytes, ...]) -> _LinuxTaskIds:
    """提取 values 的四项真实、有效、保存和文件系统 ID，失配抛固定错误。"""
    code = "CREDENTIALS_UNPROVEN"
    if len(values) != 4:
        raise _LinuxTaskSourceError(code)
    real, effective, saved, filesystem = (_linux_decimal(value, 0, _LINUX_TASK_MAX_U32, code) for value in values)
    return real, effective, saved, filesystem


def _linux_parse_task(status: bytes, stat: bytes, *, expected_tid: int, expected_tgid: int) -> _LinuxTaskRow:
    """核对 status/stat 和期望 TID/TGID，返回同一任务身份，失配时抛固定错误。"""
    if max(len(status), len(stat)) > _LINUX_TASK_METADATA_LIMIT:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    code = "TASK_ROSTER_UNPROVEN"
    fields = _linux_fields(status, _LINUX_TASK_READ_FIELDS, code)
    tid = _linux_one_number(fields[b"Pid"], 1, _LINUX_TASK_MAX_I31, code)
    tgid = _linux_one_number(fields[b"Tgid"], 1, _LINUX_TASK_MAX_I31, code)
    ppid = _linux_one_number(fields[b"PPid"], 0, _LINUX_TASK_MAX_I31, code)
    lead, opening, _ = stat.partition(b" (")
    prefix, closing, raw_tail = stat.rpartition(b") ")
    tail = raw_tail.split()
    if (
        tid != expected_tid or tgid != expected_tgid or not opening or not closing
        or len(prefix) < len(lead) + len(opening) or len(tail) <= _LINUX_TASK_START_INDEX
        or _linux_decimal(lead, 1, _LINUX_TASK_MAX_I31, code) != tid
        or _linux_decimal(tail[1], 0, _LINUX_TASK_MAX_I31, code) != ppid
        or not fields[b"State"] or fields[b"State"][0] not in _LINUX_TASK_STATES or tail[0] not in _LINUX_TASK_STATES
    ):
        raise _LinuxTaskSourceError(code)
    return _LinuxTaskRow(tid, tgid, ppid, _linux_decimal(tail[_LINUX_TASK_START_INDEX], 0, _LINUX_TASK_MAX_U64, code),
                 _linux_credentials(fields[b"Uid"]), _linux_credentials(fields[b"Gid"]),
                 fields[b"State"][0] in _LINUX_TASK_DEAD or tail[0] in _LINUX_TASK_DEAD)


def _linux_close_all(fds: list[int], *, primary_failure: bool) -> None:
    """逐个关闭 fds，保留已有 primary failure，否则报告关闭失败。"""
    close_failed = False
    for fd in reversed(fds):
        try:
            os.close(fd)
        except OSError:
            close_failed = True
    if close_failed and not primary_failure:
        raise _LinuxTaskSourceError("RESOURCE_CLOSE_FAILED")


@contextmanager
def _linux_holding() -> Iterator[list[int]]:
    """提供本层已拥有的 FD 列表，异常时完成清理后重抛 primary。"""
    fds: list[int] = []
    failed = False
    try:
        yield fds
    except BaseException:
        failed = True
        raise
    finally:
        _linux_close_all(fds, primary_failure=failed)


def _linux_stat_identity(item: os.stat_result) -> _LinuxTaskIdentity:
    """投影 item 的九项原生身份字段，无额外 I/O 或异常转换。"""
    return (
        item.st_dev, item.st_ino, item.st_mode, item.st_nlink, item.st_uid,
        item.st_gid, item.st_size, item.st_mtime_ns, item.st_ctime_ns,
    )


def _linux_check_roster(initial: tuple[_LinuxTaskRow, ...], read: Callable[[], tuple[_LinuxTaskRow, ...]]) -> None:
    """重读任务并核对 initial，任务源消失或身份变化时抛漂移错误。"""
    try:
        current = read()
    except _LinuxTaskSourceError as error:
        if error.code not in {"TASK_ROSTER_UNPROVEN", "CREDENTIALS_UNPROVEN"}:
            raise
        current = None
    if current != initial:
        raise _LinuxTaskSourceError("TASK_ROSTER_DRIFT")


_LINUX_TASK_EPOCH = re.compile(r"[0-9a-f]{64}")
_LINUX_TASK_MAX_I64 = (1 << 63) - 1
_LINUX_TASK_OPENAT2 = 437
_LINUX_TASK_RESOLVE = 0x01 | 0x04 | 0x08  # NO_XDEV | NO_SYMLINKS | BENEATH
_LINUX_TASK_OPEN_HOW_BYTES = 24
_LINUX_TASK_SLOT_VISITS = 3
_LINUX_TASK_PROC_ROOT = "/proc"
_LINUX_TASK_PROC_NAMES = frozenset({"task", "fd", "fdinfo", "status", "stat"})
_LINUX_TASK_DIGITS = re.compile(r"0|[1-9][0-9]{0,9}")
_LinuxNativeValue = TypeVar("_LinuxNativeValue")


@dataclass(frozen=True, slots=True)
class _LinuxTaskControls:
    """同一次局部观测的期限、时钟代和取消来源。"""

    deadline_monotonic_ns: int
    expected_monotonic_epoch_identity_sha256: str
    clock: HostStoreQuiescenceMonotonicClockV1
    cancellation: HostStoreQuiescenceCancellationV1

    def check(self) -> None:
        """按取消、代、时间、期限校验，无返回值，失效抛固定错误。"""
        cancellation_failure: _LinuxTaskCode | None = None
        try:
            self.cancellation.raise_if_cancelled()
        except OfficialLauncherEvidenceError as error:
            cancellation_failure = (
                "CANCELLED" if error.code == OfficialLauncherEvidenceErrorCodeV1.CANCELLED else "CONTROL_FAILED"
            )
        except Exception:
            cancellation_failure = "CONTROL_FAILED"
        if cancellation_failure is not None:
            raise _LinuxTaskSourceError(cancellation_failure)

        try:
            epoch = self.clock.monotonic_epoch_identity_sha256()
        except Exception:
            epoch = None
        if type(epoch) is not str or _LINUX_TASK_EPOCH.fullmatch(epoch) is None:
            raise _LinuxTaskSourceError("CLOCK_INVALID")
        if epoch != self.expected_monotonic_epoch_identity_sha256:
            raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")

        try:
            current = self.clock.now_monotonic_ns()
        except Exception:
            current = None
        if type(current) is not int or not 0 <= current <= _LINUX_TASK_MAX_I64:
            raise _LinuxTaskSourceError("CLOCK_INVALID")
        if current >= self.deadline_monotonic_ns:
            raise _LinuxTaskSourceError("DEADLINE_EXCEEDED")


class _LinuxCheckpoint(Protocol):
    """为原生采样提供调用内控制检查。"""

    def check(self) -> None:
        """无参数和返回值，失效时抛固定观察错误。"""
        ...


class _LinuxOpenHow(ctypes.Structure):
    """Linux ARM64 openat2 的固定三字段 ABI。"""

    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64), ("resolve", ctypes.c_uint64)]


def _linux_native(
    controls: _LinuxCheckpoint,
    operation: Callable[[], _LinuxNativeValue],
    *,
    code: _LinuxTaskCode,
    register: Callable[[_LinuxNativeValue], None] | None = None,
    flavor: Literal["openat2", "slot"] | None = None,
) -> _LinuxNativeValue:
    """带 controls 执行一个原生操作，登记新资源并返回结果，失败只抛固定码。"""
    controls.check()
    try:
        result = operation()
    except OSError as error:
        errno_value = error.errno
    else:
        if register is not None:
            register(result)
        controls.check()
        return result

    # 退出原异常处理后再查控制，保证固定错误不携原生异常。
    controls.check()
    if flavor == "openat2":
        if errno_value in (errno.EXDEV, errno.ELOOP):
            code = "PROCFS_UNVERIFIED"
        elif errno_value in (errno.ENOSYS, errno.EINVAL):
            code = "ABI_UNSUPPORTED"
    elif flavor == "slot" and errno_value in _LINUX_TASK_VANISHED:
        code = "FD_GONE"
    raise _LinuxTaskSourceError(code)


@lru_cache(maxsize=1)
def _linux_libc() -> ctypes.CDLL:
    """绑定经校验 ABI 的 libc 符号，返回低层库，缺失时抛原生异常。"""
    lib = ctypes.CDLL(None, use_errno=True)
    lib.syscall.argtypes = (ctypes.c_long,)
    lib.syscall.restype = ctypes.c_long
    lib.fstatfs.argtypes = (ctypes.c_int, ctypes.c_void_p)
    lib.fstatfs.restype = ctypes.c_int
    lib.getdents64.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)
    lib.getdents64.restype = ctypes.c_ssize_t
    lib.pidfd_open.argtypes = (ctypes.c_int, ctypes.c_uint)
    lib.pidfd_open.restype = ctypes.c_int
    return lib


def _linux_profile(controls: _LinuxCheckpoint) -> None:
    """校验受支持 Linux profile 和控制时序，失败时抛 ABI_UNSUPPORTED。"""
    controls.check()
    if sys.platform != "linux":
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")
    host = _linux_native(controls, os.uname, code="ABI_UNSUPPORTED")
    controls.check()
    try:
        version = os.confstr("CS_GNU_LIBC_VERSION")
    except (AttributeError, OSError, ValueError):
        version = None
    controls.check()
    if (
        host.sysname != "Linux" or host.release != _LINUX_TASK_KERNEL or host.machine != _LINUX_TASK_ARCH
        or sys.byteorder != "little" or ctypes.sizeof(ctypes.c_long) != 8
        or ctypes.sizeof(_LinuxOpenHow) != _LINUX_TASK_OPEN_HOW_BYTES
        or version != _LINUX_TASK_LIBC_VERSION
    ):
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")
    try:
        _linux_libc()
    except (AttributeError, OSError):
        supported = False
    else:
        supported = True
    controls.check()
    if not supported:
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")


def _linux_getdents64(held_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
    """将 held_fd 的一批记录放入 buffer，返回读到的字节数，负数由读取者判断。"""
    return int(_linux_libc().getdents64(held_fd, buffer, len(buffer)))


def _linux_read_numeric_directory(
    held_fd: int, *, limit: int, allow_zero: bool, controls: _LinuxCheckpoint,
) -> tuple[int, ...]:
    """复用 held_fd 读至 EOF，返回排序数字槽，超 limit 或源失败时抛固定错误。"""
    code: _LinuxTaskCode = "FD_UNREADABLE" if allow_zero else "TASK_ROSTER_UNPROVEN"
    if _linux_native(controls, partial(os.lseek, held_fd, 0, os.SEEK_SET), code=code) != 0:
        raise _LinuxTaskSourceError(code)
    buffer = ctypes.create_string_buffer(_LINUX_TASK_BATCH_BYTES)
    seen: set[int] = set()
    # 两个点记录可各占一批，最后一次调用必须实际读到零。
    for batch in range(limit + 3):
        size = _linux_native(controls, partial(_linux_getdents64, held_fd, buffer), code=code)
        if size == 0:
            return tuple(sorted(slot for slot in seen if slot >= 0))
        if size < 0:
            raise _LinuxTaskSourceError(code)
        if size > len(buffer):
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        if batch == limit + 2:
            raise _LinuxTaskSourceError("RESOURCE_LIMIT")
        present = _linux_decode_dirents(buffer.raw[:size], allow_zero=allow_zero)
        if not seen.isdisjoint(present):
            raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
        seen.update(present)
        if len(seen) - sum(slot in seen for slot in _LINUX_TASK_DOT_SLOTS.values()) > limit:
            raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    raise AssertionError("unreachable EOF bound")


def _linux_openat2(parent: int, name: str, flags: int) -> int:
    """以单组件约束打开同挂载 name，返回 FD，失败且未登记时抛原生错误。"""
    return _linux_openat2_bytes(parent, name.encode("ascii"), flags)


def _linux_openat2_bytes(parent: int, name: bytes, flags: int) -> int:
    """以原始 name 字节在 parent 下打开已验证分量，返回 FD，失败抛原生错误。"""
    how = _LinuxOpenHow(flags, 0, _LINUX_TASK_RESOLVE)
    fd = int(_linux_libc().syscall(
        _LINUX_TASK_OPENAT2, ctypes.c_int(parent), ctypes.c_char_p(name),
        ctypes.byref(how), ctypes.c_size_t(_LINUX_TASK_OPEN_HOW_BYTES),
    ))
    if fd < 0:
        errno_value = ctypes.get_errno()
        raise OSError(errno_value, "openat2")
    return fd


def _linux_require_procfs(
    fd: int, controls: _LinuxCheckpoint, *, directory: bool,
) -> os.stat_result:
    """校验已登记 fd 的 procfs 和期望类型，返回 stat，失配抛固定错误。"""
    code = "PROCFS_UNVERIFIED"
    info = _linux_native(controls, partial(os.fstat, fd), code=code)
    matches_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not matches_type:
        raise _LinuxTaskSourceError(code)
    _linux_require_fs_type(fd, controls, _LINUX_TASK_PROC_SUPER_MAGIC, code)
    return info


def _linux_require_fs_type(fd: int, controls: _LinuxCheckpoint, magic: int, code: _LinuxTaskCode) -> None:
    """核对 fd 的文件系统 magic，无返回值，无法证明时抛出 code。"""
    buffer = ctypes.create_string_buffer(_LINUX_TASK_STATFS_BYTES)
    result = _linux_native(controls, partial(_linux_libc().fstatfs, fd, buffer), code=code)
    if result != 0 or _LINUX_TASK_FS_TYPE.unpack_from(buffer.raw)[0] != magic:
        raise _LinuxTaskSourceError(code)


def _linux_proc_root(handles: list[int], controls: _LinuxCheckpoint) -> tuple[int, tuple[int, int]]:
    """登记固定根目录，返回 FD 及 dev/inode，无法核验时抛固定错误。"""
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_NONBLOCK
    fd = _linux_native(
        controls, partial(os.open, _LINUX_TASK_PROC_ROOT, flags), code="PROCFS_UNVERIFIED", register=handles.append,
    )
    info = _linux_require_procfs(fd, controls, directory=True)
    return fd, (info.st_dev, info.st_ino)


def _linux_open_proc_slot(
    handles: list[int], parent: int, name: str, controls: _LinuxCheckpoint, *,
    directory: bool, code: _LinuxTaskCode,
) -> tuple[int, os.stat_result]:
    """在已持 parent 打开并登记指定 procfs 槽，返回 FD 和身份，失配时拒绝。"""
    if name not in _LINUX_TASK_PROC_NAMES and (
        _LINUX_TASK_DIGITS.fullmatch(name) is None or int(name) > _LINUX_TASK_MAX_I31
    ):
        raise _LinuxTaskSourceError("PROCFS_UNVERIFIED")
    return _linux_open_proc_component(handles, parent, name, controls, directory=directory, code=code)


def _linux_open_proc_component(
    handles: list[int], parent: int, name: str, controls: _LinuxCheckpoint, *,
    directory: bool, code: _LinuxTaskCode,
) -> tuple[int, os.stat_result]:
    """打开已受调用方白名单限制的 procfs 分量，返回 FD 和身份，失配时拒绝。"""
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    fd = _linux_native(
        controls, partial(_linux_openat2, parent, name, flags),
        code=code, register=handles.append, flavor="openat2",
    )
    return fd, _linux_require_procfs(fd, controls, directory=directory)


def _linux_read_at(parent: int, name: str, controls: _LinuxCheckpoint, *, code: _LinuxTaskCode) -> bytes:
    """读取 parent 里经验证的常规叶，返回有界内容，失败抛固定错误。"""
    with _linux_holding() as handles:
        fd, _ = _linux_open_proc_slot(handles, parent, name, controls, directory=False, code=code)
        return _linux_read_bounded(fd, _LINUX_TASK_METADATA_LIMIT, controls, code)


def _linux_read_bounded(fd: int, limit: int, controls: _LinuxCheckpoint, code: _LinuxTaskCode) -> bytes:
    """完整读至 EOF 并返回内容，超过 limit 或读取失败时抛固定错误。"""
    content = bytearray()
    while True:
        length = min(_LINUX_TASK_BATCH_BYTES, limit + 1 - len(content))
        block = _linux_native(controls, partial(os.read, fd, length), code=code)
        if not block:
            return bytes(content)
        content.extend(block)
        if len(content) > limit:
            raise _LinuxTaskSourceError("RESOURCE_LIMIT")


def _linux_task_at(task: int, tid: int, pid: int, controls: _LinuxCheckpoint) -> _LinuxTaskRow:
    """读取 task 的 TID/TGID 身份，返回匹配记录，源失配时抛固定错误。"""
    code = "TASK_ROSTER_UNPROVEN"
    status = _linux_read_at(task, "status", controls, code=code)
    proc_stat = _linux_read_at(task, "stat", controls, code=code)
    return _linux_parse_task(status, proc_stat, expected_tid=tid, expected_tgid=pid)


def _linux_roster(root: int, pid: int, controls: _LinuxCheckpoint) -> tuple[_LinuxTaskRow, ...]:
    """按 root 中的目录完整采样 pid，返回排序任务，源错误时抛固定错误。"""
    result: list[_LinuxTaskRow] = []
    code = "TASK_ROSTER_UNPROVEN"
    for tid in _linux_read_numeric_directory(root, limit=_LINUX_TASK_TASK_LIMIT, allow_zero=False, controls=controls):
        with _linux_holding() as handles:
            task, _ = _linux_open_proc_slot(handles, root, str(tid), controls, directory=True, code=code)
            result.append(_linux_task_at(task, tid, pid, controls))
    return tuple(result)


def _linux_slot_stat(directory: int, number: int, controls: _LinuxCheckpoint) -> _LinuxFdRow:
    """三次 stat 核对同一目录数字 magic 槽，仅返回目标元数据，漂移时拒绝。"""
    name = str(number)
    code = "FD_UNREADABLE"
    link = partial(os.stat, name, dir_fd=directory, follow_symlinks=False)
    before = _linux_native(controls, link, code=code, flavor="slot")
    if not stat.S_ISLNK(before.st_mode):
        raise _LinuxTaskSourceError("FD_FORMAT_INVALID")
    target = _linux_native(
        controls, partial(os.stat, name, dir_fd=directory, follow_symlinks=True), code=code, flavor="slot",
    )
    after = _linux_native(controls, link, code=code, flavor="slot")
    if (before.st_dev, before.st_ino, stat.S_IFMT(before.st_mode)) != (
        after.st_dev, after.st_ino, stat.S_IFMT(after.st_mode),
    ):
        raise _LinuxTaskSourceError("FD_DRIFT")
    return _LinuxFdRow(number, _linux_stat_identity(target))


def _linux_scan_table(
    root: int, controls: _LinuxCheckpoint, expected: _LinuxTaskRow, remaining: int, *,
    budget: _StrictProcessReadBudgetV1 | None = None,
) -> tuple[_LinuxFdRow, ...]:
    """从 root 核对 expected 任务并读取 FD 表，预算或身份失配时抛固定错误。"""
    with _linux_holding() as handles:
        task, _ = _linux_open_proc_slot(
            handles, root, str(expected.tid), controls, directory=True, code="TASK_ROSTER_DRIFT",
        )
        try:
            actual = _linux_task_at(task, expected.tid, expected.tgid, controls)
        except _LinuxTaskSourceError as error:
            if error.code != "TASK_ROSTER_UNPROVEN":
                raise
            actual = None
        if actual != expected:
            raise _LinuxTaskSourceError("TASK_ROSTER_DRIFT")
        directory, _ = _linux_open_proc_slot(
            handles, task, "fd", controls, directory=True, code="FD_UNREADABLE",
        )
        return _linux_scan_held_table(directory, controls, remaining, budget=budget)


def _linux_scan_held_table(
    directory: int, controls: _LinuxCheckpoint, remaining: int, *, budget: _StrictProcessReadBudgetV1 | None = None,
) -> tuple[_LinuxFdRow, ...]:
    """读取已持 directory 的完整槽表，按 remaining 与共享预算计费，失证时抛固定错误。"""
    slots = _linux_read_numeric_directory(directory, limit=_LINUX_TASK_FD_LIMIT, allow_zero=True, controls=controls)
    entries: list[_LinuxFdRow] = []
    for slot in slots:
        controls.check()
        if remaining < _LINUX_TASK_SLOT_VISITS:
            raise _LinuxTaskSourceError("RESOURCE_LIMIT")
        remaining -= _LINUX_TASK_SLOT_VISITS
        if budget is not None:
            if budget.remaining_descriptor_visits < _LINUX_TASK_SLOT_VISITS:
                raise _LinuxTaskSourceError("RESOURCE_LIMIT")
            budget.remaining_descriptor_visits -= _LINUX_TASK_SLOT_VISITS
        entries.append(_linux_slot_stat(directory, slot, controls))
    return tuple(entries)


def _linux_sample(
    pid: int, read: Callable[[], tuple[_LinuxTaskRow, ...]],
    scan: Callable[[_LinuxTaskRow, int], tuple[_LinuxFdRow, ...]], controls: _LinuxCheckpoint, *,
    capture_metadata: Callable[[_LinuxTaskRow], None] | None = None,
    recheck_metadata_view: Callable[[], None] | None = None,
) -> _LinuxTaskSample:
    """双轮核对同 pid 的任务与 FD 表，返回单份一致数据，失配时抛固定错误。"""
    initial = read()
    leader = next((row for row in initial if row.tid == pid), None)
    if leader is None or any(row.dead for row in initial):
        raise _LinuxTaskSourceError("TASK_ROSTER_UNPROVEN")
    if any((row.uids, row.gids) != (initial[0].uids, initial[0].gids) for row in initial):
        raise _LinuxTaskSourceError("TASK_CREDENTIALS_DIVERGENT")

    first_pass: tuple[_LinuxFdRow, ...] | None = None
    remaining = _LINUX_TASK_STAT_LIMIT
    for _ in range(2):
        if capture_metadata is not None:
            capture_metadata(leader)
        table: tuple[_LinuxFdRow, ...] | None = None
        for row in initial:
            controls.check()
            current = scan(row, remaining)
            remaining -= len(current) * _LINUX_TASK_SLOT_VISITS
            if remaining < 0:
                raise _LinuxTaskSourceError("RESOURCE_LIMIT")
            if table is None:
                table = current
            elif table != current:
                raise _LinuxTaskSourceError("TASK_FD_TABLE_DIVERGENT")
        _linux_check_roster(initial, read)
        if recheck_metadata_view is not None:
            recheck_metadata_view()
        if first_pass is None:
            first_pass = table
        elif first_pass != table:
            raise _LinuxTaskSourceError("FD_DRIFT")
    assert first_pass is not None  # 至少有已验证的 leader。
    return _LinuxTaskSample(initial, first_pass)


def _linux_pidfd_open(pid: int) -> int:
    """打开目标 pidfd，返回其 FD，失败时抛原生异常。"""
    fd = int(_linux_libc().pidfd_open(pid, 0))
    if fd < 0:
        errno_value = ctypes.get_errno()
        raise OSError(errno_value, "pidfd_open")
    return fd


def _linux_verify_pidfd(info_dir: int, pidfd: int, pid: int, controls: _LinuxCheckpoint) -> None:
    """用已持 info_dir 核对 pidfd 的本域 pid 和存活，无返回值，失配时拒绝。"""
    code = "PROCFS_DRIFT"
    fields = _linux_fields(_linux_read_at(info_dir, str(pidfd), controls, code=code), frozenset({b"Pid"}), code)
    if _linux_one_number(fields[b"Pid"], 1, _LINUX_TASK_MAX_I31, code) != pid:
        raise _LinuxTaskSourceError(code)
    poller = _linux_native(controls, select.poll, code=code)
    _linux_native(controls, partial(poller.register, pidfd, select.POLLIN), code=code)
    if _linux_native(controls, partial(poller.poll, 0), code=code):
        raise _LinuxTaskSourceError(code)


@dataclass(frozen=True, slots=True)
class _LinuxPidHold:
    """在同一 proc 根中持有的一个 PID 的描述符与目录身份。"""

    pid: int
    pidfd: int
    directory: int
    identity: tuple[int, int]


@dataclass(frozen=True, slots=True)
class _LinuxTaskScope:
    """一个已核验目标与观察者的共同 procfs 持有范围。"""

    root: int
    root_identity: tuple[int, int]
    info: int
    target: _LinuxPidHold
    tasks: int
    observer: _LinuxMetadataObserver | None


def _linux_validate_task_input(pid: int, controls: _LinuxTaskControls) -> None:
    """核对 pid 和 controls 的原生范围，无返回值，失配抛固定输入错误。"""
    if type(pid) is not int or not 1 <= pid <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError("INPUT_INVALID")
    _linux_validate_task_controls(controls)


def _linux_validate_task_controls(controls: _LinuxTaskControls) -> None:
    """检查 controls 的期限和期望时钟代，无返回值，失配抛固定输入错误。"""
    if (
        type(controls.deadline_monotonic_ns) is not int
        or not 1 <= controls.deadline_monotonic_ns <= _LINUX_TASK_MAX_I64
        or type(controls.expected_monotonic_epoch_identity_sha256) is not str
        or _LINUX_TASK_EPOCH.fullmatch(controls.expected_monotonic_epoch_identity_sha256) is None
    ):
        raise _LinuxTaskSourceError("INPUT_INVALID")


def _linux_observer_pid(pid: int, controls: _LinuxCheckpoint) -> int:
    """求当前观察者 PID，拒绝 pid 为自身或原生 ABI 无法核验的目标。"""
    observer_pid = _linux_native(controls, os.getpid, code="ABI_UNSUPPORTED")
    if type(observer_pid) is not int or not 1 <= observer_pid <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")
    if observer_pid == pid:
        raise _LinuxTaskSourceError("SELF_UNPROVEN")
    return observer_pid


def _linux_hold_pid(
    handles: list[int], root: int, pid: int, controls: _LinuxCheckpoint, *, code: _LinuxTaskCode,
) -> _LinuxPidHold:
    """在 root 打开 pidfd 和数字目录并登记，返回持有身份，失败时抛固定错误。"""
    pidfd = _linux_native(controls, partial(_linux_pidfd_open, pid), code=code, register=handles.append)
    directory, info = _linux_open_proc_slot(handles, root, str(pid), controls, directory=True, code=code)
    return _LinuxPidHold(pid, pidfd, directory, (info.st_dev, info.st_ino))


def _linux_observation_scope(
    handles: list[int], pid: int, observer_pid: int, controls: _LinuxCheckpoint, *, metadata: bool = False,
) -> _LinuxTaskScope:
    """在同一 root 持有目标及所需观察源，返回 scope，失配时抛固定错误。"""
    with _linux_reclassify_proc("PROCFS_DOMAIN_UNPROVEN", enabled=metadata):
        root, root_identity = _linux_proc_root(handles, controls)
    if metadata:
        observer = _linux_open_metadata_observer(handles, root, observer_pid, controls)
        info = observer.info
    else:
        observer = None
        directory, _ = _linux_open_proc_slot(
            handles, root, str(observer_pid), controls, directory=True, code="PROCFS_UNVERIFIED",
        )
        info, _ = _linux_open_proc_slot(
            handles, directory, "fdinfo", controls, directory=True, code="PROCFS_UNVERIFIED",
        )
    target = _linux_hold_pid(handles, root, pid, controls, code="PROCFS_DRIFT")
    tasks, _ = _linux_open_proc_slot(
        handles, target.directory, "task", controls, directory=True, code="TASK_ROSTER_UNPROVEN",
    )
    _linux_verify_pidfd(info, target.pidfd, pid, controls)
    return _LinuxTaskScope(root, root_identity, info, target, tasks, observer)


def _linux_reopen_pid(
    handles: list[int], root: int, hold: _LinuxPidHold, controls: _LinuxCheckpoint, *, code: _LinuxTaskCode,
) -> int:
    """独立重开 hold 的数字目录，返回已登记的同一 PID 目录 FD，漂移时抛 code。"""
    directory, info = _linux_open_proc_slot(handles, root, str(hold.pid), controls, directory=True, code=code)
    if (info.st_dev, info.st_ino) != hold.identity:
        raise _LinuxTaskSourceError(code)
    return directory


def _linux_fresh_root(
    handles: list[int], scope: _LinuxTaskScope, controls: _LinuxCheckpoint,
) -> int:
    """结束时检查 pidfd 再重开固定 root，返回同一根 FD，漂移时抛固定错误。"""
    with _linux_reclassify_proc("PROCFS_DRIFT", enabled=scope.observer is not None):
        _linux_verify_pidfd(scope.info, scope.target.pidfd, scope.target.pid, controls)
        fresh, identity = _linux_proc_root(handles, controls)
    if identity != scope.root_identity:
        raise _LinuxTaskSourceError("PROCFS_DRIFT")
    return fresh


def _read_linux_task_source(*, pid: int, controls: _LinuxTaskControls) -> _LinuxTaskSample:
    """采样外部单目标 pid，返回同构的局部任务和 FD 证据，失败抛固定错误。"""
    _linux_validate_task_input(pid, controls)
    observer_pid = _linux_observer_pid(pid, controls)
    _linux_profile(controls)

    with _linux_holding() as handles:
        scope = _linux_observation_scope(handles, pid, observer_pid, controls)
        sample = _linux_sample(
            pid, partial(_linux_roster, scope.tasks, pid, controls),
            partial(_linux_scan_table, scope.tasks, controls), controls,
        )
        fresh = _linux_fresh_root(handles, scope, controls)
        _linux_reopen_pid(handles, fresh, scope.target, controls, code="PROCFS_DRIFT")

    controls.check()
    return sample


_StrictProcessDetailV1: TypeAlias = Literal[
    "INPUT_INVALID", "DEPENDENCY_INVALID", "ACCOUNT_INVALID", "OS_UNSUPPORTED", "ABI_UNSUPPORTED",
    "CANCELLED", "CONTROL_FAILED", "CLOCK_INVALID", "CLOCK_EPOCH_DRIFT", "DEADLINE_EXCEEDED", "RESOURCE_LIMIT",
    "BOOT_UNPROVEN", "BOOT_DRIFT", "CATALOG_UNPROVEN", "CATALOG_LIMIT", "CATALOG_DRIFT", "SELF_UNPROVEN",
    "PROCESS_UNREADABLE", "PROCESS_GONE", "PROCESS_DRIFT", "CREDENTIALS_UNPROVEN", "PARENT_UNPROVEN",
    "TASK_ROSTER_UNPROVEN", "TASK_ROSTER_DRIFT", "TASK_FD_TABLE_DIVERGENT", "TASK_CREDENTIALS_DIVERGENT",
    "PROCFS_UNVERIFIED", "PROCFS_DOMAIN_UNPROVEN", "PROCFS_DRIFT", "EXE_UNPROVEN", "EXE_SOURCE_MISMATCH",
    "EXE_UNSAFE", "EXE_LIMIT", "AUDIT_GENERATION_MISMATCH", "CODE_PROFILE_UNPROVEN", "CWD_UNPROVEN",
    "ARGV_SOURCE_UNPROVEN", "ARGV_LIMIT", "ARGV_CLOSED", "ARGV_CONSUMER_FAILED",
    "FD_UNREADABLE", "FD_GONE", "FD_LIMIT", "FD_FORMAT_INVALID", "FD_TYPE_UNKNOWN", "FD_DRIFT",
    "NATIVE_PARTIAL", "NATIVE_STATUS_UNKNOWN", "RESOURCE_CLOSE_FAILED",
]
_STRICT_PROCESS_DETAIL_CODES = frozenset(get_args(_StrictProcessDetailV1))
_MIB = 1024 * 1024
_ARGV_READ_LIMIT = _MIB
_ARGV_WORD_LIMIT = 4096
_ARGV_DECODE_SIZE_FACTOR = 4
_ARGV_DECODE_WORD_OVERHEAD = 80
_ARGV_NUL = b"\0"
_ARGV_ERASE_BLOCK = bytes(4096)
_ARGV_EXPORT_ERROR = "StrictProcessArgumentsV1 cannot be copied or serialized"


class StrictProcessObservationErrorV1(RuntimeError):
    """只携带固定细分码及已知 PID、TID、FD 的进程观察错误。"""

    __slots__ = ("_detail_code", "_pid", "_tid", "_fd")

    def __init__(
        self, *, detail_code: _StrictProcessDetailV1, pid: int | None, tid: int | None, fd: int | None,
    ) -> None:
        """校验细分码及身份字段并初始化错误，无返回，非法字段抛 ValueError。"""
        if type(detail_code) is not str or detail_code not in _STRICT_PROCESS_DETAIL_CODES:
            raise ValueError("INPUT_INVALID")
        for value, minimum in ((pid, 1), (tid, 1), (fd, 0)):
            if value is not None and (type(value) is not int or not minimum <= value <= _LINUX_TASK_MAX_I31):
                raise ValueError("INPUT_INVALID")
        super().__init__(detail_code)
        self._detail_code = detail_code
        self._pid = pid
        self._tid = tid
        self._fd = fd

    @property
    def detail_code(self) -> _StrictProcessDetailV1:
        """无参数，返回细分码，不抛异常。"""
        return self._detail_code

    @property
    def pid(self) -> int | None:
        """无参数，返回已知 PID 或 None，不抛异常。"""
        return self._pid

    @property
    def tid(self) -> int | None:
        """无参数，返回已知 TID 或 None，不抛异常。"""
        return self._tid

    @property
    def fd(self) -> int | None:
        """无参数，返回已知 FD 或 None，不抛异常。"""
        return self._fd


@dataclass(slots=True)
class _StrictProcessReadBudgetV1:
    """一次观察的累计读限额和同时持有容量，由同一私有锁保护。"""

    remaining_executable_bytes: int = 512 * _MIB
    remaining_argv_source_bytes: int = 32 * _MIB
    remaining_argv_words: int = 131072
    available_live_argv_bytes: int = 16 * _MIB
    available_decoded_argv_bytes: int = 96 * _MIB
    remaining_descriptor_visits: int = 131070
    available_held_fds: int = 16384
    remaining_canonical_nodes: int = 2_000_000
    remaining_retained_metadata_bytes: int = 8 * _MIB
    remaining_canonical_upper_bytes: int = 64 * _MIB


def _strict_argument_checkpoint(controls: _LinuxTaskControls, pid: int | None) -> None:
    """用既有 controls 校验 PID 的取消和时钟，无返回，失败抛固定观察错误。"""
    try:
        controls.check()
    except _LinuxTaskSourceError as error:
        code = error.code
        if type(code) is not str or code not in (
            "CANCELLED", "CONTROL_FAILED", "CLOCK_INVALID", "CLOCK_EPOCH_DRIFT", "DEADLINE_EXCEEDED",
        ):
            code = "CONTROL_FAILED"
    except BaseException:
        code = "CONTROL_FAILED"
    else:
        return
    raise StrictProcessObservationErrorV1(detail_code=code, pid=pid, tid=None, fd=None)


def _strict_erase_arguments(raw: bytearray) -> None:
    """覆盖 raw 的全部字节，无返回，调用者已独占缓冲，异常原样抛出。"""
    with memoryview(raw) as target:
        for offset in range(0, len(raw), len(_ARGV_ERASE_BLOCK)):
            size = min(len(_ARGV_ERASE_BLOCK), len(raw) - offset)
            target[offset:offset + size] = _ARGV_ERASE_BLOCK[:size]


def _strict_argument_end(raw: bytearray, start: int, pid: int) -> int:
    """在 raw 中查找起点后的首个 NUL，返回索引，边界失效抛固定错误。"""
    end = raw.find(_ARGV_NUL, start)
    if end == -1:
        raise StrictProcessObservationErrorV1(detail_code="ARGV_SOURCE_UNPROVEN", pid=pid, tid=None, fd=None)
    return end


def _strict_decode_argument(raw: bytearray, start: int, end: int, pid: int) -> str:
    """解码 raw 的单词区间，返回原字面词，UTF-8 失效抛固定错误。"""
    try:
        with memoryview(raw)[start:end] as word:
            return str(word, "utf-8", "strict")
    except UnicodeDecodeError:
        pass
    raise StrictProcessObservationErrorV1(detail_code="ARGV_SOURCE_UNPROVEN", pid=pid, tid=None, fd=None)


def _strict_reserve_decoded_arguments(
    budget: _StrictProcessReadBudgetV1, decoded_size: int, pid: int,
) -> None:
    """在持锁时为 PID 预留 decoded_size，无返回，额度不足抛固定错误。"""
    if decoded_size > budget.available_decoded_argv_bytes:
        raise StrictProcessObservationErrorV1(detail_code="RESOURCE_LIMIT", pid=pid, tid=None, fd=None)
    budget.available_decoded_argv_bytes -= decoded_size


class StrictProcessArgumentsConsumerV1(Protocol):
    """同步借用受保护参数用于启动器分类的内部消费者。"""

    def consume_v1(self, *, words: tuple[str, ...]) -> None:
        """接收原字面词 words 并完成本次分类，无返回，失败交观察者裁决。"""
        ...


class StrictProcessArgumentsV1:
    """由进程观察模块接管，支持一次同步借用的参数缓冲。"""

    __slots__ = ("_raw", "_state", "_pid", "_controls", "_budget", "_owner_lock", "_decoded_size")
    _raw: bytearray | None
    _state: Literal["OPEN", "CLAIMED", "CLOSED"]
    _pid: int
    _controls: _LinuxTaskControls
    _budget: _StrictProcessReadBudgetV1
    _owner_lock: LockType
    _decoded_size: int

    def __new__(cls) -> Self:
        """无输入或返回，直接构造抛 TypeError；实例由模块内部接管缓冲。"""
        raise TypeError("StrictProcessArgumentsV1 requires an internal owner")

    def __repr__(self) -> str:
        """无额外参数，返回固定标记，不抛异常。"""
        return "<StrictProcessArgumentsV1 protected>"

    # 显式保留身份等同性，由 Python 将本类的哈希方法设为 None。
    __eq__ = object.__eq__

    def __getstate__(self) -> NoReturn:
        """无输入或返回，状态导出请求抛 TypeError。"""
        raise TypeError(_ARGV_EXPORT_ERROR)

    def __reduce__(self) -> NoReturn:
        """无输入或返回，序列化与复制请求一律抛 TypeError。"""
        raise TypeError(_ARGV_EXPORT_ERROR)

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> NoReturn:
        """所有序列化或复制协议均无返回，抛 TypeError。"""
        del protocol
        self.__reduce__()

    def _require_claimed(self) -> bytearray:
        """在持锁时返回仍由本次借用持有的缓冲，已关闭则抛固定错误。"""
        if self._state != "CLAIMED" or self._raw is None:
            raise StrictProcessObservationErrorV1(detail_code="ARGV_CLOSED", pid=self._pid, tid=None, fd=None)
        return self._raw

    def _close_locked(self) -> None:
        """在持锁时清除缓冲并释放 live 容量，无返回，不触发外部回调。"""
        if self._raw is not None:
            _strict_erase_arguments(self._raw)
            self._budget.available_live_argv_bytes += len(self._raw)
            self._raw = None
        self._state = "CLOSED"

    def close_v1(self) -> None:
        """无额外参数，幂等关闭和清零，无返回，不触发外部回调。"""
        with self._owner_lock:
            self._close_locked()

    def consume_for_launcher_classification_v1(self, *, consumer: StrictProcessArgumentsConsumerV1) -> None:
        """同步向 consumer 借出一次参数，无返回，控制、状态或回调异常抛固定错误。"""
        claimed = False
        decoded_reserved = False
        collected: list[str] = []
        words: tuple[str, ...] = ()
        try:
            with self._owner_lock:
                if self._state != "OPEN":
                    raise StrictProcessObservationErrorV1(detail_code="ARGV_CLOSED", pid=self._pid, tid=None, fd=None)
                claimed = True
                self._state = "CLAIMED"

            _strict_argument_checkpoint(self._controls, self._pid)
            with self._owner_lock:
                size = len(self._require_claimed())
                _strict_reserve_decoded_arguments(self._budget, self._decoded_size, self._pid)
                decoded_reserved = True

            offset = 0
            while offset < size:
                _strict_argument_checkpoint(self._controls, self._pid)
                with self._owner_lock:
                    raw = self._require_claimed()
                    end = _strict_argument_end(raw, offset, self._pid)
                    collected.append(_strict_decode_argument(raw, offset, end, self._pid))
                    offset = end + 1
            with self._owner_lock:
                self._require_claimed()
                self._close_locked()

            words = tuple(collected)
            collected.clear()
            _strict_argument_checkpoint(self._controls, self._pid)
            try:
                callback_failed = consumer.consume_v1(words=words) is not None
            except BaseException:
                callback_failed = True
        finally:
            words = ()
            collected.clear()
            if claimed:
                with self._owner_lock:
                    self._close_locked()
                    if decoded_reserved:
                        self._budget.available_decoded_argv_bytes += self._decoded_size
            del consumer
        if callback_failed:
            raise StrictProcessObservationErrorV1(
                detail_code="ARGV_CONSUMER_FAILED", pid=self._pid, tid=None, fd=None,
            )
        _strict_argument_checkpoint(self._controls, self._pid)


def _strict_validate_argument_words(
    raw: bytearray, pid: int, controls: _LinuxTaskControls, budget: _StrictProcessReadBudgetV1, owner_lock: LockType,
) -> int:
    """校验合成接管缓冲的词边界和 UTF-8，返回解码预留量，失配抛固定错误。"""
    offset = 0
    count = 0
    while offset < len(raw):
        _strict_argument_checkpoint(controls, pid)
        with owner_lock:
            offset = _strict_argument_end(raw, offset, pid) + 1
            count += 1
            if count > _ARGV_WORD_LIMIT:
                raise StrictProcessObservationErrorV1(detail_code="ARGV_LIMIT", pid=pid, tid=None, fd=None)

    decoded_size = _ARGV_DECODE_SIZE_FACTOR * len(raw) + _ARGV_DECODE_WORD_OVERHEAD * count
    with owner_lock:
        _strict_reserve_decoded_arguments(budget, decoded_size, pid)
    try:
        offset = 0
        while offset < len(raw):
            _strict_argument_checkpoint(controls, pid)
            with owner_lock:
                if budget.remaining_argv_words <= 0:
                    raise StrictProcessObservationErrorV1(detail_code="RESOURCE_LIMIT", pid=pid, tid=None, fd=None)
                end = _strict_argument_end(raw, offset, pid)
                _strict_decode_argument(raw, offset, end, pid)
                budget.remaining_argv_words -= 1
                offset = end + 1
    finally:
        with owner_lock:
            budget.available_decoded_argv_bytes += decoded_size
    return decoded_size


def _take_strict_process_arguments_v1(
    raw: bytearray, *, pid: int, controls: _LinuxTaskControls, budget: _StrictProcessReadBudgetV1, owner_lock: LockType,
) -> StrictProcessArgumentsV1:
    """接管独占的 raw，使用 PID、控制、预算及锁返回参数所有者，失败清零并抛固定错误。"""
    if type(raw) is not bytearray:
        del raw
        raise StrictProcessObservationErrorV1(detail_code="INPUT_INVALID", pid=None, tid=None, fd=None)

    known_pid = pid if type(pid) is int and 1 <= pid <= _LINUX_TASK_MAX_I31 else None
    live_reserved = False
    transferred = False
    try:
        with owner_lock:
            size = len(raw)
            if size > budget.remaining_argv_source_bytes:
                budget.remaining_argv_source_bytes = 0
                raise StrictProcessObservationErrorV1(
                    detail_code="RESOURCE_LIMIT", pid=known_pid, tid=None, fd=None,
                )
            budget.remaining_argv_source_bytes -= size
            if size > _ARGV_READ_LIMIT:
                raise StrictProcessObservationErrorV1(detail_code="ARGV_LIMIT", pid=known_pid, tid=None, fd=None)
            if size > budget.available_live_argv_bytes:
                raise StrictProcessObservationErrorV1(
                    detail_code="RESOURCE_LIMIT", pid=known_pid, tid=None, fd=None,
                )
            budget.available_live_argv_bytes -= size
            live_reserved = True
            if (
                known_pid is None
                or type(controls) is not _LinuxTaskControls
                or type(controls.deadline_monotonic_ns) is not int
                or not 1 <= controls.deadline_monotonic_ns <= _LINUX_TASK_MAX_I64
                or type(controls.expected_monotonic_epoch_identity_sha256) is not str
                or _LINUX_TASK_EPOCH.fullmatch(controls.expected_monotonic_epoch_identity_sha256) is None
            ):
                raise StrictProcessObservationErrorV1(
                    detail_code="INPUT_INVALID", pid=known_pid, tid=None, fd=None,
                )
            if not raw or raw[-1] != 0:
                raise StrictProcessObservationErrorV1(
                    detail_code="ARGV_SOURCE_UNPROVEN", pid=known_pid, tid=None, fd=None,
                )

        _strict_argument_checkpoint(controls, pid)
        decoded_size = _strict_validate_argument_words(raw, pid, controls, budget, owner_lock)
        _strict_argument_checkpoint(controls, pid)
        arguments = object.__new__(StrictProcessArgumentsV1)
        arguments._raw = raw
        arguments._state = "OPEN"
        arguments._pid = pid
        arguments._controls = controls
        arguments._budget = budget
        arguments._owner_lock = owner_lock
        arguments._decoded_size = decoded_size
        transferred = True
        return arguments
    finally:
        if not transferred:
            with owner_lock:
                _strict_erase_arguments(raw)
                if live_reserved:
                    budget.available_live_argv_bytes += len(raw)


# F0 P3 的单目标 Linux 元数据沿用上述逐线程采样和公共持有范围。
_LINUX_METADATA_HELD_FDS = 32
_LINUX_METADATA_BOOT_ID_LIMIT = 128
_LINUX_METADATA_SELF_LINK_LIMIT = 64
_LINUX_METADATA_PATH_LIMIT = 4096
_LINUX_METADATA_NSFS_MAGIC = 0x6E736673
_LINUX_METADATA_O_PATH = 0o10000000
_LINUX_METADATA_BOOT_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\n")
_LINUX_METADATA_TIME_LINK = re.compile(rb"time:\[([1-9][0-9]{0,19})\]")
_LINUX_METADATA_VIEW_FIELDS = frozenset({b"Pid", b"Tgid", b"NSpid", b"NStgid"})
_LinuxMetadataMagic = Literal["cwd", "exe", "time"]
_LinuxMetadataLink = Literal["self", "thread-self", "cwd", "exe", "time"]
_LinuxExecutableArchitecture = Literal["ARM64", "X86_64"]
_LINUX_EXECUTABLE_FILE_LIMIT = 128 * _MIB
_LINUX_EXECUTABLE_READ_BLOCK = 64 * 1024
_LINUX_EXECUTABLE_ELF_HEADER = Struct("<16sHHIQQQIHHHHHH")
_LINUX_EXECUTABLE_ELF_IDENT = b"\x7fELF\x02\x01\x01"
_LINUX_EXECUTABLE_ELF_TYPES = (2, 3)  # ET_EXEC, ET_DYN
_LINUX_EXECUTABLE_ELF_VERSION = 1
_LINUX_EXECUTABLE_PROGRAM_HEADER_SIZE = 56
_LINUX_EXECUTABLE_ELF_PN_XNUM = 0xffff
_LINUX_EXECUTABLE_ELF_MACHINES: dict[int, _LinuxExecutableArchitecture] = {183: "ARM64", 62: "X86_64"}
_LINUX_PROC_FAILURES: tuple[_LinuxTaskCode, ...] = ("PROCFS_UNVERIFIED",)
_LINUX_PID_FAILURES: tuple[_LinuxTaskCode, ...] = (
    "PROCFS_UNVERIFIED", "PROCFS_DRIFT", "TASK_ROSTER_UNPROVEN", "CREDENTIALS_UNPROVEN",
)
_LINUX_TIME_FAILURES: tuple[_LinuxTaskCode, ...] = ("PROCFS_UNVERIFIED", "PROCFS_DOMAIN_UNPROVEN")


@dataclass(frozen=True, slots=True)
class _LinuxMetadataControls:
    """保留 Linux 采样检查时序并使用已验收的进程错误转换。"""

    controls: _LinuxTaskControls
    pid: int | None

    def check(self) -> None:
        """无参数及返回值，控制状态无效时抛固定进程观察错误。"""
        _strict_argument_checkpoint(self.controls, self.pid)


@dataclass(frozen=True, slots=True)
class _LinuxMetadataView:
    """原生启动时间投影所依赖的 boot 和观察者时间命名空间。"""

    boot_id: str
    time_namespace: tuple[int, int]
    boot_time: int
    ticks_per_second: int


@dataclass(frozen=True, slots=True)
class _LinuxMetadataRound:
    """经同一次 held 范围读取的单轮进程元数据。"""

    view: _LinuxMetadataView
    target: _LinuxTaskRow
    parent: _LinuxTaskRow
    target_create_time_ieee754_hex: str
    parent_create_time_ieee754_hex: str
    cwd_vnode: _LinuxTaskIdentity
    cwd_hint_sha256: str = field(repr=False)
    executable_vnode: _LinuxTaskIdentity
    executable_full_bytes_sha256: str = field(repr=False)
    executable_architecture: _LinuxExecutableArchitecture


_LINUX_BOOT_IDENTITY_DOMAIN = b"DAYU_F0_CORE_PROCESS_BOOT_V1"
_LINUX_START_IDENTITY_DOMAIN = b"DAYU_F0_CORE_PROCESS_START_V1"
_LINUX_START_TICK_PREFIX = "LINUX_TICKS:"
_LINUX_START_TICK_DECIMAL = re.compile(r"0|[1-9][0-9]{0,19}")
_LINUX_START_TIME_HEX = re.compile(r"0x[01]\.[0-9a-f]{13}p[+-](?:0|[1-9][0-9]{0,3})")
_LINUX_START_TIME_HEX_MAX = 23
_LINUX_START_BOOT_TEXT_SIZE = 36
_LINUX_START_BOOT_BODY_SIZE = 80
_LINUX_START_BODY_FIXED_SIZE = 147  # START 仅另计 PID 十进制和时间 hex 的长度。
_LINUX_START_GRAPH_NODES = 6 + 5 + 2 * 9  # 样本与 DTO、BOOT、目标及父进程 START。
_LINUX_START_RETAINED_FIXED_SIZE = 2 * (5 + 64 + 64 + len(_LINUX_START_TICK_PREFIX))
_STRICT_PROCESS_IDENTITY_INVALID = "STRICT_PROCESS_IDENTITY_INVALID"


def _strict_process_id_valid(value: int | None) -> bool:
    """核对一个 value 是否为精确 U32 凭据，返回布尔，无异常转换。"""
    return type(value) is int and 0 <= value <= _LINUX_TASK_MAX_U32


def _strict_process_time_hex_valid(text: str) -> bool:
    """先验证 text 的有界语法，再核对 IEEE754 规范表示，坏值返回 False。"""
    if (
        type(text) is not str or not 1 <= len(text) <= _LINUX_START_TIME_HEX_MAX
        or _LINUX_START_TIME_HEX.fullmatch(text) is None
    ):
        return False
    try:
        value = float.fromhex(text)
    except (ValueError, OverflowError):
        return False
    return math.isfinite(value) and value > 0.0 and value.hex() == text


def _strict_linux_ticks_token_valid(token: str) -> bool:
    """检查 token 的规范 Linux U64 整数表示，坏值返回 False，无原生读取。"""
    prefix = _LINUX_START_TICK_PREFIX
    if type(token) is not str or not len(prefix) < len(token) <= len(prefix) + 20 or not token.startswith(prefix):
        return False
    decimal = token[len(prefix):]
    return _LINUX_START_TICK_DECIMAL.fullmatch(decimal) is not None and int(decimal) <= _LINUX_TASK_MAX_U64


@dataclass(frozen=True, slots=True, kw_only=True)
class StrictProcessCredentialsV1:
    """精确保留同一任务的真实、有效、保存及文件系统凭据。"""

    real_uid: int
    effective_uid: int
    saved_uid: int
    fs_uid: int | None
    real_gid: int
    effective_gid: int
    saved_gid: int
    fs_gid: int | None

    def __post_init__(self) -> None:
        """校验所有凭据及可空 FS 对，无参数和返回值，非法值抛固定 ValueError。"""
        ordinary = (self.real_uid, self.effective_uid, self.saved_uid, self.real_gid, self.effective_gid, self.saved_gid)
        has_filesystem_ids = self.fs_uid is not None or self.fs_gid is not None
        if not all(map(_strict_process_id_valid, ordinary)) or (
            has_filesystem_ids and not all(map(_strict_process_id_valid, (self.fs_uid, self.fs_gid)))
        ):
            raise ValueError(_STRICT_PROCESS_IDENTITY_INVALID)


@dataclass(frozen=True, slots=True, kw_only=True)
class StrictProcessStartIdentityV1:
    """同一 boot 内的进程启动投影，保留独立 Linux 原生 tick。"""

    os_family: Literal["MACOS", "LINUX"]
    boot_identity_sha256: str = field(repr=False)
    pid: int
    create_time_ieee754_hex: str = field(repr=False)
    kernel_start_token: str = field(repr=False)
    process_start_identity_sha256: str = field(repr=False)

    def __post_init__(self) -> None:
        """检查字段的规范 Linux 值，无参数和返回值，非法值抛固定 ValueError。"""
        hashes = (self.boot_identity_sha256, self.process_start_identity_sha256)
        if (
            type(self.os_family) is not str or self.os_family != "LINUX"
            or type(self.pid) is not int or not 1 <= self.pid <= _LINUX_TASK_MAX_I31
            or not all(type(value) is str and _LINUX_TASK_EPOCH.fullmatch(value) is not None for value in hashes)
            or not _strict_process_time_hex_valid(self.create_time_ieee754_hex)
            or not _strict_linux_ticks_token_valid(self.kernel_start_token)
        ):
            raise ValueError(_STRICT_PROCESS_IDENTITY_INVALID)


@dataclass(frozen=True, slots=True, kw_only=True)
class StrictProcessParentIdentityV1:
    """同一被验证父进程的启动身份和完整凭据。"""

    start: StrictProcessStartIdentityV1
    credentials: StrictProcessCredentialsV1

    def __post_init__(self) -> None:
        """核对嵌套值类型，无参数和返回值，非法类型抛固定 ValueError。"""
        if type(self.start) is not StrictProcessStartIdentityV1 or type(self.credentials) is not StrictProcessCredentialsV1:
            raise ValueError(_STRICT_PROCESS_IDENTITY_INVALID)


@dataclass(frozen=True, slots=True)
class _LinuxProcessMetadataSample:
    """双轮匹配的元数据、可证明的 cwd 路径及共享逐线程证据。"""

    metadata: _LinuxMetadataRound
    cwd_path: Path | None = field(repr=False)
    task_source: _LinuxTaskSample
    start: StrictProcessStartIdentityV1 = field(repr=False)
    credentials: StrictProcessCredentialsV1 = field(repr=False)
    parent: StrictProcessParentIdentityV1 = field(repr=False)


@dataclass(frozen=True, slots=True)
class _LinuxMetadataObserver:
    """依同一原生 PID/TID 视图登记的观察者和时间命名空间。"""

    pid: int
    tid: int
    info: int
    ns: int
    mount_id: int
    view: _LinuxMetadataView
    fds: int


@contextmanager
def _linux_reclassify_proc(
    replacement: _LinuxTaskCode, *, eligible: tuple[_LinuxTaskCode, ...] = _LINUX_PROC_FAILURES,
    enabled: bool = True,
) -> Iterator[None]:
    """仅将 eligible 的 proc 失证转换为 replacement，控制、限额和清理错误原样传播。"""
    try:
        yield
    except _LinuxTaskSourceError as error:
        if not enabled or error.code not in eligible:
            raise
    else:
        return
    raise _LinuxTaskSourceError(replacement)


@lru_cache(maxsize=1)
def _linux_metadata_libc() -> ctypes.CDLL:
    """绑定元数据专用的 readlinkat，返回原生库，缺失符号时抛原错误。"""
    lib = _linux_libc()
    lib.readlinkat.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t)
    lib.readlinkat.restype = ctypes.c_ssize_t
    return lib


def _linux_metadata_profile(controls: _LinuxCheckpoint) -> None:
    """校验 Linux 资料读取所需 ABI，无返回，失败抛 ABI_UNSUPPORTED。"""
    _linux_profile(controls)
    # os 只在 Linux 构建暴露 O_PATH，读取平台属性以核对本原生 ABI。
    flags = getattr(os, "O_PATH", None)
    try:
        _linux_metadata_libc()
    except (AttributeError, OSError):
        flags = None
    controls.check()
    if type(flags) is not int or flags != _LINUX_METADATA_O_PATH:
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")


def _linux_metadata_readlink(link_fd: int, buffer: ctypes.Array[ctypes.c_char]) -> int:
    """读取 link_fd 的空路径链接至 buffer，返回长度，失败抛原生错误。"""
    size = int(_linux_metadata_libc().readlinkat(link_fd, b"", buffer, len(buffer)))
    if size < 0:
        raise OSError(ctypes.get_errno(), "readlinkat")
    return size


def _linux_metadata_hint(
    link_fd: int, controls: _LinuxCheckpoint, code: _LinuxTaskCode, limit: int,
) -> bytes:
    """返回最多 limit 字节的 held link 提示，空结果或超限抛固定错误。"""
    buffer = ctypes.create_string_buffer(limit + 1)
    size = _linux_native(controls, partial(_linux_metadata_readlink, link_fd, buffer), code=code)
    if size > limit:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    if size <= 0:
        raise _LinuxTaskSourceError(code)
    return buffer.raw[:size]


def _linux_metadata_hold_link(
    handles: list[int], directory: int, name: _LinuxMetadataLink | int,
    controls: _LinuxCheckpoint, code: _LinuxTaskCode, *, mismatch_code: _LinuxTaskCode | None = None,
) -> tuple[int, tuple[int, int, int]]:
    """从 directory 登记固定链接或本次 held FD 的数字链接，返回 FD 和身份，失证时抛固定码。"""
    if isinstance(name, int):
        if type(name) is not int or not 0 <= name <= _LINUX_TASK_MAX_I31:
            raise _LinuxTaskSourceError(code)
        component = str(name)
    elif type(name) is str and name in ("self", "thread-self", "cwd", "exe", "time"):
        component = name
    else:
        raise _LinuxTaskSourceError(code)
    flags = _LINUX_METADATA_O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = _linux_native(
        controls, partial(_linux_openat2, directory, component, flags), code=code,
        register=handles.append, flavor="openat2",
    )
    info = _linux_native(controls, partial(os.fstat, fd), code=code)
    if not stat.S_ISLNK(info.st_mode):
        raise _LinuxTaskSourceError(mismatch_code or code)
    _linux_require_fs_type(fd, controls, _LINUX_TASK_PROC_SUPER_MAGIC, mismatch_code or code)
    return fd, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))


def _linux_hold_magic_target(
    handles: list[int], directory: int, name: _LinuxMetadataMagic, controls: _LinuxCheckpoint,
    code: _LinuxTaskCode, *, hint_limit: int | None = None,
) -> tuple[int, os.stat_result, bytes]:
    """验证 magic 源并持有 O_PATH 目标，返回身份及可选提示，失证抛固定错误。"""
    with _linux_reclassify_proc(code), _linux_holding() as links:
        first, identity = _linux_metadata_hold_link(links, directory, name, controls, code)
        hint = b"" if hint_limit is None else _linux_metadata_hint(first, controls, code, hint_limit)
        # 只跟随本模块固定的内核 magic 分量，目标 FD 没有读文件内容的权限。
        target = _linux_native(
            controls, partial(os.open, name, _LINUX_METADATA_O_PATH | os.O_CLOEXEC, dir_fd=directory),
            code=code, register=handles.append,
        )
        target_info = _linux_native(controls, partial(os.fstat, target), code=code)
        _, fresh = _linux_metadata_hold_link(links, directory, name, controls, code)
        if fresh != identity:
            raise _LinuxTaskSourceError(code)
    return target, target_info, hint


def _linux_verify_pid_view_status(data: bytes, *, pid: int, tid: int) -> None:
    """核对 status 的四个单值本域标识，无返回，缺失或跨域时拒绝。"""
    code = "PROCFS_DOMAIN_UNPROVEN"
    values = _linux_fields(data, _LINUX_METADATA_VIEW_FIELDS, code)
    for name, expected in ((b"Pid", tid), (b"Tgid", pid), (b"NSpid", tid), (b"NStgid", pid)):
        if _linux_one_number(values[name], 1, _LINUX_TASK_MAX_I31, code) != expected:
            raise _LinuxTaskSourceError(code)


def _linux_observer_witness(
    handles: list[int], root: int, pid: int, tid: int, controls: _LinuxCheckpoint,
) -> int:
    """证明 root 对齐真实观察者，返回已登记的 TID 目录，失证时拒绝。"""
    code = "PROCFS_DOMAIN_UNPROVEN"
    pid_text = str(pid).encode("ascii")
    tid_text = str(tid).encode("ascii")
    with _linux_reclassify_proc(code), _linux_holding() as links:
        self_link, _ = _linux_metadata_hold_link(links, root, "self", controls, code)
        thread_link, _ = _linux_metadata_hold_link(links, root, "thread-self", controls, code)
        if (
            _linux_metadata_hint(self_link, controls, code, _LINUX_METADATA_SELF_LINK_LIMIT) != pid_text
            or _linux_metadata_hint(thread_link, controls, code, _LINUX_METADATA_SELF_LINK_LIMIT)
            != pid_text + b"/task/" + tid_text
        ):
            raise _LinuxTaskSourceError(code)

        # 真实目录仍从同一根按数字分量打开，不把见证读出的文字当作路径。
        leader, _ = _linux_open_proc_slot(links, root, str(pid), controls, directory=True, code=code)
        _linux_verify_pid_view_status(_linux_read_at(leader, "status", controls, code=code), pid=pid, tid=pid)
        tasks, _ = _linux_open_proc_slot(links, leader, "task", controls, directory=True, code=code)
        thread, _ = _linux_open_proc_slot(handles, tasks, str(tid), controls, directory=True, code=code)
        _linux_verify_pid_view_status(_linux_read_at(thread, "status", controls, code=code), pid=pid, tid=tid)
    return thread


def _linux_parse_boot_id(data: bytes) -> str:
    """返回 data 中严格原生 UUID，非预期格式或大小时抛固定错误。"""
    if len(data) > _LINUX_METADATA_BOOT_ID_LIMIT:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    if _LINUX_METADATA_BOOT_ID.fullmatch(data) is None:
        raise _LinuxTaskSourceError("BOOT_UNPROVEN")
    return data[:-1].decode("ascii")


def _linux_parse_boot_time(data: bytes) -> int:
    """返回 stat 中唯一规范 btime 值，大小、格式或记录不合时抛固定错误。"""
    if len(data) > _LINUX_TASK_METADATA_LIMIT:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    clock: int | None = None
    code = "BOOT_UNPROVEN"
    if not data.endswith(b"\n"):
        raise _LinuxTaskSourceError(code)
    for line in data.split(b"\n"):
        if line.split(maxsplit=1)[:1] != [b"btime"]:
            continue
        if clock is not None or not line.startswith(b"btime "):
            raise _LinuxTaskSourceError(code)
        clock = _linux_decimal(line[len(b"btime "):], 1, _LINUX_TASK_MAX_I64, code)
    if clock is None:
        raise _LinuxTaskSourceError(code)
    return clock


def _linux_metadata_hz() -> int:
    """返回原生 SC_CLK_TCK，不能查询时抛原生错误供统一转换。"""
    try:
        return os.sysconf("SC_CLK_TCK")
    except ValueError:
        pass
    raise OSError(errno.EINVAL, "sysconf")


def _linux_metadata_boot_id(root: int, controls: _LinuxCheckpoint) -> str:
    """从本轮已持 procfs 读取并验证规范 boot UUID。

    Args:
        root: 本次观察已核的 procfs 根 FD。
        controls: 同次原生操作的控制检查。
    Returns:
        内核原小写 UUID 文本，不含 LF。
    Raises:
        _LinuxTaskSourceError: 路径、限制或原 UUID 不可信。
    """
    code = "BOOT_UNPROVEN"
    with _linux_reclassify_proc(code), _linux_holding() as fds:
        directory = root
        for name in ("sys", "kernel", "random"):
            directory, _ = _linux_open_proc_component(fds, directory, name, controls, directory=True, code=code)
        leaf, _ = _linux_open_proc_component(fds, directory, "boot_id", controls, directory=False, code=code)
        return _linux_parse_boot_id(_linux_read_bounded(leaf, _LINUX_METADATA_BOOT_ID_LIMIT, controls, code))


def _linux_metadata_boot_view(
    root: int, namespace: tuple[int, int], controls: _LinuxCheckpoint,
) -> _LinuxMetadataView:
    """从 root 取得同轮启动和 tick 参数，返回完整视图，失证时抛固定错误。"""
    code = "BOOT_UNPROVEN"
    boot_id = _linux_metadata_boot_id(root, controls)
    with _linux_reclassify_proc(code):
        btime = _linux_parse_boot_time(_linux_read_at(root, "stat", controls, code=code))
    hz = _linux_native(controls, _linux_metadata_hz, code=code)
    if type(hz) is not int or not 1 <= hz <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError(code)
    return _LinuxMetadataView(boot_id, namespace, btime, hz)


def _linux_metadata_time_namespace(
    fds: list[int], ns: int, tid: int, controls: _LinuxCheckpoint, *, code: _LinuxTaskCode,
) -> tuple[int, int]:
    """登记当前 TID 的 nsfs 对象，返回 dev/inode 对，失证时抛出 code。"""
    if _linux_native(controls, threading.get_native_id, code=code) != tid:
        raise _LinuxTaskSourceError(code)
    target, info, hint = _linux_hold_magic_target(
        fds, ns, "time", controls, code, hint_limit=_LINUX_METADATA_SELF_LINK_LIMIT,
    )
    _linux_require_fs_type(target, controls, _LINUX_METADATA_NSFS_MAGIC, code)
    match = _LINUX_METADATA_TIME_LINK.fullmatch(hint)
    if match is None or _linux_decimal(match[1], 1, _LINUX_TASK_MAX_U64, code) != info.st_ino:
        raise _LinuxTaskSourceError(code)
    return info.st_dev, info.st_ino


def _linux_compare_metadata_view(before: _LinuxMetadataView, after: _LinuxMetadataView) -> None:
    """比较两轮时间视图，无返回值，命名空间漂移优先于启动数据漂移。"""
    if before.time_namespace != after.time_namespace:
        raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")
    if before != after:
        raise _LinuxTaskSourceError("BOOT_DRIFT")


def _linux_proc_mount_id(
    root: int, observer_fdinfo: int, controls: _LinuxCheckpoint, *, code: _LinuxTaskCode,
) -> int:
    """用已证观察线程的 fdinfo 核根 FD 对应的真实挂载。

    Args:
        root: 持续打开的 procfs 根 FD。
        observer_fdinfo: 已核观察线程的 fdinfo 目录 FD。
        controls: 同次原生操作的控制检查。
        code: 当前观察位置的固定失败码。
    Returns:
        正的原生 u64 挂载 ID。
    Raises:
        _LinuxTaskSourceError: fdinfo 读取、字段或挂载身份不合法。
    """
    data = _linux_read_at(observer_fdinfo, str(root), controls, code=code)
    field = _linux_fields(data, frozenset({b"mnt_id"}), code)[b"mnt_id"]
    return _linux_one_number(field, 1, _LINUX_TASK_MAX_U64, code)


def _linux_open_metadata_observer(
    handles: list[int], root: int, pid: int, controls: _LinuxCheckpoint, *,
    before: _LinuxMetadataObserver | None = None,
) -> _LinuxMetadataObserver:
    """登记同域观察者及初始或复验时间对象，返回其私有视图，失证时拒绝。"""
    code = "PROCFS_DOMAIN_UNPROVEN" if before is None else "PROCFS_DRIFT"
    root_failures: tuple[_LinuxTaskCode, ...] = ("PROCFS_DOMAIN_UNPROVEN", "PROCFS_UNVERIFIED")
    tid = _linux_native(controls, threading.get_native_id, code=code)
    if type(tid) is not int or not 1 <= tid <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError(code)
    if before is not None and tid != before.tid:
        raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")
    with _linux_reclassify_proc(code, eligible=root_failures):
        thread = _linux_observer_witness(handles, root, pid, tid, controls)
        fds, _ = _linux_open_proc_slot(handles, thread, "fd", controls, directory=True, code=code)
        info, _ = _linux_open_proc_slot(handles, thread, "fdinfo", controls, directory=True, code=code)
        mnt_id = _linux_proc_mount_id(root, info, controls, code=code)
        if before is not None and mnt_id != before.mount_id:
            raise _LinuxTaskSourceError("PROCFS_DRIFT")
    ns_code = "PROCFS_DOMAIN_UNPROVEN" if before is None else "CLOCK_EPOCH_DRIFT"
    with _linux_reclassify_proc(ns_code, eligible=_LINUX_TIME_FAILURES):
        ns, _ = _linux_open_proc_component(handles, thread, "ns", controls, directory=True, code=ns_code)
        ns_identity = _linux_metadata_time_namespace(handles, ns, tid, controls, code=ns_code)
    if before is not None and ns_identity != before.view.time_namespace:
        raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")
    view = _linux_metadata_boot_view(root, ns_identity, controls)
    if before is not None:
        _linux_compare_metadata_view(before.view, view)
    return _LinuxMetadataObserver(pid, tid, info, ns, mnt_id, view, fds)


_LINUX_HOST_STORE_ZERO_OFFSETS = b"monotonic           0         0\nboottime            0         0\n"
_HOST_STORE_WRITER_CLOCK_UNPROVEN = "HOST_STORE_WRITER_CLOCK_UNPROVEN"


class _LinuxHostStoreClockSourceError(RuntimeError):
    """表示本次原生时钟来源无法证明。"""


@dataclass(frozen=True, slots=True)
class _LinuxHostStoreClockCheckpoint:
    """仅在当前调用中绑定真实 leader 的 PID 和 TID。"""

    leader: int

    def check(self) -> None:
        """复核此时仍由初始进程的同一实际 leader 采样。

        Args:
            无。
        Returns:
            无。
        Raises:
            _LinuxTaskSourceError: 进程或执行线程发生变化。
        """
        if os.getpid() != self.leader or threading.get_native_id() != self.leader:
            raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")


@dataclass(frozen=True, slots=True)
class _LinuxHostStoreClockView:
    """一次持有期间可比较的挂载、时间命名空间和原 boot。"""

    mount_id: int
    time_namespace: tuple[int, int]
    boot_id: bytes = field(repr=False)


def _linux_host_store_clock_view(
    handles: list[int], root: int, controls: _LinuxHostStoreClockCheckpoint,
) -> _LinuxHostStoreClockView:
    """证明本次 clock 输入属于指定根和同一 live leader。

    Args:
        handles: 本次采样拥有的 FD 清单，根和 ns 继续持有。
        root: 原或独立新开的已核 procfs 根。
        controls: 同一次调用中的真实 leader 检查。
    Returns:
        禁止偏移后的 mount、namespace 和 UUID16。
    Raises:
        _LinuxTaskSourceError: 任一身份、原生读取或偏移未证。
    """
    code = "PROCFS_DOMAIN_UNPROVEN"
    pid = controls.leader
    thread = _linux_observer_witness(handles, root, pid, pid, controls)
    with _linux_holding() as temporary:
        info, _ = _linux_open_proc_slot(temporary, thread, "fdinfo", controls, directory=True, code=code)
        mount_id = _linux_proc_mount_id(root, info, controls, code=code)
        ns, _ = _linux_open_proc_component(temporary, thread, "ns", controls, directory=True, code=code)
        namespace = _linux_metadata_time_namespace(handles, ns, pid, controls, code=code)
        process, _ = _linux_open_proc_slot(temporary, root, str(pid), controls, directory=True, code=code)
        offsets, _ = _linux_open_proc_component(temporary, process, "timens_offsets", controls, directory=False, code=code)
        if _linux_read_bounded(offsets, len(_LINUX_HOST_STORE_ZERO_OFFSETS), controls, code) != _LINUX_HOST_STORE_ZERO_OFFSETS:
            raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")
    boot_id = UUID(_linux_metadata_boot_id(root, controls)).bytes
    if boot_id == bytes(16):
        raise _LinuxTaskSourceError("BOOT_UNPROVEN")
    return _LinuxHostStoreClockView(mount_id, namespace, boot_id)


def _sample_linux_host_store_clock_v1() -> tuple[bytes, int, int]:
    """采样 Linux ARM64 实际 leader 所在的同一内核时钟坐标。

    Args:
        无。
    Returns:
        原 OS UUID16、UTC ns、单调 ns，只在全部关闭与复验后交付。
    Raises:
        _LinuxHostStoreClockSourceError: 原生来源、身份或时钟无法证明。
    """
    try:
        pid = os.getpid()
        if (
            sys.platform != "linux" or os.uname().machine != "aarch64" or os.geteuid() <= 0
            or type(pid) is not int or not 1 <= pid <= _LINUX_TASK_MAX_I31
        ):
            raise _LinuxTaskSourceError("PROCFS_DOMAIN_UNPROVEN")
        controls = _LinuxHostStoreClockCheckpoint(pid)
        controls.check()
        _linux_metadata_profile(controls)
        with _linux_holding() as handles:
            original, identity = _linux_proc_root(handles, controls)
            observed = _linux_host_store_clock_view(handles, original, controls)
            utc = _linux_native(controls, partial(time.clock_gettime_ns, time.CLOCK_REALTIME), code="CLOCK_INVALID")
            mono = _linux_native(controls, partial(time.clock_gettime_ns, time.CLOCK_MONOTONIC), code="CLOCK_INVALID")
            retained = _linux_require_procfs(original, controls, directory=True)
            if (retained.st_dev, retained.st_ino) != identity:
                raise _LinuxTaskSourceError("PROCFS_DRIFT")
            if _linux_host_store_clock_view(handles, original, controls) != observed:
                raise _LinuxTaskSourceError("CLOCK_EPOCH_DRIFT")
            fresh, fresh_identity = _linux_proc_root(handles, controls)
            if fresh_identity != identity or _linux_host_store_clock_view(handles, fresh, controls) != observed:
                raise _LinuxTaskSourceError("PROCFS_DRIFT")
        controls.check()
    except (_LinuxTaskSourceError, OSError, OverflowError, ValueError):
        raise _LinuxHostStoreClockSourceError(_HOST_STORE_WRITER_CLOCK_UNPROVEN) from None
    return observed.boot_id, utc, mono


def _linux_cwd_text(raw: bytes) -> str | None:
    """仅返回 raw 的规范字面绝对路径，否则返回 None，不抛解码异常。"""
    if not 1 <= len(raw) <= _LINUX_METADATA_PATH_LIMIT:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if (
        not text.startswith("/")
        or not unicodedata.is_normalized("NFC", text)
        or any(unicodedata.category(char) in ("Cc", "Cf") for char in text)
        or (text != "/" and any(part in ("", ".", "..") for part in text[1:].split("/")))
    ):
        return None
    return text


def _linux_prove_cwd_path(raw: bytes, target: os.stat_result, controls: _LinuxCheckpoint) -> str | None:
    """从独立根逐字面分量确认 raw 指向 target，不能确认返回 None，控制或清理错误仍抛出。"""
    if target.st_nlink == 0:
        return None
    text = _linux_cwd_text(raw)
    if text is None:
        return None
    code = "CWD_UNPROVEN"
    flags = _LINUX_METADATA_O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC
    with _linux_holding() as fds:
        try:
            current = _linux_native(controls, partial(os.open, "/", flags), code=code, register=fds.append)
            for part in (() if raw == b"/" else raw[1:].split(b"/")):
                current = _linux_native(
                    controls, partial(_linux_openat2_bytes, current, part, flags), code=code,
                    register=fds.append, flavor="openat2",
                )
                _linux_close_all([fds.pop(0)], primary_failure=False)
            found = _linux_native(controls, partial(os.fstat, current), code=code)
        except _LinuxTaskSourceError as error:
            # 在持有范围内处理可选路径失证，让关闭错误仍可向上传播。
            if error.code in ("CWD_UNPROVEN", "PROCFS_UNVERIFIED"):
                return None
            raise
    if stat.S_ISDIR(found.st_mode) and (found.st_dev, found.st_ino) == (target.st_dev, target.st_ino):
        return text
    return None


def _linux_retain_cwd(text: str | None, budget: _StrictProcessReadBudgetV1) -> Path | None:
    """扣一次已证明文字的 UTF-8 限额并返回 Path，超额时拒绝且不分配结果。"""
    if text is None:
        return None
    size = len(text.encode("utf-8"))
    if budget.remaining_retained_metadata_bytes < size:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    budget.remaining_retained_metadata_bytes -= size
    return Path(text)


def _linux_metadata_cwd(
    target: int, controls: _LinuxCheckpoint,
) -> tuple[_LinuxTaskIdentity, str, str | None]:
    """读取内核 cwd vnode 及可独立确认的提示，返回身份、摘要、文字，失证时抛固定错误。"""
    code = "CWD_UNPROVEN"
    with _linux_holding() as fds:
        _, info, raw = _linux_hold_magic_target(
            fds, target, "cwd", controls, code, hint_limit=_LINUX_METADATA_PATH_LIMIT,
        )
        if not stat.S_ISDIR(info.st_mode):
            raise _LinuxTaskSourceError(code)
        return _linux_stat_identity(info), hashlib.sha256(raw).hexdigest(), _linux_prove_cwd_path(raw, info, controls)


def _linux_executable_elf_architecture(header: bytes | bytearray, size: int) -> _LinuxExecutableArchitecture:
    """按已证文件 size 校验 ELF64 header，返回其机器架构，格式不符抛 EXE_UNSAFE。"""
    layout = _LINUX_EXECUTABLE_ELF_HEADER
    if len(header) != layout.size:
        raise _LinuxTaskSourceError("EXE_UNSAFE")
    ident, kind, machine, version, _, phoff, _, _, ehsize, phentsize, phnum, _, _, _ = layout.unpack(header)
    architecture = _LINUX_EXECUTABLE_ELF_MACHINES.get(machine)
    if (
        not ident.startswith(_LINUX_EXECUTABLE_ELF_IDENT)
        or kind not in _LINUX_EXECUTABLE_ELF_TYPES
        or version != _LINUX_EXECUTABLE_ELF_VERSION
        or ehsize != layout.size
        or phentsize != _LINUX_EXECUTABLE_PROGRAM_HEADER_SIZE
        or not 1 <= phnum < _LINUX_EXECUTABLE_ELF_PN_XNUM
        or phoff < layout.size
        or phoff + phentsize * phnum > size
        or architecture is None
    ):
        raise _LinuxTaskSourceError("EXE_UNSAFE")
    return architecture


def _linux_debit_executable_read(budget: _StrictProcessReadBudgetV1, block: bytes) -> None:
    """将实际返回的 block 字节数扣入本次 budget，无返回或异常转换。"""
    budget.remaining_executable_bytes -= len(block)


def _linux_read_executable(
    fd: int, size: int, controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
) -> tuple[str, _LinuxExecutableArchitecture]:
    """受 controls 和共享 budget 约束读取已证 fd 的 size 字节，返回摘要和架构，失证抛固定错误。"""
    header_size = _LINUX_EXECUTABLE_ELF_HEADER.size
    if size < header_size:
        raise _LinuxTaskSourceError("EXE_UNSAFE")
    if size > _LINUX_EXECUTABLE_FILE_LIMIT or size > budget.remaining_executable_bytes:
        raise _LinuxTaskSourceError("EXE_LIMIT")

    debit = partial(_linux_debit_executable_read, budget)
    header = bytearray()
    digest = hashlib.sha256()
    architecture = None
    remaining_size = size
    while remaining_size:
        # 解析完已证明的 ELF 头之前，只读取头部尚缺的字节。
        block_size = header_size - len(header) if architecture is None else _LINUX_EXECUTABLE_READ_BLOCK
        request = min(remaining_size, budget.remaining_executable_bytes, block_size)
        if request <= 0:
            raise _LinuxTaskSourceError("EXE_LIMIT")
        block = _linux_native(controls, partial(os.read, fd, request), code="EXE_UNPROVEN", register=debit)
        if not block:
            raise _LinuxTaskSourceError("EXE_SOURCE_MISMATCH")
        digest.update(block)
        remaining_size -= len(block)
        if architecture is None:
            header.extend(block)
            if len(header) == header_size:
                architecture = _linux_executable_elf_architecture(header, size)
                if architecture != "ARM64":  # _linux_metadata_profile 仅允许当前 aarch64 观察 ABI。
                    raise _LinuxTaskSourceError("EXE_UNSAFE")
    assert architecture is not None
    return digest.hexdigest(), architecture


def _linux_hold_executable(
    handles: list[int], target: int, controls: _LinuxCheckpoint, *, expected: _LinuxTaskIdentity | None,
) -> tuple[int, os.stat_result]:
    """从 held target 登记 exe O_PATH 并核对 expected，返回 FD 和 stat，失证抛固定错误。"""
    code = "EXE_UNPROVEN" if expected is None else "EXE_SOURCE_MISMATCH"
    held_fd, info, _ = _linux_hold_magic_target(handles, target, "exe", controls, code)
    if expected is not None and _linux_stat_identity(info) != expected:
        raise _LinuxTaskSourceError("EXE_SOURCE_MISMATCH")
    if not stat.S_ISREG(info.st_mode):
        raise _LinuxTaskSourceError("EXE_UNSAFE")
    return held_fd, info


def _linux_check_executable_fds(
    held_fd: int, reader: int, expected: _LinuxTaskIdentity, controls: _LinuxCheckpoint,
) -> None:
    """核对 held_fd 与 reader 同为 expected 的原始普通文件，无返回，变化抛固定错误。"""
    code = "EXE_SOURCE_MISMATCH"
    for fd in (held_fd, reader):
        info = _linux_native(controls, partial(os.fstat, fd), code="EXE_UNPROVEN")
        if not stat.S_ISREG(info.st_mode) or _linux_stat_identity(info) != expected:
            raise _LinuxTaskSourceError(code)


def _linux_metadata_executable(
    target: int, observer_fds: int, controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
    *, expected: _LinuxTaskIdentity | None = None,
) -> tuple[_LinuxTaskIdentity, str, _LinuxExecutableArchitecture]:
    """从 target 经本次 observer_fds 读取并复验运行对象，返回身份、摘要和架构，失证抛固定错误。"""
    mismatch = "EXE_SOURCE_MISMATCH"
    with _linux_holding() as fds:
        held_fd, info = _linux_hold_executable(fds, target, controls, expected=expected)
        identity = _linux_stat_identity(info)
        with _linux_reclassify_proc(mismatch), _linux_holding() as links:
            _, initial_alias = _linux_metadata_hold_link(
                links, observer_fds, held_fd, controls, "EXE_UNPROVEN", mismatch_code=mismatch,
            )
            # 只跟随刚证明的数字分量，且读权限由内核按原对象检查。
            flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY
            reader = _linux_native(
                controls, partial(os.open, str(held_fd), flags, dir_fd=observer_fds),
                code="EXE_UNPROVEN", register=fds.append,
            )
            _, alias_before_read = _linux_metadata_hold_link(links, observer_fds, held_fd, controls, mismatch)
            if alias_before_read != initial_alias:
                raise _LinuxTaskSourceError(mismatch)

            _linux_check_executable_fds(held_fd, reader, identity, controls)
            digest, architecture = _linux_read_executable(reader, info.st_size, controls, budget)
            _linux_check_executable_fds(held_fd, reader, identity, controls)
            _, alias_after_read = _linux_metadata_hold_link(links, observer_fds, held_fd, controls, mismatch)
            if alias_after_read != initial_alias:
                raise _LinuxTaskSourceError(mismatch)
        with _linux_holding() as fresh:
            _linux_hold_executable(fresh, target, controls, expected=identity)
    return identity, digest, architecture


def _linux_create_time(view: _LinuxMetadataView, row: _LinuxTaskRow) -> str:
    """返回 view 中 row 的严格 IEEE754 时间投影，非有限正数时拒绝。"""
    value = view.boot_time + row.start_ticks / view.ticks_per_second
    if not math.isfinite(value) or value <= 0.0:
        raise _LinuxTaskSourceError("BOOT_UNPROVEN")
    return value.hex()


def _linux_validate_start_row(row: _LinuxTaskRow, code: _LinuxTaskCode) -> None:
    """核对 row 的活 leader 和 U64 tick，格式失败抛 code，凭据失证抛固定码。"""
    if (
        type(row) is not _LinuxTaskRow or row.dead is not False
        or type(row.tid) is not int or not 1 <= row.tid <= _LINUX_TASK_MAX_I31
        or type(row.tgid) is not int or row.tgid != row.tid
        or type(row.start_ticks) is not int or not 0 <= row.start_ticks <= _LINUX_TASK_MAX_U64
    ):
        raise _LinuxTaskSourceError(code)
    for values in (row.uids, row.gids):
        if type(values) is not tuple or len(values) != 4 or not all(map(_strict_process_id_valid, values)):
            raise _LinuxTaskSourceError("CREDENTIALS_UNPROVEN")


def _linux_identity_digest(record: CanonicalRecord, domain: bytes, body_size: int, code: _LinuxTaskCode) -> str:
    """用已预约的 body_size 编码 record 并在 domain 求摘要，失配抛 code。"""
    try:
        body = encode_canonical_json(record, max_bytes=body_size)
    except ValueError:
        body = b""
    if len(body) != body_size:
        raise _LinuxTaskSourceError(code)
    digest = hashlib.sha256(domain)
    digest.update(b"\0")
    digest.update(body_size.to_bytes(4, "big"))
    digest.update(body)
    return digest.hexdigest()


def _linux_start_identity(
    row: _LinuxTaskRow, time_hex: str, pid_text: str, ticks_text: str, boot_digest: str, body_size: int,
    controls: _LinuxCheckpoint, code: _LinuxTaskCode,
) -> StrictProcessStartIdentityV1:
    """编码已验证 row 的启动字段，返回身份，构造失证或控制失败抛固定码。"""
    record = CanonicalRecord((
        ("boot_identity_sha256", boot_digest),
        ("create_time_ieee754_hex", time_hex),
        ("os_family", "LINUX"),
        ("pid", CanonicalInteger(pid_text)),
    ))
    digest = _linux_identity_digest(record, _LINUX_START_IDENTITY_DOMAIN, body_size, code)
    controls.check()
    try:
        return StrictProcessStartIdentityV1(
            os_family="LINUX", boot_identity_sha256=boot_digest, pid=row.tid,
            create_time_ieee754_hex=time_hex, kernel_start_token=_LINUX_START_TICK_PREFIX + ticks_text,
            process_start_identity_sha256=digest,
        )
    except ValueError:
        pass
    raise _LinuxTaskSourceError(code)


def _linux_start_credentials(row: _LinuxTaskRow) -> StrictProcessCredentialsV1:
    """将已验证 row 的两套四元组投影到凭据值，失证抛固定码。"""
    real_uid, effective_uid, saved_uid, fs_uid = row.uids
    real_gid, effective_gid, saved_gid, fs_gid = row.gids
    try:
        return StrictProcessCredentialsV1(
            real_uid=real_uid, effective_uid=effective_uid, saved_uid=saved_uid, fs_uid=fs_uid,
            real_gid=real_gid, effective_gid=effective_gid, saved_gid=saved_gid, fs_gid=fs_gid,
        )
    except ValueError:
        pass
    raise _LinuxTaskSourceError("CREDENTIALS_UNPROVEN")


def _linux_build_start_identities(
    snapshot: _LinuxMetadataRound, controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
) -> tuple[StrictProcessStartIdentityV1, StrictProcessCredentialsV1, StrictProcessParentIdentityV1]:
    """用同一已证 snapshot 和共享预算构造目标及实际父身份，失败抛固定观察错误。"""
    boot_token = snapshot.view.boot_id
    target_hex = snapshot.target_create_time_ieee754_hex
    parent_hex = snapshot.parent_create_time_ieee754_hex
    if (
        type(boot_token) is not str or len(boot_token) != _LINUX_START_BOOT_TEXT_SIZE or not boot_token.isascii()
        or _LINUX_METADATA_BOOT_ID.fullmatch(boot_token.encode("ascii") + b"\n") is None
        or not _strict_process_time_hex_valid(target_hex) or not _strict_process_time_hex_valid(parent_hex)
    ):
        raise _LinuxTaskSourceError("BOOT_UNPROVEN")
    _linux_validate_start_row(snapshot.target, "PROCESS_DRIFT")
    _linux_validate_start_row(snapshot.parent, "PARENT_UNPROVEN")
    if (
        type(snapshot.target.ppid) is not int or snapshot.target.ppid != snapshot.parent.tid
        or snapshot.target.tid == snapshot.parent.tid
    ):
        raise _LinuxTaskSourceError("PARENT_UNPROVEN")

    # 先量有界 ASCII 标量。校验三项预算之前不分配规范节点或身份对象。
    target_pid, parent_pid = str(snapshot.target.tid), str(snapshot.parent.tid)
    target_ticks, parent_ticks = str(snapshot.target.start_ticks), str(snapshot.parent.start_ticks)
    target_size = _LINUX_START_BODY_FIXED_SIZE + len(target_pid) + len(target_hex)
    parent_size = _LINUX_START_BODY_FIXED_SIZE + len(parent_pid) + len(parent_hex)
    body_size = _LINUX_START_BOOT_BODY_SIZE + target_size + parent_size
    retained = _LINUX_START_RETAINED_FIXED_SIZE + len(target_hex) + len(parent_hex) + len(target_ticks) + len(parent_ticks)
    if (
        budget.remaining_canonical_nodes < _LINUX_START_GRAPH_NODES
        or budget.remaining_canonical_upper_bytes < body_size
        or budget.remaining_retained_metadata_bytes < retained
    ):
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    budget.remaining_canonical_nodes -= _LINUX_START_GRAPH_NODES
    budget.remaining_canonical_upper_bytes -= body_size
    budget.remaining_retained_metadata_bytes -= retained

    record = CanonicalRecord((("native_boot_token", boot_token), ("os_family", "LINUX")))
    boot_digest = _linux_identity_digest(record, _LINUX_BOOT_IDENTITY_DOMAIN, _LINUX_START_BOOT_BODY_SIZE, "BOOT_UNPROVEN")
    controls.check()
    start = _linux_start_identity(
        snapshot.target, target_hex, target_pid, target_ticks, boot_digest, target_size, controls, "PROCESS_DRIFT",
    )
    parent_start = _linux_start_identity(
        snapshot.parent, parent_hex, parent_pid, parent_ticks, boot_digest, parent_size, controls, "PARENT_UNPROVEN",
    )
    credentials = _linux_start_credentials(snapshot.target)
    parent_credentials = _linux_start_credentials(snapshot.parent)
    try:
        parent = StrictProcessParentIdentityV1(start=parent_start, credentials=parent_credentials)
    except ValueError:
        pass
    else:
        return start, credentials, parent
    raise _LinuxTaskSourceError("PARENT_UNPROVEN")


class _LinuxMetadataCapture:
    """绑定一次目标采样中的持有锚和两轮元数据。"""

    def __init__(
        self, handles: list[int], scope: _LinuxTaskScope, controls: _LinuxCheckpoint,
        budget: _StrictProcessReadBudgetV1,
    ) -> None:
        """保存本次 handles、scope、controls 与共享 budget，无返回，调用方须已验证观察者。"""
        assert scope.observer is not None
        self.handles = handles
        self.scope = scope
        self.observer = scope.observer
        self.controls = controls
        self.budget = budget
        self.parent: _LinuxPidHold | None = None
        self.prepared_parent: _LinuxTaskRow | None = None
        self.snapshot: _LinuxMetadataRound | None = None
        self.cwd_text: str | None = None

    def _time(self) -> tuple[int, int]:
        """复验证当前已证明的观测线程时间身份，变化或失证时拒绝。"""
        code = "CLOCK_EPOCH_DRIFT"
        with _linux_holding() as fds:
            identity = _linux_metadata_time_namespace(
                fds, self.observer.ns, self.observer.tid, self.controls, code=code,
            )
        if identity != self.observer.view.time_namespace:
            raise _LinuxTaskSourceError(code)
        return identity

    def recheck_view(self) -> None:
        """在本轮 FD/roster 之后复验观察者时间身份，无返回，失证时拒绝。"""
        self._time()

    def _view(self) -> _LinuxMetadataView:
        """由同一持有根获取完整时间视图并和初始锚核对，变化时拒绝。"""
        view = _linux_metadata_boot_view(self.scope.root, self._time(), self.controls)
        _linux_compare_metadata_view(self.observer.view, view)
        return view

    def _target(self, expected: _LinuxTaskRow) -> _LinuxTaskRow:
        """复核已持目标及其实际 leader，返回 row，变化时拒绝。"""
        hold = self.scope.target
        code = "PROCESS_DRIFT"
        _linux_verify_pidfd(self.scope.info, hold.pidfd, hold.pid, self.controls)
        with _linux_reclassify_proc(code, eligible=_LINUX_PID_FAILURES):
            row = _linux_task_at(hold.directory, hold.pid, hold.pid, self.controls)
        if row != expected or row.dead:
            raise _LinuxTaskSourceError(code)
        return row

    def _parent(self, ppid: int) -> _LinuxTaskRow:
        """持有或复验目标的实际 ppid，返回父 row，失证或漂移时拒绝。"""
        hold = self.parent
        code = "PARENT_UNPROVEN" if hold is None else "PROCESS_DRIFT"
        if ppid == 0 or ppid == self.scope.target.pid or (hold is not None and ppid != hold.pid):
            raise _LinuxTaskSourceError(code)
        with _linux_reclassify_proc(code, eligible=_LINUX_PID_FAILURES):
            if hold is None:
                hold = _linux_hold_pid(self.handles, self.scope.root, ppid, self.controls, code=code)
            _linux_verify_pidfd(self.scope.info, hold.pidfd, ppid, self.controls)
            row = _linux_task_at(hold.directory, ppid, ppid, self.controls)
        expected = self.snapshot.parent if self.snapshot is not None else self.prepared_parent
        if row.dead or (expected is not None and row != expected):
            raise _LinuxTaskSourceError(code)
        self.parent = hold
        return row

    def prepare_parent(self, leader: _LinuxTaskRow) -> None:
        """为 self 的 leader 在 A 前登记实际父及完整行，无返回，失证抛固定错误。"""
        assert self.parent is None and self.snapshot is None
        self.prepared_parent = self._parent(leader.ppid)

    def capture(self, leader: _LinuxTaskRow) -> None:
        """按本轮 leader 取元数据并核对已有轮，失证不保留部分结果。"""
        view = self._view()
        target = self._target(leader)
        parent = self._parent(target.ppid)
        directory = self.scope.target.directory
        cwd, hint, text = _linux_metadata_cwd(directory, self.controls)
        previous = self.snapshot
        executable, digest, architecture = _linux_metadata_executable(
            directory, self.observer.fds, self.controls, self.budget,
            expected=None if previous is None else previous.executable_vnode,
        )
        current = _LinuxMetadataRound(
            view, target, parent, _linux_create_time(view, target), _linux_create_time(view, parent),
            cwd, hint, executable, digest, architecture,
        )
        if previous is not None:
            if (
                previous.executable_full_bytes_sha256 != digest
                or previous.executable_architecture != architecture
            ):
                raise _LinuxTaskSourceError("EXE_SOURCE_MISMATCH")
            if previous != current or self.cwd_text != text:
                raise _LinuxTaskSourceError("PROCESS_DRIFT")
        self.snapshot = current
        self.cwd_text = text

    def finish(
        self, tasks: _LinuxTaskSample, *, self_held: dict[int, _LinuxSelfTaskHold] | None = None,
    ) -> tuple[_LinuxMetadataRound, Path | None]:
        """对 tasks 及可选 self_held 完成末次验证，返回已计费快照和路径，失证抛固定错误。"""
        snapshot = self.snapshot
        parent = self.parent
        assert snapshot is not None and parent is not None
        if self_held is not None:
            _linux_verify_self_caller(self.observer, self.controls)
        fresh_root = _linux_fresh_root(self.handles, self.scope, self.controls)
        fresh = _linux_open_metadata_observer(
            self.handles, fresh_root, self.observer.pid, self.controls, before=self.observer,
        )
        target = self.scope.target
        with _linux_reclassify_proc("PROCFS_DRIFT"):
            _linux_verify_pidfd(fresh.info, target.pidfd, target.pid, self.controls)
            fresh_pid = _linux_reopen_pid(self.handles, fresh_root, target, self.controls, code="PROCFS_DRIFT")
        row = self._target(snapshot.target)
        with _linux_reclassify_proc("PROCESS_DRIFT", eligible=_LINUX_PID_FAILURES):
            _linux_verify_pidfd(fresh.info, parent.pidfd, parent.pid, self.controls)
            _linux_reopen_pid(self.handles, fresh_root, parent, self.controls, code="PROCESS_DRIFT")
        self._parent(row.ppid)
        if self_held is None:
            _linux_check_roster(tasks.tasks, partial(_linux_roster, self.scope.tasks, target.pid, self.controls))
        else:
            _linux_verify_fresh_self_roster(self.handles, fresh_pid, self.scope.tasks, self_held, tasks, self.controls)
        with _linux_holding() as executable:
            _linux_hold_executable(executable, target.directory, self.controls, expected=snapshot.executable_vnode)
        return snapshot, _linux_retain_cwd(self.cwd_text, self.budget)


def _linux_collect_metadata(
    pid: int, controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
) -> _LinuxProcessMetadataSample:
    """执行一次外部单目标元数据采样，成功返回完整结果，失证时抛固定错误。"""
    if budget.available_held_fds < _LINUX_METADATA_HELD_FDS:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    budget.available_held_fds -= _LINUX_METADATA_HELD_FDS
    try:
        observer_pid = _linux_observer_pid(pid, controls)
        _linux_metadata_profile(controls)
        # 固定锚上限为 22 个，含原、新观察者各一个 fd 目录。临时链最多
        # 6 个，双轮的读 FD 与末次 O_PATH 复验各自退出局部持有范围。
        with _linux_holding() as handles:
            scope = _linux_observation_scope(handles, pid, observer_pid, controls, metadata=True)
            capture = _LinuxMetadataCapture(handles, scope, controls, budget)
            tasks = _linux_sample(
                pid, partial(_linux_roster, scope.tasks, pid, controls),
                partial(_linux_scan_table, scope.tasks, controls, budget=budget), controls,
                capture_metadata=capture.capture, recheck_metadata_view=capture.recheck_view,
            )
            snapshot, cwd = capture.finish(tasks)
    finally:
        budget.available_held_fds += _LINUX_METADATA_HELD_FDS
    return _linux_finish_metadata_sample(snapshot, cwd, tasks, controls, budget)


def _linux_finish_metadata_sample(
    snapshot: _LinuxMetadataRound, cwd: Path | None, tasks: _LinuxTaskSample,
    controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
) -> _LinuxProcessMetadataSample:
    """在原生关闭后以 snapshot、cwd、tasks 构造共享预算内的结果，失证抛固定错误。"""
    controls.check()
    start, credentials, parent = _linux_build_start_identities(snapshot, controls, budget)
    result = _LinuxProcessMetadataSample(snapshot, cwd, tasks, start, credentials, parent)
    controls.check()
    return result


def _read_linux_metadata_source(
    *, pid: int, controls: _LinuxTaskControls, budget: _StrictProcessReadBudgetV1,
) -> _LinuxProcessMetadataSample:
    """私有单目标元数据入口，使用调用内预算，失败只抛固定进程观察错误。"""
    known_pid = pid if type(pid) is int and 1 <= pid <= _LINUX_TASK_MAX_I31 else None
    try:
        _linux_validate_task_input(pid, controls)
        checkpoint = _LinuxMetadataControls(controls, pid)
        checkpoint.check()
        return _linux_collect_metadata(pid, checkpoint, budget)
    except _LinuxTaskSourceError as error:
        code = error.code
    raise StrictProcessObservationErrorV1(detail_code=code, pid=known_pid, tid=None, fd=None)


# self 的两轮使用同一组已验证句柄，避免扫描自身时引入瞬态数字槽。
_LINUX_SELF_BASE_HELD_FDS = 32
_LINUX_SELF_HELD_FDS_PER_TASK = 4


@dataclass(frozen=True, slots=True)
class _LinuxSelfTaskHold:
    """同一 task 的准备基线和贯穿两轮的四个原生源。"""

    row: _LinuxTaskRow
    task: int
    fds: int
    status: int
    proc_stat: int


def _linux_hold_self_task(
    handles: list[int], root: int, row: _LinuxTaskRow, controls: _LinuxCheckpoint,
) -> _LinuxSelfTaskHold:
    """从已持 root 登记 row 的四个 procfs 源，返回 held 行，失证抛 TASK_ROSTER_DRIFT。"""
    code = "TASK_ROSTER_DRIFT"
    task, _ = _linux_open_proc_slot(handles, root, str(row.tid), controls, directory=True, code=code)
    fds, _ = _linux_open_proc_slot(handles, task, "fd", controls, directory=True, code=code)
    status, _ = _linux_open_proc_slot(handles, task, "status", controls, directory=False, code=code)
    proc_stat, _ = _linux_open_proc_slot(handles, task, "stat", controls, directory=False, code=code)
    return _LinuxSelfTaskHold(row, task, fds, status, proc_stat)


def _linux_prepare_self_tasks(
    handles: list[int], root: int, rows: tuple[_LinuxTaskRow, ...], controls: _LinuxCheckpoint,
) -> dict[int, _LinuxSelfTaskHold]:
    """按 rows 顺序预持每个 TID 的源，返回有序表，源失证抛 TASK_ROSTER_DRIFT。"""
    with _linux_reclassify_proc("TASK_ROSTER_DRIFT"):
        return {row.tid: _linux_hold_self_task(handles, root, row, controls) for row in rows}


def _linux_read_held_self_task(hold: _LinuxSelfTaskHold, controls: _LinuxCheckpoint) -> _LinuxTaskRow:
    """从 hold 的两片已持叶重新读任务，返回原样一致的行，漂移时抛固定错误。"""
    code = "TASK_ROSTER_DRIFT"
    body: list[bytes] = []
    for fd in (hold.status, hold.proc_stat):
        if _linux_native(controls, partial(os.lseek, fd, 0, os.SEEK_SET), code=code) != 0:
            raise _LinuxTaskSourceError(code)
        body.append(_linux_read_bounded(fd, _LINUX_TASK_METADATA_LIMIT, controls, code))
    with _linux_reclassify_proc(code, eligible=("TASK_ROSTER_UNPROVEN", "CREDENTIALS_UNPROVEN")):
        row = _linux_parse_task(body[0], body[1], expected_tid=hold.row.tid, expected_tgid=hold.row.tgid)
    if row != hold.row:
        raise _LinuxTaskSourceError(code)
    return row


def _linux_read_held_self_roster(
    root: int, held: dict[int, _LinuxSelfTaskHold], controls: _LinuxCheckpoint,
) -> tuple[_LinuxTaskRow, ...]:
    """复核 root 中的 exact TID 集与 held 各行，返回完整排序表，失证抛固定错误。"""
    code = "TASK_ROSTER_DRIFT"
    with _linux_reclassify_proc(code, eligible=("TASK_ROSTER_UNPROVEN",)):
        tids = _linux_read_numeric_directory(root, limit=_LINUX_TASK_TASK_LIMIT, allow_zero=False, controls=controls)
    if tids != tuple(held):
        raise _LinuxTaskSourceError(code)
    return tuple(_linux_read_held_self_task(hold, controls) for hold in held.values())


def _linux_scan_held_self_task(
    held: dict[int, _LinuxSelfTaskHold], controls: _LinuxCheckpoint, expected: _LinuxTaskRow, remaining: int, *,
    budget: _StrictProcessReadBudgetV1,
) -> tuple[_LinuxFdRow, ...]:
    """重证 expected 的已持源并原样扫描 FD，按剩余额度计费，失证抛固定错误。"""
    hold = held[expected.tid]
    if _linux_read_held_self_task(hold, controls) != expected:
        raise _LinuxTaskSourceError("TASK_ROSTER_DRIFT")
    return _linux_scan_held_table(hold.fds, controls, remaining, budget=budget)


def _linux_self_proc_identity(fd: int, controls: _LinuxCheckpoint) -> tuple[int, int, int]:
    """从已验证 fd 取 proc 源的 dev/inode/类型，失证抛 TASK_ROSTER_DRIFT。"""
    info = _linux_native(controls, partial(os.fstat, fd), code="TASK_ROSTER_DRIFT")
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _linux_verify_self_task_sources(
    root: int, held: dict[int, _LinuxSelfTaskHold], controls: _LinuxCheckpoint,
) -> None:
    """从 fresh root 逐 TID 复核原 held 源，无返回值，漂移时抛固定错误。"""
    code = "TASK_ROSTER_DRIFT"
    with _linux_reclassify_proc(code):
        for original in held.values():
            with _linux_holding() as handles:
                fresh = _linux_hold_self_task(handles, root, original.row, controls)
                old_fds = (original.task, original.fds, original.status, original.proc_stat)
                fresh_fds = (fresh.task, fresh.fds, fresh.status, fresh.proc_stat)
                # FD 目录此时含复验器新开句柄，源身份只看 dev/inode/类型。
                for old, new in zip(old_fds, fresh_fds, strict=True):
                    if _linux_self_proc_identity(old, controls) != _linux_self_proc_identity(new, controls):
                        raise _LinuxTaskSourceError(code)


def _linux_verify_self_caller(observer: _LinuxMetadataObserver, controls: _LinuxCheckpoint) -> None:
    """核对实际 PID/TID 仍等于 observer，无返回，变化时抛 SELF_UNPROVEN。"""
    code = "SELF_UNPROVEN"
    pid = _linux_native(controls, os.getpid, code=code)
    tid = _linux_native(controls, threading.get_native_id, code=code)
    if type(pid) is not int or pid != observer.pid or type(tid) is not int or tid != observer.tid:
        raise _LinuxTaskSourceError(code)


def _linux_verify_fresh_self_roster(
    handles: list[int], fresh_pid: int, tasks: int, held: dict[int, _LinuxSelfTaskHold],
    sample: _LinuxTaskSample, controls: _LinuxCheckpoint,
) -> None:
    """以现有 fresh_pid 核对 tasks、held 四源及 sample roster，变化时抛固定错误。"""
    code = "TASK_ROSTER_DRIFT"
    with _linux_reclassify_proc(code):
        fresh_tasks, _ = _linux_open_proc_slot(handles, fresh_pid, "task", controls, directory=True, code=code)
    if _linux_self_proc_identity(tasks, controls) != _linux_self_proc_identity(fresh_tasks, controls):
        raise _LinuxTaskSourceError(code)
    _linux_verify_self_task_sources(fresh_tasks, held, controls)
    _linux_check_roster(sample.tasks, partial(_linux_read_held_self_roster, tasks, held, controls))


def _linux_finish_self_task_source(
    handles: list[int], scope: _LinuxTaskScope, observer: _LinuxMetadataObserver,
    held: dict[int, _LinuxSelfTaskHold], sample: _LinuxTaskSample, controls: _LinuxCheckpoint,
) -> None:
    """在 scope 与 held 仍有效时复验实际调用者和 fresh 来源，变化时抛固定错误。"""
    _linux_verify_self_caller(observer, controls)
    fresh_root = _linux_fresh_root(handles, scope, controls)
    fresh_observer = _linux_open_metadata_observer(handles, fresh_root, observer.pid, controls, before=observer)
    with _linux_reclassify_proc("PROCFS_DRIFT"):
        _linux_verify_pidfd(fresh_observer.info, scope.target.pidfd, observer.pid, controls)
        fresh_pid = _linux_reopen_pid(handles, fresh_root, scope.target, controls, code="PROCFS_DRIFT")
    _linux_verify_fresh_self_roster(handles, fresh_pid, scope.tasks, held, sample, controls)


def _linux_self_pid(controls: _LinuxCheckpoint) -> int:
    """用 controls 取得实际 PID，返回 exact 正 INT31，失证抛 SELF_UNPROVEN。"""
    code = "SELF_UNPROVEN"
    pid = _linux_native(controls, os.getpid, code=code)
    if type(pid) is not int or not 1 <= pid <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError(code)
    return pid


@contextmanager
def _linux_hold_self_scope(
    pid: int, controls: _LinuxCheckpoint, budget: _StrictProcessReadBudgetV1,
) -> Iterator[tuple[list[int], _LinuxTaskScope, _LinuxMetadataObserver, dict[int, _LinuxSelfTaskHold]]]:
    """为已核 pid 预留 budget，持有 scope 及全部线程源，失证时清理并抛固定错误。"""
    if budget.available_held_fds < _LINUX_SELF_BASE_HELD_FDS:
        raise _LinuxTaskSourceError("RESOURCE_LIMIT")
    budget.available_held_fds -= _LINUX_SELF_BASE_HELD_FDS
    reserved_tasks = 0
    try:
        with _linux_holding() as handles:
            scope = _linux_observation_scope(handles, pid, pid, controls, metadata=True)
            observer = scope.observer
            if observer is None:
                raise _LinuxTaskSourceError("SELF_UNPROVEN")
            rows = _linux_roster(scope.tasks, pid, controls)
            live_tids = {row.tid for row in rows if not row.dead}
            if pid not in live_tids or observer.tid not in live_tids:
                raise _LinuxTaskSourceError("SELF_UNPROVEN")
            task_fds = len(rows) * _LINUX_SELF_HELD_FDS_PER_TASK
            if budget.available_held_fds < task_fds:
                raise _LinuxTaskSourceError("RESOURCE_LIMIT")
            budget.available_held_fds -= task_fds
            reserved_tasks = task_fds
            held = _linux_prepare_self_tasks(handles, scope.tasks, rows, controls)
            yield handles, scope, observer, held
    finally:
        budget.available_held_fds += _LINUX_SELF_BASE_HELD_FDS + reserved_tasks


def _read_linux_self_task_source(*, controls: _LinuxTaskControls, budget: _StrictProcessReadBudgetV1) -> _LinuxTaskSample:
    """见证当前内核调用者的完整 task/FD 双轮，使用共享预算，失证抛固定错误。"""
    _linux_validate_task_controls(controls)
    _linux_metadata_profile(controls)
    pid = _linux_self_pid(controls)
    with _linux_hold_self_scope(pid, controls, budget) as (handles, scope, observer, held):
        sample = _linux_sample(
            pid, partial(_linux_read_held_self_roster, scope.tasks, held, controls),
            partial(_linux_scan_held_self_task, held, controls, budget=budget), controls,
        )
        _linux_finish_self_task_source(handles, scope, observer, held, sample, controls)
    controls.check()
    return sample


def _read_linux_self_metadata_source(
    *, controls: _LinuxTaskControls, budget: _StrictProcessReadBudgetV1,
) -> _LinuxProcessMetadataSample:
    """以 controls 和同一 budget 采集当前进程完整局部元数据，失证抛固定进程观察错误。"""
    known_pid: int | None = None
    try:
        _linux_validate_task_controls(controls)
        initial = _LinuxMetadataControls(controls, None)
        _linux_metadata_profile(initial)
        pid = _linux_self_pid(initial)
        known_pid = pid
        checkpoint = _LinuxMetadataControls(controls, pid)
        with _linux_hold_self_scope(pid, checkpoint, budget) as (handles, scope, _, held):
            capture = _LinuxMetadataCapture(handles, scope, checkpoint, budget)
            capture.prepare_parent(held[pid].row)
            # 原元数据临时句柄只可在每个 raw FD 窗口外生存。
            tasks = _linux_sample(
                pid, partial(_linux_read_held_self_roster, scope.tasks, held, checkpoint),
                partial(_linux_scan_held_self_task, held, checkpoint, budget=budget), checkpoint,
                capture_metadata=capture.capture, recheck_metadata_view=capture.recheck_view,
            )
            snapshot, cwd = capture.finish(tasks, self_held=held)
        return _linux_finish_metadata_sample(snapshot, cwd, tasks, checkpoint, budget)
    except _LinuxTaskSourceError as error:
        code = error.code
    raise StrictProcessObservationErrorV1(detail_code=code, pid=known_pid, tid=None, fd=None)


@dataclass(frozen=True, slots=True, repr=False)
class StrictLinuxCutoverDirectChildFdV1:
    """实际目标 FD 数字槽和 kernel stat 的受限投影。"""

    number: int
    device: int
    inode: int
    mode: int


@dataclass(frozen=True, slots=True, repr=False)
class StrictLinuxCutoverDirectChildObservationV1:
    """已知直系子进程的原生 START、执行文件和四槽 FD 事实。"""

    start: StrictProcessStartIdentityV1
    credentials: StrictProcessCredentialsV1
    parent: StrictProcessParentIdentityV1
    executable_vnode: tuple[int, ...]
    executable_sha256: bytes
    descriptors: tuple[StrictLinuxCutoverDirectChildFdV1, ...]


class LinuxCutoverDirectChildObserverV1:
    """让同一父进程在同一累计读预算内顺序观察同一已知 child 两次。"""

    __slots__ = ("_pid", "_bootstrap_fd", "_owner_pid", "_controls", "_budget", "_remaining")

    def __init__(self, pid: int, bootstrap_fd: int, controls: _LinuxTaskControls) -> None:
        """私有工厂在验证输入后建立同一观察 scope。

        Args:
            pid: 当前父进程持有的实际 direct child PID。
            bootstrap_fd: 要证明的唯一非标准槽。
            controls: 两次共享的 clock/cancellation/absolute deadline。
        Returns:
            无。
        Raises:
            无。形式检查由工厂执行。
        """
        self._pid = pid
        self._bootstrap_fd = bootstrap_fd
        self._owner_pid = os.getpid()
        self._controls = controls
        self._budget = _StrictProcessReadBudgetV1()
        self._remaining = 2

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        """拒绝复制、序列化或恢复观察 scope。

        Args:
            protocol: Python 复制协议版本。
        Returns:
            无。
        Raises:
            StrictProcessObservationErrorV1: 序列化请求不可用。
        """
        raise StrictProcessObservationErrorV1(detail_code="INPUT_INVALID", pid=None, tid=None, fd=None)

    def observe(self) -> StrictLinuxCutoverDirectChildObservationV1:
        """用原 F0 全轮取下一份真实子证据，任何失败终止此观察器。

        Args:
            无。
        Returns:
            不含路径、raw proc 或持有描述符的冻结真值。
        Raises:
            StrictProcessObservationErrorV1: 调用序位、源、父子身份或槽位异常。
        """
        pid = self._pid
        if self._remaining <= 0 or os.getpid() != self._owner_pid:
            raise StrictProcessObservationErrorV1(detail_code="INPUT_INVALID", pid=pid, tid=None, fd=None)
        remaining = self._remaining - 1
        self._remaining = 0
        sample = _read_linux_metadata_source(pid=pid, controls=self._controls, budget=self._budget)
        if (
            sample.start.pid != pid or sample.metadata.target.tid != pid or sample.parent.start.pid != self._owner_pid
            or not sample.task_source.tasks
            or any(task.tgid != pid or task.ppid != self._owner_pid or task.dead for task in sample.task_source.tasks)
        ):
            raise StrictProcessObservationErrorV1(detail_code="PARENT_UNPROVEN", pid=pid, tid=None, fd=None)
        descriptors = sample.task_source.table
        if tuple(entry.number for entry in descriptors) != (0, 1, 2, self._bootstrap_fd):
            raise StrictProcessObservationErrorV1(detail_code="FD_DRIFT", pid=pid, tid=None, fd=None)
        result = StrictLinuxCutoverDirectChildObservationV1(
            sample.start, sample.credentials, sample.parent, sample.metadata.executable_vnode,
            bytes.fromhex(sample.metadata.executable_full_bytes_sha256),
            tuple(StrictLinuxCutoverDirectChildFdV1(entry.number, *entry.stat_identity[:3]) for entry in descriptors),
        )
        _strict_argument_checkpoint(self._controls, pid)
        self._remaining = remaining
        return result


def verify_linux_cutover_first_frame_profile_v1(
    *, deadline_monotonic_ns: int, expected_monotonic_epoch_identity_sha256: str,
    clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1,
) -> None:
    """复用原 F0 native 平台检查，在发送挑战之前拒绝其它平台。

    Args:
        deadline_monotonic_ns: 当前连接共用的绝对截止。
        expected_monotonic_epoch_identity_sha256: 已独立选择的当前时钟代。
        clock: 当前父进程同代单调源。
        cancellation: 当前一次连接的取消源。
    Returns:
        无。
    Raises:
        StrictProcessObservationErrorV1: 平台、时钟或取消失证。
    """
    controls = _LinuxTaskControls(deadline_monotonic_ns, expected_monotonic_epoch_identity_sha256, clock, cancellation)
    try:
        _linux_validate_task_controls(controls)
        _linux_metadata_profile(_LinuxMetadataControls(controls, None))
    except _LinuxTaskSourceError as error:
        raise StrictProcessObservationErrorV1(detail_code=error.code, pid=None, tid=None, fd=None) from None


def prepare_linux_cutover_direct_child_observer_v1(
    pid: int, bootstrap_fd: int, deadline_monotonic_ns: int, expected_monotonic_epoch_identity_sha256: str,
    clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1,
) -> LinuxCutoverDirectChildObserverV1:
    """为实际 Popen known child 初始化原生双观察能力。

    Args:
        pid: 通过实际父端选择的 direct child PID。
        bootstrap_fd: 原 inherited socket 的数字位置。
        deadline_monotonic_ns: 同一次父端的绝对截止。
        expected_monotonic_epoch_identity_sha256: 本次同代时钟身份。
        clock: 本次受证单调源。
        cancellation: 该连接唯一取消源。
    Returns:
        同父进程私有的不可导出双观察器。
    Raises:
        StrictProcessObservationErrorV1: 槽位、PID 或 controls 非法。
    """
    controls = _LinuxTaskControls(deadline_monotonic_ns, expected_monotonic_epoch_identity_sha256, clock, cancellation)
    valid_pid = pid if type(pid) is int and 1 <= pid <= _LINUX_TASK_MAX_I31 else None
    try:
        _linux_validate_task_input(pid, controls)
        if (
            type(bootstrap_fd) is not int or not 3 <= bootstrap_fd <= _LINUX_TASK_MAX_I31
            or pid == os.getpid()
        ):
            raise _LinuxTaskSourceError("INPUT_INVALID")
        _strict_argument_checkpoint(controls, pid)
    except _LinuxTaskSourceError as error:
        raise StrictProcessObservationErrorV1(detail_code=error.code, pid=valid_pid, tid=None, fd=None) from None
    return LinuxCutoverDirectChildObserverV1(pid, bootstrap_fd, controls)
