"""WeChat 系统 service 管理。

该模块负责 `dayu.wechat` 在受支持平台上的用户级托管：
- macOS: `launchd` LaunchAgent
- Linux: `systemd --user` unit

模块提供两层能力：
- 面向 CLI 的统一 service 管理接口
- 面向各平台后端的细粒度实现函数，便于单测精确覆盖
"""

from __future__ import annotations

import hashlib
import os
import pwd
import plistlib
import re
import shlex
import stat
import struct
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from contextlib import ExitStack
from pathlib import Path
from typing import Literal, Mapping, Sequence, TypeAlias, cast, NoReturn

from dayu.log import Log
from dayu import process_liveness as _process
from dayu.contracts.agent_canonical_json import (
    CanonicalArray, CanonicalInteger, CanonicalRecord, CanonicalValue, encode_canonical_json,
)
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, HostStoreQuiescenceMonotonicClockV1,
    OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
)
from dayu.wechat.arg_parsing import (
    WechatInstalledRuntimeIdentityV1, WechatRuntimeIdentityErrorV1, parse_installed_wechat_runtime_identity_v1,
)

ServiceBackend = Literal["launchd", "systemd"]

SERVICE_LABEL_PREFIX = "com.dayu.wechat"
STOP_WAIT_INTERVAL_SEC = 0.2
STOP_WAIT_TIMEOUT_SEC = 10.0
_PID_PATTERN = re.compile(r"\bpid\s*=\s*(\d+)")
_SYSTEMD_KEY_VALUE_PATTERN = re.compile(r"^(?P<key>[A-Za-z][A-Za-z0-9]*)=(?P<value>.*)$")
_SYSTEMD_RUNNING_STATES = frozenset({"active", "activating", "reloading"})
_PLATFORM_TO_BACKEND: dict[str, ServiceBackend] = {
    "Darwin": "launchd",
    "Linux": "systemd",
}
MODULE = "APP.WECHAT.SERVICE"


@dataclass(frozen=True)
class ServiceSpec:
    """系统 service 安装规格。"""

    backend: ServiceBackend
    label: str
    definition_path: Path
    working_directory: Path
    program_arguments: tuple[str, ...]
    environment_variables: tuple[tuple[str, str], ...] = ()
    stdout_path: Path | None = None
    stderr_path: Path | None = None


@dataclass(frozen=True)
class ServiceStatus:
    """系统 service 状态快照。"""

    backend: ServiceBackend
    label: str
    definition_path: Path
    installed: bool
    loaded: bool
    pid: int | None = None
    raw_output: str = ""


@dataclass(frozen=True)
class InstalledServiceDefinition:
    """已安装 service definition 的只读视图。"""

    backend: ServiceBackend
    label: str
    definition_path: Path
    program_arguments: tuple[str, ...]
    working_directory: Path | None = None


def is_service_running(status: ServiceStatus) -> bool:
    """判断 service 状态快照是否表示当前已处于运行态。

    Args:
        status: service 状态快照。

    Returns:
        `True` 表示当前无需再次执行 start；`False` 表示仍应执行启动恢复路径。

    Raises:
        无。
    """

    if not status.loaded:
        return False
    if status.backend == "launchd":
        return status.pid is not None
    return True


def resolve_launchd_log_paths(state_dir: Path) -> tuple[Path, Path]:
    """解析 launchd stdout/stderr 日志路径。

    Args:
        state_dir: WeChat 状态目录。

    Returns:
        ``(stdout_path, stderr_path)``。

    Raises:
        ValueError: 当状态目录为空时抛出。
    """

    resolved_state_dir = Path(state_dir).expanduser().resolve()
    normalized = str(resolved_state_dir).strip()
    if not normalized:
        raise ValueError("state_dir 不能为空")
    log_dir = resolved_state_dir / "logs"
    return log_dir / "launchd.stdout.log", log_dir / "launchd.stderr.log"


def detect_service_backend(platform_name: str | None = None) -> ServiceBackend:
    """根据当前平台解析 service backend。

    Args:
        platform_name: 可选的平台名覆盖；未传时使用当前运行平台。

    Returns:
        当前平台对应的 service backend。

    Raises:
        RuntimeError: 当当前平台尚未支持时抛出。
    """

    resolved_platform_name = str(platform_name or __import__("platform").system()).strip()
    backend = _PLATFORM_TO_BACKEND.get(resolved_platform_name)
    if backend is None:
        raise RuntimeError("当前仅支持 macOS launchd 和 Linux systemd --user；Windows 暂未实现")
    return backend


def describe_service_backend(backend: ServiceBackend) -> str:
    """返回面向用户的 backend 描述。

    Args:
        backend: service backend。

    Returns:
        适合打印到 CLI 的简短描述。

    Raises:
        ValueError: 当 backend 非法时抛出。
    """

    if backend == "launchd":
        return "macOS launchd"
    if backend == "systemd":
        return "Linux systemd --user"
    raise ValueError(f"未知 service backend: {backend}")


def build_service_label(state_dir: Path) -> str:
    """根据状态目录生成稳定 service label。

    Args:
        state_dir: WeChat 状态目录。

    Returns:
        稳定的 service label。

    Raises:
        ValueError: 当状态目录为空时抛出。
    """

    normalized = str(Path(state_dir).expanduser().resolve()).strip()
    if not normalized:
        raise ValueError("state_dir 不能为空")
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]
    return f"{SERVICE_LABEL_PREFIX}.{digest}"


def build_service_log_lines(*, label: str, state_dir: Path, backend: ServiceBackend) -> tuple[str, ...]:
    """构建适合 CLI 打印的日志定位信息。

    Args:
        label: service label。
        state_dir: WeChat 状态目录。
        backend: service backend。

    Returns:
        适合逐行打印的日志提示。

    Raises:
        ValueError: 当 backend 非法时抛出。
    """

    if backend == "launchd":
        stdout_path, stderr_path = resolve_launchd_log_paths(state_dir)
        return (
            f"log_stdout: {stdout_path}",
            f"log_stderr: {stderr_path}",
        )
    if backend == "systemd":
        unit_name = _build_systemd_unit_name(label)
        follow_command = shlex.join(["journalctl", "--user", "-u", unit_name, "-f"])
        return (
            "log_backend: journal",
            f"log_follow_command: {follow_command}",
        )
    raise ValueError(f"未知 service backend: {backend}")


def resolve_service_definition_path(label: str, *, backend: ServiceBackend) -> Path:
    """解析当前 backend 的 service 定义文件路径。

    Args:
        label: service label。
        backend: service backend。

    Returns:
        service 定义文件绝对路径。

    Raises:
        ValueError: 当 backend 非法时抛出。
    """

    if backend == "launchd":
        return resolve_launch_agent_plist_path(label)
    if backend == "systemd":
        return resolve_systemd_user_unit_path(label)
    raise ValueError(f"未知 service backend: {backend}")


def list_installed_service_definitions(backend: ServiceBackend) -> tuple[InstalledServiceDefinition, ...]:
    """枚举当前 backend 下已写入磁盘的 WeChat service definition。

    Args:
        backend: service backend。

    Returns:
        已安装 definition 视图元组。

    Raises:
        ValueError: 当 backend 非法时抛出。
    """

    if backend == "launchd":
        return _list_launchd_service_definitions()
    if backend == "systemd":
        return _list_systemd_service_definitions()
    raise ValueError(f"未知 service backend: {backend}")


def _list_launchd_service_definitions() -> tuple[InstalledServiceDefinition, ...]:
    """枚举 launchd WeChat service definition。"""

    launch_agent_root = resolve_launch_agent_plist_path(f"{SERVICE_LABEL_PREFIX}.probe").parent
    if not launch_agent_root.is_dir():
        return ()
    definitions: list[InstalledServiceDefinition] = []
    for plist_path in sorted(launch_agent_root.glob(f"{SERVICE_LABEL_PREFIX}.*.plist")):
        definition = _read_launchd_service_definition(plist_path)
        if definition is None:
            continue
        definitions.append(definition)
    return tuple(definitions)


def _read_launchd_service_definition(plist_path: Path) -> InstalledServiceDefinition | None:
    """读取单个 launchd plist 并提取 WeChat definition 视图。"""

    try:
        with Path(plist_path).expanduser().resolve().open("rb") as handle:
            payload = plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException):
        return None
    if not isinstance(payload, dict):
        return None
    label = str(payload.get("Label") or "").strip()
    if not _is_wechat_service_label(label):
        return None
    raw_program_arguments = payload.get("ProgramArguments")
    if not isinstance(raw_program_arguments, list):
        return None
    program_arguments = _normalize_program_arguments(raw_program_arguments)
    if not program_arguments:
        return None
    raw_working_directory = payload.get("WorkingDirectory")
    working_directory = _normalize_optional_path(raw_working_directory)
    return InstalledServiceDefinition(
        backend="launchd",
        label=label,
        definition_path=Path(plist_path).expanduser().resolve(),
        program_arguments=program_arguments,
        working_directory=working_directory,
    )


def _list_systemd_service_definitions() -> tuple[InstalledServiceDefinition, ...]:
    """枚举 systemd WeChat service definition。"""

    unit_root = resolve_systemd_user_unit_path(f"{SERVICE_LABEL_PREFIX}.probe").parent
    if not unit_root.is_dir():
        return ()
    definitions: list[InstalledServiceDefinition] = []
    for unit_path in sorted(unit_root.glob(f"{SERVICE_LABEL_PREFIX}.*.service")):
        definition = _read_systemd_service_definition(unit_path)
        if definition is None:
            continue
        definitions.append(definition)
    return tuple(definitions)


def _read_systemd_service_definition(unit_path: Path) -> InstalledServiceDefinition | None:
    """读取单个 systemd unit 并提取 WeChat definition 视图。"""

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    label = resolved_unit_path.stem
    if not _is_wechat_service_label(label):
        return None
    try:
        unit_text = resolved_unit_path.read_text(encoding="utf-8")
    except OSError:
        return None
    working_directory_text, exec_start_text = _parse_systemd_unit_runtime_fields(unit_text)
    if exec_start_text is None:
        return None
    try:
        program_arguments = tuple(shlex.split(exec_start_text))
    except ValueError:
        return None
    if not program_arguments:
        return None
    return InstalledServiceDefinition(
        backend="systemd",
        label=label,
        definition_path=resolved_unit_path,
        program_arguments=program_arguments,
        working_directory=_normalize_optional_path(working_directory_text),
    )


def _parse_systemd_unit_runtime_fields(raw_unit_text: str) -> tuple[str | None, str | None]:
    """从 systemd unit 文本中提取运行时字段。"""

    working_directory: str | None = None
    exec_start: str | None = None
    for raw_line in raw_unit_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("WorkingDirectory="):
            working_directory = line.removeprefix("WorkingDirectory=").strip() or None
            continue
        if line.startswith("ExecStart="):
            exec_start = line.removeprefix("ExecStart=").strip() or None
    return working_directory, exec_start


def _normalize_program_arguments(raw_program_arguments: list[object]) -> tuple[str, ...]:
    """把 definition 中的 ProgramArguments 标准化为字符串元组。"""

    normalized_arguments: list[str] = []
    for raw_argument in raw_program_arguments:
        argument = str(raw_argument or "").strip()
        if not argument:
            continue
        normalized_arguments.append(argument)
    return tuple(normalized_arguments)


def _normalize_optional_path(raw_path: object) -> Path | None:
    """把可选路径字段标准化为绝对路径。"""

    normalized_path = str(raw_path or "").strip()
    if not normalized_path:
        return None
    return Path(normalized_path).expanduser().resolve()


def _is_wechat_service_label(label: str) -> bool:
    """判断 label 是否属于 Dayu WeChat service。"""

    return bool(label.startswith(f"{SERVICE_LABEL_PREFIX}."))


def build_service_spec(
    *,
    state_dir: Path,
    working_directory: Path,
    python_executable: str,
    run_arguments: Sequence[str],
    environment_variables: Mapping[str, str] | None = None,
    backend: ServiceBackend,
) -> ServiceSpec:
    """构建当前 backend 的 service 安装规格。

    Args:
        state_dir: WeChat 状态目录。
        working_directory: 运行目录。
        python_executable: Python 可执行文件路径。
        run_arguments: `python -m dayu.wechat` 后续参数。
        backend: service backend。

    Returns:
        统一的 service 安装规格。

    Raises:
        ValueError: 当 backend 非法或关键参数为空时抛出。
    """

    if backend == "launchd":
        return build_launchd_service_spec(
            state_dir=state_dir,
            working_directory=working_directory,
            python_executable=python_executable,
            run_arguments=run_arguments,
            environment_variables=environment_variables,
        )
    if backend == "systemd":
        return build_systemd_service_spec(
            state_dir=state_dir,
            working_directory=working_directory,
            python_executable=python_executable,
            run_arguments=run_arguments,
            environment_variables=environment_variables,
        )
    raise ValueError(f"未知 service backend: {backend}")


def _normalize_environment_variables(environment_variables: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    """标准化 service 需要注入的环境变量映射。

    Args:
        environment_variables: 原始环境变量映射。

    Returns:
        过滤空 key/value 后的稳定有序键值对。

    Raises:
        无。
    """

    normalized_items: list[tuple[str, str]] = []
    for raw_key, raw_value in dict(environment_variables or {}).items():
        key = str(raw_key or "").strip()
        value = str(raw_value or "")
        if not key or not value:
            continue
        normalized_items.append((key, value))
    normalized_items.sort(key=lambda item: item[0])
    return tuple(normalized_items)


def install_service(spec: ServiceSpec) -> Path:
    """写入 service 定义文件。

    Args:
        spec: service 安装规格。

    Returns:
        写入后的定义文件路径。

    Raises:
        OSError: 当写文件失败时抛出。
        RuntimeError: 当后台管理命令失败时抛出。
    """

    if spec.backend == "launchd":
        return install_launchd_service(spec)
    if spec.backend == "systemd":
        return install_systemd_service(spec)
    raise ValueError(f"未知 service backend: {spec.backend}")


def query_service_status(*, label: str, definition_path: Path, backend: ServiceBackend) -> ServiceStatus:
    """查询当前 backend 的 service 状态。

    Args:
        label: service label。
        definition_path: service 定义文件路径。
        backend: service backend。

    Returns:
        统一的 service 状态快照。

    Raises:
        RuntimeError: 当后台管理命令执行失败时抛出。
    """

    if backend == "launchd":
        return query_launchd_service_status(label=label, plist_path=definition_path)
    if backend == "systemd":
        return query_systemd_service_status(label=label, unit_path=definition_path)
    raise ValueError(f"未知 service backend: {backend}")


def start_service(*, label: str, definition_path: Path, backend: ServiceBackend) -> None:
    """启动当前 backend 的 service。

    Args:
        label: service label。
        definition_path: service 定义文件路径。
        backend: service backend。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当定义文件不存在时抛出。
        RuntimeError: 当后台管理命令执行失败时抛出。
    """

    if backend == "launchd":
        start_launchd_service(label=label, plist_path=definition_path)
        return
    if backend == "systemd":
        start_systemd_service(label=label, unit_path=definition_path)
        return
    raise ValueError(f"未知 service backend: {backend}")


def restart_service(*, label: str, definition_path: Path, backend: ServiceBackend) -> None:
    """重启当前 backend 的 service。

    Args:
        label: service label。
        definition_path: service 定义文件路径。
        backend: service backend。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当定义文件不存在时抛出。
        RuntimeError: 当后台管理命令执行失败时抛出。
    """

    if backend == "launchd":
        restart_launchd_service(label=label, plist_path=definition_path)
        return
    if backend == "systemd":
        restart_systemd_service(label=label, unit_path=definition_path)
        return
    raise ValueError(f"未知 service backend: {backend}")


def stop_service(*, label: str, definition_path: Path, backend: ServiceBackend) -> bool:
    """停止当前 backend 的 service。

    Args:
        label: service label。
        definition_path: service 定义文件路径。
        backend: service backend。

    Returns:
        `True` 表示本次执行了停止动作；`False` 表示服务本来就未运行。

    Raises:
        RuntimeError: 当后台管理命令执行失败时抛出。
    """

    if backend == "launchd":
        return stop_launchd_service(label=label, plist_path=definition_path)
    if backend == "systemd":
        return stop_systemd_service(label=label, unit_path=definition_path)
    raise ValueError(f"未知 service backend: {backend}")


def uninstall_service(*, label: str, definition_path: Path, backend: ServiceBackend) -> bool:
    """卸载当前 backend 的 service。

    Args:
        label: service label。
        definition_path: service 定义文件路径。
        backend: service backend。

    Returns:
        `True` 表示确实删除了定义文件；`False` 表示定义文件原本不存在。

    Raises:
        RuntimeError: 当后台管理命令执行失败时抛出。
        OSError: 当删除定义文件失败时抛出。
    """

    if backend == "launchd":
        return uninstall_launchd_service(label=label, plist_path=definition_path)
    if backend == "systemd":
        return uninstall_systemd_service(label=label, unit_path=definition_path)
    raise ValueError(f"未知 service backend: {backend}")


def resolve_launch_agent_plist_path(label: str) -> Path:
    """解析 LaunchAgent plist 文件路径。

    Args:
        label: service label。

    Returns:
        plist 绝对路径。

    Raises:
        ValueError: 当 label 为空时抛出。
    """

    normalized = str(label or "").strip()
    if not normalized:
        raise ValueError("label 不能为空")
    return Path("~/Library/LaunchAgents").expanduser().resolve() / f"{normalized}.plist"


def build_launchd_service_spec(
    *,
    state_dir: Path,
    working_directory: Path,
    python_executable: str,
    run_arguments: Sequence[str],
    environment_variables: Mapping[str, str] | None = None,
) -> ServiceSpec:
    """构建 launchd 安装规格。

    Args:
        state_dir: WeChat 状态目录。
        working_directory: 运行目录。
        python_executable: Python 可执行文件路径。
        run_arguments: `python -m dayu.wechat` 后续参数。

    Returns:
        launchd 安装规格。

    Raises:
        ValueError: 当参数为空时抛出。
    """

    resolved_state_dir = Path(state_dir).expanduser().resolve()
    resolved_working_directory = Path(working_directory).expanduser().resolve()
    executable = str(python_executable or "").strip()
    if not executable:
        raise ValueError("python_executable 不能为空")
    label = build_service_label(resolved_state_dir)
    stdout_path, stderr_path = resolve_launchd_log_paths(resolved_state_dir)
    return ServiceSpec(
        backend="launchd",
        label=label,
        definition_path=resolve_launch_agent_plist_path(label),
        working_directory=resolved_working_directory,
        program_arguments=tuple([executable, "-m", "dayu.wechat", *run_arguments]),
        environment_variables=_normalize_environment_variables(environment_variables),
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )


def install_launchd_service(spec: ServiceSpec) -> Path:
    """写入 launchd plist 文件。

    Args:
        spec: launchd 安装规格。

    Returns:
        写入后的 plist 路径。

    Raises:
        OSError: 当写文件失败时抛出。
        ValueError: 当规格不属于 launchd 时抛出。
    """

    if spec.backend != "launchd":
        raise ValueError("install_launchd_service 仅接受 launchd 规格")
    if spec.stdout_path is None or spec.stderr_path is None:
        raise ValueError("launchd service 需要 stdout_path / stderr_path")
    spec.definition_path.parent.mkdir(parents=True, exist_ok=True)
    spec.stdout_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": spec.label,
        "ProgramArguments": list(spec.program_arguments),
        "WorkingDirectory": str(spec.working_directory),
        "RunAtLoad": True,
        "StandardOutPath": str(spec.stdout_path),
        "StandardErrorPath": str(spec.stderr_path),
        "ProcessType": "Background",
        "EnvironmentVariables": {
            "PYTHONUNBUFFERED": "1",
            **{key: value for key, value in spec.environment_variables},
        },
    }
    with spec.definition_path.open("wb") as handle:
        plistlib.dump(payload, handle, sort_keys=True)
    return spec.definition_path


def query_launchd_service_status(*, label: str, plist_path: Path) -> ServiceStatus:
    """查询 launchd 服务状态。

    Args:
        label: service label。
        plist_path: plist 路径。

    Returns:
        服务状态快照。

    Raises:
        RuntimeError: 当 `launchctl` 执行异常时抛出。
    """

    resolved_plist_path = Path(plist_path).expanduser().resolve()
    installed = resolved_plist_path.exists()
    if not installed:
        return ServiceStatus(
            backend="launchd",
            label=label,
            definition_path=resolved_plist_path,
            installed=False,
            loaded=False,
        )
    target = _build_launchctl_service_target(label)
    result = _run_launchctl(["print", target], check=False)
    combined_output = _combine_process_output(result)
    if result.returncode != 0:
        return ServiceStatus(
            backend="launchd",
            label=label,
            definition_path=resolved_plist_path,
            installed=True,
            loaded=False,
            raw_output=combined_output,
        )
    return ServiceStatus(
        backend="launchd",
        label=label,
        definition_path=resolved_plist_path,
        installed=True,
        loaded=True,
        pid=_extract_launchd_pid(combined_output),
        raw_output=combined_output,
    )


def start_launchd_service(*, label: str, plist_path: Path) -> None:
    """启动 launchd 服务。

    Args:
        label: service label。
        plist_path: plist 路径。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当 plist 不存在时抛出。
        RuntimeError: 当 `launchctl` 执行失败时抛出。
    """

    resolved_plist_path = Path(plist_path).expanduser().resolve()
    if not resolved_plist_path.exists():
        raise FileNotFoundError(f"launchd plist 不存在: {resolved_plist_path}")
    status = query_launchd_service_status(label=label, plist_path=resolved_plist_path)
    if status.loaded:
        if status.pid is None:
            _run_launchctl(["kickstart", _build_launchctl_service_target(label)], check=True)
        return
    _run_launchctl(["bootstrap", _build_launchctl_domain_target(), str(resolved_plist_path)], check=True)


def restart_launchd_service(*, label: str, plist_path: Path) -> None:
    """重启 launchd 服务。

    Args:
        label: service label。
        plist_path: plist 路径。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当 plist 不存在时抛出。
        RuntimeError: 当 `launchctl` 执行失败时抛出。
    """

    resolved_plist_path = Path(plist_path).expanduser().resolve()
    if not resolved_plist_path.exists():
        raise FileNotFoundError(f"launchd plist 不存在: {resolved_plist_path}")
    status = query_launchd_service_status(label=label, plist_path=resolved_plist_path)
    if status.loaded:
        _run_launchctl(["kickstart", "-k", _build_launchctl_service_target(label)], check=True)
        return
    _run_launchctl(["bootstrap", _build_launchctl_domain_target(), str(resolved_plist_path)], check=True)


def stop_launchd_service(*, label: str, plist_path: Path) -> bool:
    """停止 launchd 服务。

    Args:
        label: service label。
        plist_path: plist 路径。

    Returns:
        `True` 表示本次执行了停止动作；`False` 表示服务本来就未加载。

    Raises:
        RuntimeError: 当 `launchctl` 执行失败时抛出。
    """

    resolved_plist_path = Path(plist_path).expanduser().resolve()
    status = query_launchd_service_status(label=label, plist_path=resolved_plist_path)
    if not status.loaded:
        return False
    if status.pid is not None:
        _run_launchctl(["kill", "SIGTERM", _build_launchctl_service_target(label)], check=True)
        stopped_gracefully = _wait_for_launchd_service_process_exit(
            label=label,
            plist_path=resolved_plist_path,
            timeout_sec=STOP_WAIT_TIMEOUT_SEC,
        )
        if not stopped_gracefully:
            Log.warning(
                f"WeChat daemon 在 {STOP_WAIT_TIMEOUT_SEC:.1f}s 内未完成优雅退出，继续执行 launchd bootout",
                module=MODULE,
            )
    _run_launchctl(["bootout", _build_launchctl_domain_target(), str(resolved_plist_path)], check=True)
    return True


def _wait_for_launchd_service_process_exit(*, label: str, plist_path: Path, timeout_sec: float) -> bool:
    """等待 launchd service 进程在收到 SIGTERM 后退出。

    Args:
        label: service label。
        plist_path: plist 路径。
        timeout_sec: 最长等待秒数。

    Returns:
        `True` 表示观察到 pid 已退出；`False` 表示等待超时。

    Raises:
        无。
    """

    deadline = time.monotonic() + max(float(timeout_sec), 0.0)
    while time.monotonic() < deadline:
        status = query_launchd_service_status(label=label, plist_path=plist_path)
        if status.pid is None:
            return True
        time.sleep(STOP_WAIT_INTERVAL_SEC)
    return False


def uninstall_launchd_service(*, label: str, plist_path: Path) -> bool:
    """卸载 launchd 服务。

    Args:
        label: service label。
        plist_path: plist 路径。

    Returns:
        `True` 表示确实删除了 plist；`False` 表示 plist 原本不存在。

    Raises:
        RuntimeError: 当 `launchctl` 执行失败时抛出。
        OSError: 当删除 plist 失败时抛出。
    """

    resolved_plist_path = Path(plist_path).expanduser().resolve()
    status = query_launchd_service_status(label=label, plist_path=resolved_plist_path)
    if status.loaded:
        _run_launchctl(["bootout", _build_launchctl_domain_target(), str(resolved_plist_path)], check=True)
    if not resolved_plist_path.exists():
        return False
    resolved_plist_path.unlink()
    return True


def resolve_systemd_user_unit_path(label: str) -> Path:
    """解析 systemd user unit 文件路径。

    Args:
        label: service label。

    Returns:
        unit 文件绝对路径。

    Raises:
        ValueError: 当 label 为空时抛出。
    """

    normalized = str(label or "").strip()
    if not normalized:
        raise ValueError("label 不能为空")
    return Path("~/.config/systemd/user").expanduser().resolve() / f"{normalized}.service"


def build_systemd_service_spec(
    *,
    state_dir: Path,
    working_directory: Path,
    python_executable: str,
    run_arguments: Sequence[str],
    environment_variables: Mapping[str, str] | None = None,
) -> ServiceSpec:
    """构建 systemd --user 安装规格。

    Args:
        state_dir: WeChat 状态目录。
        working_directory: 运行目录。
        python_executable: Python 可执行文件路径。
        run_arguments: `python -m dayu.wechat` 后续参数。

    Returns:
        systemd user service 安装规格。

    Raises:
        ValueError: 当参数为空时抛出。
    """

    resolved_state_dir = Path(state_dir).expanduser().resolve()
    resolved_working_directory = Path(working_directory).expanduser().resolve()
    executable = str(python_executable or "").strip()
    if not executable:
        raise ValueError("python_executable 不能为空")
    label = build_service_label(resolved_state_dir)
    return ServiceSpec(
        backend="systemd",
        label=label,
        definition_path=resolve_systemd_user_unit_path(label),
        working_directory=resolved_working_directory,
        program_arguments=tuple([executable, "-m", "dayu.wechat", *run_arguments]),
        environment_variables=_normalize_environment_variables(environment_variables),
    )


def _render_systemd_environment_line(key: str, value: str) -> str:
    """渲染单条 systemd `Environment=` 配置。

    Args:
        key: 环境变量名。
        value: 环境变量值。

    Returns:
        一条可直接写入 unit 的 `Environment=` 配置行。

    Raises:
        无。
    """

    assignment = f"{key}={value}"
    escaped = assignment.replace("\\", "\\\\").replace('"', '\\"')
    return f'Environment="{escaped}"'


def install_systemd_service(spec: ServiceSpec) -> Path:
    """写入 systemd user unit 文件并刷新 daemon-reload。

    Args:
        spec: systemd 安装规格。

    Returns:
        写入后的 unit 文件路径。

    Raises:
        OSError: 当写文件失败时抛出。
        RuntimeError: 当 `systemctl --user daemon-reload` 失败时抛出。
        ValueError: 当规格不属于 systemd 时抛出。
    """

    if spec.backend != "systemd":
        raise ValueError("install_systemd_service 仅接受 systemd 规格")
    spec.definition_path.parent.mkdir(parents=True, exist_ok=True)
    spec.definition_path.write_text(_render_systemd_unit(spec), encoding="utf-8")
    _run_systemctl_user(["daemon-reload"], check=True)
    return spec.definition_path


def query_systemd_service_status(*, label: str, unit_path: Path) -> ServiceStatus:
    """查询 systemd --user 服务状态。

    Args:
        label: service label。
        unit_path: unit 文件路径。

    Returns:
        服务状态快照。

    Raises:
        RuntimeError: 当 `systemctl` 执行异常时抛出。
    """

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    installed = resolved_unit_path.exists()
    if not installed:
        return ServiceStatus(
            backend="systemd",
            label=label,
            definition_path=resolved_unit_path,
            installed=False,
            loaded=False,
        )
    result = _run_systemctl_user(
        [
            "show",
            _build_systemd_unit_name(label),
            "--property=LoadState",
            "--property=ActiveState",
            "--property=MainPID",
        ],
        check=False,
    )
    combined_output = _combine_process_output(result)
    if result.returncode != 0:
        return ServiceStatus(
            backend="systemd",
            label=label,
            definition_path=resolved_unit_path,
            installed=True,
            loaded=False,
            raw_output=combined_output,
        )
    fields = _parse_systemd_show_output(combined_output)
    active_state = str(fields.get("ActiveState", "")).strip()
    pid = _parse_systemd_pid(fields.get("MainPID"))
    return ServiceStatus(
        backend="systemd",
        label=label,
        definition_path=resolved_unit_path,
        installed=True,
        loaded=active_state in _SYSTEMD_RUNNING_STATES,
        pid=pid,
        raw_output=combined_output,
    )


def start_systemd_service(*, label: str, unit_path: Path) -> None:
    """启动 systemd --user 服务。

    Args:
        label: service label。
        unit_path: unit 文件路径。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当 unit 文件不存在时抛出。
        RuntimeError: 当 `systemctl` 执行失败时抛出。
    """

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    if not resolved_unit_path.exists():
        raise FileNotFoundError(f"systemd unit 不存在: {resolved_unit_path}")
    _run_systemctl_user(["daemon-reload"], check=True)
    _run_systemctl_user(["start", _build_systemd_unit_name(label)], check=True)


def restart_systemd_service(*, label: str, unit_path: Path) -> None:
    """重启 systemd --user 服务。

    Args:
        label: service label。
        unit_path: unit 文件路径。

    Returns:
        无。

    Raises:
        FileNotFoundError: 当 unit 文件不存在时抛出。
        RuntimeError: 当 `systemctl` 执行失败时抛出。
    """

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    if not resolved_unit_path.exists():
        raise FileNotFoundError(f"systemd unit 不存在: {resolved_unit_path}")
    _run_systemctl_user(["daemon-reload"], check=True)
    status = query_systemd_service_status(label=label, unit_path=resolved_unit_path)
    command = "restart" if status.loaded else "start"
    _run_systemctl_user([command, _build_systemd_unit_name(label)], check=True)


def stop_systemd_service(*, label: str, unit_path: Path) -> bool:
    """停止 systemd --user 服务。

    Args:
        label: service label。
        unit_path: unit 文件路径。

    Returns:
        `True` 表示本次执行了停止动作；`False` 表示服务本来就未运行。

    Raises:
        RuntimeError: 当 `systemctl` 执行失败时抛出。
    """

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    status = query_systemd_service_status(label=label, unit_path=resolved_unit_path)
    if not status.loaded:
        return False
    _run_systemctl_user(["stop", _build_systemd_unit_name(label)], check=True)
    return True


def uninstall_systemd_service(*, label: str, unit_path: Path) -> bool:
    """卸载 systemd --user 服务。

    Args:
        label: service label。
        unit_path: unit 文件路径。

    Returns:
        `True` 表示确实删除了 unit 文件；`False` 表示 unit 文件原本不存在。

    Raises:
        RuntimeError: 当 `systemctl` 执行失败时抛出。
        OSError: 当删除 unit 文件失败时抛出。
    """

    resolved_unit_path = Path(unit_path).expanduser().resolve()
    status = query_systemd_service_status(label=label, unit_path=resolved_unit_path)
    if status.loaded:
        _run_systemctl_user(["stop", _build_systemd_unit_name(label)], check=True)
    if not resolved_unit_path.exists():
        return False
    resolved_unit_path.unlink()
    _run_systemctl_user(["daemon-reload"], check=True)
    return True


def _render_systemd_unit(spec: ServiceSpec) -> str:
    """渲染 systemd user unit 内容。

    Args:
        spec: systemd 安装规格。

    Returns:
        unit 文件文本。

    Raises:
        ValueError: 当规格不属于 systemd 时抛出。
    """

    if spec.backend != "systemd":
        raise ValueError("_render_systemd_unit 仅接受 systemd 规格")
    exec_start = shlex.join(spec.program_arguments)
    return "\n".join(
        [
            "[Unit]",
            f"Description=Dayu WeChat daemon ({spec.label})",
            "After=default.target",
            "",
            "[Service]",
            "Type=simple",
            f"WorkingDirectory={spec.working_directory}",
            f"ExecStart={exec_start}",
            "Environment=PYTHONUNBUFFERED=1",
            *[_render_systemd_environment_line(key, value) for key, value in spec.environment_variables],
            "KillSignal=SIGTERM",
            f"TimeoutStopSec={int(max(STOP_WAIT_TIMEOUT_SEC, 1.0))}",
            "Restart=no",
            "StandardOutput=journal",
            "StandardError=journal",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def _build_systemd_unit_name(label: str) -> str:
    """构造 systemd unit 名称。

    Args:
        label: service label。

    Returns:
        unit 名称。

    Raises:
        无。
    """

    return f"{label}.service"


def _parse_systemd_show_output(raw_output: str) -> dict[str, str]:
    """解析 `systemctl show` 的 key=value 输出。

    Args:
        raw_output: 原始输出文本。

    Returns:
        解析后的字段字典。

    Raises:
        无。
    """

    parsed: dict[str, str] = {}
    for line in str(raw_output or "").splitlines():
        match = _SYSTEMD_KEY_VALUE_PATTERN.match(line.strip())
        if match is None:
            continue
        parsed[match.group("key")] = match.group("value")
    return parsed


def _parse_systemd_pid(raw_value: str | None) -> int | None:
    """解析 systemd `MainPID` 字段。

    Args:
        raw_value: `MainPID` 原始文本。

    Returns:
        pid；无效或为 0 时返回 `None`。

    Raises:
        无。
    """

    normalized = str(raw_value or "").strip()
    if not normalized:
        return None
    if not normalized.isdigit():
        return None
    pid = int(normalized)
    if pid <= 0:
        return None
    return pid


def _build_launchctl_domain_target() -> str:
    """构造当前用户的 launchctl domain target。

    Args:
        无。

    Returns:
        launchctl domain target。

    Raises:
        RuntimeError: 在不支持 launchctl 的平台上调用时抛出。
    """

    if sys.platform == "win32":
        raise RuntimeError("launchctl 仅在 macOS 上可用")
    return f"gui/{os.getuid()}"


def _build_launchctl_service_target(label: str) -> str:
    """构造 launchctl service target。

    Args:
        label: service label。

    Returns:
        launchctl service target。

    Raises:
        无。
    """

    return f"{_build_launchctl_domain_target()}/{label}"


def _run_launchctl(arguments: Sequence[str], *, check: bool) -> subprocess.CompletedProcess[str]:
    """执行一次 launchctl 命令。

    Args:
        arguments: launchctl 参数列表。
        check: 失败时是否抛异常。

    Returns:
        子进程执行结果。

    Raises:
        RuntimeError: 当命令失败且 `check=True` 时抛出。
    """

    result = subprocess.run(
        ["launchctl", *arguments],
        check=False,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError("launchctl 执行失败: " + _combine_process_output(result).strip())
    return result


def _run_systemctl_user(arguments: Sequence[str], *, check: bool) -> subprocess.CompletedProcess[str]:
    """执行一次 `systemctl --user` 命令。

    Args:
        arguments: `systemctl --user` 参数列表。
        check: 失败时是否抛异常。

    Returns:
        子进程执行结果。

    Raises:
        RuntimeError: 当命令失败且 `check=True` 时抛出。
    """

    result = subprocess.run(
        ["systemctl", "--user", *arguments],
        check=False,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError("systemctl --user 执行失败: " + _combine_process_output(result).strip())
    return result


def _combine_process_output(result: subprocess.CompletedProcess[str]) -> str:
    """合并子进程 stdout/stderr。

    Args:
        result: 子进程执行结果。

    Returns:
        合并后的文本。

    Raises:
        无。
    """

    stdout = str(result.stdout or "").strip()
    stderr = str(result.stderr or "").strip()
    if stdout and stderr:
        return f"{stdout}\n{stderr}"
    return stdout or stderr


def _extract_launchd_pid(raw_output: str) -> int | None:
    """从 `launchctl print` 输出中提取 pid。

    Args:
        raw_output: 原始输出文本。

    Returns:
        pid；未匹配到时返回 `None`。

    Raises:
        无。
    """

    match = _PID_PATTERN.search(str(raw_output or ""))
    if not match:
        return None
    return int(match.group(1))


__all__ = [
    "ServiceBackend",
    "build_service_log_lines",
    "InstalledServiceDefinition",
    "ServiceSpec",
    "ServiceStatus",
    "build_service_label",
    "build_service_spec",
    "build_launchd_service_spec",
    "build_systemd_service_spec",
    "describe_service_backend",
    "detect_service_backend",
    "is_service_running",
    "install_service",
    "install_launchd_service",
    "install_systemd_service",
    "list_installed_service_definitions",
    "query_service_status",
    "query_launchd_service_status",
    "query_systemd_service_status",
    "resolve_launch_agent_plist_path",
    "resolve_launchd_log_paths",
    "resolve_service_definition_path",
    "resolve_systemd_user_unit_path",
    "restart_service",
    "restart_launchd_service",
    "restart_systemd_service",
    "start_service",
    "start_launchd_service",
    "start_systemd_service",
    "stop_service",
    "stop_launchd_service",
    "stop_systemd_service",
    "uninstall_service",
    "uninstall_launchd_service",
    "uninstall_systemd_service",
]

# F0 P2 独立严格观察路径，不复用上面的UI容错reader或mutation runner。
_ManagerDetailV1: TypeAlias = Literal[
    "INPUT_INVALID",
    "ACCOUNT_INVALID",
    "HOME_INVALID",
    "PROBE_FAILED",
    "PROBE_FORMAT_UNKNOWN",
    "ROOT_UNREADABLE",
    "ROOT_INVALID",
    "ROOT_DRIFT",
    "ROOT_LIMIT",
    "CANDIDATE_LIMIT",
    "DEFINITION_BUDGET",
    "DEFINITION_UNSAFE",
    "DEFINITION_UNKNOWN",
    "LABEL_CONFLICT",
    "MANAGER_UNKNOWN",
    "UNIT_NOT_FOUND_UNPROVEN",
    "FRAGMENT_MISMATCH",
    "CATALOG_DRIFT",
    "CANCELLED",
    "CONTROL_FAILED",
    "CLOCK_INVALID",
    "CLOCK_EPOCH_DRIFT",
    "DEADLINE_EXCEEDED",
    "FD_CLOSE_FAILED",
]
_ManagerDisposition: TypeAlias = Literal[
    "VALID", "NON_DAYU", "MALFORMED", "UNREADABLE", "WRONG_KIND", "WRONG_OWNER", "UNSUPPORTED"
]
_ManagerBasis: TypeAlias = Literal["WECHAT_DIRECT", "OTHER_PYTHON_MODULE", "TRUSTED_NATIVE_DIRECT", "UNKNOWN"]
_ManagerLoad: TypeAlias = Literal["LOADED", "NOT_FOUND", "MASKED", "UNLOADED"]
_ManagerActive: TypeAlias = Literal["RUNNING", "STOPPED"]
_MANAGER_DETAILS: tuple[_ManagerDetailV1, ...] = (
    "INPUT_INVALID",
    "ACCOUNT_INVALID",
    "HOME_INVALID",
    "PROBE_FAILED",
    "PROBE_FORMAT_UNKNOWN",
    "ROOT_UNREADABLE",
    "ROOT_INVALID",
    "ROOT_DRIFT",
    "ROOT_LIMIT",
    "CANDIDATE_LIMIT",
    "DEFINITION_BUDGET",
    "DEFINITION_UNSAFE",
    "DEFINITION_UNKNOWN",
    "LABEL_CONFLICT",
    "MANAGER_UNKNOWN",
    "UNIT_NOT_FOUND_UNPROVEN",
    "FRAGMENT_MISMATCH",
    "CATALOG_DRIFT",
    "CANCELLED",
    "CONTROL_FAILED",
    "CLOCK_INVALID",
    "CLOCK_EPOCH_DRIFT",
    "DEADLINE_EXCEEDED",
    "FD_CLOSE_FAILED",
)
_MANAGER_OPERATIONS: tuple[_process.ManagerProbeOperationV1, ...] = (
    "MAC_GUI_PRINT",
    "MAC_GUI_DISABLED",
    "MAC_SERVICE_PRINT",
    "LINUX_MANAGER_ENV",
    "LINUX_UNIT_PATHS",
    "LINUX_UNIT_FILES",
    "LINUX_LOADED_UNITS",
    "LINUX_SERVICE_SHOW",
)
_MANAGER_LIMIT = 4096
_MANAGER_FILE_LIMIT = 1 << 20
_MANAGER_TOTAL_LIMIT = 16 << 20
_MANAGER_MAX = (1 << 63) - 1
_MANAGER_ID_MAX = (1 << 31) - 1
_MANAGER_XML_DEPTH = 32
_MANAGER_XML_NODES = 65536
_MANAGER_APPLE_DOCTYPE = (
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
)
_MANAGER_ROOT_ENV = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS", "SYSTEMD_UNIT_PATH")
_MANAGER_FILE_STATES = frozenset(
    (
        "enabled",
        "enabled-runtime",
        "linked",
        "linked-runtime",
        "alias",
        "masked",
        "masked-runtime",
        "static",
        "disabled",
        "indirect",
        "generated",
        "transient",
    )
)
_MANAGER_SHOW_KEYS = frozenset(
    (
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
)
_MANAGER_MAC_DIAGNOSTIC = frozenset(
    (
        "type",
        "handle",
        "active count",
        "service count",
        "active service count",
        "creator",
        "endpoint",
        "special ports",
        "environment",
        "unmanaged processes",
        "endpoints",
        "task special ports",
        "exception ports",
        "security context",
        "defaults",
        "properties",
        "domain",
        "asid",
        "minimum runtime",
        "exit timeout",
        "runs",
        "immediate reason",
        "forks",
        "execs",
        "initialized",
        "last exit code",
        "default environment",
        "inherited environment",
    )
)


def _manager_int(value: int, maximum: int = _MANAGER_MAX) -> None:
    """参数为整数/上界；纯校验无返回；非法抛ValueError。"""
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("INPUT_INVALID")


def _manager_hash(value: str) -> None:
    """参数为摘要；纯校验无返回；非法抛ValueError。"""
    if type(value) is not str or re.fullmatch("[0-9a-f]{64}", value) is None:
        raise ValueError("INPUT_INVALID")


def _manager_path(value: Path) -> None:
    """参数为绝对词法路径；纯校验无返回；非法抛ValueError。"""
    text = str(value)
    if not isinstance(value, Path) or not text.startswith("/") or text != unicodedata.normalize("NFC", text):
        raise ValueError("INPUT_INVALID")
    if text != "/" and any(part in ("", ".", "..") for part in text[1:].split("/")):
        raise ValueError("INPUT_INVALID")
    if "\\" in text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("INPUT_INVALID")
    text.encode("utf-8", errors="strict")


def _manager_path_text(text: str) -> Path:
    """参数为未归一化原路径；返回验证后的Path；坏词法抛ValueError。"""
    if (
        type(text) is not str
        or not text.startswith("/")
        or (text != "/" and any(p in ("", ".", "..") for p in text[1:].split("/")))
    ):
        raise ValueError("INPUT_INVALID")
    if text != unicodedata.normalize("NFC", text) or "\\" in text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("INPUT_INVALID")
    text.encode("utf-8", errors="strict")
    return Path(text)


def _manager_backend(value: ServiceBackend) -> None:
    """参数为backend；纯校验无返回；非法抛ValueError。"""
    if value not in ("launchd", "systemd"):
        raise ValueError("INPUT_INVALID")


class OfficialLauncherManagerObservationErrorV1(RuntimeError):
    """携带已观察候选但绝非partial成功的固定码错误。"""

    __slots__ = ("_detail_code", "_candidates")

    def __init__(
        self, *, detail_code: _ManagerDetailV1, candidates: tuple[OfficialLauncherDefinitionCandidateV1, ...]
    ) -> None:
        """参数为固定码/候选；返回异常；非法字段抛ValueError。"""
        if detail_code not in _MANAGER_DETAILS or type(candidates) is not tuple:
            raise ValueError("INPUT_INVALID")
        if any(not isinstance(c, OfficialLauncherDefinitionCandidateV1) for c in candidates):
            raise ValueError("INPUT_INVALID")
        self._detail_code: _ManagerDetailV1 = detail_code
        self._candidates = candidates
        super().__init__(detail_code)

    @property
    def detail_code(self) -> _ManagerDetailV1:
        """无参数；返回固定只读码；无异常。"""
        return self._detail_code

    @property
    def candidates(self) -> tuple[OfficialLauncherDefinitionCandidateV1, ...]:
        """无参数；返回已观察来源；无异常。"""
        return self._candidates


def _manager_fail(code: _ManagerDetailV1) -> NoReturn:
    """参数为固定码；无正常返回；始终抛观察错误。"""
    raise OfficialLauncherManagerObservationErrorV1(detail_code=code, candidates=())


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerContextV1:
    """显式同账户、同单调时钟代的观察上下文。"""

    os_family: Literal["MACOS", "LINUX"]
    expected_uid: int
    expected_gid: int
    expected_monotonic_epoch_identity_sha256: str
    monotonic_clock: HostStoreQuiescenceMonotonicClockV1

    def __post_init__(self) -> None:
        """无参数；纯校验字段；非法抛ValueError。"""
        if self.os_family not in ("MACOS", "LINUX"):
            raise ValueError("INPUT_INVALID")
        _manager_int(self.expected_uid, _MANAGER_ID_MAX)
        _manager_int(self.expected_gid, _MANAGER_ID_MAX)
        _manager_hash(self.expected_monotonic_epoch_identity_sha256)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerAccountV1:
    """passwd来源及held home身份。"""

    uid: int
    gid: int
    home: Path
    home_st_dev: int
    home_st_ino: int
    home_mode: int

    def __post_init__(self) -> None:
        """无参数；纯校验账户字段；非法抛ValueError。"""
        _manager_int(self.uid, _MANAGER_ID_MAX)
        _manager_int(self.gid, _MANAGER_ID_MAX)
        _manager_path(self.home)
        _manager_int(self.home_st_dev)
        _manager_int(self.home_st_ino)
        _manager_int(self.home_mode, 0o7777)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerRootV1:
    """所有搜索根，包括有证明的absence，按优先级保留。"""

    ordinal: int
    backend: ServiceBackend
    path: Path
    disposition: Literal["DIRECTORY", "ABSENT"]
    st_dev: int | None
    st_ino: int | None
    uid: int | None
    gid: int | None
    mode: int | None
    mtime_ns: int | None
    ctime_ns: int | None
    source_operation: _process.ManagerProbeOperationV1 | None

    def __post_init__(self) -> None:
        """无参数；核验presence/metadata闭合；非法抛ValueError。"""
        _manager_int(self.ordinal)
        _manager_backend(self.backend)
        _manager_path(self.path)
        values = (self.st_dev, self.st_ino, self.uid, self.gid, self.mode, self.mtime_ns, self.ctime_ns)
        if self.disposition == "ABSENT":
            if any(v is not None for v in values):
                raise ValueError("INPUT_INVALID")
        elif self.disposition == "DIRECTORY":
            for v in values:
                if v is None:
                    raise ValueError("INPUT_INVALID")
                _manager_int(v)
            assert self.uid is not None and self.gid is not None and self.mode is not None
            _manager_int(self.uid, _MANAGER_ID_MAX)
            _manager_int(self.gid, _MANAGER_ID_MAX)
            _manager_int(self.mode, 0o7777)
        else:
            raise ValueError("INPUT_INVALID")
        if self.source_operation is not None and self.source_operation not in _MANAGER_OPERATIONS:
            raise ValueError("INPUT_INVALID")


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerProbeEvidenceV1:
    """仅含bounded输出身份和完整semantic承诺的审计行。"""

    operation: _process.ManagerProbeOperationV1
    executable: _process.OfficialLauncherProbeFileIdentityV1
    argv: tuple[str, ...]
    returncode: int
    stdout_bytes: int
    stdout_sha256: str
    stderr_bytes: int
    stderr_sha256: str
    semantic_sha256: str

    def __post_init__(self) -> None:
        """无参数；纯核验闭集/长度/hash；非法抛ValueError。"""
        if self.operation not in _MANAGER_OPERATIONS or not isinstance(
            self.executable, _process.OfficialLauncherProbeFileIdentityV1
        ):
            raise ValueError("INPUT_INVALID")
        if type(self.argv) is not tuple or not self.argv or any(type(v) is not str for v in self.argv):
            raise ValueError("INPUT_INVALID")
        if type(self.returncode) is not int:
            raise ValueError("INPUT_INVALID")
        _manager_int(self.stdout_bytes, _MANAGER_FILE_LIMIT)
        _manager_int(self.stderr_bytes, _MANAGER_FILE_LIMIT)
        for h in (self.stdout_sha256, self.stderr_sha256, self.semantic_sha256):
            _manager_hash(h)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherDefinitionCandidateV1:
    """待分类定义；NON_DAYU显式保留，不伪造WeChat identity。"""

    root_ordinal: int
    path: Path
    backend: ServiceBackend
    disposition: _ManagerDisposition
    file_identity: _process.OfficialLauncherProbeFileIdentityV1 | None
    label: str | None
    runtime_identity: WechatInstalledRuntimeIdentityV1 | None = field(repr=False)
    classification_basis: _ManagerBasis
    classification_evidence_sha256: str
    semantic_sha256: str

    def __post_init__(self) -> None:
        """无参数；核验classification成功/失败形态；非法抛ValueError。"""
        _manager_int(self.root_ordinal)
        _manager_path(self.path)
        _manager_backend(self.backend)
        if self.disposition not in (
            "VALID",
            "NON_DAYU",
            "MALFORMED",
            "UNREADABLE",
            "WRONG_KIND",
            "WRONG_OWNER",
            "UNSUPPORTED",
        ):
            raise ValueError("INPUT_INVALID")
        if self.classification_basis not in (
            "WECHAT_DIRECT",
            "OTHER_PYTHON_MODULE",
            "TRUSTED_NATIVE_DIRECT",
            "UNKNOWN",
        ):
            raise ValueError("INPUT_INVALID")
        if self.disposition in ("VALID", "NON_DAYU") and (self.file_identity is None or self.label is None):
            raise ValueError("INPUT_INVALID")
        if self.disposition == "VALID" and (
            self.runtime_identity is None or self.classification_basis != "WECHAT_DIRECT"
        ):
            raise ValueError("INPUT_INVALID")
        if self.disposition == "NON_DAYU" and (
            self.runtime_identity is not None
            or self.classification_basis not in ("OTHER_PYTHON_MODULE", "TRUSTED_NATIVE_DIRECT")
        ):
            raise ValueError("INPUT_INVALID")
        if self.file_identity is not None and (
            not isinstance(self.file_identity, _process.OfficialLauncherProbeFileIdentityV1)
            or self.file_identity.path != self.path
        ):
            raise ValueError("INPUT_INVALID")
        if self.runtime_identity is not None and not isinstance(
            self.runtime_identity, WechatInstalledRuntimeIdentityV1
        ):
            raise ValueError("INPUT_INVALID")
        if self.label is not None:
            pattern = r"[A-Za-z0-9_.:@-]+\.service" if self.backend == "systemd" else r"[A-Za-z0-9_.:-]+"
            if type(self.label) is not str or self.label.startswith("-") or re.fullmatch(pattern, self.label) is None:
                raise ValueError("INPUT_INVALID")
        for digest in (self.classification_evidence_sha256, self.semantic_sha256):
            _manager_hash(digest)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerUnitV1:
    """只含已验证WeChat单位，不把generic unit强塞入该状态机。"""

    backend: ServiceBackend
    name: str
    definition_path: Path | None
    load_state: _ManagerLoad
    active_state: _ManagerActive
    disabled: bool
    main_pid: int | None
    candidate_paths: tuple[Path, ...]
    semantic_sha256: str

    def __post_init__(self) -> None:
        """无参数；核验状态可达形态；非法抛ValueError。"""
        _manager_backend(self.backend)
        if self.load_state not in ("LOADED", "NOT_FOUND", "MASKED", "UNLOADED") or self.active_state not in (
            "RUNNING",
            "STOPPED",
        ):
            raise ValueError("INPUT_INVALID")
        if type(self.disabled) is not bool or type(self.name) is not str or not self.name:
            raise ValueError("INPUT_INVALID")
        if self.definition_path is not None:
            _manager_path(self.definition_path)
        if self.main_pid is not None:
            _manager_int(self.main_pid, _MANAGER_ID_MAX)
            if self.main_pid == 0:
                raise ValueError("INPUT_INVALID")
        if (self.active_state == "RUNNING") != (self.main_pid is not None):
            raise ValueError("INPUT_INVALID")
        if self.load_state != "LOADED" and self.active_state != "STOPPED":
            raise ValueError("INPUT_INVALID")
        if type(self.candidate_paths) is not tuple or len(set(self.candidate_paths)) != len(self.candidate_paths):
            raise ValueError("INPUT_INVALID")
        for p in self.candidate_paths:
            _manager_path(p)
        _manager_hash(self.semantic_sha256)


@dataclass(frozen=True, slots=True, kw_only=True)
class OfficialLauncherManagerObservationV1:
    """完整成功来源图；没有partial/complete bool。"""

    account: OfficialLauncherManagerAccountV1
    roots: tuple[OfficialLauncherManagerRootV1, ...]
    probes: tuple[OfficialLauncherManagerProbeEvidenceV1, ...]
    candidates: tuple[OfficialLauncherDefinitionCandidateV1, ...]
    units: tuple[OfficialLauncherManagerUnitV1, ...]
    generation_sha256: str

    def __post_init__(self) -> None:
        """无参数；纯核验ordered闭合集合；非法抛ValueError。"""
        if not isinstance(self.account, OfficialLauncherManagerAccountV1):
            raise ValueError("INPUT_INVALID")
        if any(type(v) is not tuple for v in (self.roots, self.probes, self.candidates, self.units)):
            raise ValueError("INPUT_INVALID")
        if (
            any(not isinstance(r, OfficialLauncherManagerRootV1) for r in self.roots)
            or any(not isinstance(p, OfficialLauncherManagerProbeEvidenceV1) for p in self.probes)
            or any(not isinstance(c, OfficialLauncherDefinitionCandidateV1) for c in self.candidates)
            or any(not isinstance(u, OfficialLauncherManagerUnitV1) for u in self.units)
        ):
            raise ValueError("INPUT_INVALID")
        if (
            len(self.roots) > _MANAGER_LIMIT
            or len(self.candidates) > _MANAGER_LIMIT
            or len(self.units) > _MANAGER_LIMIT
            or len(set(r.path for r in self.roots)) != len(self.roots)
        ):
            raise ValueError("INPUT_INVALID")
        if tuple(r.ordinal for r in self.roots) != tuple(range(len(self.roots))):
            raise ValueError("INPUT_INVALID")
        keys = [(c.root_ordinal, str(c.path).encode("utf-8")) for c in self.candidates]
        if keys != sorted(set(keys)):
            raise ValueError("INPUT_INVALID")
        for candidate in self.candidates:
            if (
                candidate.root_ordinal >= len(self.roots)
                or candidate.path.parent != self.roots[candidate.root_ordinal].path
                or candidate.backend != self.roots[candidate.root_ordinal].backend
            ):
                raise ValueError("INPUT_INVALID")
        unit_keys = [(u.backend, u.name.encode("utf-8")) for u in self.units]
        if unit_keys != sorted(set(unit_keys)):
            raise ValueError("INPUT_INVALID")
        _manager_hash(self.generation_sha256)


@dataclass(frozen=True, slots=True)
class _ManagerControl:
    """同代绝对预算，不拥有source或业务状态。"""

    context: OfficialLauncherManagerContextV1
    deadline: int
    cancellation: HostStoreQuiescenceCancellationV1

    def checkpoint(self) -> None:
        """无参数；取消/时钟/期限检查；失败抛固定观察错误。"""
        try:
            self.cancellation.raise_if_cancelled()
        except OfficialLauncherEvidenceError as exc:
            _manager_fail(
                "CANCELLED" if exc.code == OfficialLauncherEvidenceErrorCodeV1.CANCELLED else "CONTROL_FAILED"
            )
        except Exception:
            _manager_fail("CONTROL_FAILED")
        try:
            clock = self.context.monotonic_clock
            epoch = clock.monotonic_epoch_identity_sha256()
            _manager_hash(epoch)
            if epoch != self.context.expected_monotonic_epoch_identity_sha256:
                _manager_fail("CLOCK_EPOCH_DRIFT")
            now = clock.now_monotonic_ns()
            _manager_int(now)
        except OfficialLauncherManagerObservationErrorV1:
            raise
        except Exception:
            _manager_fail("CLOCK_INVALID")
        if now >= self.deadline:
            _manager_fail("DEADLINE_EXCEEDED")


def _m_record(**values: CanonicalValue) -> CanonicalRecord:
    """参数为typed字段；返回sorted record；坏AST抛ValueError。"""
    return CanonicalRecord(tuple(sorted(values.items())))


def _m_num(value: int | None) -> CanonicalValue:
    """参数为整数/null；返回AST；非法值由AST抛ValueError。"""
    return None if value is None else CanonicalInteger(str(value))


def _m_path_value(value: Path | None) -> CanonicalValue:
    """参数为路径/null；返回词法字串/null；无异常。"""
    return None if value is None else str(value)


def _m_hash(domain: str, body: CanonicalValue) -> str:
    """参数为固定域/AST；返回framed SHA；非法canonical数据抛ValueError。"""
    payload = encode_canonical_json(body, max_bytes=64 << 20)
    return hashlib.sha256(domain.encode("ascii") + b"\0" + struct.pack(">I", len(payload)) + payload).hexdigest()


def _m_words(words: tuple[str, ...]) -> str:
    """参数为原argv；返回UTF8 count/length framing摘要；坏词抛UnicodeError。"""
    digest = hashlib.sha256(struct.pack(">I", len(words)))
    for word in words:
        raw = word.encode("utf-8", errors="strict")
        digest.update(struct.pack(">I", len(raw)))
        digest.update(raw)
    return digest.hexdigest()


def _m_file(identity: _process.OfficialLauncherProbeFileIdentityV1 | None) -> CanonicalValue:
    """参数为文件身份/null；返回完整AST；无异常。"""
    if identity is None:
        return None
    return _m_record(
        path=str(identity.path),
        st_dev=_m_num(identity.st_dev),
        st_ino=_m_num(identity.st_ino),
        uid=_m_num(identity.uid),
        gid=_m_num(identity.gid),
        mode=_m_num(identity.mode),
        nlink=_m_num(identity.nlink),
        size=_m_num(identity.size),
        mtime_ns=_m_num(identity.mtime_ns),
        ctime_ns=_m_num(identity.ctime_ns),
        file_sha256=identity.file_sha256,
    )


def _m_runtime(identity: WechatInstalledRuntimeIdentityV1 | None) -> CanonicalValue:
    """参数为WeChat身份/null；返回排除raw自由文本的完整投影；坏UTF8抛错。"""
    if identity is None:
        return None
    return _m_record(
        python_executable=str(identity.python_executable),
        workspace_root=str(identity.workspace_root),
        config_root=_m_path_value(identity.config_root),
        instance_label=identity.instance_label,
        state_dir=str(identity.state_dir),
        program_arguments_sha256=_m_words(identity.program_arguments),
    )


def _m_candidate_body(row: OfficialLauncherDefinitionCandidateV1) -> CanonicalRecord:
    """参数为候选；返回完整非自引用AST；无异常。"""
    return _m_record(
        root_ordinal=_m_num(row.root_ordinal),
        path=str(row.path),
        backend=row.backend,
        disposition=row.disposition,
        file_identity=_m_file(row.file_identity),
        label=row.label,
        runtime_identity=_m_runtime(row.runtime_identity),
        classification_basis=row.classification_basis,
        classification_evidence_sha256=row.classification_evidence_sha256,
    )


def _m_root_body(row: OfficialLauncherManagerRootV1) -> CanonicalRecord:
    """参数为搜索根；返回完整AST；无异常。"""
    return _m_record(
        ordinal=_m_num(row.ordinal),
        backend=row.backend,
        path=str(row.path),
        disposition=row.disposition,
        st_dev=_m_num(row.st_dev),
        st_ino=_m_num(row.st_ino),
        uid=_m_num(row.uid),
        gid=_m_num(row.gid),
        mode=_m_num(row.mode),
        mtime_ns=_m_num(row.mtime_ns),
        ctime_ns=_m_num(row.ctime_ns),
        source_operation=row.source_operation,
    )


def _m_unit_body(row: OfficialLauncherManagerUnitV1) -> CanonicalRecord:
    """参数为单位；返回完整非自引用AST；无异常。"""
    return _m_record(
        backend=row.backend,
        name=row.name,
        definition_path=_m_path_value(row.definition_path),
        load_state=row.load_state,
        active_state=row.active_state,
        disabled=row.disabled,
        main_pid=_m_num(row.main_pid),
        candidate_paths=CanonicalArray(tuple(str(p) for p in row.candidate_paths)),
    )


def _m_unit_full(row: OfficialLauncherManagerUnitV1) -> CanonicalRecord:
    """参数为单位；返回含semantic hash的完整AST；无异常。"""
    return CanonicalRecord(tuple(sorted((*_m_unit_body(row).entries, ("semantic_sha256", row.semantic_sha256)))))


@dataclass(frozen=True, slots=True, kw_only=True)
class _ManagerExecutionEvidenceV1:
    """native decoder所得执行语义；不是caller断言。"""

    program: Path
    arguments: tuple[str, ...]
    working_directory: Path | None
    execution_form: Literal["DIRECT", "SHELL", "SCRIPT", "WRAPPER", "UNKNOWN"]
    expansion_status: Literal["RESOLVED", "UNRESOLVED"]


@dataclass(frozen=True, slots=True, kw_only=True)
class _ManagerDefinitionClassificationV1:
    """私有闭集分类及其来源承诺。"""

    verdict: Literal["WECHAT", "NON_DAYU", "UNKNOWN"]
    basis: _ManagerBasis
    evidence_sha256: str


def _m_execution_hash(execution: _ManagerExecutionEvidenceV1 | None) -> CanonicalValue:
    """参数为执行证据/null；返回framed SHA/null；坏UTF8抛错。"""
    if execution is None:
        return None
    return _m_hash(
        "DAYU_F0_CORE_MANAGER_EXECUTION_V1",
        _m_record(
            program=str(execution.program),
            working_directory=_m_path_value(execution.working_directory),
            arguments_sha256=_m_words(execution.arguments),
            execution_form=execution.execution_form,
            expansion_status=execution.expansion_status,
        ),
    )


def _classify_manager_definition_v1(
    *,
    backend: ServiceBackend,
    definition_execution: _ManagerExecutionEvidenceV1,
    manager_execution: _ManagerExecutionEvidenceV1 | None,
    file_identity: _process.OfficialLauncherProbeFileIdentityV1,
    label: str,
    executable_identity: _process.OfficialLauncherProbeFileIdentityV1 | None,
) -> _ManagerDefinitionClassificationV1:
    """参数为实际decoded执行/文件证据；返回闭集分类；不把P1失败当NON_DAYU。"""
    args = definition_execution.arguments
    verdict: Literal["WECHAT", "NON_DAYU", "UNKNOWN"] = "UNKNOWN"
    basis: _ManagerBasis = "UNKNOWN"
    index = 1
    if args[index : index + 2] == ("-I", "-B"):
        index += 2
    elif args[index : index + 1] in (("-I",), ("-B",)):
        index += 1
    module = args[index + 1] if args[index : index + 1] == ("-m",) and len(args) > index + 1 else None
    # 潜在WeChat先归入，再由P1发现坏option/label/base，绝不反向降级NON_DAYU。
    if module == "dayu.wechat":
        verdict, basis = "WECHAT", "WECHAT_DIRECT"
    elif (
        definition_execution.execution_form == "DIRECT"
        and definition_execution.expansion_status == "RESOLVED"
        and (manager_execution is None or manager_execution == definition_execution)
        and executable_identity is not None
        and executable_identity.path == definition_execution.program
        and executable_identity.uid == 0
        and executable_identity.nlink == 1
        and not executable_identity.mode & 0o022
    ):
        trusted = str(executable_identity.path)
        if (
            trusted == "/usr/bin/python3"
            and module is not None
            and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", module, re.ASCII)
            and module != "dayu"
            and not module.startswith("dayu.")
            and not any("dayu" in word.lower() for word in args[index + 2 :])
        ):
            verdict, basis = "NON_DAYU", "OTHER_PYTHON_MODULE"
        elif trusted in ("/usr/bin/true", "/usr/bin/false", "/bin/sleep") and module is None:
            verdict, basis = "NON_DAYU", "TRUSTED_NATIVE_DIRECT"
    digest = _m_hash(
        "DAYU_F0_CORE_MANAGER_CLASSIFICATION_V1",
        _m_record(
            verdict=verdict,
            basis=basis,
            backend=backend,
            label=label,
            definition_file_sha256=file_identity.file_sha256,
            definition_execution_sha256=_m_execution_hash(definition_execution),
            manager_execution_sha256=_m_execution_hash(manager_execution),
            executable_identity=_m_file(executable_identity),
        ),
    )
    return _ManagerDefinitionClassificationV1(verdict=verdict, basis=basis, evidence_sha256=digest)


def _m_text(raw: bytes) -> str:
    """参数为bounded原字节；返回严格UTF8文本；坏编码/control抛固定错误。"""
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    if any(ord(c) < 32 and c not in "\n\t" for c in text) or "\x7f" in text:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    return text


def _m_name(name: str, backend: ServiceBackend) -> None:
    """参数为native name/backend；无返回；坏token抛固定错误。"""
    pattern = r"[A-Za-z0-9_.:@-]+\.service" if backend == "systemd" else r"[A-Za-z0-9_.:-]+"
    if (
        name in (".", "..")
        or name.startswith("-")
        or re.fullmatch(pattern, name) is None
        or (backend == "systemd" and name.count(".service") != 1)
    ):
        _manager_fail("PROBE_FORMAT_UNKNOWN")


def _m_decimal(value: str, maximum: int = _MANAGER_ID_MAX) -> int:
    """参数为原decimal及上界；返回整数；坏表示抛固定错误。"""
    if re.fullmatch(r"0|[1-9][0-9]*", value) is None or len(value) > 19:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    result = int(value)
    if result > maximum:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    return result


def _m_lex_words(text: str) -> tuple[str, ...]:
    """独立systemd whole-word词法器；参数为原值，返回原词；歧义/坏escape抛错误。"""
    words: list[str] = []
    i = 0
    escapes = {"\\": "\\", '"': '"', "'": "'", "s": " ", "t": "\t", "n": "\n", "r": "\r"}
    while i < len(text):
        while i < len(text) and text[i] in " \t":
            i += 1
        if i == len(text):
            break
        quote = text[i] if text[i] in "\"'" else ""
        if quote:
            i += 1
        value: list[str] = []
        closed = not quote
        while i < len(text):
            char = text[i]
            if quote and char == quote:
                i += 1
                if i < len(text) and text[i] not in " \t":
                    _manager_fail("DEFINITION_UNKNOWN")
                closed = True
                break
            if not quote and char in " \t":
                break
            if not quote and char in "\"'":
                _manager_fail("DEFINITION_UNKNOWN")
            if char == "\\":
                i += 1
                if i >= len(text):
                    _manager_fail("DEFINITION_UNKNOWN")
                code = text[i]
                if code in escapes:
                    value.append(escapes[code])
                elif code in ("x", "u", "U"):
                    count = {"x": 2, "u": 4, "U": 8}[code]
                    token = text[i + 1 : i + 1 + count]
                    if len(token) != count or re.fullmatch("[0-9a-fA-F]+", token) is None:
                        _manager_fail("DEFINITION_UNKNOWN")
                    number = int(token, 16)
                    if number > 0x10FFFF or 0xD800 <= number <= 0xDFFF or number == 0:
                        _manager_fail("DEFINITION_UNKNOWN")
                    value.append(chr(number))
                    i += count
                else:
                    _manager_fail("DEFINITION_UNKNOWN")
            else:
                if ord(char) < 32 or char == "\x7f":
                    _manager_fail("DEFINITION_UNKNOWN")
                value.append(char)
            i += 1
        if not closed:
            _manager_fail("DEFINITION_UNKNOWN")
        word = "".join(value)
        if "\0" in word:
            _manager_fail("DEFINITION_UNKNOWN")
        word.encode("utf-8", errors="strict")
        words.append(word)
        if len(words) > 256:
            _manager_fail("DEFINITION_UNKNOWN")
    return tuple(words)


def _m_execution(
    args: tuple[str, ...], directory: Path | None, *, literal_words: bool = False
) -> _ManagerExecutionEvidenceV1:
    """参数为decoded argv/cwd；返回执行层证据；缺/坏绝对路径抛错误。"""
    if not args:
        _manager_fail("DEFINITION_UNKNOWN")
    program = _manager_path_text(args[0])
    _manager_path(program)
    if directory is not None:
        _manager_path(directory)
    form: Literal["DIRECT", "SHELL", "SCRIPT", "WRAPPER", "UNKNOWN"] = "DIRECT"
    if program.name in ("sh", "bash", "zsh", "fish", "dash", "csh"):
        form = "SHELL"
    elif program.name in ("env", "nice", "nohup", "xargs", "sudo", "open", "osascript"):
        form = "WRAPPER"
    elif program.suffix in (".py", ".sh", ".command") or "-c" in args[1:]:
        form = "SCRIPT"
    expansion: Literal["RESOLVED", "UNRESOLVED"] = (
        "UNRESOLVED" if not literal_words and any("$" in s or "%" in s for s in args) else "RESOLVED"
    )
    return _ManagerExecutionEvidenceV1(
        program=program, arguments=args, working_directory=directory, execution_form=form, expansion_status=expansion
    )


@dataclass(frozen=True, slots=True)
class _ManagerDefinition:
    """generic container输出，随后才应用WeChat identity。"""

    label: str
    execution: _ManagerExecutionEvidenceV1


def _m_xml_value(element: ET.Element, depth: int, budget: list[int]) -> CanonicalValue:
    """参数为XML节点/深度/剩余节点预算；返回typed AST；不支持结构抛错误。"""
    budget[0] -= 1
    if depth > _MANAGER_XML_DEPTH or budget[0] < 0 or element.attrib or (element.tail and element.tail.strip()):
        _manager_fail("DEFINITION_UNKNOWN")
    tag = element.tag
    children = list(element)
    text = element.text or ""
    if tag == "string" and not children:
        return text
    if tag in ("true", "false") and not children and not text.strip():
        return tag == "true"
    if tag == "integer" and not children and re.fullmatch(r"0|-?[1-9][0-9]*", text):
        return CanonicalInteger(text)
    if tag == "array" and not text.strip():
        return CanonicalArray(tuple(_m_xml_value(c, depth + 1, budget) for c in children))
    if tag == "dict" and not text.strip() and len(children) % 2 == 0:
        entries: list[tuple[str, CanonicalValue]] = []
        seen: set[str] = set()
        for i in range(0, len(children), 2):
            key = children[i]
            name = key.text or ""
            if key.tag != "key" or key.attrib or len(key) or name in seen or (key.tail and key.tail.strip()):
                _manager_fail("DEFINITION_UNKNOWN")
            budget[0] -= 1
            seen.add(name)
            entries.append((name, _m_xml_value(children[i + 1], depth + 1, budget)))
        return CanonicalRecord(tuple(sorted(entries)))
    _manager_fail("DEFINITION_UNKNOWN")
    raise AssertionError("unreachable")


def _m_plist(raw: bytes) -> _ManagerDefinition:
    """参数为完整XML plist；返回generic执行定义；重复/未知/坏结构抛错误。"""
    text = _m_text(raw)
    if text.count(_MANAGER_APPLE_DOCTYPE) > 1:
        _manager_fail("DEFINITION_UNKNOWN")
    text = text.replace(_MANAGER_APPLE_DOCTYPE, "")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        _manager_fail("DEFINITION_UNKNOWN")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        _manager_fail("DEFINITION_UNKNOWN")
    if root.tag != "plist" or root.attrib != {"version": "1.0"} or len(root) != 1:
        _manager_fail("DEFINITION_UNKNOWN")
    value = _m_xml_value(root[0], 0, [_MANAGER_XML_NODES])
    if not isinstance(value, CanonicalRecord):
        _manager_fail("DEFINITION_UNKNOWN")
    assert isinstance(value, CanonicalRecord)
    fields = dict(value.entries)
    allowed = {
        "Label",
        "ProgramArguments",
        "WorkingDirectory",
        "RunAtLoad",
        "StandardOutPath",
        "StandardErrorPath",
        "ProcessType",
        "EnvironmentVariables",
    }
    if not fields.keys() <= allowed or not {"Label", "ProgramArguments"} <= fields.keys():
        _manager_fail("DEFINITION_UNKNOWN")
    label, args = fields["Label"], fields["ProgramArguments"]
    if (
        not isinstance(label, str)
        or not isinstance(args, CanonicalArray)
        or any(type(a) is not str for a in args.items)
    ):
        _manager_fail("DEFINITION_UNKNOWN")
    assert isinstance(label, str) and isinstance(args, CanonicalArray)
    _m_name(label, "launchd")
    wd = fields.get("WorkingDirectory")
    if wd is not None and not isinstance(wd, str):
        _manager_fail("DEFINITION_UNKNOWN")
    for key in ("StandardOutPath", "StandardErrorPath", "ProcessType"):
        if key in fields and not isinstance(fields[key], str):
            _manager_fail("DEFINITION_UNKNOWN")
    if "RunAtLoad" in fields and type(fields["RunAtLoad"]) is not bool:
        _manager_fail("DEFINITION_UNKNOWN")
    environment = fields.get("EnvironmentVariables")
    if environment is not None and (
        not isinstance(environment, CanonicalRecord) or any(type(v) is not str for _, v in environment.entries)
    ):
        _manager_fail("DEFINITION_UNKNOWN")
    return _ManagerDefinition(
        label,
        _m_execution(
            cast(tuple[str, ...], args.items),
            _manager_path_text(wd) if isinstance(wd, str) else None,
            literal_words=True,
        ),
    )


def _m_systemd_definition(raw: bytes, name: str) -> _ManagerDefinition:
    """参数为完整unit bytes/name；返回generic执行定义；不支持语法抛错误。"""
    fields: dict[str, str] = {}
    sections: set[str] = set()
    environment: set[str] = set()
    current = ""
    allowed = {
        "Unit": {"Description", "After"},
        "Service": {
            "Type",
            "WorkingDirectory",
            "ExecStart",
            "Environment",
            "KillSignal",
            "TimeoutStopSec",
            "Restart",
            "StandardOutput",
            "StandardError",
        },
        "Install": {"WantedBy"},
    }
    for line in _m_text(raw).splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            if current not in allowed or current in sections:
                _manager_fail("DEFINITION_UNKNOWN")
            sections.add(current)
            continue
        key, equal, value = line.partition("=")
        if not equal or current not in allowed or key not in allowed[current] or line.endswith("\\"):
            _manager_fail("DEFINITION_UNKNOWN")
        if key == "Environment":
            for word in _m_lex_words(value):
                envkey, sep, _ = word.partition("=")
                if not sep or re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", envkey) is None or envkey in environment:
                    _manager_fail("DEFINITION_UNKNOWN")
                environment.add(envkey)
        else:
            if key in fields:
                _manager_fail("DEFINITION_UNKNOWN")
            fields[key] = value
    if not fields.get("ExecStart"):
        _manager_fail("DEFINITION_UNKNOWN")
    wd = _manager_path_text(fields["WorkingDirectory"]) if "WorkingDirectory" in fields else None
    return _ManagerDefinition(name, _m_execution(_m_lex_words(fields["ExecStart"]), wd))


def _m_mac_lines(text: str) -> list[str]:
    """仅以实际LF划分native结构行；其它Unicode码点保留为原词数据。"""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _m_mac_document(text: str, heading: str) -> dict[str, tuple[str, ...]]:
    """参数为完整print文本/绑定heading；返回唯一top层字段；坏braces/extra抛错误。"""
    lines = _m_mac_lines(text)
    if len(lines) < 2 or lines[0].strip(" \t") != heading + " = {" or lines[-1].strip(" \t") != "}":
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    result: dict[str, tuple[str, ...]] = {}
    i = 1
    while i < len(lines) - 1:
        line = lines[i].strip(" \t")
        if not line:
            i += 1
            continue
        key, sep, value = line.partition(" = ")
        if not sep or not key or key in result:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        if key == "arguments" and value != "{":
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        if value == "{" and key == "arguments":
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip("\t"))]
            # LOCAL_SYNTHETIC_PROFILE supports unindented words or one nested tab level.
            # Space-indented headers are ambiguous with literal argument whitespace.
            if lines[i] != indent + "arguments = {":
                _manager_fail("PROBE_FORMAT_UNKNOWN")
            prefix = indent + "\t" if indent else ""
            block = []
            i += 1
            while i < len(lines) - 1 and lines[i] != indent + "}":
                if not lines[i].startswith(prefix):
                    _manager_fail("PROBE_FORMAT_UNKNOWN")
                word = lines[i][len(prefix) :]
                if not word or any(c in word for c in "{}\t"):
                    _manager_fail("PROBE_FORMAT_UNKNOWN")
                block.append(word)
                i += 1
            if i >= len(lines) - 1:
                _manager_fail("PROBE_FORMAT_UNKNOWN")
            result[key] = tuple(block)
            i += 1
        elif value == "{":
            depth = 1
            block: list[str] = []
            i += 1
            while i < len(lines) - 1 and depth:
                item = lines[i].strip(" \t")
                if item.endswith(" = {"):
                    depth += 1
                elif item == "}":
                    depth -= 1
                elif "{" in item or "}" in item:
                    _manager_fail("PROBE_FORMAT_UNKNOWN")
                if depth:
                    block.append(item)
                i += 1
            if depth:
                _manager_fail("PROBE_FORMAT_UNKNOWN")
            result[key] = tuple(block)
        else:
            if "{" in value or "}" in value:
                _manager_fail("PROBE_FORMAT_UNKNOWN")
            result[key] = (value,)
            i += 1
    return result


def _m_mac_catalog(text: str, uid: int) -> tuple[tuple[str, int | None, int | None], ...]:
    """参数为GUI print及uid；返回完整有序catalog；未知字段/重复/截断抛错误。"""
    fields = _m_mac_document(text, f"gui/{uid}")
    if "services" not in fields or not fields.keys() <= _MANAGER_MAC_DIAGNOSTIC | {"services"}:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    rows: list[tuple[str, int | None, int | None]] = []
    for line in fields["services"]:
        tokens = line.split()
        if len(tokens) != 3:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        pid, status, label = tokens
        _m_name(label, "launchd")
        number = _m_decimal(pid)
        if status != "-" and re.fullmatch(r"-?(?:0|[1-9][0-9]*)", status) is None:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        status_number = None if status == "-" else int(status)
        if status_number is not None and not -_MANAGER_ID_MAX <= status_number <= _MANAGER_ID_MAX:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        rows.append((label, number or None, status_number))
    if len(rows) > _MANAGER_LIMIT or len({r[0] for r in rows}) != len(rows):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    if "service count" in fields and (
        len(fields["service count"]) != 1 or _m_decimal(fields["service count"][0]) != len(rows)
    ):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    return tuple(sorted(rows))


def _m_mac_disabled(text: str, uid: int) -> tuple[tuple[str, bool], ...]:
    """参数为绑定GUI的disabled输出/uid；返回完整表；未知/重复抛错误。"""
    # native print-disabled本身使用disabled services heading；domain由固定argv绑定。
    lines = _m_mac_lines(text)
    if (
        len(lines) < 2
        or lines[0].strip(" \t") not in ("disabled services = {", f"gui/{uid} = {{")
        or lines[-1].strip(" \t") != "}"
    ):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    rows: list[tuple[str, bool]] = []
    for line in lines[1:-1]:
        if not line.strip(" \t"):
            continue
        label, sep, state = line.strip(" \t").partition(" => ")
        if label.startswith('"') and label.endswith('"'):
            label = label[1:-1]
        _m_name(label, "launchd")
        if not sep or state not in ("true", "false"):
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        rows.append((label, state == "true"))
    if len(rows) > _MANAGER_LIMIT or len({r[0] for r in rows}) != len(rows):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    return tuple(sorted(rows))


@dataclass(frozen=True, slots=True)
class _ManagerNativeUnit:
    """完整generic unit语义；diagnostic已单独raw承诺。"""

    name: str
    path: Path | None
    execution: _ManagerExecutionEvidenceV1 | None
    load: str
    active: str
    sub: str
    pid: int | None
    names: tuple[str, ...]
    drop_ins: tuple[str, ...]
    file_state: str
    ignore_errors: bool | None


def _m_mac_unit(text: str, uid: int, name: str) -> _ManagerNativeUnit:
    """参数为精确target输出；返回generic unit；坏origin/执行字段抛错误。"""
    fields = _m_mac_document(text, f"gui/{uid}/{name}")
    allowed = _MANAGER_MAC_DIAGNOSTIC | {"path", "state", "program", "arguments", "working directory", "pid"}
    if not fields.keys() <= allowed or not {"path", "state", "program", "arguments"} <= fields.keys():
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    for key in ("path", "state", "program", "working directory", "pid"):
        if key in fields and len(fields[key]) != 1:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
    path = _manager_path_text(fields["path"][0])
    _manager_path(path)
    args = fields["arguments"]
    if not args or fields["program"][0] != args[0] or any(not a or any(ord(c) < 32 for c in a) for a in args):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    wd = _manager_path_text(fields["working directory"][0]) if "working directory" in fields else None
    pid = _m_decimal(fields["pid"][0]) if "pid" in fields else 0
    return _ManagerNativeUnit(
        name,
        path,
        _m_execution(args, wd, literal_words=True),
        "loaded",
        fields["state"][0],
        "",
        pid or None,
        (name,),
        (),
        "",
        None,
    )


def _m_systemd_show(text: str, name: str) -> _ManagerNativeUnit:
    """参数为全部show properties及name；返回generic unit；缺失/重复/歧义抛错误。"""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key not in _MANAGER_SHOW_KEYS or key in fields:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        fields[key] = value
    if fields.keys() != _MANAGER_SHOW_KEYS or fields["Id"] != name:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    names = tuple(fields["Names"].split())
    if name not in names or len(set(names)) != len(names):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    for n in names:
        _m_name(n, "systemd")
    pid = _m_decimal(fields["MainPID"])
    path = _manager_path_text(fields["FragmentPath"]) if fields["FragmentPath"] else None
    if path is not None:
        _manager_path(path)
    execution: _ManagerExecutionEvidenceV1 | None = None
    ignore: bool | None = None
    if fields["ExecStart"]:
        raw = fields["ExecStart"]
        if not raw.startswith("{ ") or not raw.endswith(" }"):
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        values: dict[str, str] = {}
        for item in raw[2:-2].split(" ; "):
            key, sep, value = item.partition("=")
            if not sep or key in values or any(c in value for c in "{};"):
                _manager_fail("PROBE_FORMAT_UNKNOWN")
            values[key] = value
        expected = {"path", "argv[]", "ignore_errors", "start_time", "stop_time", "pid", "code", "status"}
        if values.keys() != expected or values["ignore_errors"] != "no":
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        _m_decimal(values["pid"])
        args = _m_lex_words(values["argv[]"])
        if not args or args[0] != values["path"]:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        execution = _m_execution(args, None)
        ignore = False
    elif fields["LoadState"] not in ("not-found", "masked"):
        _manager_fail("DEFINITION_UNKNOWN")
    return _ManagerNativeUnit(
        name,
        path,
        execution,
        fields["LoadState"],
        fields["ActiveState"],
        fields["SubState"],
        pid or None,
        tuple(sorted(names)),
        tuple(fields["DropInPaths"].split()),
        fields["UnitFileState"],
        ignore,
    )


def _m_native_rows(unit: _ManagerNativeUnit, backend: ServiceBackend) -> CanonicalArray:
    """参数为generic unit；返回完整semantic rows；无异常。"""
    exe = unit.execution
    if backend == "launchd":
        row = _m_record(
            label=unit.name,
            path=_m_path_value(unit.path),
            state=unit.active,
            program=_m_path_value(exe.program if exe else None),
            program_arguments_sha256=_m_words(exe.arguments) if exe else None,
            working_directory=_m_path_value(exe.working_directory if exe else None),
            pid=_m_num(unit.pid),
        )
    else:
        row = _m_record(
            id=unit.name,
            names=CanonicalArray(tuple(unit.names)),
            load=unit.load,
            active=unit.active,
            sub=unit.sub,
            main_pid=_m_num(unit.pid),
            fragment_path=_m_path_value(unit.path),
            drop_in_paths=CanonicalArray(tuple(unit.drop_ins)),
            unit_file_state=unit.file_state,
            exec_start_path=_m_path_value(exe.program if exe else None),
            exec_start_argv_sha256=_m_words(exe.arguments) if exe else None,
            exec_start_ignore_errors=unit.ignore_errors,
        )
    return CanonicalArray((row,))


def _m_probe(
    operation: _process.ManagerProbeOperationV1,
    name: str | None,
    environment: tuple[tuple[str, str], ...],
    account: OfficialLauncherManagerAccountV1,
    controls: _ManagerControl,
) -> tuple[str, _process.OfficialLauncherManagerProbeOutputV1]:
    """参数为固定operation/账户预算；返回UTF8输出及身份；工具失败抛观察错误。"""
    controls.checkpoint()
    request = _process.OfficialLauncherManagerProbeRequestV1(
        operation=operation,
        expected_uid=account.uid,
        expected_gid=account.gid,
        account_home=account.home,
        unit_name=name,
        root_environment=environment,
        expected_monotonic_epoch_identity_sha256=controls.context.expected_monotonic_epoch_identity_sha256,
    )
    try:
        output = _process.run_official_launcher_manager_probe_v1(
            request=request,
            deadline_monotonic_ns=controls.deadline,
            monotonic_clock=controls.context.monotonic_clock,
            cancellation=controls.cancellation,
        )
    except _process.OfficialLauncherManagerProbeErrorV1 as exc:
        detail = exc.detail_code
        if detail in (
            "CANCELLED",
            "CONTROL_FAILED",
            "CLOCK_INVALID",
            "CLOCK_EPOCH_DRIFT",
            "DEADLINE_EXCEEDED",
            "FD_CLOSE_FAILED",
        ):
            _manager_fail(cast(_ManagerDetailV1, detail))
        _manager_fail("PROBE_FAILED")
    controls.checkpoint()
    if output.operation != operation or output.returncode != 0:
        _manager_fail("PROBE_FAILED")
    if output.stderr:
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    return _m_text(output.stdout), output


def _m_record_probe(
    output: _process.OfficialLauncherManagerProbeOutputV1,
    rows: CanonicalArray,
    probes: list[OfficialLauncherManagerProbeEvidenceV1],
) -> None:
    """参数为已完整解析输出/rows；追加有序证据无返回；坏AST抛错。"""
    semantic = _m_hash(
        "DAYU_F0_CORE_MANAGER_PROBE_V1",
        _m_record(operation=output.operation, executable=_m_file(output.executable), parsed_rows=rows),
    )
    probes.append(
        OfficialLauncherManagerProbeEvidenceV1(
            operation=output.operation,
            executable=output.executable,
            argv=output.argv,
            returncode=output.returncode,
            stdout_bytes=len(output.stdout),
            stdout_sha256=output.stdout_sha256,
            stderr_bytes=len(output.stderr),
            stderr_sha256=output.stderr_sha256,
            semantic_sha256=semantic,
        )
    )


@dataclass(frozen=True, slots=True)
class _ManagerCatalog:
    """一次完整manager目录，保留全部generic来源。"""

    names: tuple[str, ...]
    paths: tuple[Path, ...]
    environment: tuple[tuple[str, str], ...]
    disabled: tuple[tuple[str, bool], ...]
    mac_rows: tuple[tuple[str, int | None, int | None], ...]
    file_rows: tuple[tuple[str, str, str | None], ...]
    loaded_rows: tuple[tuple[str, str, str, str], ...]


def _m_catalog(
    account: OfficialLauncherManagerAccountV1,
    controls: _ManagerControl,
    probes: list[OfficialLauncherManagerProbeEvidenceV1],
) -> _ManagerCatalog:
    """参数为账户/预算；完整query解析catalog并承诺；失败抛固定错误。"""
    if controls.context.os_family == "MACOS":
        text, output = _m_probe("MAC_GUI_PRINT", None, (), account, controls)
        rows = _m_mac_catalog(text, account.uid)
        _m_record_probe(
            output,
            CanonicalArray(tuple(_m_record(label=n, pid=_m_num(p), status=_m_num(s)) for n, p, s in rows)),
            probes,
        )
        text, output = _m_probe("MAC_GUI_DISABLED", None, (), account, controls)
        disabled = _m_mac_disabled(text, account.uid)
        _m_record_probe(output, CanonicalArray(tuple(_m_record(label=n, disabled=d) for n, d in disabled)), probes)
        return _ManagerCatalog(tuple(r[0] for r in rows), (), (), disabled, rows, (), ())
    text, output = _m_probe("LINUX_MANAGER_ENV", None, (), account, controls)
    environment: dict[str, str] = {}
    seen: set[str] = set()
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key) is None or key in seen:
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        seen.add(key)
        if key in _MANAGER_ROOT_ENV:
            environment[key] = value
        elif key == "XDG_RUNTIME_DIR" and value != f"/run/user/{account.uid}":
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        elif key == "DBUS_SESSION_BUS_ADDRESS" and value != f"unix:path=/run/user/{account.uid}/bus":
            _manager_fail("PROBE_FORMAT_UNKNOWN")
    env = tuple(sorted(environment.items()))
    _m_record_probe(output, CanonicalArray(tuple(_m_record(name=k, value=v) for k, v in env)), probes)
    text, output = _m_probe("LINUX_UNIT_PATHS", None, env, account, controls)
    paths = tuple(_manager_path_text(line) for line in text.splitlines())
    if not paths or len(paths) > _MANAGER_LIMIT or len(set(paths)) != len(paths):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    for path in paths:
        _manager_path(path)
    _m_record_probe(
        output, CanonicalArray(tuple(_m_record(ordinal=_m_num(i), path=str(p)) for i, p in enumerate(paths))), probes
    )
    text, output = _m_probe("LINUX_UNIT_FILES", None, (), account, controls)
    file_rows: list[tuple[str, str, str | None]] = []
    for line in text.splitlines():
        words = line.split()
        if len(words) not in (2, 3):
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        _m_name(words[0], "systemd")
        if words[1] not in _MANAGER_FILE_STATES or (len(words) == 3 and words[2] not in ("enabled", "disabled", "-")):
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        file_rows.append((words[0], words[1], words[2] if len(words) == 3 else None))
    if len(file_rows) > _MANAGER_LIMIT or len({r[0] for r in file_rows}) != len(file_rows):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    file_rows.sort()
    _m_record_probe(
        output, CanonicalArray(tuple(_m_record(name=n, state=s, preset=p) for n, s, p in file_rows)), probes
    )
    text, output = _m_probe("LINUX_LOADED_UNITS", None, (), account, controls)
    loaded: list[tuple[str, str, str, str]] = []
    for line in text.splitlines():
        words = line.split(maxsplit=4)
        if len(words) != 5 or not words[4] or words[1] not in ("loaded", "not-found", "masked"):
            _manager_fail("PROBE_FORMAT_UNKNOWN")
        _m_name(words[0], "systemd")
        loaded.append((words[0], words[1], words[2], words[3]))
    if len(loaded) > _MANAGER_LIMIT or len({r[0] for r in loaded}) != len(loaded):
        _manager_fail("PROBE_FORMAT_UNKNOWN")
    loaded.sort()
    _m_record_probe(
        output, CanonicalArray(tuple(_m_record(name=n, load=load, active=a, sub=s) for n, load, a, s in loaded)), probes
    )
    names = tuple(sorted({r[0] for r in file_rows} | {r[0] for r in loaded}))
    if len(names) > _MANAGER_LIMIT:
        _manager_fail("CANDIDATE_LIMIT")
    return _ManagerCatalog(names, paths, env, (), (), tuple(file_rows), tuple(loaded))


def _m_query_unit(
    name: str,
    account: OfficialLauncherManagerAccountV1,
    controls: _ManagerControl,
    probes: list[OfficialLauncherManagerProbeEvidenceV1],
) -> _ManagerNativeUnit:
    """参数为catalog来源name/预算；返回完整generic单位；失败抛固定错误。"""
    mac = controls.context.os_family == "MACOS"
    operation: _process.ManagerProbeOperationV1 = "MAC_SERVICE_PRINT" if mac else "LINUX_SERVICE_SHOW"
    text, output = _m_probe(operation, name, (), account, controls)
    unit = _m_mac_unit(text, account.uid, name) if mac else _m_systemd_show(text, name)
    _m_record_probe(output, _m_native_rows(unit, "launchd" if mac else "systemd"), probes)
    return unit


def _m_close(fd: int) -> None:
    """参数为owned FD；关闭无返回；失败抛FD_CLOSE_FAILED。"""
    try:
        os.close(fd)
    except OSError:
        _manager_fail("FD_CLOSE_FAILED")


def _m_stat_key(info: os.stat_result) -> tuple[int, ...]:
    """参数为stat；返回不含atime的完整身份；无异常。"""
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


@dataclass(frozen=True, slots=True)
class _ManagerHeldSlot:
    """锚定目录链slot或双ENOENT；根关闭由ExitStack独占。"""

    fd: int | None
    parent: int | None
    name: str
    before: os.stat_result | None


def _m_open_directory(
    path: Path, controls: _ManagerControl, stack: ExitStack, slots: list[_ManagerHeldSlot]
) -> int | None:
    """参数为绝对目录/资源owner；逐组件nofollow打开；返回FD/证实absence，未知抛错。"""
    _manager_path(path)
    controls.checkpoint()
    current = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    stack.callback(_m_close, current)
    slots.append(_ManagerHeldSlot(current, None, "/", os.fstat(current)))
    for name in path.parts[1:]:
        controls.checkpoint()
        try:
            before = os.stat(name, dir_fd=current, follow_symlinks=False)
        except FileNotFoundError:
            try:
                os.stat(name, dir_fd=current, follow_symlinks=False)
            except FileNotFoundError:
                slots.append(_ManagerHeldSlot(None, current, name, None))
                controls.checkpoint()
                return None
            _manager_fail("ROOT_DRIFT")
        if not stat.S_ISDIR(before.st_mode):
            _manager_fail("ROOT_INVALID")
        # sticky、root-owned临时祖先可承载test-owned私有树；所有slot被FD锚定。
        if before.st_uid not in (0, controls.context.expected_uid) or (
            before.st_mode & 0o022 and not (before.st_uid == 0 and before.st_mode & stat.S_ISVTX)
        ):
            _manager_fail("ROOT_INVALID")
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=current)
        stack.callback(_m_close, child)
        if _m_stat_key(before) != _m_stat_key(os.fstat(child)):
            _manager_fail("ROOT_DRIFT")
        slots.append(_ManagerHeldSlot(child, current, name, before))
        current = child
        controls.checkpoint()
    return current


def _m_recheck_slots(slots: list[_ManagerHeldSlot], controls: _ManagerControl) -> None:
    """参数为held链及预算；复核目录slot/absence；变化抛固定错误。"""
    for slot in slots:
        controls.checkpoint()
        if slot.fd is None:
            try:
                os.stat(slot.name, dir_fd=slot.parent, follow_symlinks=False)
            except FileNotFoundError:
                continue
            _manager_fail("ROOT_DRIFT")
        assert slot.fd is not None and slot.before is not None
        after = os.fstat(slot.fd)
        path_after = (
            os.stat(slot.name, dir_fd=slot.parent, follow_symlinks=False) if slot.parent is not None else os.stat("/")
        )
        # 祖先的无关子项变化不污染观察，但slot身份/owner/mode必须相同。
        if (
            _m_stat_key(after)[:5] != _m_stat_key(slot.before)[:5]
            or _m_stat_key(path_after)[:5] != _m_stat_key(slot.before)[:5]
        ):
            _manager_fail("ROOT_DRIFT")
        controls.checkpoint()


@dataclass(frozen=True, slots=True)
class _ManagerHeldRoot:
    """已held根及完整名字/metadata承诺。"""

    row: OfficialLauncherManagerRootV1
    fd: int | None
    names: tuple[str, ...]


def _m_names(fd: int, controls: _ManagerControl) -> tuple[str, ...]:
    """参数为held目录/预算；返回完整名字；坏编码/上限/alias抛错误。"""
    controls.checkpoint()
    names = os.listdir(fd)
    controls.checkpoint()
    if len(names) > _MANAGER_LIMIT:
        _manager_fail("CANDIDATE_LIMIT")
    for name in names:
        if not name or name in (".", "..") or name != unicodedata.normalize("NFC", name):
            _manager_fail("ROOT_INVALID")
        name.encode("utf-8", errors="strict")
    if len(set(names)) != len(names):
        _manager_fail("ROOT_DRIFT")
    return tuple(sorted(names, key=lambda n: n.encode("utf-8")))


def _discover_official_launcher_manager_roots_v1(
    account: OfficialLauncherManagerAccountV1,
    catalog: _ManagerCatalog,
    early: tuple[_ManagerNativeUnit, ...],
    controls: _ManagerControl,
    stack: ExitStack,
    slots: list[_ManagerHeldSlot],
) -> tuple[_ManagerHeldRoot, ...]:
    """参数为前置可信目录/units；返回全部held根；未知/不可读抛错误。"""
    mac = controls.context.os_family == "MACOS"
    backend: ServiceBackend = "launchd" if mac else "systemd"
    paths = (
        [account.home / "Library/LaunchAgents", Path("/Library/LaunchAgents"), Path("/System/Library/LaunchAgents")]
        if mac
        else list(catalog.paths)
    )
    sources: list[_process.ManagerProbeOperationV1 | None] = [None if mac else "LINUX_UNIT_PATHS"] * len(paths)
    for unit in early:
        if unit.path is None:
            if mac or unit.load not in ("not-found", "masked"):
                _manager_fail("UNIT_NOT_FOUND_UNPROVEN")
            continue
        if unit.path.parent not in paths:
            paths.append(unit.path.parent)
            sources.append("MAC_SERVICE_PRINT" if mac else "LINUX_SERVICE_SHOW")
    if len(paths) > _MANAGER_LIMIT or len(set(paths)) != len(paths):
        _manager_fail("ROOT_LIMIT")
    roots: list[_ManagerHeldRoot] = []
    for ordinal, (path, source) in enumerate(zip(paths, sources, strict=True)):
        fd = _m_open_directory(path, controls, stack, slots)
        info = os.fstat(fd) if fd is not None else None
        if info is not None:
            user = path == account.home or account.home in path.parents
            system = path in (Path("/Library/LaunchAgents"), Path("/System/Library/LaunchAgents"))
            expected_owner = (0, 0) if system or (not user and info.st_uid == 0) else (account.uid, account.gid)
            if (info.st_uid, info.st_gid) != expected_owner or info.st_mode & 0o022:
                _manager_fail("ROOT_INVALID")
        row = OfficialLauncherManagerRootV1(
            ordinal=ordinal,
            backend=backend,
            path=path,
            disposition="DIRECTORY" if info else "ABSENT",
            st_dev=info.st_dev if info else None,
            st_ino=info.st_ino if info else None,
            uid=info.st_uid if info else None,
            gid=info.st_gid if info else None,
            mode=stat.S_IMODE(info.st_mode) if info else None,
            mtime_ns=info.st_mtime_ns if info else None,
            ctime_ns=info.st_ctime_ns if info else None,
            source_operation=source,
        )
        roots.append(_ManagerHeldRoot(row, fd, _m_names(fd, controls) if fd is not None else ()))
        if sum(len(r.names) for r in roots) > _MANAGER_LIMIT:
            _manager_fail("CANDIDATE_LIMIT")
    return tuple(roots)


@dataclass(slots=True)
class _ManagerReadBudget:
    """每次观察累计raw definition预算。"""

    remaining: int = _MANAGER_TOTAL_LIMIT


@dataclass(frozen=True, slots=True)
class _ManagerHeldFile:
    """前后核验定义或受信执行体的held文件。"""

    fd: int
    parent: int
    name: str
    identity: _process.OfficialLauncherProbeFileIdentityV1


def _m_read_identity(
    fd: int,
    path: Path,
    controls: _ManagerControl,
    budget: _ManagerReadBudget | None,
    expected_owner: tuple[int, int] | None = None,
) -> tuple[bytes, _process.OfficialLauncherProbeFileIdentityV1]:
    """参数为held文件和预算；返回原bytes/full身份；预算/漂移/坏文件抛错误。"""
    controls.checkpoint()
    before = os.fstat(fd)
    if expected_owner is not None and (before.st_uid, before.st_gid) != expected_owner:
        _manager_fail("DEFINITION_UNSAFE")
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_mode & 0o022:
        _manager_fail("DEFINITION_UNSAFE")
    if before.st_size < 0 or (
        budget is not None and (before.st_size > _MANAGER_FILE_LIMIT or before.st_size > budget.remaining)
    ):
        _manager_fail("DEFINITION_BUDGET")
    if budget is not None:
        budget.remaining -= before.st_size
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    digest = hashlib.sha256()
    count = 0
    while True:
        controls.checkpoint()
        chunk = os.read(fd, min(65536, before.st_size + 1 - count))
        controls.checkpoint()
        if not chunk:
            break
        count += len(chunk)
        if count > before.st_size:
            _manager_fail("ROOT_DRIFT")
        digest.update(chunk)
        if budget is not None:
            chunks.append(chunk)
        elif not chunks:
            chunks.append(chunk[:4])
    raw = b"".join(chunks)
    if count != before.st_size or _m_stat_key(before) != _m_stat_key(os.fstat(fd)):
        _manager_fail("ROOT_DRIFT")
    identity = _process.OfficialLauncherProbeFileIdentityV1(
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
    return raw, identity


def _m_open_file(
    parent: int,
    name: str,
    path: Path,
    controls: _ManagerControl,
    stack: ExitStack,
    held: list[_ManagerHeldFile],
    budget: _ManagerReadBudget | None,
    expected_owner: tuple[int, int] | None = None,
) -> tuple[bytes, _process.OfficialLauncherProbeFileIdentityV1]:
    """参数为held父/词法文件；返回原字节/身份并登记；坏kind/owner/race抛错误。"""
    controls.checkpoint()
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        _manager_fail("DEFINITION_UNSAFE")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
    stack.callback(_m_close, fd)
    opened = os.fstat(fd)
    if _m_stat_key(before) != _m_stat_key(opened):
        _manager_fail("ROOT_DRIFT")
    if expected_owner is not None and (opened.st_uid, opened.st_gid) != expected_owner:
        _manager_fail("DEFINITION_UNSAFE")
    raw, identity = _m_read_identity(fd, path, controls, budget, expected_owner)
    if expected_owner is not None and (identity.uid, identity.gid) != expected_owner:
        _manager_fail("DEFINITION_UNSAFE")
    held.append(_ManagerHeldFile(fd, parent, name, identity))
    return raw, identity


def _m_classification_executable(
    execution: _ManagerExecutionEvidenceV1,
    controls: _ManagerControl,
    stack: ExitStack,
    slots: list[_ManagerHeldSlot],
    held: list[_ManagerHeldFile],
) -> _process.OfficialLauncherProbeFileIdentityV1 | None:
    """参数为待分类执行层；只读最小闭集native profile；未知返回None，坏source抛错。"""
    path = execution.program
    if str(path) not in ("/usr/bin/python3", "/usr/bin/true", "/usr/bin/false", "/bin/sleep"):
        return None
    # potential WeChat不需要这里证明python，P3负责其完整实际exe身份。
    if "dayu.wechat" in execution.arguments:
        return None
    parent = _m_open_directory(path.parent, controls, stack, slots)
    if parent is None:
        _manager_fail("DEFINITION_UNKNOWN")
    assert parent is not None
    raw, identity = _m_open_file(parent, path.name, path, controls, stack, held, None)
    if identity.uid != 0 or raw[:4] not in (
        b"\x7fELF",
        b"\xcf\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf",
        b"\xca\xfe\xba\xbe",
        b"\xbe\xba\xfe\xca",
    ):
        _manager_fail("DEFINITION_UNKNOWN")
    return identity


def _m_bad_candidate(
    root: OfficialLauncherManagerRootV1,
    path: Path,
    disposition: _ManagerDisposition,
    identity: _process.OfficialLauncherProbeFileIdentityV1 | None,
    label: str | None = None,
    basis: _ManagerBasis = "UNKNOWN",
    evidence: str | None = None,
) -> OfficialLauncherDefinitionCandidateV1:
    """参数为已得来源；返回不伪造身份的失败row；坏AST抛错。"""
    if evidence is None:
        evidence = _m_hash(
            "DAYU_F0_CORE_MANAGER_CLASSIFICATION_V1",
            _m_record(
                verdict="UNKNOWN",
                basis="UNKNOWN",
                backend=root.backend,
                label=label,
                definition_file_sha256=identity.file_sha256 if identity else None,
                definition_execution_sha256=None,
                manager_execution_sha256=None,
                executable_identity=None,
            ),
        )
    row = OfficialLauncherDefinitionCandidateV1(
        root_ordinal=root.ordinal,
        path=path,
        backend=root.backend,
        disposition=disposition,
        file_identity=identity,
        label=label,
        runtime_identity=None,
        classification_basis=basis,
        classification_evidence_sha256=evidence,
        semantic_sha256="0" * 64,
    )
    return replace(
        row,
        semantic_sha256=_m_hash("DAYU_F0_CORE_MANAGER_OfficialLauncherDefinitionCandidate_V1", _m_candidate_body(row)),
    )


@dataclass(frozen=True, slots=True)
class _ManagerDecodedCandidate:
    """同一held定义及其分类执行体身份，用于补query后绑定完整generic执行证据。"""

    definition: _ManagerDefinition
    executable_identity: _process.OfficialLauncherProbeFileIdentityV1 | None


def _scan_installed_wechat_service_definition_candidates_v1(
    roots: tuple[_ManagerHeldRoot, ...],
    early: tuple[_ManagerNativeUnit, ...],
    controls: _ManagerControl,
    stack: ExitStack,
    slots: list[_ManagerHeldSlot],
    held: list[_ManagerHeldFile],
    budget: _ManagerReadBudget,
    observed: list[OfficialLauncherDefinitionCandidateV1],
    decoded: dict[Path, _ManagerDecodedCandidate],
) -> tuple[OfficialLauncherDefinitionCandidateV1, ...]:
    """参数为完整held sources；返回所有分类row；bad保留到外层统一失败，控制错误即失败。"""
    rows = observed
    paths = {u.path: u for u in early if u.path is not None}
    inodes: set[tuple[int, int]] = set()
    for root in roots:
        for name in root.names:
            controls.checkpoint()
            path = root.row.path / name
            suffix = ".plist" if root.row.backend == "launchd" else ".service"
            if not (name.endswith(suffix) or name.startswith(("com.dayu.wechat.", "dayu-wechat-")) or path in paths):
                continue
            if len(rows) >= _MANAGER_LIMIT:
                _manager_fail("CANDIDATE_LIMIT")
            assert root.fd is not None
            identity: _process.OfficialLauncherProbeFileIdentityV1 | None = None
            try:
                info = os.stat(name, dir_fd=root.fd, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    rows.append(_m_bad_candidate(root.row, path, "WRONG_KIND", None))
                    continue
                if (info.st_uid, info.st_gid) != (root.row.uid, root.row.gid) or info.st_mode & 0o022:
                    rows.append(_m_bad_candidate(root.row, path, "WRONG_OWNER", None))
                    continue
                assert root.row.uid is not None and root.row.gid is not None
                raw, identity = _m_open_file(
                    root.fd, name, path, controls, stack, held, budget, (root.row.uid, root.row.gid)
                )
                inode = (identity.st_dev, identity.st_ino)
                if inode in inodes:
                    _manager_fail("LABEL_CONFLICT")
                inodes.add(inode)
                definition = _m_plist(raw) if root.row.backend == "launchd" else _m_systemd_definition(raw, name)
                if root.row.backend == "launchd" and path.stem != definition.label:
                    _manager_fail("LABEL_CONFLICT")
                native = paths.get(path)
                manager_execution = native.execution if native else None
                if manager_execution is not None and (
                    manager_execution.arguments != definition.execution.arguments
                    or (
                        manager_execution.working_directory is not None
                        and manager_execution.working_directory != definition.execution.working_directory
                    )
                ):
                    _manager_fail("FRAGMENT_MISMATCH")
                if manager_execution is not None and root.row.backend == "systemd":
                    manager_execution = replace(
                        manager_execution, working_directory=definition.execution.working_directory
                    )
                exe_identity = _m_classification_executable(definition.execution, controls, stack, slots, held)
                result = _classify_manager_definition_v1(
                    backend=root.row.backend,
                    definition_execution=definition.execution,
                    manager_execution=manager_execution,
                    file_identity=identity,
                    label=definition.label,
                    executable_identity=exe_identity,
                )
                if (
                    result.verdict == "UNKNOWN"
                    or definition.execution.execution_form != "DIRECT"
                    or definition.execution.expansion_status != "RESOLVED"
                ):
                    rows.append(
                        _m_bad_candidate(
                            root.row,
                            path,
                            "UNSUPPORTED",
                            identity,
                            definition.label,
                            result.basis,
                            result.evidence_sha256,
                        )
                    )
                    continue
                runtime: WechatInstalledRuntimeIdentityV1 | None = None
                if result.verdict == "WECHAT":
                    try:
                        runtime = parse_installed_wechat_runtime_identity_v1(
                            program_arguments=definition.execution.arguments,
                            working_directory=definition.execution.working_directory,
                        )
                    except WechatRuntimeIdentityErrorV1:
                        rows.append(
                            _m_bad_candidate(
                                root.row,
                                path,
                                "MALFORMED",
                                identity,
                                definition.label,
                                result.basis,
                                result.evidence_sha256,
                            )
                        )
                        continue
                decoded[path] = _ManagerDecodedCandidate(definition, exe_identity)
                row = OfficialLauncherDefinitionCandidateV1(
                    root_ordinal=root.row.ordinal,
                    path=path,
                    backend=root.row.backend,
                    disposition="VALID" if runtime else "NON_DAYU",
                    file_identity=identity,
                    label=definition.label,
                    runtime_identity=runtime,
                    classification_basis=result.basis,
                    classification_evidence_sha256=result.evidence_sha256,
                    semantic_sha256="0" * 64,
                )
                rows.append(
                    replace(
                        row,
                        semantic_sha256=_m_hash(
                            "DAYU_F0_CORE_MANAGER_OfficialLauncherDefinitionCandidate_V1", _m_candidate_body(row)
                        ),
                    )
                )
            except (ValueError, UnicodeError):
                rows.append(_m_bad_candidate(root.row, path, "MALFORMED", identity))
            except OSError:
                rows.append(_m_bad_candidate(root.row, path, "UNREADABLE", identity))
            except OfficialLauncherManagerObservationErrorV1 as exc:
                if exc.detail_code in ("DEFINITION_UNKNOWN", "DEFINITION_UNSAFE", "PROBE_FORMAT_UNKNOWN"):
                    rows.append(_m_bad_candidate(root.row, path, "UNSUPPORTED", identity))
                else:
                    if exc.detail_code == "DEFINITION_BUDGET":
                        rows.append(_m_bad_candidate(root.row, path, "UNSUPPORTED", identity))
                    raise
    return tuple(rows)


def _observe_wechat_service_manager_units_v1(
    catalog: _ManagerCatalog,
    native_units: tuple[_ManagerNativeUnit, ...],
    candidates: tuple[OfficialLauncherDefinitionCandidateV1, ...],
    account: OfficialLauncherManagerAccountV1,
    controls: _ManagerControl,
    probes: list[OfficialLauncherManagerProbeEvidenceV1],
    decoded: dict[Path, _ManagerDecodedCandidate],
    observed: list[OfficialLauncherDefinitionCandidateV1],
) -> tuple[tuple[OfficialLauncherManagerUnitV1, ...], tuple[_ManagerNativeUnit, ...]]:
    """参数为完整sources；返回WeChat单位/实际查询集合；未知来源或不一致抛错误。"""
    native = {u.name: u for u in native_units}
    grouped: dict[str, list[OfficialLauncherDefinitionCandidateV1]] = {}
    for candidate in candidates:
        assert candidate.label is not None
        grouped.setdefault(candidate.label, []).append(candidate)
    mac = controls.context.os_family == "MACOS"
    disabled = dict(catalog.disabled)
    mac_pids = {n: p for n, p, _ in catalog.mac_rows}
    file_states = {n: s for n, s, _ in catalog.file_rows}
    loaded_states = {n: (load, a, s) for n, load, a, s in catalog.loaded_rows}
    units: list[OfficialLauncherManagerUnitV1] = []
    for name in sorted(set(native) | set(grouped) | set(disabled)):
        controls.checkpoint()
        rows = grouped.get(name, [])
        if not rows:
            _manager_fail("UNIT_NOT_FOUND_UNPROVEN")
        non_dayu = any(c.disposition == "NON_DAYU" for c in rows)
        if non_dayu and any(c.disposition != "NON_DAYU" for c in rows):
            _manager_fail("LABEL_CONFLICT")
        definitions = [decoded[c.path].definition.execution for c in rows]
        if any(d != definitions[0] for d in definitions):
            _manager_fail("LABEL_CONFLICT")
        unit = native.get(name)
        if unit is None and not mac:
            unit = _m_query_unit(name, account, controls, probes)
            native[name] = unit
        selected = rows[0]
        load: _ManagerLoad = "UNLOADED"
        active: _ManagerActive = "STOPPED"
        pid: int | None = None
        is_disabled = (
            disabled.get(name, False) if mac else file_states.get(name) in ("disabled", "masked", "masked-runtime")
        )
        # Generic origin/execution/catalog checks apply to every classification.
        if unit is not None:
            if unit.path is not None:
                matches = [c for c in rows if c.path == unit.path]
                if len(matches) != 1 or (not mac and matches[0] != rows[0]):
                    _manager_fail("FRAGMENT_MISMATCH")
                selected = matches[0]
            elif mac or unit.load not in ("not-found", "masked"):
                _manager_fail("UNIT_NOT_FOUND_UNPROVEN")
            definition = decoded[selected.path]
            execution = unit.execution
            if execution is not None:
                expected = definition.definition.execution
                if execution.arguments != expected.arguments or (
                    execution.working_directory is not None
                    and execution.working_directory != expected.working_directory
                ):
                    _manager_fail("FRAGMENT_MISMATCH")
                if not mac:
                    execution = replace(execution, working_directory=expected.working_directory)
                assert selected.file_identity is not None and selected.label is not None
                classification = _classify_manager_definition_v1(
                    backend=selected.backend,
                    definition_execution=expected,
                    manager_execution=execution,
                    file_identity=selected.file_identity,
                    label=selected.label,
                    executable_identity=definition.executable_identity,
                )
                if classification.verdict != ("NON_DAYU" if non_dayu else "WECHAT"):
                    _manager_fail("DEFINITION_UNKNOWN")
                updated = replace(selected, classification_evidence_sha256=classification.evidence_sha256)
                updated = replace(
                    updated,
                    semantic_sha256=_m_hash(
                        "DAYU_F0_CORE_MANAGER_OfficialLauncherDefinitionCandidate_V1", _m_candidate_body(updated)
                    ),
                )
                observed[observed.index(selected)] = updated
            if mac:
                if name not in mac_pids or mac_pids[name] != unit.pid:
                    _manager_fail("CATALOG_DRIFT")
            else:
                if unit.drop_ins or unit.names != (name,):
                    _manager_fail("DEFINITION_UNKNOWN")
                if unit.load not in ("loaded", "masked", "not-found"):
                    _manager_fail("MANAGER_UNKNOWN")
                if name in loaded_states:
                    if loaded_states[name] != (unit.load, unit.active, unit.sub):
                        _manager_fail("CATALOG_DRIFT")
                elif unit.load != "not-found":
                    _manager_fail("CATALOG_DRIFT")
                if name in file_states:
                    if file_states[name] != unit.file_state:
                        _manager_fail("CATALOG_DRIFT")
                elif unit.load != "not-found":
                    _manager_fail("CATALOG_DRIFT")
                if unit.load == "not-found" and (
                    name in catalog.names
                    or unit.path is not None
                    or unit.pid is not None
                    or (unit.active, unit.sub) != ("inactive", "dead")
                ):
                    _manager_fail("UNIT_NOT_FOUND_UNPROVEN")
        if non_dayu:
            continue
        if unit is not None:
            if mac:
                if unit.active == "running" and unit.pid is not None:
                    active, pid = "RUNNING", unit.pid
                elif unit.active != "not running" or unit.pid is not None:
                    _manager_fail("MANAGER_UNKNOWN")
                load = "LOADED"
            else:
                state = (unit.load, unit.active, unit.sub)
                if state == ("loaded", "active", "running") and unit.pid is not None and unit.execution is not None:
                    load, active, pid = "LOADED", "RUNNING", unit.pid
                elif state == ("loaded", "inactive", "dead") and unit.pid is None:
                    load = "LOADED"
                elif state == ("masked", "inactive", "dead") and unit.pid is None:
                    load, is_disabled = "MASKED", True
                elif (
                    state == ("not-found", "inactive", "dead")
                    and unit.pid is None
                    and unit.path is None
                    and name not in catalog.names
                ):
                    load = "UNLOADED"
                else:
                    _manager_fail("MANAGER_UNKNOWN")
        # mac GUI absence + 静态有效定义，disabled true/false/无override均是合法UNLOADED。
        row = OfficialLauncherManagerUnitV1(
            backend=selected.backend,
            name=name,
            definition_path=selected.path,
            load_state=load,
            active_state=active,
            disabled=is_disabled,
            main_pid=pid,
            candidate_paths=tuple(c.path for c in rows),
            semantic_sha256="0" * 64,
        )
        units.append(
            replace(
                row, semantic_sha256=_m_hash("DAYU_F0_CORE_MANAGER_OfficialLauncherManagerUnit_V1", _m_unit_body(row))
            )
        )
    return tuple(sorted(units, key=lambda u: (u.backend, u.name.encode("utf-8")))), tuple(native.values())


def _m_recheck_sources(
    roots: tuple[_ManagerHeldRoot, ...],
    held: list[_ManagerHeldFile],
    slots: list[_ManagerHeldSlot],
    controls: _ManagerControl,
    budget: _ManagerReadBudget,
) -> None:
    """参数为held图；核完整文件/目录/absence后态；任何漂移抛错误。"""
    _m_recheck_slots(slots, controls)
    for root in roots:
        controls.checkpoint()
        if root.fd is None:
            continue
        now = os.fstat(root.fd)
        row = root.row
        if (
            now.st_dev,
            now.st_ino,
            now.st_uid,
            now.st_gid,
            stat.S_IMODE(now.st_mode),
            now.st_mtime_ns,
            now.st_ctime_ns,
        ) != (row.st_dev, row.st_ino, row.uid, row.gid, row.mode, row.mtime_ns, row.ctime_ns) or _m_names(
            root.fd, controls
        ) != root.names:
            _manager_fail("ROOT_DRIFT")
    for source in held:
        controls.checkpoint()
        if _m_stat_key(os.fstat(source.fd)) != _m_stat_key(
            os.stat(source.name, dir_fd=source.parent, follow_symlinks=False)
        ):
            _manager_fail("ROOT_DRIFT")
        # 受信可执行体另属tool bytes，不计入definition总预算。
        definition = any(r.row.path == source.identity.path.parent for r in roots)
        _, identity = _m_read_identity(
            source.fd,
            source.identity.path,
            controls,
            budget if definition else None,
            (source.identity.uid, source.identity.gid),
        )
        if identity != source.identity:
            _manager_fail("ROOT_DRIFT")


def _m_generation(
    account: OfficialLauncherManagerAccountV1,
    roots: tuple[OfficialLauncherManagerRootV1, ...],
    candidates: tuple[OfficialLauncherDefinitionCandidateV1, ...],
    units: tuple[OfficialLauncherManagerUnitV1, ...],
    probes: tuple[OfficialLauncherManagerProbeEvidenceV1, ...],
) -> str:
    """参数为完整有序图；返回唯一local generation；坏canonical输入抛错。"""
    candidate_rows = tuple(
        CanonicalRecord(tuple(sorted((*_m_candidate_body(c).entries, ("semantic_sha256", c.semantic_sha256)))))
        for c in candidates
    )
    return _m_hash(
        "DAYU_F0_CORE_MANAGER_OBSERVATION_V1",
        _m_record(
            account=_m_record(
                uid=_m_num(account.uid),
                gid=_m_num(account.gid),
                home=str(account.home),
                home_st_dev=_m_num(account.home_st_dev),
                home_st_ino=_m_num(account.home_st_ino),
                home_mode=_m_num(account.home_mode),
            ),
            roots=CanonicalArray(tuple(_m_root_body(r) for r in roots)),
            candidates=CanonicalArray(candidate_rows),
            units=CanonicalArray(tuple(_m_unit_full(u) for u in units)),
            probe_semantic_sha256=CanonicalArray(tuple(p.semantic_sha256 for p in probes)),
        ),
    )


def observe_official_launcher_manager_v1(
    *,
    context: OfficialLauncherManagerContextV1,
    deadline_monotonic_ns: int,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> OfficialLauncherManagerObservationV1:
    """完整只读manager来源观察。参数为同账户/同代绝对预算；返回完整图；未知/漂移抛typed错误。"""
    candidates: tuple[OfficialLauncherDefinitionCandidateV1, ...] = ()
    observed: list[OfficialLauncherDefinitionCandidateV1] = []
    try:
        if not isinstance(context, OfficialLauncherManagerContextV1):
            _manager_fail("INPUT_INVALID")
        _manager_int(deadline_monotonic_ns)
        controls = _ManagerControl(context, deadline_monotonic_ns, cancellation)
        controls.checkpoint()
        if (context.expected_uid, context.expected_gid) != (os.getuid(), os.getgid()):
            _manager_fail("ACCOUNT_INVALID")
        password = pwd.getpwuid(context.expected_uid)
        if (password.pw_uid, password.pw_gid) != (context.expected_uid, context.expected_gid):
            _manager_fail("ACCOUNT_INVALID")
        home = _manager_path_text(password.pw_dir)
        _manager_path(home)
        probes: list[OfficialLauncherManagerProbeEvidenceV1] = []
        with ExitStack() as stack:
            slots: list[_ManagerHeldSlot] = []
            home_fd = _m_open_directory(home, controls, stack, slots)
            if home_fd is None:
                _manager_fail("HOME_INVALID")
            assert home_fd is not None
            home_info = os.fstat(home_fd)
            if (home_info.st_uid, home_info.st_gid) != (
                context.expected_uid,
                context.expected_gid,
            ) or home_info.st_mode & 0o022:
                _manager_fail("HOME_INVALID")
            account = OfficialLauncherManagerAccountV1(
                uid=context.expected_uid,
                gid=context.expected_gid,
                home=home,
                home_st_dev=home_info.st_dev,
                home_st_ino=home_info.st_ino,
                home_mode=stat.S_IMODE(home_info.st_mode),
            )
            catalog = _m_catalog(account, controls, probes)
            early = tuple(_m_query_unit(n, account, controls, probes) for n in catalog.names)
            roots = _discover_official_launcher_manager_roots_v1(account, catalog, early, controls, stack, slots)
            held: list[_ManagerHeldFile] = []
            budget = _ManagerReadBudget()
            decoded: dict[Path, _ManagerDecodedCandidate] = {}
            candidates = _scan_installed_wechat_service_definition_candidates_v1(
                roots, early, controls, stack, slots, held, budget, observed, decoded
            )
            if any(c.disposition not in ("VALID", "NON_DAYU") for c in candidates):
                _manager_fail("DEFINITION_UNKNOWN")
            units, all_native = _observe_wechat_service_manager_units_v1(
                catalog, early, candidates, account, controls, probes, decoded, observed
            )
            candidates = tuple(observed)
            initial_probe_count = len(probes)
            if _m_catalog(account, controls, probes) != catalog:
                _manager_fail("CATALOG_DRIFT")
            # 前置顺序+补充顺序完全重放；不按name覆盖任何probe record。
            for before in all_native:
                if _m_query_unit(before.name, account, controls, probes) != before:
                    _manager_fail("CATALOG_DRIFT")
            if tuple(p.semantic_sha256 for p in probes[:initial_probe_count]) != tuple(
                p.semantic_sha256 for p in probes[initial_probe_count:]
            ):
                _manager_fail("CATALOG_DRIFT")
            _m_recheck_sources(roots, held, slots, controls, budget)
            controls.checkpoint()
            root_rows = tuple(r.row for r in roots)
            probe_rows = tuple(probes)
            result = OfficialLauncherManagerObservationV1(
                account=account,
                roots=root_rows,
                probes=probe_rows,
                candidates=candidates,
                units=units,
                generation_sha256=_m_generation(account, root_rows, candidates, units, probe_rows),
            )
        controls.checkpoint()
        return result
    except OfficialLauncherManagerObservationErrorV1 as exc:
        raise OfficialLauncherManagerObservationErrorV1(
            detail_code=exc.detail_code, candidates=tuple(observed)
        ) from None
    except (ValueError, UnicodeError, KeyError):
        raise OfficialLauncherManagerObservationErrorV1(
            detail_code="INPUT_INVALID", candidates=tuple(observed)
        ) from None
    except OSError:
        raise OfficialLauncherManagerObservationErrorV1(
            detail_code="ROOT_UNREADABLE", candidates=tuple(observed)
        ) from None


__all__ += [
    "OfficialLauncherManagerContextV1",
    "OfficialLauncherManagerAccountV1",
    "OfficialLauncherManagerRootV1",
    "OfficialLauncherManagerProbeEvidenceV1",
    "OfficialLauncherDefinitionCandidateV1",
    "OfficialLauncherManagerUnitV1",
    "OfficialLauncherManagerObservationV1",
    "OfficialLauncherManagerObservationErrorV1",
    "observe_official_launcher_manager_v1",
]
