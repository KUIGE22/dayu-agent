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
import re
import selectors
import select
import signal
import stat
import subprocess
import sys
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
        self.code = code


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


class _LinuxOpenHow(ctypes.Structure):
    """Linux ARM64 openat2 的固定三字段 ABI。"""

    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64), ("resolve", ctypes.c_uint64)]


def _linux_native(
    controls: _LinuxTaskControls,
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


def _linux_profile(controls: _LinuxTaskControls) -> None:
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
    held_fd: int, *, limit: int, allow_zero: bool, controls: _LinuxTaskControls,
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
    how = _LinuxOpenHow(flags, 0, _LINUX_TASK_RESOLVE)
    fd = int(_linux_libc().syscall(
        _LINUX_TASK_OPENAT2, ctypes.c_int(parent), ctypes.c_char_p(name.encode("ascii")),
        ctypes.byref(how), ctypes.c_size_t(_LINUX_TASK_OPEN_HOW_BYTES),
    ))
    if fd < 0:
        errno_value = ctypes.get_errno()
        raise OSError(errno_value, "openat2")
    return fd


def _linux_require_procfs(
    fd: int, controls: _LinuxTaskControls, *, directory: bool,
) -> os.stat_result:
    """校验已登记 fd 的 procfs 和期望类型，返回 stat，失配抛固定错误。"""
    code = "PROCFS_UNVERIFIED"
    info = _linux_native(controls, partial(os.fstat, fd), code=code)
    matches_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not matches_type:
        raise _LinuxTaskSourceError(code)
    buffer = ctypes.create_string_buffer(_LINUX_TASK_STATFS_BYTES)
    result = _linux_native(controls, partial(_linux_libc().fstatfs, fd, buffer), code=code)
    if result != 0 or _LINUX_TASK_FS_TYPE.unpack_from(buffer.raw)[0] != _LINUX_TASK_PROC_SUPER_MAGIC:
        raise _LinuxTaskSourceError(code)
    return info


def _linux_proc_root(handles: list[int], controls: _LinuxTaskControls) -> tuple[int, tuple[int, int]]:
    """登记固定根目录，返回 FD 及 dev/inode，无法核验时抛固定错误。"""
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_NONBLOCK
    fd = _linux_native(
        controls, partial(os.open, _LINUX_TASK_PROC_ROOT, flags), code="PROCFS_UNVERIFIED", register=handles.append,
    )
    info = _linux_require_procfs(fd, controls, directory=True)
    return fd, (info.st_dev, info.st_ino)


def _linux_open_proc_slot(
    handles: list[int], parent: int, name: str, controls: _LinuxTaskControls, *,
    directory: bool, code: _LinuxTaskCode,
) -> tuple[int, os.stat_result]:
    """在已持 parent 打开并登记指定 procfs 槽，返回 FD 和身份，失配时拒绝。"""
    if name not in _LINUX_TASK_PROC_NAMES and (
        _LINUX_TASK_DIGITS.fullmatch(name) is None or int(name) > _LINUX_TASK_MAX_I31
    ):
        raise _LinuxTaskSourceError("PROCFS_UNVERIFIED")
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    fd = _linux_native(
        controls, partial(_linux_openat2, parent, name, flags),
        code=code, register=handles.append, flavor="openat2",
    )
    return fd, _linux_require_procfs(fd, controls, directory=directory)


def _linux_read_at(parent: int, name: str, controls: _LinuxTaskControls, *, code: _LinuxTaskCode) -> bytes:
    """读取 parent 里经验证的常规叶，返回有界内容，失败抛固定错误。"""
    with _linux_holding() as handles:
        fd, _ = _linux_open_proc_slot(handles, parent, name, controls, directory=False, code=code)
        content = bytearray()
        while True:
            length = min(_LINUX_TASK_BATCH_BYTES, _LINUX_TASK_METADATA_LIMIT + 1 - len(content))
            block = _linux_native(controls, partial(os.read, fd, length), code=code)
            if not block:
                return bytes(content)
            content.extend(block)
            if len(content) > _LINUX_TASK_METADATA_LIMIT:
                raise _LinuxTaskSourceError("RESOURCE_LIMIT")


def _linux_task_at(task: int, tid: int, pid: int, controls: _LinuxTaskControls) -> _LinuxTaskRow:
    """读取 task 的 TID/TGID 身份，返回匹配记录，源失配时抛固定错误。"""
    code = "TASK_ROSTER_UNPROVEN"
    status = _linux_read_at(task, "status", controls, code=code)
    proc_stat = _linux_read_at(task, "stat", controls, code=code)
    return _linux_parse_task(status, proc_stat, expected_tid=tid, expected_tgid=pid)


def _linux_roster(root: int, pid: int, controls: _LinuxTaskControls) -> tuple[_LinuxTaskRow, ...]:
    """按 root 中的目录完整采样 pid，返回排序任务，源错误时抛固定错误。"""
    result: list[_LinuxTaskRow] = []
    code = "TASK_ROSTER_UNPROVEN"
    for tid in _linux_read_numeric_directory(root, limit=_LINUX_TASK_TASK_LIMIT, allow_zero=False, controls=controls):
        with _linux_holding() as handles:
            task, _ = _linux_open_proc_slot(handles, root, str(tid), controls, directory=True, code=code)
            result.append(_linux_task_at(task, tid, pid, controls))
    return tuple(result)


def _linux_slot_stat(directory: int, number: int, controls: _LinuxTaskControls) -> _LinuxFdRow:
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
    root: int, controls: _LinuxTaskControls, expected: _LinuxTaskRow, remaining: int,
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
        slots = _linux_read_numeric_directory(directory, limit=_LINUX_TASK_FD_LIMIT, allow_zero=True, controls=controls)
        entries: list[_LinuxFdRow] = []
        for slot in slots:
            controls.check()
            if remaining < _LINUX_TASK_SLOT_VISITS:
                raise _LinuxTaskSourceError("RESOURCE_LIMIT")
            remaining -= _LINUX_TASK_SLOT_VISITS
            entries.append(_linux_slot_stat(directory, slot, controls))
        return tuple(entries)


def _linux_sample(
    pid: int, read: Callable[[], tuple[_LinuxTaskRow, ...]],
    scan: Callable[[_LinuxTaskRow, int], tuple[_LinuxFdRow, ...]], controls: _LinuxTaskControls,
) -> _LinuxTaskSample:
    """双轮核对同 pid 的任务与 FD 表，返回单份一致数据，失配时抛固定错误。"""
    initial = read()
    if not any(row.tid == pid for row in initial) or any(row.dead for row in initial):
        raise _LinuxTaskSourceError("TASK_ROSTER_UNPROVEN")
    if any((row.uids, row.gids) != (initial[0].uids, initial[0].gids) for row in initial):
        raise _LinuxTaskSourceError("TASK_CREDENTIALS_DIVERGENT")

    first_pass: tuple[_LinuxFdRow, ...] | None = None
    remaining = _LINUX_TASK_STAT_LIMIT
    for _ in range(2):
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


def _linux_verify_pidfd(info_dir: int, pidfd: int, pid: int, controls: _LinuxTaskControls) -> None:
    """用已持 info_dir 核对 pidfd 的本域 pid 和存活，无返回值，失配时拒绝。"""
    code = "PROCFS_DRIFT"
    fields = _linux_fields(_linux_read_at(info_dir, str(pidfd), controls, code=code), frozenset({b"Pid"}), code)
    if _linux_one_number(fields[b"Pid"], 1, _LINUX_TASK_MAX_I31, code) != pid:
        raise _LinuxTaskSourceError(code)
    poller = _linux_native(controls, select.poll, code=code)
    _linux_native(controls, partial(poller.register, pidfd, select.POLLIN), code=code)
    if _linux_native(controls, partial(poller.poll, 0), code=code):
        raise _LinuxTaskSourceError(code)


def _read_linux_task_source(*, pid: int, controls: _LinuxTaskControls) -> _LinuxTaskSample:
    """采样外部单目标 pid，返回同构的局部任务和 FD 证据，失败抛固定错误。"""
    if (
        type(pid) is not int or not 1 <= pid <= _LINUX_TASK_MAX_I31
        or type(controls.deadline_monotonic_ns) is not int
        or not 1 <= controls.deadline_monotonic_ns <= _LINUX_TASK_MAX_I64
        or type(controls.expected_monotonic_epoch_identity_sha256) is not str
        or _LINUX_TASK_EPOCH.fullmatch(controls.expected_monotonic_epoch_identity_sha256) is None
    ):
        raise _LinuxTaskSourceError("INPUT_INVALID")
    observer_pid = _linux_native(controls, os.getpid, code="ABI_UNSUPPORTED")
    if type(observer_pid) is not int or not 1 <= observer_pid <= _LINUX_TASK_MAX_I31:
        raise _LinuxTaskSourceError("ABI_UNSUPPORTED")
    if observer_pid == pid:
        raise _LinuxTaskSourceError("SELF_UNPROVEN")
    _linux_profile(controls)

    with _linux_holding() as handles:
        root, root_identity = _linux_proc_root(handles, controls)
        observer, _ = _linux_open_proc_slot(
            handles, root, str(observer_pid), controls, directory=True, code="PROCFS_UNVERIFIED",
        )
        info, _ = _linux_open_proc_slot(handles, observer, "fdinfo", controls, directory=True, code="PROCFS_UNVERIFIED")
        pidfd = _linux_native(controls, partial(_linux_pidfd_open, pid), code="PROCFS_DRIFT", register=handles.append)
        target, target_stat = _linux_open_proc_slot(
            handles, root, str(pid), controls, directory=True, code="PROCFS_DRIFT",
        )
        tasks, _ = _linux_open_proc_slot(
            handles, target, "task", controls, directory=True, code="TASK_ROSTER_UNPROVEN",
        )
        _linux_verify_pidfd(info, pidfd, pid, controls)
        sample = _linux_sample(
            pid, partial(_linux_roster, tasks, pid, controls), partial(_linux_scan_table, tasks, controls), controls,
        )
        _linux_verify_pidfd(info, pidfd, pid, controls)
        fresh_root, fresh_identity = _linux_proc_root(handles, controls)
        if fresh_identity != root_identity:
            raise _LinuxTaskSourceError("PROCFS_DRIFT")
        _, fresh_target = _linux_open_proc_slot(
            handles, fresh_root, str(pid), controls, directory=True, code="PROCFS_DRIFT",
        )
        if (target_stat.st_dev, target_stat.st_ino) != (fresh_target.st_dev, fresh_target.st_ino):
            raise _LinuxTaskSourceError("PROCFS_DRIFT")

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


def _strict_argument_checkpoint(controls: _LinuxTaskControls, pid: int) -> None:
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
