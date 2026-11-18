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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeAlias, Protocol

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
