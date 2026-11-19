"""测试跨平台进程判活 `dayu.process_liveness.is_pid_alive`。

设计原则：
- 唯一的「真实进程」用例是当前进程判活，因为 `os.getpid()` 必然对应当前运行的 Python 进程，
  任何 OS/CI 环境都能给出确定结果。
- 其余分支（PID 不存在、权限被拒、Win32 错误码等）全部通过 monkeypatch 直接桩住
  `os.kill` 或 Win32 `OpenProcess` 返回值，不依赖任何「某个 PID 当前空闲」或
  「子进程 PID 不会被立刻回收」这类与 OS 调度相关的不确定性。
- Windows 分支通过 `importlib.reload` 在 mock 了 `sys.platform` 和 `ctypes` 之后重新
  导入模块来覆盖，使得 `if sys.platform == "win32":` 块及其内部函数得以执行。
"""

from __future__ import annotations

import copy
import importlib
import pickle
import hashlib
import json
import pwd
import signal
import subprocess
import time
from pathlib import Path
from dataclasses import asdict, dataclass, field, replace
from collections.abc import Hashable, Mapping, Sequence
import os
import sys
import types
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from typing import Protocol, cast
from unittest.mock import MagicMock

import pytest

from dayu import process_liveness as liveness_module
from dayu.process_liveness import OwnerIdentity, current_owner_identity, is_owner_identity_alive, is_pid_alive
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
)


class _CtypesPointerLike(Protocol):
    """ctypes 指针对象的最小协议，支持 `.contents.value` 读写。"""

    @property
    def contents(self) -> _CtypesValueLike: ...


class _CtypesValueLike(Protocol):
    """ctypes 值对象的最小协议，支持 `.value` 读写。"""

    value: int

_POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX 分支专用")
_WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="Windows 分支专用")


@pytest.mark.unit
def test_is_pid_alive_returns_true_for_current_process() -> None:
    """当前进程的 PID 一定被判为存活。"""

    assert is_pid_alive(os.getpid()) is True


@pytest.mark.unit
@_POSIX_ONLY
def test_posix_branch_returns_false_on_process_lookup_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """POSIX 下 `os.kill` 抛 `ProcessLookupError` 时判定为已退出。"""

    def _raise_lookup(pid: int, sig: int) -> None:
        del pid, sig
        raise ProcessLookupError

    monkeypatch.setattr(liveness_module.os, "kill", _raise_lookup)
    assert liveness_module._is_pid_alive_posix(12345) is False


@pytest.mark.unit
@_POSIX_ONLY
def test_posix_branch_returns_true_on_permission_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """POSIX 下 `os.kill` 抛 `PermissionError` 表示目标存在、仅无权限发信号。"""

    def _raise_permission(pid: int, sig: int) -> None:
        del pid, sig
        raise PermissionError

    monkeypatch.setattr(liveness_module.os, "kill", _raise_permission)
    assert liveness_module._is_pid_alive_posix(12345) is True


@pytest.mark.unit
@_POSIX_ONLY
def test_posix_branch_returns_true_when_kill_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """POSIX 下 `os.kill(pid, 0)` 正常返回即表示目标进程存活。"""

    def _noop(pid: int, sig: int) -> None:
        del pid, sig

    monkeypatch.setattr(liveness_module.os, "kill", _noop)
    assert liveness_module._is_pid_alive_posix(12345) is True


@pytest.mark.unit
@_WINDOWS_ONLY
def test_windows_branch_returns_false_for_invalid_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 下 `OpenProcess` 失败且 last error 为 INVALID_PARAMETER 时判定为不存在。"""

    import ctypes

    set_last_error = getattr(ctypes, "set_last_error")
    kernel32 = getattr(liveness_module, "_kernel32")
    is_alive_windows = getattr(liveness_module, "_is_pid_alive_windows")

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        set_last_error(liveness_module._ERROR_INVALID_PARAMETER)
        return 0

    monkeypatch.setattr(kernel32, "OpenProcess", _fake_open_process)
    assert is_alive_windows(999999) is False


@pytest.mark.unit
@_WINDOWS_ONLY
def test_windows_branch_returns_true_for_access_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 下 `OpenProcess` 失败且 last error 为 ACCESS_DENIED 时表示目标存在。"""

    import ctypes

    set_last_error = getattr(ctypes, "set_last_error")
    kernel32 = getattr(liveness_module, "_kernel32")
    is_alive_windows = getattr(liveness_module, "_is_pid_alive_windows")

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        set_last_error(liveness_module._ERROR_ACCESS_DENIED)
        return 0

    monkeypatch.setattr(kernel32, "OpenProcess", _fake_open_process)
    assert is_alive_windows(12345) is True


@pytest.mark.unit
@_WINDOWS_ONLY
def test_windows_branch_raises_on_unexpected_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 下 `OpenProcess` 出现未预期的 winerror 时必须外抛 OSError。"""

    import ctypes

    set_last_error = getattr(ctypes, "set_last_error")
    kernel32 = getattr(liveness_module, "_kernel32")
    is_alive_windows = getattr(liveness_module, "_is_pid_alive_windows")

    _UNEXPECTED_WINERROR = 1234

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        set_last_error(_UNEXPECTED_WINERROR)
        return 0

    monkeypatch.setattr(kernel32, "OpenProcess", _fake_open_process)
    with pytest.raises(OSError):
        is_alive_windows(12345)


# ---------------------------------------------------------------------------
# macOS/Linux 上模拟 Windows 分支的测试
#
# 因为 `if sys.platform == "win32":` 块在非 Windows 平台上不会执行，
# 需要在 mock 了 sys.platform 与 ctypes 之后通过 importlib.reload
# 重新加载模块来覆盖 Windows 分支代码。
# ---------------------------------------------------------------------------


def _build_fake_kernel32(
    open_process_fn: Callable[[int, bool, int], int],
    get_exit_code_fn: Callable[[int, _CtypesPointerLike], int],
    close_handle_fn: Callable[[int], int],
) -> MagicMock:
    """构造一个伪造的 kernel32 WinDLL 对象。

    Args:
        open_process_fn: 伪造的 OpenProcess 实现。
        get_exit_code_fn: 伪造的 GetExitCodeProcess 实现。
        close_handle_fn: 伪造的 CloseHandle 实现。

    Returns:
        配置好 argtypes/restype 的 MagicMock 实例。
    """

    fake = MagicMock()
    fake.OpenProcess = open_process_fn
    fake.GetExitCodeProcess = get_exit_code_fn
    fake.CloseHandle = close_handle_fn
    return fake


class _PtrProxy:
    """代理对象，使 `.contents.value = x` 实际写入原始 ctypes 对象。

    用于在 macOS 上替代 `ctypes.byref(wintypes.DWORD())` 的返回值，
    使得 fake GetExitCodeProcess 可以通过 `ptr.contents.value = ...` 写入退出码，
    而真实代码随后读取 `exit_code.value` 能拿到相同的值。
    """

    def __init__(self, target: _CtypesValueLike) -> None:
        self._target = target

    @property
    def contents(self) -> _CtypesValueLike:
        return self._target


def _fake_byref(obj: _CtypesValueLike) -> _PtrProxy:
    """伪造的 ctypes.byref，返回代理原始对象的指针容器。

    Args:
        obj: 原始 ctypes 对象（如 wintypes.DWORD()）。

    Returns:
        代理对象，`.contents` 返回原始对象。
    """

    return _PtrProxy(obj)


@contextmanager
def _reloaded_as_windows(
    monkeypatch: pytest.MonkeyPatch,
    fake_kernel32: MagicMock,
) -> Iterator[types.ModuleType]:
    """临时将 process_liveness 模块重载为 Windows 版本。

    通过 mock sys.platform 和 ctypes.WinDLL，然后 importlib.reload 使
    `if sys.platform == "win32":` 块执行，从而覆盖 Windows 分支代码。

    同时处理 macOS 上缺失的 ctypes.WinDLL、ctypes.set_last_error 以及
    ctypes.byref 返回值类型差异。

    上下文退出时恢复原始模块状态。

    Args:
        monkeypatch: pytest 的 monkeypatch fixture。
        fake_kernel32: 伪造的 kernel32 WinDLL 对象。

    Yields:
        重载后的 Windows 版 process_liveness 模块。
    """

    # 备份当前模块。
    original_module = sys.modules["dayu.process_liveness"]
    # 备份当前 sys.platform 真值——在真实 Windows 上 finally 必须把
    # platform 还原为 "win32"（而不是硬编码 "darwin"），否则后续 reload
    # 会让 OwnerIdentity / is_pid_alive 等 Windows 分支符号残留为
    # "POSIX 视角下的旧值"，跨测试污染。
    original_platform = sys.platform

    import ctypes  # pyright: ignore[reportRedeclaration]

    # --- 注入 macOS 上缺失的 ctypes 属性 ---
    _added_attrs: list[str] = []
    _saved_attrs: dict[str, object] = {}

    def _ensure_attr(name: str, value: object) -> None:
        """如果 ctypes 没有指定属性则注入，否则备份原值。"""

        if hasattr(ctypes, name):
            _saved_attrs[name] = getattr(ctypes, name)
        else:
            _added_attrs.append(name)
        setattr(ctypes, name, value)

    def _fake_win_dll(_name: str | None = None, **kwargs: bool) -> MagicMock:
        del _name, kwargs
        return fake_kernel32

    _ensure_attr("WinDLL", _fake_win_dll)

    # set_last_error / get_last_error：macOS 上 set_last_error 不存在，
    # 需要提供一个有状态的 mock 使得 fake OpenProcess 设置的错误码能被
    # 模块内的 ctypes.get_last_error() 读取到。
    _last_error_state = [0]

    def _mock_set_last_error(code: int) -> None:
        _last_error_state[0] = code

    def _mock_get_last_error() -> int:
        return _last_error_state[0]

    _ensure_attr("set_last_error", _mock_set_last_error)
    _ensure_attr("get_last_error", _mock_get_last_error)

    _ensure_attr("byref", _fake_byref)

    # mock sys.platform 为 win32。
    monkeypatch.setattr(sys, "platform", "win32")

    try:
        # 重新加载模块，此时 sys.platform == "win32"，if 块会执行。
        reloaded = importlib.reload(liveness_module)
        yield reloaded
    finally:
        # 模块状态回滚，两个关键点（PR-130 在 Windows CI 挂掉的根因）：
        # 1. ``sys.platform`` 必须还原为 *进入前的真值*（不能硬编码
        #    "darwin"）。在真实 Windows 上若把 platform 强行改成 darwin
        #    再 reload，模块体走 POSIX 分支不会重新绑定 ``_kernel32`` /
        #    ``_is_pid_alive_windows``——而 ``importlib.reload`` 不会清空
        #    模块字典，本上下文内被覆写为 fake 的这些名字会原样残留，
        #    污染后续测试。
        # 2. ``ctypes`` 属性必须在 reload *之前* 恢复，确保真实 Windows
        #    上 reload 时 ``_kernel32 = ctypes.WinDLL("kernel32", ...)``
        #    拿到的是真 WinDLL 而不是本上下文注入的 fake。
        for name in _added_attrs:
            delattr(ctypes, name)
        for name, orig_value in _saved_attrs.items():
            setattr(ctypes, name, orig_value)
        monkeypatch.setattr(sys, "platform", original_platform)
        sys.modules["dayu.process_liveness"] = original_module
        importlib.reload(liveness_module)


@pytest.mark.unit
def test_windows_returns_false_for_invalid_pid_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：OpenProcess 返回 0 + INVALID_PARAMETER → False。"""

    import ctypes

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        ctypes.set_last_error(liveness_module._ERROR_INVALID_PARAMETER)  # type: ignore[attr-defined]
        return 0

    fake_k32 = _build_fake_kernel32(
        open_process_fn=_fake_open_process,
        get_exit_code_fn=MagicMock(),
        close_handle_fn=MagicMock(),
    )

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        assert win_mod._is_pid_alive_windows(999999) is False


@pytest.mark.unit
def test_windows_returns_true_for_access_denied_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：OpenProcess 返回 0 + ACCESS_DENIED → True。"""

    import ctypes

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        ctypes.set_last_error(liveness_module._ERROR_ACCESS_DENIED)  # type: ignore[attr-defined]
        return 0

    fake_k32 = _build_fake_kernel32(
        open_process_fn=_fake_open_process,
        get_exit_code_fn=MagicMock(),
        close_handle_fn=MagicMock(),
    )

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        assert win_mod._is_pid_alive_windows(12345) is True


@pytest.mark.unit
def test_windows_raises_on_unexpected_error_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：OpenProcess 返回 0 + 未预期 winerror → OSError。"""

    import ctypes

    _UNEXPECTED_WINERROR = 1234

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        ctypes.set_last_error(_UNEXPECTED_WINERROR)  # type: ignore[attr-defined]
        return 0

    fake_k32 = _build_fake_kernel32(
        open_process_fn=_fake_open_process,
        get_exit_code_fn=MagicMock(),
        close_handle_fn=MagicMock(),
    )

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        with pytest.raises(OSError):
            win_mod._is_pid_alive_windows(12345)


@pytest.mark.unit
def test_windows_handle_valid_still_active_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：handle 有效 + GetExitCodeProcess 返回 STILL_ACTIVE。

    覆盖 _is_pid_alive_windows 中 handle 非零、exit_code == STILL_ACTIVE 的完整路径。
    """


    fake_handle = 12345
    close_calls: list[int] = []

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        return fake_handle

    def _fake_get_exit_code(handle: int, exit_code_ptr: _CtypesPointerLike) -> int:
        assert handle == fake_handle
        exit_code_ptr.contents.value = liveness_module._STILL_ACTIVE
        return 1

    def _fake_close_handle(handle: int) -> int:
        close_calls.append(handle)
        return 1

    fake_k32 = _build_fake_kernel32(_fake_open_process, _fake_get_exit_code, _fake_close_handle)

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        assert win_mod._is_pid_alive_windows(42) is True
        assert close_calls == [fake_handle]


@pytest.mark.unit
def test_windows_handle_valid_process_exited_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：handle 有效 + exit_code != STILL_ACTIVE。

    覆盖 _is_pid_alive_windows 中进程已退出返回 False 的分支。
    """


    fake_handle = 67890
    close_calls: list[int] = []

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        return fake_handle

    def _fake_get_exit_code(handle: int, exit_code_ptr: _CtypesPointerLike) -> int:
        assert handle == fake_handle
        exit_code_ptr.contents.value = 0
        return 1

    def _fake_close_handle(handle: int) -> int:
        close_calls.append(handle)
        return 1

    fake_k32 = _build_fake_kernel32(_fake_open_process, _fake_get_exit_code, _fake_close_handle)

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        assert win_mod._is_pid_alive_windows(42) is False
        assert close_calls == [fake_handle]


@pytest.mark.unit
def test_windows_get_exit_code_fails_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 覆盖 Windows 分支：GetExitCodeProcess 返回 0 时抛 OSError。

    同时验证 CloseHandle 在 finally 块中被调用。
    """

    import ctypes

    fake_handle = 11111
    close_calls: list[int] = []

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        return fake_handle

    def _fake_get_exit_code(handle: int, exit_code_ptr: _CtypesPointerLike) -> int:
        del handle, exit_code_ptr
        ctypes.set_last_error(997)  # type: ignore[attr-defined]
        return 0

    def _fake_close_handle(handle: int) -> int:
        close_calls.append(handle)
        return 1

    fake_k32 = _build_fake_kernel32(_fake_open_process, _fake_get_exit_code, _fake_close_handle)

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        with pytest.raises(OSError):
            win_mod._is_pid_alive_windows(42)
        # CloseHandle 应在 finally 中被调用。
        assert close_calls == [fake_handle]


@pytest.mark.unit
def test_is_pid_alive_dispatches_to_windows_branch_via_reload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过 reload 后 is_pid_alive 应调用 _is_pid_alive_windows。"""


    fake_handle = 99999

    def _fake_open_process(access: int, inherit: bool, pid: int) -> int:
        del access, inherit, pid
        return fake_handle

    def _fake_get_exit_code(handle: int, exit_code_ptr: _CtypesPointerLike) -> int:
        del handle
        exit_code_ptr.contents.value = liveness_module._STILL_ACTIVE
        return 1

    def _fake_close_handle(handle: int) -> int:
        del handle
        return 1

    fake_k32 = _build_fake_kernel32(_fake_open_process, _fake_get_exit_code, _fake_close_handle)

    with _reloaded_as_windows(monkeypatch, fake_k32) as win_mod:
        assert win_mod.is_pid_alive(42) is True


# ---------------------------------------------------------------------------
# OwnerIdentity（#106）
# ---------------------------------------------------------------------------




@pytest.mark.unit
def test_current_owner_identity_returns_current_pid() -> None:
    """current_owner_identity 必须返回当前进程的 PID。"""

    identity = current_owner_identity()
    assert identity.pid == os.getpid()


@pytest.mark.unit
def test_current_owner_identity_collects_at_least_one_field() -> None:
    """主流平台至少能采集到 process_start_time 或 boot_id 之一。"""

    identity = current_owner_identity()
    assert (identity.process_start_time is not None) or (identity.boot_id is not None)


@pytest.mark.unit
def test_is_owner_identity_alive_returns_true_for_current_process() -> None:
    """当前进程身份重新采集后应判活成功。"""

    identity = current_owner_identity()
    assert is_owner_identity_alive(identity) is True


@pytest.mark.unit
def test_is_owner_identity_alive_returns_false_when_pid_dead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PID 已死时直接返回 False，不再做后续字段比对。"""

    monkeypatch.setattr(liveness_module, "is_pid_alive", lambda pid: False)
    identity = OwnerIdentity(pid=99999, process_start_time=1.0, boot_id="b")
    assert is_owner_identity_alive(identity) is False


@pytest.mark.unit
def test_is_owner_identity_alive_returns_false_when_start_time_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PID 活但 process_start_time 不一致 → PID 复用 → False。"""

    monkeypatch.setattr(liveness_module, "is_pid_alive", lambda pid: True)
    monkeypatch.setattr(liveness_module, "_get_process_start_time", lambda pid: 222.0)
    monkeypatch.setattr(liveness_module, "_get_current_boot_id", lambda: None)
    identity = OwnerIdentity(pid=12345, process_start_time=111.0, boot_id=None)
    assert is_owner_identity_alive(identity) is False


@pytest.mark.unit
def test_is_owner_identity_alive_returns_false_when_boot_id_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PID 活但 boot_id 不一致 → 重启过 → False。"""

    monkeypatch.setattr(liveness_module, "is_pid_alive", lambda pid: True)
    monkeypatch.setattr(liveness_module, "_get_process_start_time", lambda pid: None)
    monkeypatch.setattr(liveness_module, "_get_current_boot_id", lambda: "boot-new")
    identity = OwnerIdentity(pid=12345, process_start_time=None, boot_id="boot-old")
    assert is_owner_identity_alive(identity) is False


@pytest.mark.unit
def test_is_owner_identity_alive_degrades_to_pid_when_all_fields_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """所有字段都 NULL 时退化为仅 PID 判活，行为等价 is_pid_alive。"""

    monkeypatch.setattr(liveness_module, "is_pid_alive", lambda pid: True)
    monkeypatch.setattr(liveness_module, "_get_process_start_time", lambda pid: None)
    monkeypatch.setattr(liveness_module, "_get_current_boot_id", lambda: None)
    identity = OwnerIdentity(pid=12345, process_start_time=None, boot_id=None)
    assert is_owner_identity_alive(identity) is True


@pytest.mark.unit
def test_is_owner_identity_alive_skips_field_when_either_side_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """任一侧字段 NULL 则该字段不参与等值；剩余字段一致即视为同 owner。"""

    monkeypatch.setattr(liveness_module, "is_pid_alive", lambda pid: True)
    # stored has start_time but current采集失败 → start_time 不参与
    monkeypatch.setattr(liveness_module, "_get_process_start_time", lambda pid: None)
    monkeypatch.setattr(liveness_module, "_get_current_boot_id", lambda: "boot-x")
    identity = OwnerIdentity(pid=12345, process_start_time=111.0, boot_id="boot-x")
    assert is_owner_identity_alive(identity) is True


class _ProbeClock:
    """同代测试时钟；真实transport用单调ns，其余测试可注入固定值。"""

    epoch = "a" * 64
    fixed: int | None = None
    broken = False

    def monotonic_epoch_identity_sha256(self) -> str:
        """无参数；返回固定epoch；故障时抛合成错误。"""
        if self.broken:
            raise RuntimeError("synthetic clock")
        return self.epoch

    def now_monotonic_ns(self) -> int:
        """无参数；返回同一系统单调域或固定测试值；无I/O。"""
        return time.monotonic_ns() if self.fixed is None else self.fixed

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1
    ) -> None:
        """参数为目标/取消；测试无实际等待；取消异常原样。"""
        del target_monotonic_ns
        cancellation.raise_if_cancelled()


class _ProbeCancel:
    """固定状态的合成令牌。"""

    cancelled = False
    broken = False

    def raise_if_cancelled(self) -> None:
        """无参数；检查合成取消；失败抛原neutral码/合成故障。"""
        if self.broken:
            raise RuntimeError("synthetic control")
        if self.cancelled:
            raise OfficialLauncherEvidenceError(
                code=OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="TOKEN_CANCELLED"
            )


@dataclass
class _ProbeHarness:
    """固定tool槽全部映射到owned文件；真实Popen只启动常量合成Python。"""

    home: Path
    tool: Path
    clock: _ProbeClock
    cancel: _ProbeCancel
    script: str
    calls: list[tuple[tuple[str, ...], tuple[tuple[str, str], ...]]]
    processes: list[subprocess.Popen[bytes]]
    spawn_error: bool = False
    mutate_tool: bool = False

    def request(
        self,
        operation: liveness_module.ManagerProbeOperationV1 | None = None,
        name: str | None = None,
        environment: tuple[tuple[str, str], ...] = (),
    ) -> liveness_module.OfficialLauncherManagerProbeRequestV1:
        """参数为固定操作；返回绑定测试passwd的请求；非法字段照常抛错。"""
        return liveness_module.OfficialLauncherManagerProbeRequestV1(
            operation=operation or ("MAC_GUI_PRINT" if sys.platform == "darwin" else "LINUX_MANAGER_ENV"),
            expected_uid=os.getuid(),
            expected_gid=os.getgid(),
            account_home=self.home,
            unit_name=name,
            root_environment=environment,
            expected_monotonic_epoch_identity_sha256="a" * 64,
        )

    def run(self, seconds: float = 3) -> liveness_module.OfficialLauncherManagerProbeOutputV1:
        """参数为合成deadline间隔；走真实public runner；错误原样抛出。"""
        now = self.clock.now_monotonic_ns()
        return liveness_module.run_official_launcher_manager_probe_v1(
            request=self.request(),
            deadline_monotonic_ns=now + int(seconds * 1_000_000_000),
            monotonic_clock=self.clock,
            cancellation=self.cancel,
        )


@pytest.fixture
def probe_harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_ProbeHarness]:
    """仅底层OS元数据/固定tool Popen替身；真实child由测试自己持有和清理。"""
    if os.name != "posix":
        pytest.skip("manager probe supports POSIX only")
    native_mac = sys.platform == "darwin"
    home = tmp_path.resolve() / "home"
    home.mkdir(mode=0o700)
    native_parent = home / ("native-bin" if native_mac else "native-usr")
    native_parent.mkdir(mode=0o700)
    tools = native_parent if native_mac else native_parent / "bin"
    if tools != native_parent:
        tools.mkdir(mode=0o700)
    tool = tools / ("launchctl" if native_mac else "systemctl")
    tool.write_bytes(b"synthetic-native-tool")
    tool.chmod(0o500)
    native_inodes = {(p.stat().st_dev, p.stat().st_ino) for p in (native_parent, tools, tool)}
    root = os.stat("/")
    original_open, original_fstat, original_stat = os.open, os.fstat, os.stat
    original_popen = subprocess.Popen
    harness = _ProbeHarness(home, tool, _ProbeClock(), _ProbeCancel(), "print('synthetic transport')", [], [])
    monkeypatch.setattr(
        pwd,
        "getpwuid",
        lambda uid: pwd.struct_passwd(("synthetic", "x", uid, os.getgid(), "", str(home), "/bin/false")),
    )

    def stat_owner(info: os.stat_result) -> os.stat_result:
        """参数为owned stat；仅native槽模拟root owner；返回标准stat。"""
        if (info.st_dev, info.st_ino) not in native_inodes:
            return info
        values = list(info)
        values[4], values[5] = 0, 0
        return os.stat_result(
            values, {"st_atime_ns": info.st_atime_ns, "st_mtime_ns": info.st_mtime_ns, "st_ctime_ns": info.st_ctime_ns}
        )

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """固定根bin槽映射到owned目录，其余路径真实nofollow；返回owned FD。"""
        if str(path) == ("bin" if native_mac else "usr") and dir_fd is not None:
            info = original_fstat(dir_fd)
            if (info.st_dev, info.st_ino) == (root.st_dev, root.st_ino):
                return original_open(native_parent, flags, mode)
        return original_open(path, flags, mode, dir_fd=dir_fd)

    def fstat_file(fd: int) -> os.stat_result:
        """返回同一owned inode的合成owner，其余真实stat；OS错误原样。"""
        return stat_owner(original_fstat(fd))

    def stat_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes] | int,
        *,
        dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> os.stat_result:
        """返回同一owned inode的stat；不读取实际tool文件或服务定义。"""
        return stat_owner(original_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks))

    def popen(
        args: Sequence[str],
        *,
        env: Mapping[str, str],
        cwd: str,
        stdin: int,
        stdout: int,
        stderr: int,
        close_fds: bool,
        start_new_session: bool,
    ) -> subprocess.Popen[bytes]:
        """assert真实fixed command配置，最底层替换为owned合成Python；无真实manager执行。"""
        expected_argv = (
            ("/bin/launchctl", "print", f"gui/{os.getuid()}")
            if native_mac
            else ("/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password", "show-environment")
        )
        assert tuple(args) == expected_argv
        assert cwd == "/" and stdin == subprocess.DEVNULL and stdout == subprocess.PIPE and stderr == subprocess.PIPE
        assert close_fds is True and start_new_session is True
        expected_env = {"HOME": str(home), "LANG": "C", "LC_ALL": "C", "PATH": ""}
        if not native_mac:
            expected_env.update(
                DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{os.getuid()}/bus",
                XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}",
            )
        assert dict(env) == expected_env
        harness.calls.append((tuple(args), tuple(env.items())))
        if harness.spawn_error:
            raise OSError("synthetic spawn failure")
        process = original_popen(
            (sys.executable, "-I", "-B", "-c", harness.script),
            env=dict(env),
            cwd=cwd,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            close_fds=close_fds,
            start_new_session=start_new_session,
        )
        harness.processes.append(process)
        if harness.mutate_tool:
            tool.chmod(0o700)
            tool.write_bytes(b"synthetic different tool bytes")
            tool.chmod(0o500)
        return process

    monkeypatch.setattr(os, "open", open_file)
    monkeypatch.setattr(os, "fstat", fstat_file)
    monkeypatch.setattr(os, "stat", stat_file)
    monkeypatch.setattr(subprocess, "Popen", popen)
    try:
        yield harness
    finally:
        for process in harness.processes:
            # 已失败的实现也不能让fixture残留owned child；正常断言另核owner已wait。
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=2)
            for stream in (process.stdout, process.stderr):
                if stream is not None and not stream.closed:
                    stream.close()


@pytest.mark.parametrize(
    "script,code,output",
    [("print('synthetic transport')", 0, b"synthetic transport\n"), ("import sys; sys.exit(7)", 7, b"")],
)
def test_p2_probe_real_owned_transport(probe_harness: _ProbeHarness, script: str, code: int, output: bytes) -> None:
    """真实owned child只证明transport/PGID终态，不冒充原生manager实跑。"""
    probe_harness.script = script
    result = probe_harness.run()
    assert (result.returncode, result.stdout, result.stderr) == (code, output, b"")
    assert result.owned_process_group_empty and probe_harness.processes[0].returncode == code
    assert all(s is None or s.closed for s in (probe_harness.processes[0].stdout, probe_harness.processes[0].stderr))


@pytest.mark.parametrize(
    "kind,detail",
    [
        ("stdout", "OUTPUT_LIMIT"),
        ("stderr", "OUTPUT_LIMIT"),
        ("encoding", "OUTPUT_ENCODING_INVALID"),
        ("spawn", "SPAWN_FAILED"),
        ("tool-drift", "TOOL_DRIFT"),
        ("deadline", "DEADLINE_EXCEEDED"),
    ],
)
def test_p2_probe_owned_fault_cleanup(probe_harness: _ProbeHarness, kind: str, detail: str) -> None:
    """真实固定owned子进程的限额/错误/超时仍由owner wait并关闭全部pipe。"""
    if kind in ("stdout", "stderr"):
        fd = 1 if kind == "stdout" else 2
        probe_harness.script = f"import os; os.write({fd}, b'x' * ((1 << 20) + 65536))"
    elif kind == "encoding":
        probe_harness.script = "import os; os.write(1, b'\\xff')"
    elif kind == "spawn":
        probe_harness.spawn_error = True
    elif kind == "tool-drift":
        probe_harness.mutate_tool = True
    else:
        probe_harness.script = "import time; time.sleep(30)"
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        probe_harness.run(0.15 if kind == "deadline" else 3)
    assert error.value.detail_code == detail
    assert all(p.returncode is not None for p in probe_harness.processes)


def test_p2_probe_selector_setup_failure_is_owned(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Popen之后selector构造失败不能绕过group cleanup。"""
    probe_harness.script = "import time; time.sleep(30)"

    def broken_selector() -> liveness_module.selectors.BaseSelector:
        """合成构造失败，无参数/无正常返回。"""
        raise OSError("synthetic selector setup")

    monkeypatch.setattr(liveness_module.selectors, "DefaultSelector", broken_selector)
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1):
        probe_harness.run()
    assert probe_harness.processes and all(p.returncode is not None for p in probe_harness.processes)


def test_p2_probe_owned_descendant_group_cleanup(probe_harness: _ProbeHarness) -> None:
    """期限清理覆盖同group owned后代，父handler先reap其child。"""
    probe_harness.script = """import signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(30)'])
def stop(signum, frame):
    child.wait(timeout=1)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print('synthetic child tree', flush=True)
time.sleep(30)
"""
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        probe_harness.run(0.2)
    assert error.value.detail_code == "DEADLINE_EXCEEDED"
    process = probe_harness.processes[0]
    assert process.returncode is not None
    with pytest.raises(ProcessLookupError):
        os.killpg(process.pid, 0)


@pytest.mark.parametrize("kind", ["wrong-home", "wrong-uid", "unsafe-home", "missing-home", "symlink-home"])
def test_p2_probe_passwd_and_held_home(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """账户home必须来自passwd且安全nofollow；失败前不spawn。"""
    if kind == "wrong-home":
        monkeypatch.setattr(
            pwd,
            "getpwuid",
            lambda uid: pwd.struct_passwd(("synthetic", "x", uid, os.getgid(), "", "/wrong-home", "/bin/false")),
        )
    elif kind == "wrong-uid":
        monkeypatch.setattr(
            pwd,
            "getpwuid",
            lambda uid: pwd.struct_passwd(
                ("synthetic", "x", uid + 1, os.getgid(), "", str(probe_harness.home), "/bin/false")
            ),
        )
    elif kind == "unsafe-home":
        probe_harness.home.chmod(0o777)
    elif kind == "missing-home":
        probe_harness.home = probe_harness.home / "missing"
    else:
        link = probe_harness.home.parent / "link"
        link.symlink_to(probe_harness.home, target_is_directory=True)
        probe_harness.home = link
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1):
        probe_harness.run()
    assert not probe_harness.calls


@pytest.mark.parametrize("kind", ["cancel", "control", "epoch", "clock", "negative", "expired", "overflow"])
def test_p2_probe_control_precedence(probe_harness: _ProbeHarness, kind: str) -> None:
    """控制能力在任何native spawn前失败，clock代不被重置。"""
    deadline = time.monotonic_ns() + 3_000_000_000
    if kind == "cancel":
        probe_harness.cancel.cancelled = True
    elif kind == "control":
        probe_harness.cancel.broken = True
    elif kind == "epoch":
        probe_harness.clock.epoch = "b" * 64
    elif kind == "clock":
        probe_harness.clock.broken = True
    elif kind == "negative":
        probe_harness.clock.fixed = -1
    elif kind == "expired":
        probe_harness.clock.fixed = deadline
    else:
        deadline = (1 << 63) - 1
        probe_harness.clock.fixed = deadline - 1
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        liveness_module.run_official_launcher_manager_probe_v1(
            request=probe_harness.request(),
            deadline_monotonic_ns=deadline,
            monotonic_clock=probe_harness.clock,
            cancellation=probe_harness.cancel,
        )
    assert (
        error.value.detail_code
        == {
            "cancel": "CANCELLED",
            "control": "CONTROL_FAILED",
            "epoch": "CLOCK_EPOCH_DRIFT",
            "clock": "CLOCK_INVALID",
            "negative": "CLOCK_INVALID",
            "expired": "DEADLINE_EXCEEDED",
            "overflow": "CLOCK_INVALID",
        }[kind]
    )
    assert not probe_harness.calls


@pytest.mark.parametrize(
    "operation,name",
    [
        ("MAC_GUI_PRINT", None),
        ("MAC_GUI_DISABLED", None),
        ("MAC_SERVICE_PRINT", "com.dayu.wechat.alpha"),
        ("LINUX_MANAGER_ENV", None),
        ("LINUX_UNIT_PATHS", None),
        ("LINUX_UNIT_FILES", None),
        ("LINUX_LOADED_UNITS", None),
        ("LINUX_SERVICE_SHOW", "com.dayu.wechat.alpha.service"),
    ],
)
def test_p2_probe_exact_eight_argv(
    probe_harness: _ProbeHarness,
    monkeypatch: pytest.MonkeyPatch,
    operation: liveness_module.ManagerProbeOperationV1,
    name: str | None,
) -> None:
    """独立固定tuple oracle核八op；不执行任何真实原生命令。"""
    monkeypatch.setattr(sys, "platform", "darwin" if operation.startswith("MAC_") else "linux")
    request = probe_harness.request(operation, name)
    argv, env = liveness_module._probe_command(request)
    prefix = ("/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password")
    uid = os.getuid()
    expected = {
        "MAC_GUI_PRINT": ("/bin/launchctl", "print", f"gui/{uid}"),
        "MAC_GUI_DISABLED": ("/bin/launchctl", "print-disabled", f"gui/{uid}"),
        "MAC_SERVICE_PRINT": ("/bin/launchctl", "print", f"gui/{uid}/{name}"),
        "LINUX_MANAGER_ENV": (*prefix, "show-environment"),
        "LINUX_UNIT_PATHS": ("/usr/bin/systemd-analyze", "--user", "unit-paths"),
        "LINUX_UNIT_FILES": (*prefix, "list-unit-files", "--all", "--type=service", "--no-legend", "--plain"),
        "LINUX_LOADED_UNITS": (*prefix, "list-units", "--all", "--type=service", "--no-legend", "--plain"),
        "LINUX_SERVICE_SHOW": (
            *prefix,
            "show",
            name or "",
            "--property=Id",
            "--property=Names",
            "--property=LoadState",
            "--property=ActiveState",
            "--property=SubState",
            "--property=MainPID",
            "--property=FragmentPath",
            "--property=DropInPaths",
            "--property=UnitFileState",
            "--property=ExecStart",
        ),
    }
    assert argv == expected[operation]
    assert env["HOME"] == str(probe_harness.home) and env["PATH"] == ""
    assert list(env) == sorted(env)
    assert set(env) == (
        {"HOME", "LANG", "LC_ALL", "PATH"}
        if operation.startswith("MAC_")
        else {"HOME", "LANG", "LC_ALL", "PATH", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"}
    )


@pytest.mark.parametrize("name", ["", "-option", ".", "..", "slash/name", "name\ncontrol"])
def test_p2_probe_rejects_unit_injection(probe_harness: _ProbeHarness, name: str) -> None:
    """unit token不能成为shell/option/path injection。"""
    with pytest.raises(ValueError):
        probe_harness.request("MAC_SERVICE_PRINT", name)


@pytest.mark.parametrize(
    "environment",
    [
        (("PATH", "/unsafe"),),
        (("XDG_CONFIG_HOME", "/one/../two"),),
        (("SYSTEMD_UNIT_PATH", ":"),),
        (("XDG_CONFIG_HOME", "/one:/two"),),
        (("XDG_DATA_HOME", "/one"), ("XDG_CONFIG_HOME", "/two")),
    ],
)
def test_p2_probe_root_environment_closed(
    probe_harness: _ProbeHarness, environment: tuple[tuple[str, str], ...]
) -> None:
    """manager根环境白名单和原路径词法严格闭合。"""
    with pytest.raises(ValueError):
        probe_harness.request("LINUX_UNIT_PATHS", None, environment)


def test_p2_probe_valid_root_environment(probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    """尾部默认path扩展仅SYSTEMD_UNIT_PATH允许，不覆盖base env。"""
    monkeypatch.setattr(sys, "platform", "linux")
    request = probe_harness.request(
        "LINUX_UNIT_PATHS", None, (("SYSTEMD_UNIT_PATH", "/one:"), ("XDG_CONFIG_HOME", "/config"))
    )
    _, env = liveness_module._probe_command(request)
    assert env["SYSTEMD_UNIT_PATH"] == "/one:" and env["XDG_CONFIG_HOME"] == "/config"


@dataclass
class _OwnedState:
    """pure native process替身，记录reap边界而不访问系统。"""

    pid: int = 987654
    reaped: bool = False
    timeout: bool = False
    returncode: int | None = None

    def wait(self, timeout: float) -> int:
        """参数为固定cleanup预算；模拟唯一reap；timeout时抛同型异常。"""
        assert timeout == 1.0
        if self.timeout:
            raise subprocess.TimeoutExpired("synthetic-owned", timeout)
        self.reaped = True
        self.returncode = 0
        return 0


@pytest.mark.parametrize("states", [(False, True, False, True, True), (True, True)])
def test_p2_cleanup_requires_two_consecutive_empty_checks(
    monkeypatch: pytest.MonkeyPatch, states: tuple[bool, ...]
) -> None:
    """reap后必须两次连续空组，任何TERM/KILL不得越过reap。"""
    process = _OwnedState()
    seen: list[int] = []
    checked: list[bool] = []

    def signal_group(pid: int, sig: int) -> None:
        """验证owned group和reap边界；返回无；伪造其它PID即断言失败。"""
        assert pid == process.pid and not process.reaped
        seen.append(sig)

    def group_empty(pid: int) -> bool:
        """核reap后方可判定；返回序列中的实际synthetic事实。"""
        assert pid == process.pid and process.reaped
        answer = states[len(checked)]
        checked.append(answer)
        return answer

    monkeypatch.setattr(os, "killpg", signal_group)
    monkeypatch.setattr(liveness_module, "_probe_wait_owned_exit", lambda p, timeout: False)
    monkeypatch.setattr(liveness_module, "_probe_group_empty", group_empty)
    monkeypatch.setattr(liveness_module.select, "select", lambda r, w, x, timeout: ([], [], []))
    liveness_module._probe_finish_owned(cast(subprocess.Popen[bytes], process))
    assert seen == [signal.SIGTERM, signal.SIGKILL]
    assert tuple(checked) == states


@pytest.mark.parametrize("kind", ["timeout", "nonempty", "watch-failure", "signal-error"])
def test_p2_cleanup_faults_never_skip_wait(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """grace/native signal出错仍强制wait；未证明空组/终态不得成功。"""
    process = _OwnedState(timeout=kind == "timeout")
    seen: list[int] = []

    def signal_group(pid: int, sig: int) -> None:
        """合成signal故障仍记录KILL；不接触真实PID。"""
        assert pid == process.pid and not process.reaped
        seen.append(sig)
        if kind == "signal-error":
            raise PermissionError("synthetic zombie group")

    def wait_exit(p: subprocess.Popen[bytes], timeout: float) -> bool:
        """合成grace watch故障；owner仍必须KILL/wait。"""
        del p, timeout
        if kind == "watch-failure":
            raise OSError("synthetic watch")
        return False

    monkeypatch.setattr(os, "killpg", signal_group)
    monkeypatch.setattr(liveness_module, "_probe_wait_owned_exit", wait_exit)
    monkeypatch.setattr(liveness_module, "_probe_group_empty", lambda pid: kind != "nonempty")
    monkeypatch.setattr(liveness_module.select, "select", lambda r, w, x, timeout: ([], [], []))
    if kind in ("timeout", "nonempty"):
        with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
            liveness_module._probe_finish_owned(cast(subprocess.Popen[bytes], process))
        assert error.value.detail_code == ("PROCESS_EXIT_UNKNOWN" if kind == "timeout" else "GROUP_NOT_EMPTY")
    else:
        liveness_module._probe_finish_owned(cast(subprocess.Popen[bytes], process))
        assert process.reaped
    assert seen == [signal.SIGTERM, signal.SIGKILL]


def test_p2_linux_waitid_branch_is_nonreaping(monkeypatch: pytest.MonkeyPatch) -> None:
    """Linux分支pure ABI替身核WNOWAIT和固定重试，非Linux native实测声明。"""
    calls: list[tuple[int, int, int]] = []

    def waitid(id_type: int, pid: int, flags: int) -> int | None:
        """返回一个待重试后出现的合成终态；只记录给定owned PID。"""
        calls.append((id_type, pid, flags))
        return 1 if len(calls) == 2 else None

    monkeypatch.setattr(sys, "platform", "linux")
    for name, value in [("P_PID", 1), ("WEXITED", 4), ("WNOHANG", 1), ("WNOWAIT", 8)]:
        monkeypatch.setattr(os, name, value, raising=False)
    monkeypatch.setattr(os, "waitid", waitid, raising=False)
    monkeypatch.setattr(liveness_module.select, "select", lambda r, w, x, timeout: ([], [], []))
    assert liveness_module._probe_wait_owned_exit(cast(subprocess.Popen[bytes], _OwnedState()), 0.1)
    assert calls == [(1, 987654, 13), (1, 987654, 13)]


@pytest.mark.parametrize("kind", ["selector-runtime", "allocation", "nonblocking"])
def test_p2_postspawn_preparation_failure_is_closed(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """capture allocation/selector/nonblocking失败都在真实owned清理finally以内。"""
    probe_harness.script = "import time; time.sleep(30)"
    if kind == "selector-runtime":

        def selector() -> liveness_module.selectors.BaseSelector:
            """模拟未知准备异常；没有正常返回。"""
            raise RuntimeError("synthetic preparation")

        monkeypatch.setattr(liveness_module.selectors, "DefaultSelector", selector)
    elif kind == "allocation":

        def allocate() -> bytearray:
            """模拟capture分配错误；没有正常返回。"""
            raise MemoryError("synthetic capture allocation")

        monkeypatch.setattr(liveness_module, "bytearray", allocate, raising=False)
    else:

        def blocking(fd: int, value: bool) -> None:
            """模拟已spawn pipe准备错误；没有正常返回。"""
            del fd, value
            raise OSError("synthetic nonblocking setup")

        monkeypatch.setattr(os, "set_blocking", blocking)
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        probe_harness.run()
    assert error.value.detail_code == "PROCESS_EXIT_UNKNOWN"
    assert all(p.returncode is not None for p in probe_harness.processes)
    assert all(stream is None or stream.closed for p in probe_harness.processes for stream in (p.stdout, p.stderr))


@pytest.mark.parametrize("kind", ["unsafe-tool", "symlink-tool", "hardlink-tool", "home-drift", "passwd-error"])
def test_p2_source_rejects_identity_drift(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """真实held源身份不明时拒绝，含home postflight和passwd能力故障。"""
    if kind == "unsafe-tool":
        probe_harness.tool.chmod(0o666)
    elif kind == "symlink-tool":
        probe_harness.tool.unlink()
        probe_harness.tool.symlink_to("missing-synthetic")
    elif kind == "hardlink-tool":
        os.link(probe_harness.tool, probe_harness.tool.with_name("alias"))
    elif kind == "home-drift":
        calls = 0

        def password(uid: int) -> pwd.struct_passwd:
            """第二次passwd读取模拟home身份变化；只返回synthetic数据。"""
            nonlocal calls
            calls += 1
            return pwd.struct_passwd(
                (
                    "synthetic",
                    "x",
                    uid,
                    os.getgid(),
                    "",
                    str(probe_harness.home) if calls == 1 else "/changed",
                    "/bin/false",
                )
            )

        monkeypatch.setattr(pwd, "getpwuid", password)
    else:

        def password_error(uid: int) -> pwd.struct_passwd:
            """模拟账户源故障；不查询任何真实账户。"""
            del uid
            raise KeyError("synthetic account")

        monkeypatch.setattr(pwd, "getpwuid", password_error)
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1):
        probe_harness.run()
    assert all(p.returncode is not None for p in probe_harness.processes)


@pytest.mark.parametrize(
    "key,value",
    [
        ("expected_uid", True),
        ("expected_gid", -1),
        ("expected_monotonic_epoch_identity_sha256", "A" * 64),
        ("unit_name", "unexpected"),
        ("operation", "FOREIGN"),
        ("root_environment", (("PATH", "/wrong"),)),
    ],
)
def test_p2_request_constructor_closed(
    probe_harness: _ProbeHarness, key: str, value: int | str | tuple[tuple[str, str], ...]
) -> None:
    """公开request拒绝坏typed/闭集，而非仅依靠正常builder。"""
    with pytest.raises(ValueError):
        replace(probe_harness.request(), **{key: value})


@pytest.mark.parametrize(
    "key,value",
    [
        ("uid", True),
        ("gid", -1),
        ("st_dev", -1),
        ("st_ino", 1 << 63),
        ("mode", 0o10000),
        ("nlink", False),
        ("size", -1),
        ("mtime_ns", True),
        ("ctime_ns", -1),
        ("file_sha256", "not-a-hash"),
        ("path", Path("relative")),
    ],
)
def test_p2_file_identity_constructor_closed(probe_harness: _ProbeHarness, key: str, value: int | str | Path) -> None:
    """公开文件身份校验所有数值边界和path/hash。"""
    base = liveness_module.OfficialLauncherProbeFileIdentityV1(
        path=probe_harness.home / "synthetic",
        st_dev=1,
        st_ino=2,
        uid=0,
        gid=0,
        mode=0o500,
        nlink=1,
        size=0,
        mtime_ns=1,
        ctime_ns=1,
        file_sha256=hashlib.sha256(b"").hexdigest(),
    )
    with pytest.raises(ValueError):
        replace(base, **{key: value})


@dataclass
class _CloseRecorder:
    """pure resource替身，close先记录再按请求失败。"""

    fail: bool = False
    closed: bool = False

    def close(self) -> None:
        """无参数；记录已关闭；合成错误供owner统一裁决。"""
        self.closed = True
        if self.fail:
            raise OSError("synthetic close")


@dataclass
class _CaptureResources:
    """仅close所需pipe字段的明确native替身。"""

    stdout: _CloseRecorder
    stderr: _CloseRecorder


@pytest.mark.parametrize("which", [0, 1, 2, 3])
def test_p2_capture_closes_all_even_if_one_close_fails(which: int) -> None:
    """任何selector/watch/pipe先关闭再报错，不应跳过其它资源。"""
    resources = [_CloseRecorder(fail=i == which) for i in range(4)]
    process = _CaptureResources(resources[2], resources[3])
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        liveness_module._probe_close_capture(
            cast(liveness_module.selectors.BaseSelector, resources[0]),
            cast(liveness_module._ProbeClosable, resources[1]),
            cast(subprocess.Popen[bytes], process),
        )
    assert error.value.detail_code == "FD_CLOSE_FAILED"
    assert all(r.closed for r in resources)


@pytest.mark.parametrize("kind", ["late", "close-error"])
def test_p2_probe_final_source_close_is_checked(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """最后source FD close之后仍核deadline，关闭错误也不能产生正常output。"""
    before = probe_harness.tool.stat()
    original_close, original_fstat = os.close, os.fstat
    closes = 0

    def close_file(fd: int) -> None:
        """只在original tool FD最后关闭时推进测试时钟/报告错误。"""
        nonlocal closes
        info = original_fstat(fd)
        same_tool = (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino)
        original_close(fd)
        if same_tool:
            closes += 1
            if closes == 2:
                if kind == "close-error":
                    raise OSError("synthetic final close")
                probe_harness.clock.fixed = time.monotonic_ns() + 10_000_000_000

    monkeypatch.setattr(os, "close", close_file)
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        probe_harness.run()
    assert error.value.detail_code == ("DEADLINE_EXCEEDED" if kind == "late" else "FD_CLOSE_FAILED")
    assert closes == 2 and all(p.returncode is not None for p in probe_harness.processes)


def test_p2_tool_directory_close_failure_does_not_orphan_file_fd(
    probe_harness: _ProbeHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """目录链close在返回工具FD前失败时，已打开工具本身也必须被owner关闭。"""
    info = probe_harness.tool.parent.stat()
    original_open, original_close, original_fstat = os.open, os.close, os.fstat
    live: set[int] = set()
    raised = False

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """跟踪底层owned FD，不绕过tool实际open/身份核验。"""
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        live.add(fd)
        return fd

    def close_file(fd: int) -> None:
        """真实close后只在tool parent模拟一次失败报告。"""
        nonlocal raised
        at = original_fstat(fd)
        original_close(fd)
        live.discard(fd)
        if not raised and (at.st_dev, at.st_ino) == (info.st_dev, info.st_ino):
            raised = True
            raise OSError("synthetic tool directory close")

    monkeypatch.setattr(os, "open", open_file)
    monkeypatch.setattr(os, "close", close_file)
    with pytest.raises(liveness_module.OfficialLauncherManagerProbeErrorV1) as error:
        probe_harness.run()
    assert error.value.detail_code == "FD_CLOSE_FAILED" and raised
    assert not live and not probe_harness.processes


_ARGV_PID = 4242
_ARGV_MARKER = "synthetic-argv-marker"
_ARGV_WAIT_SECONDS = 5


class _ArgvCancellation(_ProbeCancel):
    """可在指定检查点执行同步控制的合成取消来源。"""

    def __init__(self) -> None:
        """初始化合成计数和空回调，无入参、返回或异常。"""
        self.checks = 0
        self.action: Callable[[int], None] | None = None

    def raise_if_cancelled(self) -> None:
        """记录检查并执行合成动作，无返回，传播测试控制错误。"""
        self.checks += 1
        if self.action is not None:
            self.action(self.checks)
        super().raise_if_cancelled()


@dataclass
class _ArgvHarness:
    """测试在同一 owner 下复用控制与预算。"""

    cancellation: _ArgvCancellation = field(default_factory=_ArgvCancellation)
    clock: _ProbeClock = field(default_factory=_ProbeClock)
    budget: liveness_module._StrictProcessReadBudgetV1 = field(
        default_factory=liveness_module._StrictProcessReadBudgetV1,
    )
    lock: liveness_module.LockType = field(default_factory=Lock)
    controls: liveness_module._LinuxTaskControls = field(init=False)

    def __post_init__(self) -> None:
        """绑定共享期限、时钟和控制对象，无入参、返回或异常。"""
        self.controls = liveness_module._LinuxTaskControls(
            deadline_monotonic_ns=2, expected_monotonic_epoch_identity_sha256=_ProbeClock.epoch,
            clock=self.clock, cancellation=self.cancellation,
        )

    def take(self, raw: bytearray) -> liveness_module.StrictProcessArgumentsV1:
        """接管合成 raw，返回参数所有者，失败交由生产工厂清理。"""
        return liveness_module._take_strict_process_arguments_v1(
            raw, pid=_ARGV_PID, controls=self.controls, budget=self.budget, owner_lock=self.lock,
        )


@dataclass
class _ArgvConsumer:
    """仅记录固定合成词或执行合成消费者动作。"""

    action: Callable[[], None] | None = None
    received: list[tuple[str, ...]] = field(default_factory=list)

    def consume_v1(self, *, words: tuple[str, ...]) -> None:
        """记录合成 words 后执行可选动作，无返回，传播动作异常。"""
        self.received.append(words)
        if self.action is not None:
            self.action()


@pytest.fixture
def argv_harness() -> _ArgvHarness:
    """返回固定时钟的私有合成 owner，无入参和预期异常。"""
    harness = _ArgvHarness()
    harness.clock.fixed = 1
    return harness


def _assert_argv_error_opaque(error: liveness_module.StrictProcessObservationErrorV1) -> None:
    """核查 owner 堆栈及错误链不含合成标记，无返回，失配抛断言。"""
    assert error.__cause__ is None
    assert error.__context__ is None
    assert _ARGV_MARKER not in repr(error)
    frame = error.__traceback__
    while frame is not None:
        name = frame.tb_frame.f_globals.get("__name__")
        if name == liveness_module.__name__:
            assert all(_ARGV_MARKER not in repr(value) for value in frame.tb_frame.f_locals.values())
        elif name == __name__:
            assert frame.tb_frame.f_code.co_name != "raise_action"
        frame = frame.tb_next


@pytest.mark.parametrize("words", [("",), ("", "词🚀", "", "e\u0301", "")])
def test_s3a_argv_opaque_one_borrow(
    argv_harness: _ArgvHarness, words: tuple[str, ...],
) -> None:
    """给定各形状原字面词，验证一次借出、容量归还和关闭，无返回，失配抛断言。"""
    raw = bytearray("\0".join((*words, "")).encode())
    allocated = len(raw)
    baseline = replace(argv_harness.budget)
    arguments = argv_harness.take(raw)
    consumer = _ArgvConsumer()
    assert argv_harness.budget.available_live_argv_bytes == baseline.available_live_argv_bytes - allocated
    assert argv_harness.budget.remaining_argv_source_bytes == baseline.remaining_argv_source_bytes - allocated
    assert argv_harness.budget.remaining_argv_words == baseline.remaining_argv_words - len(words)
    assert arguments.consume_for_launcher_classification_v1(consumer=consumer) is None
    assert consumer.received == [words] and raw == bytearray(allocated)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^ARGV_CLOSED$"):
        arguments.consume_for_launcher_classification_v1(consumer=consumer)
    arguments.close_v1()
    arguments.close_v1()
    assert len(consumer.received) == 1
    assert argv_harness.budget.available_live_argv_bytes == baseline.available_live_argv_bytes
    assert argv_harness.budget.available_decoded_argv_bytes == baseline.available_decoded_argv_bytes


def test_s3a_argv_blocks_ordinary_exports(argv_harness: _ArgvHarness) -> None:
    """验证合成容器的 repr、普通序列化、复制和字典边界，无返回，失配抛断言。"""
    raw = bytearray((_ARGV_MARKER + "\0").encode())
    first = argv_harness.take(raw)
    second = argv_harness.take(bytearray(raw))
    admitted = replace(argv_harness.budget)
    checks = argv_harness.cancellation.checks
    try:
        assert first is not second and first != second and first == first
        assert not isinstance(first, Hashable)
        assert repr(first) == str(first) == "<StrictProcessArgumentsV1 protected>"
        assert _ARGV_MARKER not in repr([first])
        with pytest.raises(TypeError, match="^StrictProcessArgumentsV1 cannot be copied or serialized$"):
            first.__getstate__()
        for export in (copy.copy, copy.deepcopy, pickle.dumps, vars, hash):
            with pytest.raises(TypeError):
                export(first)
        with pytest.raises(TypeError):
            asdict(cast(_ArgvConsumer, first))
        with pytest.raises(TypeError):
            first.__reduce__()
        with pytest.raises(TypeError):
            liveness_module.StrictProcessArgumentsV1()
        assert raw == (_ARGV_MARKER + "\0").encode()
        assert argv_harness.budget == admitted and argv_harness.cancellation.checks == checks

        consumer = _ArgvConsumer()
        first.consume_for_launcher_classification_v1(consumer=consumer)
        assert consumer.received == [(_ARGV_MARKER,)]
    finally:
        second.close_v1()
        first.close_v1()
    assert raw == bytearray(len(raw))


@pytest.mark.parametrize(
    ("raw", "expected", "words_charged", "controls_seen"),
    [
        (b"", "ARGV_SOURCE_UNPROVEN", 0, False),
        (b"synthetic-argv-marker", "ARGV_SOURCE_UNPROVEN", 0, False),
        (b"synthetic-argv-marker\0\xff\0", "ARGV_SOURCE_UNPROVEN", 1, True),
        (b"\0" * 4097, "ARGV_LIMIT", 0, True),
        (b"x" * (1024 * 1024) + b"\0", "ARGV_LIMIT", 0, False),
    ],
)
def test_s3a_argv_rejected_source_clears_owned_bytes(
    argv_harness: _ArgvHarness, raw: bytes, expected: str, words_charged: int, controls_seen: bool,
) -> None:
    """验证坏格式与上限后的擦除和计费，无返回，失配抛断言。"""
    owned = bytearray(raw)
    baseline = replace(argv_harness.budget)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match=f"^{expected}$") as error:
        argv_harness.take(owned)
    _assert_argv_error_opaque(error.value)
    assert owned == bytearray(len(raw))
    assert bool(argv_harness.cancellation.checks) == controls_seen
    assert argv_harness.budget == replace(
        baseline, remaining_argv_source_bytes=baseline.remaining_argv_source_bytes - len(raw),
        remaining_argv_words=baseline.remaining_argv_words - words_charged,
    )


def test_s3a_argv_single_read_word_limit_is_inclusive(argv_harness: _ArgvHarness) -> None:
    """验证单次读恰好 4096 词的合法边界，无返回，失配抛断言。"""
    raw = bytearray(b"\0" * 4096)
    consumer = _ArgvConsumer()
    argv_harness.take(raw).consume_for_launcher_classification_v1(consumer=consumer)
    assert consumer.received == [("",) * 4096]


@pytest.mark.parametrize(
    ("field_name", "capacity", "source_remaining", "checks_seen"),
    [
        ("remaining_argv_source_bytes", 3, 0, False),
        ("available_live_argv_bytes", 3, 32 * 1024 * 1024 - 4, False),
        ("available_decoded_argv_bytes", 95, 32 * 1024 * 1024 - 4, True),
        ("remaining_argv_words", 0, 32 * 1024 * 1024 - 4, True),
    ],
)
def test_s3a_argv_checks_owned_budget_dimensions(
    argv_harness: _ArgvHarness, field_name: str, capacity: int, source_remaining: int, checks_seen: bool,
) -> None:
    """验证各类独立限额阻断后续阶段，无返回，失配抛断言。"""
    argv_harness.budget = replace(argv_harness.budget, **{field_name: capacity})
    baseline = replace(argv_harness.budget)
    raw = bytearray(b"abc\0")
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^RESOURCE_LIMIT$"):
        argv_harness.take(raw)
    assert raw == bytearray(4)
    assert bool(argv_harness.cancellation.checks) == checks_seen
    assert argv_harness.budget == replace(baseline, remaining_argv_source_bytes=source_remaining)


def test_s3a_argv_cumulative_budget_remains_spent(argv_harness: _ArgvHarness) -> None:
    """连续两个接管后核对累计已读取字节与已验证词，无返回，失配抛断言。"""
    argv_harness.budget = replace(argv_harness.budget, remaining_argv_source_bytes=8, remaining_argv_words=2)
    first = argv_harness.take(bytearray(b"a\0"))
    first.close_v1()
    second = bytearray(b"b\0c\0")
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^RESOURCE_LIMIT$"):
        argv_harness.take(second)
    assert second == bytearray(4)
    assert argv_harness.budget.remaining_argv_words == 0
    assert argv_harness.budget.remaining_argv_source_bytes == 2


@pytest.mark.parametrize(
    ("pid", "deadline", "epoch"), [(True, 2, "a" * 64), (1, True, "a" * 64), (1, 2, "wrong")],
)
def test_s3a_argv_invalid_scalar_fails_before_control(
    argv_harness: _ArgvHarness, pid: int, deadline: int, epoch: str,
) -> None:
    """验证坏标量仍消耗接管读取但不进控制层，无返回，失配抛断言。"""
    raw = bytearray(b"x\0")
    baseline = replace(argv_harness.budget)
    invalid = replace(argv_harness.controls, deadline_monotonic_ns=deadline, expected_monotonic_epoch_identity_sha256=epoch)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^INPUT_INVALID$"):
        liveness_module._take_strict_process_arguments_v1(
            raw, pid=pid, controls=invalid, budget=argv_harness.budget, owner_lock=argv_harness.lock,
        )
    assert raw == bytearray(2) and argv_harness.cancellation.checks == 0
    assert argv_harness.budget == replace(baseline, remaining_argv_source_bytes=baseline.remaining_argv_source_bytes - 2)


def test_s3a_argv_unowned_source_is_not_read_or_charged(argv_harness: _ArgvHarness) -> None:
    """验证 bytearray 子类不进入所有权边界，无返回，失配抛断言。"""
    class Unowned(bytearray):
        """与当前私有交接类型不符的合成缓冲。"""

    raw = Unowned(b"a\0")
    baseline = replace(argv_harness.budget)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^INPUT_INVALID$"):
        argv_harness.take(raw)
    assert raw == b"a\0" and argv_harness.cancellation.checks == 0
    assert argv_harness.budget == baseline


@pytest.mark.parametrize(
    ("code", "pid", "tid", "fd"),
    [
        ("not-proven", None, None, None), ("ARGV_CLOSED", True, None, None),
        ("ARGV_CLOSED", 0, None, None), ("ARGV_CLOSED", 1, 2**31, None),
        ("ARGV_CLOSED", 1, None, -1), ("ARGV_CLOSED", None, None, True),
    ],
)
def test_s3a_observation_error_rejects_invalid_fields(code: str, pid: int | None, tid: int | None, fd: int | None) -> None:
    """核查固定错误细分码和身份的区间，无返回，失配抛断言。"""
    with pytest.raises(ValueError, match="^INPUT_INVALID$"):
        liveness_module.StrictProcessObservationErrorV1(
            detail_code=cast(liveness_module._StrictProcessDetailV1, code), pid=pid, tid=tid, fd=fd,
        )
    valid = liveness_module.StrictProcessObservationErrorV1(
        detail_code="ARGV_CLOSED", pid=1, tid=2**31 - 1, fd=0,
    )
    assert (valid.detail_code, valid.pid, valid.tid, valid.fd, str(valid)) == ("ARGV_CLOSED", 1, 2**31 - 1, 0, "ARGV_CLOSED")
    for field_name in ("detail_code", "pid", "tid", "fd"):
        with pytest.raises(AttributeError):
            setattr(valid, field_name, None)


@pytest.mark.parametrize(
    ("kind", "code"),
    [("cancel", "CANCELLED"), ("late", "DEADLINE_EXCEEDED"), ("format", "CLOCK_INVALID"), ("drift", "CLOCK_EPOCH_DRIFT")],
)
def test_s3a_argv_post_source_controls_keep_spent_bytes(
    argv_harness: _ArgvHarness, kind: str, code: str,
) -> None:
    """在首次 post-source 检查时验证旧控制语义和读计费，无返回，失配抛断言。"""
    if kind in {"cancel", "late"}:
        argv_harness.clock.fixed = 2
        argv_harness.cancellation.cancelled = kind == "cancel"
    else:
        argv_harness.clock.epoch = "b" * 64 if kind == "drift" else "broken"
    raw = bytearray(b"word\0")
    baseline = replace(argv_harness.budget)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match=f"^{code}$"):
        argv_harness.take(raw)
    assert raw == bytearray(5) and argv_harness.cancellation.checks == 1
    assert argv_harness.budget == replace(baseline, remaining_argv_source_bytes=baseline.remaining_argv_source_bytes - 5)


@pytest.mark.parametrize("exception", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("control", ["cancel", "clock"])
@pytest.mark.parametrize("stage", ["factory-first", "factory-last", "predecode", "between", "postdecode", "post-consumer"])
def test_s3a_argv_controls_sanitize_interruptions(
    argv_harness: _ArgvHarness, monkeypatch: pytest.MonkeyPatch, stage: str, control: str, exception: type[BaseException],
) -> None:
    """验证各阶段控制故障的固定细分码和清理，无返回，失配抛断言。"""
    raw = bytearray((_ARGV_MARKER + "\0x\0").encode())
    baseline = replace(argv_harness.budget)
    consumer = _ArgvConsumer()
    during_factory = stage.startswith("factory-")
    wanted_check = {
        "factory-first": 1, "factory-last": 6, "predecode": 1, "between": 3, "postdecode": 4, "post-consumer": 5,
    }[stage]
    arguments = None if during_factory else argv_harness.take(raw)
    argv_harness.cancellation.checks = 0

    def raise_action(number: int) -> None:
        """在指定检查 number 抛合成中断，无返回，其余检查通过。"""
        if number == wanted_check:
            raise exception(_ARGV_MARKER)

    def read_clock() -> int:
        """模拟时钟边界中断，否则返回固定纳秒。"""
        raise_action(argv_harness.cancellation.checks)
        return 1

    if control == "cancel":
        argv_harness.cancellation.action = raise_action
    else:
        monkeypatch.setattr(argv_harness.clock, "now_monotonic_ns", read_clock)
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^CONTROL_FAILED$") as error:
        if arguments is None:
            argv_harness.take(raw)
        else:
            arguments.consume_for_launcher_classification_v1(consumer=consumer)
    _assert_argv_error_opaque(error.value)
    assert raw == bytearray(len(raw))
    assert argv_harness.budget == replace(
        baseline, remaining_argv_source_bytes=baseline.remaining_argv_source_bytes - len(raw),
        remaining_argv_words=baseline.remaining_argv_words - (0 if stage == "factory-first" else 2),
    )
    assert len(consumer.received) == int(stage == "post-consumer")
    if arguments is not None:
        with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^ARGV_CLOSED$"):
            arguments.consume_for_launcher_classification_v1(consumer=consumer)


@pytest.mark.parametrize("concurrent", [False, True])
def test_s3a_argv_factory_reserves_before_reentrant_control(
    argv_harness: _ArgvHarness, concurrent: bool,
) -> None:
    """验证同线程重入和双线程重叠只能留一个 raw，无返回，失配抛断言。"""
    raw = bytearray(b"abc\0")
    second = bytearray(b"def\0")
    argv_harness.budget = replace(argv_harness.budget, available_live_argv_bytes=4, remaining_argv_source_bytes=8)
    started, resume = Event(), Event()

    def reject_second() -> None:
        """提交同一 owner 的第二缓冲，预期拒绝，失配抛断言。"""
        with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^RESOURCE_LIMIT$"):
            argv_harness.take(second)
        assert argv_harness.cancellation.checks == 1
        assert second == bytearray(4) and argv_harness.budget.available_live_argv_bytes == 0

    def overlap(number: int) -> None:
        """在第一项控制检查暂停或直接重入，无返回，等待失败抛断言。"""
        if number == 1:
            if concurrent:
                started.set()
                assert resume.wait(timeout=_ARGV_WAIT_SECONDS)
            else:
                reject_second()

    argv_harness.cancellation.action = overlap
    if concurrent:
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(argv_harness.take, raw)
            try:
                assert started.wait(timeout=_ARGV_WAIT_SECONDS)
                reject_second()
            finally:
                resume.set()
            first = task.result(timeout=_ARGV_WAIT_SECONDS)
    else:
        first = argv_harness.take(raw)
    first.close_v1()
    first.close_v1()
    assert raw == bytearray(4) and argv_harness.budget.available_live_argv_bytes == 4
    assert argv_harness.budget.remaining_argv_source_bytes == 0


@pytest.mark.parametrize("stage", ["between", "consumer"])
def test_s3a_argv_close_race_returns_only_owned_capacity(
    argv_harness: _ArgvHarness, stage: str,
) -> None:
    """显式关闭与词间或消费者执行竞合时核查两类容量，无返回，失配抛断言。"""
    raw = bytearray(b"a\0b\0")
    baseline = replace(argv_harness.budget)
    subject = argv_harness.take(raw)
    argv_harness.cancellation.checks = 0
    started, resume = Event(), Event()

    def pause() -> None:
        """等待另一个线程关闭同一容器，无返回，超时抛断言。"""
        started.set()
        assert resume.wait(timeout=_ARGV_WAIT_SECONDS)

    def between(number: int) -> None:
        """在第二个词前暂停，无返回，超时抛断言。"""
        if number == 3:
            pause()

    consumer = _ArgvConsumer(action=pause if stage == "consumer" else None)
    if stage == "between":
        argv_harness.cancellation.action = between
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(subject.consume_for_launcher_classification_v1, consumer=consumer)
        try:
            assert started.wait(timeout=_ARGV_WAIT_SECONDS)
            subject.close_v1()
            subject.close_v1()
            assert raw == bytearray(4)
            assert argv_harness.budget.available_live_argv_bytes == baseline.available_live_argv_bytes
            assert argv_harness.budget.available_decoded_argv_bytes < baseline.available_decoded_argv_bytes
        finally:
            resume.set()
        if stage == "between":
            with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^ARGV_CLOSED$"):
                task.result(timeout=_ARGV_WAIT_SECONDS)
            assert not consumer.received
        else:
            assert task.result(timeout=_ARGV_WAIT_SECONDS) is None
            assert consumer.received == [("a", "b")]
    assert argv_harness.budget.available_decoded_argv_bytes == baseline.available_decoded_argv_bytes


@pytest.mark.parametrize("failure", ["raise", "return"])
def test_s3a_argv_consumer_failure_cannot_export_words(
    argv_harness: _ArgvHarness, failure: str,
) -> None:
    """模拟深层抛错或违规返回值，验证固定错误和清理，无返回，失配抛断言。"""
    raw = bytearray((_ARGV_MARKER + "\0").encode())
    subject = argv_harness.take(raw)

    def raise_action() -> None:
        """抛出含合成词的中断，无返回。"""
        raise KeyboardInterrupt(_ARGV_MARKER)

    class FailingConsumer:
        """测试携带合成词的不合约回调。"""

        def consume_v1(self, *, words: tuple[str, ...]) -> tuple[str, ...]:
            """在测试分支返回词或抛合成异常。"""
            if failure == "raise":
                raise_action()
            return words

    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^ARGV_CONSUMER_FAILED$") as error:
        subject.consume_for_launcher_classification_v1(
            consumer=cast(liveness_module.StrictProcessArgumentsConsumerV1, FailingConsumer()),
        )
    _assert_argv_error_opaque(error.value)
    assert raw == bytearray(len(raw))


def test_s3a_argv_consumer_reentry_returns_closed(argv_harness: _ArgvHarness) -> None:
    """消费者重入时只能观察关闭状态，无返回，失配抛断言。"""
    raw = bytearray(b"a\0")
    subject = argv_harness.take(raw)
    nested = _ArgvConsumer()

    def reenter() -> None:
        """重入同一容器并核对不再借用，无返回，失配抛断言。"""
        assert raw == bytearray(2)
        with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^ARGV_CLOSED$"):
            subject.consume_for_launcher_classification_v1(consumer=nested)
        subject.close_v1()

    consumer = _ArgvConsumer(action=reenter)
    subject.consume_for_launcher_classification_v1(consumer=consumer)
    assert not nested.received and consumer.received == [("a",)]


def test_s3a_argv_single_read_byte_limit_is_inclusive(argv_harness: _ArgvHarness) -> None:
    """验证单次读恰好 1 MiB 的合法边界，无返回，失配抛断言。"""
    raw = bytearray(b"x" * (1024 * 1024 - 1) + b"\0")
    owner = argv_harness.take(raw)
    owner.close_v1()
    assert raw == bytearray(1024 * 1024)
    assert argv_harness.budget.remaining_argv_words == 131071


def test_s3a_argv_uses_shared_decoded_budget_during_callback(argv_harness: _ArgvHarness) -> None:
    """并存的缓冲共享消费者当前持有的解码额度，无返回，失配抛断言。"""
    argv_harness.budget.available_decoded_argv_bytes = 96
    first = argv_harness.take(bytearray(b"abc\0"))
    second_raw = bytearray(b"xyz\0")
    second = argv_harness.take(second_raw)
    nested = _ArgvConsumer()

    def reject_contender() -> None:
        """尝试借用第二缓冲，预期资源不足，无返回，失配抛断言。"""
        assert argv_harness.budget.available_decoded_argv_bytes == 0
        with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^RESOURCE_LIMIT$"):
            second.consume_for_launcher_classification_v1(consumer=nested)
        assert second_raw == bytearray(4) and not nested.received
        assert argv_harness.budget.available_decoded_argv_bytes == 0

    first.consume_for_launcher_classification_v1(consumer=_ArgvConsumer(action=reject_contender))
    assert argv_harness.budget.available_decoded_argv_bytes == 96


_START_UUID = "01234567-89ab-cdef-0123-456789abcdef"
_START_FIXED_BOOT = "2e9b969a2074bdb8933cca64389413c42dbd7350655a152021694b18aeba5916"
_START_FIXED_TARGET = "83d0a2d620472371b80ef3ffcbebcc0dc6cb2ecd99d729767317b9c28a4386aa"
_START_FIXED_PARENT = "e5e5b4056eba268b7fce2f1c41db9fcbb4a110d463b0dba0bdfb75f2d1a4a633"
_START_RESERVATION = (29, 420, 336)


def _start_snapshot() -> liveness_module._LinuxMetadataRound:
    """返回仅用于身份适配的合成已验证轮，无入参和预期异常。"""
    view = liveness_module._LinuxMetadataView(_START_UUID, (1, 2), 100, 100)
    target = liveness_module._LinuxTaskRow(4242, 4242, 17, 200, (0, 1, 2, 3), (4, 5, 6, 4294967295), False)
    parent = liveness_module._LinuxTaskRow(17, 17, 1, 100, (8, 9, 10, 11), (12, 13, 14, 15), False)
    return liveness_module._LinuxMetadataRound(
        view, target, parent, (102.0).hex(), (101.0).hex(), (), "0" * 64, (), "1" * 64, "ARM64",
    )


def _start_budget(nodes: int, canonical: int, retained: int) -> liveness_module._StrictProcessReadBudgetV1:
    """以给定节点和两项字节限额创建预算，无预期异常。"""
    return liveness_module._StrictProcessReadBudgetV1(
        remaining_canonical_nodes=nodes, remaining_canonical_upper_bytes=canonical,
        remaining_retained_metadata_bytes=retained,
    )


def _start_balance(budget: liveness_module._StrictProcessReadBudgetV1) -> tuple[int, int, int]:
    """返回 budget 中本片三项余额，无预期异常。"""
    return budget.remaining_canonical_nodes, budget.remaining_canonical_upper_bytes, budget.remaining_retained_metadata_bytes


def _start_oracle(domain: bytes, values: Mapping[str, str | int]) -> tuple[bytes, str]:
    """独立编码 domain 和合成字段映射，返回 body 与摘要，非法类型由标准库拒绝。"""
    body = json.dumps(dict(values), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return body, hashlib.sha256(domain + b"\0" + len(body).to_bytes(4, "big") + body).hexdigest()


def test_s3_start_identity_binds_exact_canonical_vectors_and_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """拦截真实编码后的字节，核对三项精确金样及目标、父凭据，失败抛断言。"""
    original = liveness_module.encode_canonical_json
    observed: list[tuple[int, bytes]] = []

    def encode(record: liveness_module.CanonicalRecord, *, max_bytes: int) -> bytes:
        """调用真实 encoder 并记录 body 和限额，原错误原样传播。"""
        result = original(record, max_bytes=max_bytes)
        observed.append((max_bytes, result))
        return result

    monkeypatch.setattr(liveness_module, "encode_canonical_json", encode)
    budget = _start_budget(*_START_RESERVATION)
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    target, credentials, parent = liveness_module._linux_build_start_identities(_start_snapshot(), controls, budget)

    boot_domain = b"DAYU_F0_CORE_PROCESS_BOOT_V1"
    start_domain = b"DAYU_F0_CORE_PROCESS_START_V1"
    boot, boot_hash = _start_oracle(boot_domain, {"os_family": "LINUX", "native_boot_token": _START_UUID})
    target_fields: dict[str, str | int] = {
        "boot_identity_sha256": boot_hash, "os_family": "LINUX", "pid": 4242,
        "create_time_ieee754_hex": "0x1.9800000000000p+6",
    }
    target_body, target_hash = _start_oracle(start_domain, target_fields)
    parent_body, parent_hash = _start_oracle(
        start_domain, {**target_fields, "pid": 17, "create_time_ieee754_hex": "0x1.9400000000000p+6"},
    )
    assert boot == b'{"native_boot_token":"01234567-89ab-cdef-0123-456789abcdef","os_family":"LINUX"}'
    assert observed == [(80, boot), (171, target_body), (169, parent_body)]
    assert boot_hash == target.boot_identity_sha256 == parent.start.boot_identity_sha256 == _START_FIXED_BOOT
    assert target_hash == target.process_start_identity_sha256 == _START_FIXED_TARGET
    assert parent_hash == parent.start.process_start_identity_sha256 == _START_FIXED_PARENT
    assert target.pid == 4242 and target.kernel_start_token == "LINUX_TICKS:200"
    assert parent.start.pid == 17 and parent.start.kernel_start_token == "LINUX_TICKS:100"
    assert tuple(asdict(credentials).values()) == (0, 1, 2, 3, 4, 5, 6, 4294967295)
    assert tuple(asdict(parent.credentials).values()) == (8, 9, 10, 11, 12, 13, 14, 15)
    assert _start_balance(budget) == (0, 0, 0)
    assert controls.check.call_count == 3
    assert all(value not in repr(target) + repr(parent) for value in (
        _START_FIXED_BOOT, _START_FIXED_TARGET, _START_FIXED_PARENT, "LINUX_TICKS:", "0x1.",
    ))
    assert {"StrictProcessCredentialsV1", "StrictProcessStartIdentityV1", "StrictProcessParentIdentityV1"}.isdisjoint(
        liveness_module.__all__,
    )


def test_s3_start_identity_existing_start_golden_and_boot_change() -> None:
    """核对既有零摘要 START 金样和修改原生 UUID 后的域分离，失败抛断言。"""
    snapshot = _start_snapshot()
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    historical = liveness_module._linux_start_identity(
        snapshot.target, (1.0).hex(), "4242", "200", "0" * 64, 171, controls, "PROCESS_DRIFT",
    )
    assert historical.process_start_identity_sha256 == "6047c90a215a74382382e66804a42ecb3067386d41e56c22d8d8f2ddfebde42a"
    changed = replace(snapshot, view=replace(snapshot.view, boot_id=_START_UUID[:-1] + "e"))
    target, _, parent = liveness_module._linux_build_start_identities(changed, controls, _start_budget(*_START_RESERVATION))
    assert target.boot_identity_sha256 == "f59c064d0499bd23b139e254d9040599f7ffcbea3c5759182252089da408f269"
    assert parent.start.boot_identity_sha256 == target.boot_identity_sha256
    assert target.process_start_identity_sha256 != _START_FIXED_TARGET
    assert parent.start.process_start_identity_sha256 != _START_FIXED_PARENT


def test_s3_start_identity_time_view_changes_token_not_start_hash() -> None:
    """验证两个稳定时间视图的原生 ticks 不折入 START，失败抛断言。"""
    previous = _start_snapshot()
    changed = replace(
        previous, view=replace(previous.view, boot_time=99, time_namespace=(1, 3)),
        target=replace(previous.target, start_ticks=300), parent=replace(previous.parent, start_ticks=200),
    )
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    assert liveness_module._linux_create_time(changed.view, changed.target) == changed.target_create_time_ieee754_hex
    assert liveness_module._linux_create_time(changed.view, changed.parent) == changed.parent_create_time_ieee754_hex
    target, _, parent = liveness_module._linux_build_start_identities(changed, controls, _start_budget(*_START_RESERVATION))
    assert target.process_start_identity_sha256 == _START_FIXED_TARGET
    assert parent.start.process_start_identity_sha256 == _START_FIXED_PARENT
    assert target.kernel_start_token == "LINUX_TICKS:300" and parent.start.kernel_start_token == "LINUX_TICKS:200"


@pytest.mark.parametrize("missing", (0, 1, 2))
def test_s3_start_identity_precharges_all_dimensions(missing: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """每种余额少一均在 AST/DTO 分配前失败，三项均不扣，失败抛断言。"""
    available = tuple(amount - (index == missing) for index, amount in enumerate(_START_RESERVATION))
    budget = _start_budget(*available)
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    constructors: list[MagicMock] = []
    for name in ("CanonicalRecord", "CanonicalInteger", "StrictProcessStartIdentityV1", "StrictProcessCredentialsV1",
                 "StrictProcessParentIdentityV1", "encode_canonical_json"):
        deny = MagicMock(side_effect=AssertionError("unexpected allocation"))
        constructors.append(deny)
        monkeypatch.setattr(liveness_module, name, deny)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match="^RESOURCE_LIMIT$"):
        liveness_module._linux_build_start_identities(_start_snapshot(), controls, budget)
    assert _start_balance(budget) == available
    controls.check.assert_not_called()
    for deny in constructors:
        deny.assert_not_called()


@pytest.mark.parametrize("failure", ("late", "encode"))
def test_s3_start_identity_late_or_encoder_error_keeps_charges(failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """在真实 BOOT 编码或其后检查失败时保持消费且无原异常链，失败抛断言。"""
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    if failure == "late":
        controls.check.side_effect = liveness_module._LinuxTaskSourceError("DEADLINE_EXCEEDED")
        detail = "DEADLINE_EXCEEDED"
    else:
        monkeypatch.setattr(
            liveness_module, "encode_canonical_json", MagicMock(side_effect=ValueError("SYNTHETIC_ENCODING_MARKER")),
        )
        detail = "BOOT_UNPROVEN"
    budget = _start_budget(*_START_RESERVATION)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match=f"^{detail}$") as error:
        liveness_module._linux_build_start_identities(_start_snapshot(), controls, budget)
    assert not error.value.__context__ and not error.value.__cause__
    assert _start_balance(budget) == (0, 0, 0)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match="^RESOURCE_LIMIT$"):
        liveness_module._linux_build_start_identities(_start_snapshot(), controls, budget)


class _IdentityInt(int):
    """合成 int 子类，严格接口不得接纳。"""


@pytest.mark.parametrize("ticks", (0, 18446744073709551615))
def test_s3_start_identity_accepts_exact_u64_ticks_and_int31_pid(ticks: int) -> None:
    """零及 U64_MAX 原样放入 token，同时确认 PID 上界，失败抛断言。"""
    snapshot = _start_snapshot()
    updated = replace(
        snapshot, target=replace(snapshot.target, tid=2147483647, tgid=2147483647, start_ticks=ticks),
    )
    target, _, _ = liveness_module._linux_build_start_identities(
        updated, MagicMock(spec=liveness_module._LinuxCheckpoint), liveness_module._StrictProcessReadBudgetV1(),
    )
    assert target.pid == 2147483647 and target.kernel_start_token == f"LINUX_TICKS:{ticks}"


@pytest.mark.parametrize("ticks", (-1, 18446744073709551616, False, _IdentityInt(5)))
def test_s3_start_identity_rejects_bad_integer_ticks(ticks: int) -> None:
    """真实适配器拒绝非法时间整数，费用未动，失配抛断言。"""
    snapshot = _start_snapshot()
    updated = replace(snapshot, target=replace(snapshot.target, start_ticks=ticks))
    budget = _start_budget(*_START_RESERVATION)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match="^PROCESS_DRIFT$"):
        liveness_module._linux_build_start_identities(updated, MagicMock(spec=liveness_module._LinuxCheckpoint), budget)
    assert _start_balance(budget) == _START_RESERVATION


@pytest.mark.parametrize("token", ("0", "LINUX_TICKS:", "LINUX_TICKS:00", "LINUX_TICKS:+1", "LINUX_TICKS:-1",
                                   "LINUX_TICKS: 1", "LINUX_TICKS:０", "LINUX_TICKS:18446744073709551616"))
def test_s3_start_identity_constructor_rejects_noncanonical_tick_token(token: str) -> None:
    """值类型拒绝不是最短 U64 十进制的 token，无返回，失配抛断言。"""
    with pytest.raises(ValueError, match="^STRICT_PROCESS_IDENTITY_INVALID$"):
        liveness_module.StrictProcessStartIdentityV1(
            os_family="LINUX", boot_identity_sha256="0" * 64, pid=1, create_time_ieee754_hex=(1.0).hex(),
            kernel_start_token=token, process_start_identity_sha256="1" * 64,
        )


@pytest.mark.parametrize("bad_text", ("inf", "nan", "-0x1.0000000000000p+0", "0x1p+1", "0x1.0000000000000p+00001"))
def test_s3_start_identity_checks_hex_before_parsing(bad_text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """格式或长度先拒绝，非法 text 不进入 fromhex，失败抛断言。"""
    forbidden_parse = MagicMock(side_effect=AssertionError("unbounded floating-point parse"))
    monkeypatch.setattr(liveness_module, "float", MagicMock(fromhex=forbidden_parse), raising=False)
    snapshot = replace(_start_snapshot(), target_create_time_ieee754_hex=bad_text)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match="^BOOT_UNPROVEN$"):
        liveness_module._linux_build_start_identities(
            snapshot, MagicMock(spec=liveness_module._LinuxCheckpoint), _start_budget(*_START_RESERVATION),
        )
    forbidden_parse.assert_not_called()


@pytest.mark.parametrize("case,detail", (
    ("uuid-uppercase", "BOOT_UNPROVEN"), ("uuid-lf", "BOOT_UNPROVEN"), ("hex-overflow", "BOOT_UNPROVEN"),
    ("target-pid-zero", "PROCESS_DRIFT"), ("target-pid-bool", "PROCESS_DRIFT"), ("parent-dead", "PARENT_UNPROVEN"),
    ("parent-wrong", "PARENT_UNPROVEN"), ("uid-bool", "CREDENTIALS_UNPROVEN"), ("gid-overflow", "CREDENTIALS_UNPROVEN"),
))
def test_s3_start_identity_rejects_bad_same_round_values(case: str, detail: str) -> None:
    """同轮身份和携带值不合法时固定失败，并保持适配前余额，失配抛断言。"""
    snapshot = _start_snapshot()
    candidates = {
        "uuid-uppercase": replace(snapshot, view=replace(snapshot.view, boot_id=_START_UUID.upper())),
        "uuid-lf": replace(snapshot, view=replace(snapshot.view, boot_id=_START_UUID + "\n")),
        "hex-overflow": replace(snapshot, target_create_time_ieee754_hex="0x1.fffffffffffffp+9999"),
        "target-pid-zero": replace(snapshot, target=replace(snapshot.target, tid=0, tgid=0)),
        "target-pid-bool": replace(snapshot, target=replace(snapshot.target, tid=True, tgid=True)),
        "parent-dead": replace(snapshot, parent=replace(snapshot.parent, dead=True)),
        "parent-wrong": replace(snapshot, target=replace(snapshot.target, ppid=19)),
        "uid-bool": replace(snapshot, target=replace(snapshot.target, uids=(0, True, 2, 3))),
        "gid-overflow": replace(snapshot, parent=replace(snapshot.parent, gids=(1, 2, 3, 4294967296))),
    }
    budget = _start_budget(*_START_RESERVATION)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match=f"^{detail}$"):
        liveness_module._linux_build_start_identities(candidates[case], MagicMock(spec=liveness_module._LinuxCheckpoint), budget)
    assert _start_balance(budget) == _START_RESERVATION


def test_s3_start_identity_final_checkpoint_follows_native_close_and_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实局部采集在原生关闭后调用实际适配器，末次控制失败无样本，失配抛断言。"""
    snapshot = _start_snapshot()
    tasks = liveness_module._LinuxTaskSample((snapshot.target,), ())
    capture = MagicMock(spec=liveness_module._LinuxMetadataCapture)
    capture.finish.return_value = (snapshot, None)
    budget = _start_budget(*_START_RESERVATION)
    trace: list[str] = []
    controls = MagicMock(spec=liveness_module._LinuxCheckpoint)
    original_encode = liveness_module.encode_canonical_json

    def check() -> None:
        """记录检查位置，并在三份编码后模拟最后一次超时。"""
        trace.append("check")
        if trace.count("check") == 5:
            raise liveness_module._LinuxTaskSourceError("DEADLINE_EXCEEDED")

    def encode(record: liveness_module.CanonicalRecord, *, max_bytes: int) -> bytes:
        """核原 FD 已释放后才透传 real encoder，失败抛断言。"""
        assert "close" in trace and budget.available_held_fds == 16384
        trace.append("encode")
        return original_encode(record, max_bytes=max_bytes)

    def open_scope(
        handles: list[int], pid: int, observer: int, checkpoint: liveness_module._LinuxCheckpoint, *, metadata: bool,
    ) -> MagicMock:
        """登记一个合成 FD 并返回内部 scope，失败抛断言。"""
        assert budget.available_held_fds == 16384 - 32 and metadata
        handles.append(45)
        return MagicMock(spec=liveness_module._LinuxTaskScope)

    def close(fd: int) -> None:
        """记录关闭合成 FD 的顺序，错误 FD 抛断言。"""
        assert fd == 45
        trace.append("close")

    controls.check.side_effect = check
    monkeypatch.setattr(liveness_module, "_linux_observer_pid", MagicMock(return_value=11))
    monkeypatch.setattr(liveness_module, "_linux_metadata_profile", MagicMock())
    monkeypatch.setattr(liveness_module, "_linux_observation_scope", open_scope)
    monkeypatch.setattr(liveness_module, "_linux_sample", MagicMock(return_value=tasks))
    monkeypatch.setattr(liveness_module, "_LinuxMetadataCapture", MagicMock(return_value=capture))
    monkeypatch.setattr(liveness_module, "encode_canonical_json", encode)
    monkeypatch.setattr(liveness_module.os, "close", close)
    with pytest.raises(liveness_module._LinuxTaskSourceError, match="^DEADLINE_EXCEEDED$"):
        liveness_module._linux_collect_metadata(4242, controls, budget)
    assert trace == ["close", "check", "encode", "check", "encode", "check", "encode", "check", "check"]
    assert _start_balance(budget) == (0, 0, 0) and budget.available_held_fds == 16384


def _cutover_target_sample(owner_pid: int) -> liveness_module._LinuxProcessMetadataSample:
    """从原 START 测例构造两次 observer 共用的四槽诊断事实。

    Args:
        owner_pid: 测试观察者的真实 PID。
    Returns:
        表示独立观察阶段的合成投影。
    Raises:
        StrictProcessObservationErrorV1: 测试输入与已有 START 规则不合。
    """
    original = _start_snapshot()
    snapshot = replace(
        original, target=replace(original.target, ppid=owner_pid), parent=replace(original.parent, tid=owner_pid, tgid=owner_pid),
        executable_vnode=(6, 62, 0o100755, 1, 1000, 1000, 5, 0, 0),
    )
    start, credentials, parent = liveness_module._linux_build_start_identities(
        snapshot, MagicMock(spec=liveness_module._LinuxCheckpoint), liveness_module._StrictProcessReadBudgetV1(),
    )
    source = liveness_module._LinuxTaskSample(
        (snapshot.target,), tuple(
            liveness_module._LinuxFdRow(fd, (2, 20 + fd, 0o20000 if fd != 19 else 0o140000, 1, 1000, 1000, 0, 0, 0))
            for fd in (0, 1, 2, 19)
        ),
    )
    return liveness_module._LinuxProcessMetadataSample(snapshot, None, source, start, credentials, parent)


def test_cutover_direct_child_claims_two_samples_and_one_spent_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """保留本父原 START 结果、四槽、严格两次读取和同一累计预算。

    Args:
        monkeypatch: 用固定投影切入已分别验过的底层 reader。
    Returns:
        无。
    Raises:
        AssertionError: 使用了额外 round、本次观察预算被重置或返回多余原值。
    """
    sample = _cutover_target_sample(os.getpid())
    seen: list[tuple[int, int, int]] = []

    def read(
        *, pid: int, controls: liveness_module._LinuxTaskControls, budget: liveness_module._StrictProcessReadBudgetV1,
    ) -> liveness_module._LinuxProcessMetadataSample:
        """记录真实上层传入的同一 controls/budget，扣除本次合成支出。"""
        assert pid == sample.start.pid
        controls.check()
        seen.append((id(controls), id(budget), budget.remaining_descriptor_visits))
        budget.remaining_descriptor_visits -= 8
        return sample

    monkeypatch.setattr(liveness_module, "_read_linux_metadata_source", read)
    clock = _ProbeClock()
    clock.fixed = 4
    observer = liveness_module.prepare_linux_cutover_direct_child_observer_v1(sample.start.pid, 19, 100, clock.epoch, clock, _ProbeCancel())
    first = observer.observe()
    second = observer.observe()
    assert first == second and first.start == sample.start and first.parent == sample.parent
    assert first.credentials == sample.credentials and first.executable_sha256 == bytes.fromhex("1" * 64)
    assert [(row.number, row.device, row.inode) for row in first.descriptors] == [(fd, 2, 20 + fd) for fd in (0, 1, 2, 19)]
    assert len(seen) == 2 and seen[0][:2] == seen[1][:2] and seen[0][2] - seen[1][2] == 8
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^INPUT_INVALID$"):
        observer.observe()


@pytest.mark.parametrize(("variant", "failure"), (
    ("wrong-parent", "PARENT_UNPROVEN"), ("wrong-task-child", "PARENT_UNPROVEN"),
    ("extra-fd", "FD_DRIFT"), ("missing-fd", "FD_DRIFT"), ("moved-fd", "FD_DRIFT"),
))
def test_cutover_bad_direct_child_or_descriptor_projection_consumes_observer(
    monkeypatch: pytest.MonkeyPatch, variant: str, failure: str,
) -> None:
    """原定父子和 FD 四槽都必须通过，失败后不重采。

    Args:
        monkeypatch: 设置一次确定的底层异常投影。
        variant: 被变造的实际父子或槽证据。
        failure: 应成立的固定失败码。
    Returns:
        无。
    Raises:
        AssertionError: 已失证或未完整读取的原样本被接受。
    """
    sample = _cutover_target_sample(os.getpid())
    if variant == "wrong-parent":
        sample = replace(sample, parent=replace(sample.parent, start=replace(sample.parent.start, pid=1)))
    elif variant == "wrong-task-child":
        sample = replace(sample, task_source=replace(
            sample.task_source, tasks=(replace(sample.metadata.target, tgid=999),),
        ))
    else:
        table = sample.task_source.table
        if variant == "extra-fd":
            table = (*table, replace(table[-1], number=20))
        elif variant == "missing-fd":
            table = table[1:]
        else:
            table = (*table[:-1], replace(table[-1], number=20))
        sample = replace(sample, task_source=replace(sample.task_source, table=table))
    native_read = MagicMock(return_value=sample)
    monkeypatch.setattr(liveness_module, "_read_linux_metadata_source", native_read)
    clock = _ProbeClock()
    clock.fixed = 4
    observer = liveness_module.prepare_linux_cutover_direct_child_observer_v1(sample.start.pid, 20 if variant == "extra-fd" else 19,
                                                                           100, clock.epoch, clock, _ProbeCancel())
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match=f"^{failure}$"):
        observer.observe()
    with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match="^INPUT_INVALID$"):
        observer.observe()
    assert native_read.call_count == 1


def test_cutover_observer_rejects_self_malformed_controls_and_expired_clock() -> None:
    """本地窄入口只接收真实可独占观察的整型槽和有限 controls。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 输入未核对就交还观察器。
    """
    clock = _ProbeClock()
    clock.fixed = 4
    for pid, fd, deadline, epoch, failure in (
        (os.getpid(), 19, 100, clock.epoch, "INPUT_INVALID"), (4242, True, 100, clock.epoch, "INPUT_INVALID"),
        (4242, 2, 100, clock.epoch, "INPUT_INVALID"), (4242, 19, 0, clock.epoch, "INPUT_INVALID"),
        (4242, 19, 4, clock.epoch, "DEADLINE_EXCEEDED"), (4242, 19, 100, "f" * 64, "CLOCK_EPOCH_DRIFT"),
    ):
        with pytest.raises(liveness_module.StrictProcessObservationErrorV1, match=f"^{failure}$"):
            liveness_module.prepare_linux_cutover_direct_child_observer_v1(pid, fd, deadline, epoch, clock, _ProbeCancel())
