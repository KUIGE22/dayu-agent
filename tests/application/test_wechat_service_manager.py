"""WeChat 系统 service manager 测试。"""

from __future__ import annotations

import plistlib
import hashlib
import json
import struct
from dataclasses import asdict, fields
import os
import pwd
from dataclasses import dataclass, replace
import subprocess
import sys
from pathlib import Path
from typing import Any, cast, Literal, TypeAlias
from collections.abc import Callable, Iterator, Mapping, Sequence

import pytest

from dayu.wechat import service_manager
from dayu import process_liveness as p2_process
from dayu.contracts.official_launcher_evidence import (
    OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
    HostStoreQuiescenceMonotonicClockV1, HostStoreQuiescenceCancellationV1,
)
from dayu.wechat.arg_parsing import WechatInstalledRuntimeIdentityV1

# WeChat service 仅支持 macOS (launchd) 与 Linux (systemd)；Windows 上 service_manager
# 依赖 os.getuid() 等 POSIX 专属 API，不参与运行或测试。
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="WeChat service 不支持 Windows")


@pytest.mark.unit
def test_detect_service_backend_supports_linux() -> None:
    """验证 Linux 平台会路由到 systemd backend。"""

    assert service_manager.detect_service_backend("Linux") == "systemd"


@pytest.mark.unit
def test_build_service_label_is_stable(tmp_path: Path) -> None:
    """验证相同状态目录会生成稳定 label。"""

    state_dir = tmp_path / ".wechat"

    first = service_manager.build_service_label(state_dir)
    second = service_manager.build_service_label(state_dir)

    assert first == second
    assert first.startswith("com.dayu.wechat.")


@pytest.mark.unit
def test_build_launchd_service_spec_builds_expected_paths(tmp_path: Path) -> None:
    """验证 launchd spec 会生成 plist 与日志路径。"""

    state_dir = tmp_path / ".wechat"
    working_directory = tmp_path / "repo"

    spec = service_manager.build_launchd_service_spec(
        state_dir=state_dir,
        working_directory=working_directory,
        python_executable="/usr/bin/python3",
        run_arguments=["run", "--base", "/tmp/workspace"],
        environment_variables={"MIMO_API_KEY": "secret-1"},
    )

    assert spec.backend == "launchd"
    assert spec.label.startswith("com.dayu.wechat.")
    assert spec.definition_path.name == f"{spec.label}.plist"
    assert spec.program_arguments == (
        "/usr/bin/python3",
        "-m",
        "dayu.wechat",
        "run",
        "--base",
        "/tmp/workspace",
    )
    assert spec.environment_variables == (("MIMO_API_KEY", "secret-1"),)
    assert spec.stdout_path == state_dir.resolve() / "logs" / "launchd.stdout.log"
    assert spec.stderr_path == state_dir.resolve() / "logs" / "launchd.stderr.log"


@pytest.mark.unit
def test_build_systemd_service_spec_builds_expected_unit_path(tmp_path: Path) -> None:
    """验证 systemd spec 会生成 user unit 路径。"""

    state_dir = tmp_path / ".wechat"
    working_directory = tmp_path / "repo"

    spec = service_manager.build_systemd_service_spec(
        state_dir=state_dir,
        working_directory=working_directory,
        python_executable="/usr/bin/python3",
        run_arguments=["run", "--base", "/tmp/workspace"],
        environment_variables={"MIMO_API_KEY": "secret-1"},
    )

    assert spec.backend == "systemd"
    assert spec.label.startswith("com.dayu.wechat.")
    assert spec.definition_path.name == f"{spec.label}.service"
    assert spec.environment_variables == (("MIMO_API_KEY", "secret-1"),)
    assert spec.stdout_path is None
    assert spec.stderr_path is None


@pytest.mark.unit
def test_list_installed_launchd_service_definitions_reads_program_arguments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证 launchd definition 枚举会从 plist 读取 ProgramArguments。"""

    launch_agents_dir = tmp_path / "LaunchAgents"
    plist_path = launch_agents_dir / "com.dayu.wechat.alpha.plist"
    launch_agents_dir.mkdir(parents=True)
    with plist_path.open("wb") as handle:
        plistlib.dump(
            {
                "Label": "com.dayu.wechat.alpha",
                "WorkingDirectory": str(tmp_path / "repo"),
                "ProgramArguments": [
                    "/usr/bin/python3",
                    "-m",
                    "dayu.wechat",
                    "run",
                    "--base",
                    "/tmp/workspace",
                    "--label",
                    "alpha",
                ],
            },
            handle,
        )

    monkeypatch.setattr(
        service_manager,
        "resolve_launch_agent_plist_path",
        lambda label: launch_agents_dir / f"{label}.plist",
    )

    definitions = service_manager.list_installed_service_definitions("launchd")

    assert definitions == (
        service_manager.InstalledServiceDefinition(
            backend="launchd",
            label="com.dayu.wechat.alpha",
            definition_path=plist_path.resolve(),
            program_arguments=(
                "/usr/bin/python3",
                "-m",
                "dayu.wechat",
                "run",
                "--base",
                "/tmp/workspace",
                "--label",
                "alpha",
            ),
            working_directory=(tmp_path / "repo").resolve(),
        ),
    )


@pytest.mark.unit
def test_list_installed_systemd_service_definitions_reads_exec_start(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证 systemd definition 枚举会从 unit 读取 ExecStart。"""

    unit_dir = tmp_path / "systemd"
    unit_path = unit_dir / "com.dayu.wechat.alpha.service"
    unit_dir.mkdir(parents=True)
    unit_path.write_text(
        "\n".join(
            [
                "[Service]",
                f"WorkingDirectory={tmp_path / 'repo'}",
                'ExecStart=/usr/bin/python3 -m dayu.wechat run --base /tmp/workspace --label alpha',
                "",
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        service_manager,
        "resolve_systemd_user_unit_path",
        lambda label: unit_dir / f"{label}.service",
    )

    definitions = service_manager.list_installed_service_definitions("systemd")

    assert definitions == (
        service_manager.InstalledServiceDefinition(
            backend="systemd",
            label="com.dayu.wechat.alpha",
            definition_path=unit_path.resolve(),
            program_arguments=(
                "/usr/bin/python3",
                "-m",
                "dayu.wechat",
                "run",
                "--base",
                "/tmp/workspace",
                "--label",
                "alpha",
            ),
            working_directory=(tmp_path / "repo").resolve(),
        ),
    )


@pytest.mark.unit
def test_query_launchd_service_status_returns_not_installed(tmp_path: Path) -> None:
    """验证 plist 不存在时 launchd 状态为未安装。"""

    status = service_manager.query_launchd_service_status(
        label="com.dayu.wechat.test",
        plist_path=tmp_path / "missing.plist",
    )

    assert status.installed is False
    assert status.loaded is False
    assert status.pid is None


@pytest.mark.unit
def test_query_launchd_service_status_extracts_pid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 `launchctl print` 输出中的 pid 会被解析出来。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")

    def _fake_run_launchctl(_arguments, *, check: bool):
        assert check is False
        return subprocess.CompletedProcess(
            args=["launchctl"],
            returncode=0,
            stdout="service = { pid = 123; state = running; }",
            stderr="",
        )

    monkeypatch.setattr(service_manager, "_run_launchctl", _fake_run_launchctl)

    status = service_manager.query_launchd_service_status(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert status.installed is True
    assert status.loaded is True
    assert status.pid == 123


@pytest.mark.unit
def test_query_systemd_service_status_extracts_pid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 `systemctl --user show` 输出中的 MainPID 会被解析出来。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")

    def _fake_run_systemctl(_arguments, *, check: bool):
        assert check is False
        return subprocess.CompletedProcess(
            args=["systemctl", "--user"],
            returncode=0,
            stdout="LoadState=loaded\nActiveState=active\nMainPID=456\n",
            stderr="",
        )

    monkeypatch.setattr(service_manager, "_run_systemctl_user", _fake_run_systemctl)

    status = service_manager.query_systemd_service_status(
        label="com.dayu.wechat.test",
        unit_path=unit_path,
    )

    assert status.installed is True
    assert status.loaded is True
    assert status.pid == 456


@pytest.mark.unit
def test_is_service_running_returns_true_for_launchd_with_pid(tmp_path: Path) -> None:
    """验证 launchd 仅在存在 pid 时才视为运行中。"""

    status = service_manager.ServiceStatus(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.plist",
        installed=True,
        loaded=True,
        pid=123,
    )

    assert service_manager.is_service_running(status) is True


@pytest.mark.unit
def test_is_service_running_returns_false_for_launchd_without_pid(tmp_path: Path) -> None:
    """验证 launchd 即使 loaded 但无 pid，仍要允许上层继续走启动恢复。"""

    status = service_manager.ServiceStatus(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.plist",
        installed=True,
        loaded=True,
        pid=None,
    )

    assert service_manager.is_service_running(status) is False


@pytest.mark.unit
def test_is_service_running_returns_true_for_loaded_systemd(tmp_path: Path) -> None:
    """验证 systemd 的 loaded 运行态按后端语义直接视为运行中。"""

    status = service_manager.ServiceStatus(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.service",
        installed=True,
        loaded=True,
        pid=None,
    )

    assert service_manager.is_service_running(status) is True


@pytest.mark.unit
def test_install_launchd_service_writes_plist(tmp_path: Path) -> None:
    """验证安装 launchd service 时会写入 plist 文件。"""

    plist_path = tmp_path / "LaunchAgents" / "com.dayu.wechat.test.plist"
    spec = service_manager.ServiceSpec(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=plist_path,
        working_directory=tmp_path / "repo",
        program_arguments=("/usr/bin/python3", "-m", "dayu.wechat", "run"),
        environment_variables=(("MIMO_API_KEY", "secret-1"),),
        stdout_path=tmp_path / "logs" / "stdout.log",
        stderr_path=tmp_path / "logs" / "stderr.log",
    )

    written_path = service_manager.install_launchd_service(spec)

    assert written_path == plist_path
    assert plist_path.exists()
    payload = __import__("plistlib").load(plist_path.open("rb"))
    assert payload["EnvironmentVariables"]["MIMO_API_KEY"] == "secret-1"


@pytest.mark.unit
def test_install_systemd_service_writes_unit_and_reload(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证安装 systemd service 时会写入 unit 文件并执行 daemon-reload。"""

    unit_path = tmp_path / "systemd" / "com.dayu.wechat.test.service"
    spec = service_manager.ServiceSpec(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=unit_path,
        working_directory=tmp_path / "repo",
        program_arguments=("/usr/bin/python3", "-m", "dayu.wechat", "run"),
        environment_variables=(("MIMO_API_KEY", "secret-1"),),
    )
    command_calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda arguments, *, check: command_calls.append(tuple(arguments))
        or subprocess.CompletedProcess(args=["systemctl", "--user", *arguments], returncode=0, stdout="", stderr=""),
    )

    written_path = service_manager.install_systemd_service(spec)

    assert written_path == unit_path
    assert unit_path.exists()
    assert "ExecStart=/usr/bin/python3 -m dayu.wechat run" in unit_path.read_text(encoding="utf-8")
    assert 'Environment="MIMO_API_KEY=secret-1"' in unit_path.read_text(encoding="utf-8")
    assert command_calls == [("daemon-reload",)]


@pytest.mark.unit
def test_start_launchd_service_noops_when_process_running(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd service start 在已运行时不会触发重启。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=123,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.start_launchd_service(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert command_calls == []


@pytest.mark.unit
def test_restart_launchd_service_uses_kickstart_k(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd service restart 会显式执行 kickstart -k。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=123,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.restart_launchd_service(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert command_calls == [
        (("kickstart", "-k", service_manager._build_launchctl_service_target("com.dayu.wechat.test")), True),
    ]


@pytest.mark.unit
def test_start_systemd_service_calls_systemctl_start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 systemd service start 会调用 `systemctl --user start`。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")
    command_calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda arguments, *, check: command_calls.append(tuple(arguments))
        or subprocess.CompletedProcess(args=["systemctl", "--user", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.start_systemd_service(
        label="com.dayu.wechat.test",
        unit_path=unit_path,
    )

    assert command_calls == [
        ("daemon-reload",),
        ("start", "com.dayu.wechat.test.service"),
    ]


@pytest.mark.unit
def test_restart_systemd_service_calls_systemctl_restart_when_loaded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证运行中的 systemd service restart 会调用 `systemctl --user restart`。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")
    command_calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        service_manager,
        "query_systemd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="systemd",
            label="com.dayu.wechat.test",
            definition_path=unit_path,
            installed=True,
            loaded=True,
            pid=456,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda arguments, *, check: command_calls.append(tuple(arguments))
        or subprocess.CompletedProcess(args=["systemctl", "--user", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.restart_systemd_service(
        label="com.dayu.wechat.test",
        unit_path=unit_path,
    )

    assert command_calls == [
        ("daemon-reload",),
        ("restart", "com.dayu.wechat.test.service"),
    ]


@pytest.mark.unit
def test_stop_launchd_service_sends_sigterm_before_bootout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd service stop 会先发 SIGTERM，再卸载 launchd 定义。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=123,
        ),
    )
    monkeypatch.setattr(service_manager, "_wait_for_launchd_service_process_exit", lambda **_kwargs: True)

    def _fake_run_launchctl(arguments, *, check: bool):
        command_calls.append((tuple(arguments), check))
        return subprocess.CompletedProcess(args=["launchctl"], returncode=0, stdout="", stderr="")

    monkeypatch.setattr(service_manager, "_run_launchctl", _fake_run_launchctl)

    stopped = service_manager.stop_launchd_service(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert stopped is True
    assert command_calls == [
        (("kill", "SIGTERM", service_manager._build_launchctl_service_target("com.dayu.wechat.test")), True),
        (("bootout", service_manager._build_launchctl_domain_target(), str(plist_path.resolve())), True),
    ]


@pytest.mark.unit
def test_stop_launchd_service_logs_warning_when_graceful_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证 launchd service stop 等待优雅退出超时后会输出 warning。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    warnings: list[str] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=123,
        ),
    )
    monkeypatch.setattr(service_manager, "_wait_for_launchd_service_process_exit", lambda **_kwargs: False)
    monkeypatch.setattr(
        service_manager.Log,
        "warning",
        lambda message, *, module="APP": warnings.append(f"{module}:{message}"),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    stopped = service_manager.stop_launchd_service(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert stopped is True
    assert warnings == [
        f"APP.WECHAT.SERVICE:WeChat daemon 在 {service_manager.STOP_WAIT_TIMEOUT_SEC:.1f}s 内未完成优雅退出，继续执行 launchd bootout"
    ]


@pytest.mark.unit
def test_stop_systemd_service_calls_systemctl_stop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 systemd service stop 会调用 `systemctl --user stop`。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")
    command_calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        service_manager,
        "query_systemd_service_status",
        lambda **_kwargs: service_manager.ServiceStatus(
            backend="systemd",
            label="com.dayu.wechat.test",
            definition_path=unit_path,
            installed=True,
            loaded=True,
            pid=456,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda arguments, *, check: command_calls.append(tuple(arguments))
        or subprocess.CompletedProcess(args=["systemctl", "--user", *arguments], returncode=0, stdout="", stderr=""),
    )

    stopped = service_manager.stop_systemd_service(
        label="com.dayu.wechat.test",
        unit_path=unit_path,
    )

    assert stopped is True
    assert command_calls == [("stop", "com.dayu.wechat.test.service")]


@pytest.mark.unit
def test_service_manager_generic_wrappers_dispatch_launchd_backend(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证 backend 无关 wrapper 会正确路由到 launchd 实现。"""

    definition_path = tmp_path / "service.plist"
    spec = service_manager.ServiceSpec(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=definition_path,
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3", "-m", "dayu.wechat", "run"),
    )
    status = service_manager.ServiceStatus(
        backend="launchd",
        label=spec.label,
        definition_path=definition_path,
        installed=True,
        loaded=True,
        pid=123,
    )
    calls: list[tuple[str, object]] = []

    monkeypatch.setattr(
        service_manager,
        "resolve_launch_agent_plist_path",
        lambda label: calls.append(("resolve", label)) or definition_path,
    )
    monkeypatch.setattr(
        service_manager,
        "build_launchd_service_spec",
        lambda **kwargs: calls.append(("build", kwargs["state_dir"])) or spec,
    )
    monkeypatch.setattr(
        service_manager,
        "install_launchd_service",
        lambda incoming: calls.append(("install", incoming.label)) or definition_path,
    )
    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **kwargs: calls.append(("query", kwargs["label"])) or status,
    )
    monkeypatch.setattr(
        service_manager,
        "start_launchd_service",
        lambda **kwargs: calls.append(("start", kwargs["label"])),
    )
    monkeypatch.setattr(
        service_manager,
        "restart_launchd_service",
        lambda **kwargs: calls.append(("restart", kwargs["label"])),
    )
    monkeypatch.setattr(
        service_manager,
        "stop_launchd_service",
        lambda **kwargs: calls.append(("stop", kwargs["label"])) or True,
    )
    monkeypatch.setattr(
        service_manager,
        "uninstall_launchd_service",
        lambda **kwargs: calls.append(("uninstall", kwargs["label"])) or True,
    )

    assert service_manager.resolve_service_definition_path(spec.label, backend="launchd") == definition_path
    assert (
        service_manager.build_service_spec(
            state_dir=tmp_path / ".wechat",
            working_directory=tmp_path,
            python_executable="/usr/bin/python3",
            run_arguments=["run"],
            backend="launchd",
        )
        == spec
    )
    assert service_manager.install_service(spec) == definition_path
    assert (
        service_manager.query_service_status(
            label=spec.label,
            definition_path=definition_path,
            backend="launchd",
        )
        == status
    )
    service_manager.start_service(label=spec.label, definition_path=definition_path, backend="launchd")
    service_manager.restart_service(label=spec.label, definition_path=definition_path, backend="launchd")
    assert service_manager.stop_service(label=spec.label, definition_path=definition_path, backend="launchd") is True
    assert (
        service_manager.uninstall_service(
            label=spec.label,
            definition_path=definition_path,
            backend="launchd",
        )
        is True
    )
    assert [name for name, _ in calls] == [
        "resolve",
        "build",
        "install",
        "query",
        "start",
        "restart",
        "stop",
        "uninstall",
    ]


@pytest.mark.unit
def test_service_manager_generic_wrappers_dispatch_systemd_backend(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """验证 backend 无关 wrapper 会正确路由到 systemd 实现。"""

    definition_path = tmp_path / "service.service"
    spec = service_manager.ServiceSpec(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=definition_path,
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3", "-m", "dayu.wechat", "run"),
    )
    status = service_manager.ServiceStatus(
        backend="systemd",
        label=spec.label,
        definition_path=definition_path,
        installed=True,
        loaded=True,
        pid=456,
    )
    calls: list[tuple[str, object]] = []

    monkeypatch.setattr(
        service_manager,
        "resolve_systemd_user_unit_path",
        lambda label: calls.append(("resolve", label)) or definition_path,
    )
    monkeypatch.setattr(
        service_manager,
        "build_systemd_service_spec",
        lambda **kwargs: calls.append(("build", kwargs["state_dir"])) or spec,
    )
    monkeypatch.setattr(
        service_manager,
        "install_systemd_service",
        lambda incoming: calls.append(("install", incoming.label)) or definition_path,
    )
    monkeypatch.setattr(
        service_manager,
        "query_systemd_service_status",
        lambda **kwargs: calls.append(("query", kwargs["label"])) or status,
    )
    monkeypatch.setattr(
        service_manager,
        "start_systemd_service",
        lambda **kwargs: calls.append(("start", kwargs["label"])),
    )
    monkeypatch.setattr(
        service_manager,
        "restart_systemd_service",
        lambda **kwargs: calls.append(("restart", kwargs["label"])),
    )
    monkeypatch.setattr(
        service_manager,
        "stop_systemd_service",
        lambda **kwargs: calls.append(("stop", kwargs["label"])) or True,
    )
    monkeypatch.setattr(
        service_manager,
        "uninstall_systemd_service",
        lambda **kwargs: calls.append(("uninstall", kwargs["label"])) or True,
    )

    assert service_manager.resolve_service_definition_path(spec.label, backend="systemd") == definition_path
    assert (
        service_manager.build_service_spec(
            state_dir=tmp_path / ".wechat",
            working_directory=tmp_path,
            python_executable="/usr/bin/python3",
            run_arguments=["run"],
            backend="systemd",
        )
        == spec
    )
    assert service_manager.install_service(spec) == definition_path
    assert (
        service_manager.query_service_status(
            label=spec.label,
            definition_path=definition_path,
            backend="systemd",
        )
        == status
    )
    service_manager.start_service(label=spec.label, definition_path=definition_path, backend="systemd")
    service_manager.restart_service(label=spec.label, definition_path=definition_path, backend="systemd")
    assert service_manager.stop_service(label=spec.label, definition_path=definition_path, backend="systemd") is True
    assert (
        service_manager.uninstall_service(
            label=spec.label,
            definition_path=definition_path,
            backend="systemd",
        )
        is True
    )
    assert [name for name, _ in calls] == [
        "resolve",
        "build",
        "install",
        "query",
        "start",
        "restart",
        "stop",
        "uninstall",
    ]


@pytest.mark.unit
def test_service_manager_generic_wrappers_reject_unknown_backend(tmp_path: Path) -> None:
    """验证 backend 无关 wrapper 遇到未知 backend 会稳定失败。"""

    spec = service_manager.ServiceSpec(
        backend=cast(Any, "bad"),
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.bad",
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3",),
    )

    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.resolve_service_definition_path("com.dayu.wechat.test", backend=cast(Any, "bad"))
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.build_service_spec(
            state_dir=tmp_path / ".wechat",
            working_directory=tmp_path,
            python_executable="/usr/bin/python3",
            run_arguments=["run"],
            backend=cast(Any, "bad"),
        )
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.install_service(spec)
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.query_service_status(
            label=spec.label,
            definition_path=spec.definition_path,
            backend=cast(Any, "bad"),
        )
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.start_service(label=spec.label, definition_path=spec.definition_path, backend=cast(Any, "bad"))
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.restart_service(label=spec.label, definition_path=spec.definition_path, backend=cast(Any, "bad"))
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.stop_service(label=spec.label, definition_path=spec.definition_path, backend=cast(Any, "bad"))
    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.uninstall_service(label=spec.label, definition_path=spec.definition_path, backend=cast(Any, "bad"))


@pytest.mark.unit
def test_service_manager_command_runners_cover_success_and_checked_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 launchctl/systemctl 命令封装的成功路径与 checked 失败路径。"""

    calls: list[tuple[str, ...]] = []

    def _fake_run(arguments, *, check: bool, capture_output: bool, text: bool):
        del check
        del capture_output
        del text
        calls.append(tuple(arguments))
        if arguments[0] == "launchctl":
            return subprocess.CompletedProcess(args=arguments, returncode=0, stdout="ok", stderr="")
        return subprocess.CompletedProcess(args=arguments, returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(service_manager.subprocess, "run", _fake_run)

    launch_result = service_manager._run_launchctl(("print", "gui/1/x"), check=False)
    assert launch_result.stdout == "ok"
    with pytest.raises(RuntimeError, match="systemctl --user 执行失败"):
        service_manager._run_systemctl_user(("status", "x.service"), check=True)
    assert calls == [
        ("launchctl", "print", "gui/1/x"),
        ("systemctl", "--user", "status", "x.service"),
    ]


@pytest.mark.unit
def test_is_service_running_returns_false_when_not_loaded(tmp_path: Path) -> None:
    """验证 service 未 loaded 时 is_service_running 返回 False。"""

    status = service_manager.ServiceStatus(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.service",
        installed=True,
        loaded=False,
    )

    assert service_manager.is_service_running(status) is False


@pytest.mark.unit
def test_combine_process_output_with_stdout_and_stderr() -> None:
    """验证 stdout 和 stderr 同时有内容时合并输出。"""

    result = subprocess.CompletedProcess(
        args=["cmd"],
        returncode=0,
        stdout="out message",
        stderr="err message",
    )

    combined = service_manager._combine_process_output(result)

    assert combined == "out message\nerr message"


@pytest.mark.unit
def test_combine_process_output_with_only_stdout() -> None:
    """验证仅 stdout 有内容时返回 stdout。"""

    result = subprocess.CompletedProcess(args=["cmd"], returncode=0, stdout="only out", stderr="")

    assert service_manager._combine_process_output(result) == "only out"


@pytest.mark.unit
def test_combine_process_output_with_only_stderr() -> None:
    """验证仅 stderr 有内容时返回 stderr。"""

    result = subprocess.CompletedProcess(args=["cmd"], returncode=0, stdout="", stderr="only err")

    assert service_manager._combine_process_output(result) == "only err"


@pytest.mark.unit
def test_extract_launchd_pid_returns_none_on_no_match() -> None:
    """验证 launchctl 输出中无 pid 时返回 None。"""

    assert service_manager._extract_launchd_pid("state = running;") is None
    assert service_manager._extract_launchd_pid("") is None


@pytest.mark.unit
def test_build_service_log_lines_launchd(tmp_path: Path) -> None:
    """验证 build_service_log_lines 在 launchd 后端返回日志路径。"""

    lines = service_manager.build_service_log_lines(
        label="com.dayu.wechat.test",
        state_dir=tmp_path / ".wechat",
        backend="launchd",
    )

    assert len(lines) == 2
    assert lines[0].startswith("log_stdout:")
    assert lines[1].startswith("log_stderr:")


@pytest.mark.unit
def test_build_service_log_lines_systemd() -> None:
    """验证 build_service_log_lines 在 systemd 后端返回 journal 命令。"""

    lines = service_manager.build_service_log_lines(
        label="com.dayu.wechat.test",
        state_dir=Path("/tmp/state"),
        backend="systemd",
    )

    assert len(lines) == 2
    assert lines[0] == "log_backend: journal"
    assert "journalctl" in lines[1]


@pytest.mark.unit
def test_build_service_log_lines_unknown_backend(tmp_path: Path) -> None:
    """验证 build_service_log_lines 遇到未知 backend 时抛出 ValueError。"""

    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.build_service_log_lines(
            label="com.dayu.wechat.test",
            state_dir=tmp_path,
            backend=cast(Any, "unknown"),
        )


@pytest.mark.unit
def test_normalize_program_arguments_filters_empty_values() -> None:
    """验证空参数在标准化时被过滤。"""

    result = service_manager._normalize_program_arguments(["python", "", "  ", None])

    assert result == ("python",)


@pytest.mark.unit
def test_normalize_optional_path_returns_none_for_empty() -> None:
    """验证空路径标准化返回 None。"""

    assert service_manager._normalize_optional_path(None) is None
    assert service_manager._normalize_optional_path("") is None
    assert service_manager._normalize_optional_path("  ") is None




@pytest.mark.unit
def test_detect_service_backend_raises_on_unknown_platform() -> None:
    """验证未知平台时 detect_service_backend 抛出 RuntimeError。"""

    with pytest.raises(RuntimeError, match="当前仅支持 macOS"):
        service_manager.detect_service_backend("Windows")


@pytest.mark.unit
def test_detect_service_backend_supports_darwin() -> None:
    """验证 Darwin 平台会路由到 launchd backend。"""

    assert service_manager.detect_service_backend("Darwin") == "launchd"


@pytest.mark.unit
def test_describe_service_backend_launchd() -> None:
    """验证 launchd backend 描述。"""

    assert service_manager.describe_service_backend("launchd") == "macOS launchd"


@pytest.mark.unit
def test_describe_service_backend_systemd() -> None:
    """验证 systemd backend 描述。"""

    assert service_manager.describe_service_backend("systemd") == "Linux systemd --user"


@pytest.mark.unit
def test_describe_service_backend_raises_on_unknown() -> None:
    """验证未知 backend 描述时抛出 ValueError。"""

    with pytest.raises(ValueError, match="未知 service backend"):
        service_manager.describe_service_backend(cast(Any, "unknown"))


@pytest.mark.unit
def test_parse_systemd_pid_returns_none_for_empty() -> None:
    """验证空 MainPID 返回 None。"""

    assert service_manager._parse_systemd_pid(None) is None
    assert service_manager._parse_systemd_pid("") is None


@pytest.mark.unit
def test_parse_systemd_pid_returns_none_for_zero() -> None:
    """验证 MainPID=0 返回 None。"""

    assert service_manager._parse_systemd_pid("0") is None


@pytest.mark.unit
def test_parse_systemd_pid_returns_none_for_non_digit() -> None:
    """验证非数字 MainPID 返回 None。"""

    assert service_manager._parse_systemd_pid("not_a_pid") is None


@pytest.mark.unit
def test_parse_systemd_pid_returns_valid_pid() -> None:
    """验证有效的 MainPID 返回整数 pid。"""

    assert service_manager._parse_systemd_pid("1234") == 1234


@pytest.mark.unit
def test_parse_systemd_show_output_skips_non_matching_lines() -> None:
    """验证非 key=value 行被忽略。"""

    result = service_manager._parse_systemd_show_output("invalid line\n=missing_key\nValidKey=value")

    assert result == {"ValidKey": "value"}


@pytest.mark.unit
def test_render_systemd_unit_raises_on_non_systemd_spec(tmp_path: Path) -> None:
    """验证 _render_systemd_unit 对非 systemd 规格抛出 ValueError。"""

    spec = service_manager.ServiceSpec(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.plist",
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3",),
    )

    with pytest.raises(ValueError, match="_render_systemd_unit 仅接受 systemd 规格"):
        service_manager._render_systemd_unit(spec)


@pytest.mark.unit
def test_render_systemd_environment_line_escapes_special_chars() -> None:
    """验证环境变量值中的特殊字符被正确转义。"""

    line = service_manager._render_systemd_environment_line("KEY", 'val"ue\\x')

    assert line == 'Environment="KEY=val\\"ue\\\\x"'


@pytest.mark.unit
def test_build_launchd_service_spec_raises_on_empty_executable(tmp_path: Path) -> None:
    """验证空 python_executable 时 build_launchd_service_spec 抛出 ValueError。"""

    with pytest.raises(ValueError, match="python_executable 不能为空"):
        service_manager.build_launchd_service_spec(
            state_dir=tmp_path / ".wechat",
            working_directory=tmp_path,
            python_executable="",
            run_arguments=["run"],
        )


@pytest.mark.unit
def test_build_systemd_service_spec_raises_on_empty_executable(tmp_path: Path) -> None:
    """验证空 python_executable 时 build_systemd_service_spec 抛出 ValueError。"""

    with pytest.raises(ValueError, match="python_executable 不能为空"):
        service_manager.build_systemd_service_spec(
            state_dir=tmp_path / ".wechat",
            working_directory=tmp_path,
            python_executable="",
            run_arguments=["run"],
        )


@pytest.mark.unit
def test_install_launchd_service_raises_on_non_launchd_spec(tmp_path: Path) -> None:
    """验证 install_launchd_service 对非 launchd 规格抛出 ValueError。"""

    spec = service_manager.ServiceSpec(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.service",
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3",),
    )

    with pytest.raises(ValueError, match="install_launchd_service 仅接受 launchd 规格"):
        service_manager.install_launchd_service(spec)


@pytest.mark.unit
def test_install_launchd_service_raises_on_missing_log_paths(tmp_path: Path) -> None:
    """验证 launchd spec 缺少日志路径时 install_launchd_service 抛出 ValueError。"""

    spec = service_manager.ServiceSpec(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "LaunchAgents" / "service.plist",
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3",),
        stdout_path=None,
        stderr_path=None,
    )

    with pytest.raises(ValueError, match="launchd service 需要 stdout_path / stderr_path"):
        service_manager.install_launchd_service(spec)


@pytest.mark.unit
def test_install_systemd_service_raises_on_non_systemd_spec(tmp_path: Path) -> None:
    """验证 install_systemd_service 对非 systemd 规格抛出 ValueError。"""

    spec = service_manager.ServiceSpec(
        backend="launchd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.plist",
        working_directory=tmp_path,
        program_arguments=("/usr/bin/python3",),
    )

    with pytest.raises(ValueError, match="install_systemd_service 仅接受 systemd 规格"):
        service_manager.install_systemd_service(spec)


@pytest.mark.unit
def test_build_launchctl_domain_target_raises_on_win32(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证在 win32 上 _build_launchctl_domain_target 抛出 RuntimeError。"""

    monkeypatch.setattr(service_manager.sys, "platform", "win32")

    with pytest.raises(RuntimeError, match="launchctl 仅在 macOS 上可用"):
        service_manager._build_launchctl_domain_target()


@pytest.mark.unit
def test_launchd_perror_lines_not_covered_elsewhere() -> None:
    """验证 extract_launchd_pid 能正确提取 pid。"""

    assert service_manager._extract_launchd_pid("pid = 999;") == 999


@pytest.mark.unit
def test_launchd_service_not_installed_status_fields(tmp_path: Path) -> None:
    """验证 launchd 未安装的 status 字段完整性。"""

    status = service_manager.query_launchd_service_status(
        label="com.dayu.wechat.test",
        plist_path=tmp_path / "nonexistent.plist",
    )

    assert status.backend == "launchd"
    assert status.installed is False
    assert status.loaded is False
    assert status.pid is None
    assert status.raw_output == ""


@pytest.mark.unit
def test_launchd_service_installed_but_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd 已安装但 launchctl 返回非零时状态为 installed 但 not loaded。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")

    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda _args, **_kw: subprocess.CompletedProcess(
            args=["launchctl"], returncode=1, stdout="", stderr="not found",
        ),
    )

    status = service_manager.query_launchd_service_status(
        label="com.dayu.wechat.test",
        plist_path=plist_path,
    )

    assert status.installed is True
    assert status.loaded is False
    assert "not found" in status.raw_output


@pytest.mark.unit
def test_systemd_service_not_installed_status_fields(tmp_path: Path) -> None:
    """验证 systemd 未安装的 status 字段完整性。"""

    status = service_manager.query_systemd_service_status(
        label="com.dayu.wechat.test",
        unit_path=tmp_path / "nonexistent.service",
    )

    assert status.backend == "systemd"
    assert status.installed is False
    assert status.loaded is False


@pytest.mark.unit
def test_systemd_service_installed_but_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 systemd 已安装但 systemctl 返回非零时状态为 installed 但 not loaded。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")

    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda _args, **_kw: subprocess.CompletedProcess(
            args=["systemctl", "--user"], returncode=1, stdout="", stderr="unit not found",
        ),
    )

    status = service_manager.query_systemd_service_status(
        label="com.dayu.wechat.test",
        unit_path=unit_path,
    )

    assert status.installed is True
    assert status.loaded is False
    assert "unit not found" in status.raw_output


@pytest.mark.unit
def test_is_service_running_systemd_loaded_without_pid(tmp_path: Path) -> None:
    """验证 systemd loaded 无 pid 时仍视为运行中。"""

    status = service_manager.ServiceStatus(
        backend="systemd",
        label="com.dayu.wechat.test",
        definition_path=tmp_path / "service.service",
        installed=True,
        loaded=True,
        pid=None,
    )

    assert service_manager.is_service_running(status) is True


@pytest.mark.unit
def test_launchd_start_service_bootstraps_when_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd service 在未加载时执行 bootstrap 启动。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=False,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.start_launchd_service(label="com.dayu.wechat.test", plist_path=plist_path)

    assert len(command_calls) == 1
    assert command_calls[0][0][0] == "bootstrap"


@pytest.mark.unit
def test_launchd_restart_service_bootstraps_when_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd service restart 在未加载时执行 bootstrap。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=False,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.restart_launchd_service(label="com.dayu.wechat.test", plist_path=plist_path)

    assert len(command_calls) == 1
    assert command_calls[0][0][0] == "bootstrap"


@pytest.mark.unit
def test_launchd_start_service_kickstart_when_loaded_without_pid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd 已加载但无 pid 时执行 kickstart。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=None,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    service_manager.start_launchd_service(label="com.dayu.wechat.test", plist_path=plist_path)

    assert command_calls == [
        (("kickstart", service_manager._build_launchctl_service_target("com.dayu.wechat.test")), True),
    ]


@pytest.mark.unit
def test_stop_launchd_service_returns_false_when_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd 未加载时 stop 返回 False。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=False,
        ),
    )

    assert service_manager.stop_launchd_service(label="com.dayu.wechat.test", plist_path=plist_path) is False


@pytest.mark.unit
def test_stop_launchd_service_skips_sigterm_when_no_pid(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 launchd 已加载但无 pid 时跳过 SIGTERM 直接 bootout。"""

    plist_path = tmp_path / "service.plist"
    plist_path.write_text("plist", encoding="utf-8")
    command_calls: list[tuple[tuple[str, ...], bool]] = []

    monkeypatch.setattr(
        service_manager,
        "query_launchd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="launchd",
            label="com.dayu.wechat.test",
            definition_path=plist_path,
            installed=True,
            loaded=True,
            pid=None,
        ),
    )
    monkeypatch.setattr(
        service_manager,
        "_run_launchctl",
        lambda arguments, *, check: command_calls.append((tuple(arguments), check))
        or subprocess.CompletedProcess(args=["launchctl", *arguments], returncode=0, stdout="", stderr=""),
    )

    stopped = service_manager.stop_launchd_service(label="com.dayu.wechat.test", plist_path=plist_path)

    assert stopped is True
    assert command_calls == [
        (("bootout", service_manager._build_launchctl_domain_target(), str(plist_path.resolve())), True),
    ]


@pytest.mark.unit
def test_stop_systemd_service_returns_false_when_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 systemd 未加载时 stop 返回 False。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")

    monkeypatch.setattr(
        service_manager,
        "query_systemd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="systemd",
            label="com.dayu.wechat.test",
            definition_path=unit_path,
            installed=True,
            loaded=False,
        ),
    )

    assert service_manager.stop_systemd_service(label="com.dayu.wechat.test", unit_path=unit_path) is False


@pytest.mark.unit
def test_restart_systemd_service_starts_when_not_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """验证 systemd 未加载时 restart 执行 start。"""

    unit_path = tmp_path / "service.service"
    unit_path.write_text("[Service]\n", encoding="utf-8")
    command_calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        service_manager,
        "_run_systemctl_user",
        lambda arguments, *, check: command_calls.append(tuple(arguments))
        or subprocess.CompletedProcess(args=["systemctl", "--user", *arguments], returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(
        service_manager,
        "query_systemd_service_status",
        lambda **_kw: service_manager.ServiceStatus(
            backend="systemd",
            label="com.dayu.wechat.test",
            definition_path=unit_path,
            installed=True,
            loaded=False,
        ),
    )

    service_manager.restart_systemd_service(label="com.dayu.wechat.test", unit_path=unit_path)

    assert command_calls == [
        ("daemon-reload",),
        ("start", "com.dayu.wechat.test.service"),
    ]


@pytest.mark.unit
def test_launchd_service_start_raises_on_missing_plist(tmp_path: Path) -> None:
    """验证 plist 不存在时 start_launchd_service 抛出 FileNotFoundError。"""

    with pytest.raises(FileNotFoundError, match="launchd plist 不存在"):
        service_manager.start_launchd_service(
            label="com.dayu.wechat.test",
            plist_path=tmp_path / "missing.plist",
        )


@pytest.mark.unit
def test_launchd_service_restart_raises_on_missing_plist(tmp_path: Path) -> None:
    """验证 plist 不存在时 restart_launchd_service 抛出 FileNotFoundError。"""

    with pytest.raises(FileNotFoundError, match="launchd plist 不存在"):
        service_manager.restart_launchd_service(
            label="com.dayu.wechat.test",
            plist_path=tmp_path / "missing.plist",
        )


@pytest.mark.unit
def test_systemd_service_start_raises_on_missing_unit(tmp_path: Path) -> None:
    """验证 unit 不存在时 start_systemd_service 抛出 FileNotFoundError。"""

    with pytest.raises(FileNotFoundError, match="systemd unit 不存在"):
        service_manager.start_systemd_service(
            label="com.dayu.wechat.test",
            unit_path=tmp_path / "missing.service",
        )


@pytest.mark.unit
def test_systemd_service_restart_raises_on_missing_unit(tmp_path: Path) -> None:
    """验证 unit 不存在时 restart_systemd_service 抛出 FileNotFoundError。"""

    with pytest.raises(FileNotFoundError, match="systemd unit 不存在"):
        service_manager.restart_systemd_service(
            label="com.dayu.wechat.test",
            unit_path=tmp_path / "missing.service",
        )


@pytest.mark.unit
def test_resolve_launch_agent_plist_path_raises_on_empty_label() -> None:
    """验证空 label 时 resolve_launch_agent_plist_path 抛出 ValueError。"""

    with pytest.raises(ValueError, match="label 不能为空"):
        service_manager.resolve_launch_agent_plist_path("")


@pytest.mark.unit
def test_resolve_systemd_user_unit_path_raises_on_empty_label() -> None:
    """验证空 label 时 resolve_systemd_user_unit_path 抛出 ValueError。"""

    with pytest.raises(ValueError, match="label 不能为空"):
        service_manager.resolve_systemd_user_unit_path("")
# P2：完整正常入口，只有最底层passwd、OS namespace和固定command runner为合成能力。

_P2_EPOCH = "a" * 64
_P2_DEADLINE = 9_000_000_000


class _P2Cancel:
    """合成取消令牌。"""

    cancelled = False
    broken = False

    def raise_if_cancelled(self) -> None:
        """无参数；正常无返回；显式取消或故障抛合成异常。"""
        if self.broken:
            raise RuntimeError("synthetic")
        if self.cancelled:
            raise OfficialLauncherEvidenceError(
                code=OfficialLauncherEvidenceErrorCodeV1.CANCELLED, detail_code="TOKEN_CANCELLED"
            )


class _P2Clock:
    """测试同代时钟，不看当前系统时间。"""

    now = 1
    epoch = _P2_EPOCH
    broken = False

    def monotonic_epoch_identity_sha256(self) -> str:
        """无参数；返回合成代；坏能力抛RuntimeError。"""
        if self.broken:
            raise RuntimeError("synthetic")
        return self.epoch

    def now_monotonic_ns(self) -> int:
        """无参数；返回合成时间；无异常。"""
        return self.now

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1
    ) -> None:
        """参数为目标/令牌；推进合成时间；取消会抛错。"""
        cancellation.raise_if_cancelled()
        self.now = target_monotonic_ns


def _p2_stat(info: os.stat_result, uid: int, gid: int) -> os.stat_result:
    """参数为owned文件stat/合成owner；返回标准stat_result；无异常。"""
    values = list(info)
    values[4], values[5] = uid, gid
    return os.stat_result(
        values, {"st_atime_ns": info.st_atime_ns, "st_mtime_ns": info.st_mtime_ns, "st_ctime_ns": info.st_ctime_ns}
    )


def _p2_identity(path: Path) -> p2_process.OfficialLauncherProbeFileIdentityV1:
    """参数为合成原生tool路径；返回明确synthetic身份；无外部读。"""
    return p2_process.OfficialLauncherProbeFileIdentityV1(
        path=path,
        st_dev=7,
        st_ino=8,
        uid=0,
        gid=0,
        mode=0o555,
        nlink=1,
        size=4,
        mtime_ns=1,
        ctime_ns=1,
        file_sha256=hashlib.sha256(b"fake").hexdigest(),
    )


@dataclass
class _P2World:
    """仅测试owner创建的目录、manager文本和控制能力。"""

    home: Path
    roots: tuple[Path, ...]
    clock: _P2Clock
    cancel: _P2Cancel
    family: Literal["MACOS", "LINUX"]
    outputs: dict[tuple[str, str | None], str]
    calls: list[tuple[str, str | None]]
    failures: dict[tuple[str, str | None], tuple[int, bytes]]
    mutate: Callable[[str, str | None, int], None] | None = None

    def context(self) -> service_manager.OfficialLauncherManagerContextV1:
        """无参数；返回同代上下文；无I/O。"""
        return service_manager.OfficialLauncherManagerContextV1(
            os_family=self.family,
            expected_uid=os.getuid(),
            expected_gid=os.getgid(),
            expected_monotonic_epoch_identity_sha256=_P2_EPOCH,
            monotonic_clock=self.clock,
        )

    def run(
        self,
        *,
        request: p2_process.OfficialLauncherManagerProbeRequestV1,
        deadline_monotonic_ns: int,
        monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
        cancellation: HostStoreQuiescenceCancellationV1,
    ) -> p2_process.OfficialLauncherManagerProbeOutputV1:
        """参数为生产固定请求/预算；返回合成底层输出；未知调用直接失败。"""
        assert deadline_monotonic_ns == _P2_DEADLINE
        assert monotonic_clock is self.clock and cancellation is self.cancel
        key = (request.operation, request.unit_name)
        self.calls.append(key)
        if self.mutate:
            self.mutate(*key, self.calls.count(key))
        assert key in self.outputs, key
        stdout = self.outputs[key].encode("utf-8")
        rc, stderr = self.failures.get(key, (0, b""))
        path = (
            Path("/bin/launchctl")
            if request.operation.startswith("MAC_")
            else Path("/usr/bin/systemd-analyze" if request.operation == "LINUX_UNIT_PATHS" else "/usr/bin/systemctl")
        )
        return p2_process.OfficialLauncherManagerProbeOutputV1(
            operation=request.operation,
            executable=_p2_identity(path),
            argv=(str(path), request.operation, request.unit_name or "-"),
            returncode=rc,
            stdout=stdout,
            stderr=stderr,
            stdout_sha256=hashlib.sha256(stdout).hexdigest(),
            stderr_sha256=hashlib.sha256(stderr).hexdigest(),
            owned_process_group_empty=True,
        )

    def observe(self) -> service_manager.OfficialLauncherManagerObservationV1:
        """无参数；走真实public入口；所有typed失败原样抛出。"""
        return service_manager.observe_official_launcher_manager_v1(
            context=self.context(), deadline_monotonic_ns=_P2_DEADLINE, cancellation=self.cancel
        )


def _p2_namespace(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """参数为owned home；仅映射固定系统槽到owned树；保留生产heldFD/检查不被替换。"""
    fake = home / "synthetic-system"
    for name in ("usr/bin", "bin", "Library/LaunchAgents", "System/Library/LaunchAgents"):
        (fake / name).mkdir(parents=True, exist_ok=True)
    system_inodes: set[tuple[int, int]] = set()
    for name in ("usr/bin/python3", "usr/bin/true", "usr/bin/false", "bin/sleep"):
        path = fake / name
        path.write_bytes(b"\xcf\xfa\xed\xfe" + b"synthetic-only")
        path.chmod(0o500)
        i = path.stat()
        system_inodes.add((i.st_dev, i.st_ino))
    for name in ("Library", "Library/LaunchAgents", "System", "System/Library", "System/Library/LaunchAgents"):
        i = (fake / name).stat()
        system_inodes.add((i.st_dev, i.st_ino))
    root_info = os.stat("/")
    original_open, original_stat, original_fstat = os.open, os.stat, os.fstat

    def mapped(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes], parent: int | None
    ) -> str | bytes | os.PathLike[str] | os.PathLike[bytes]:
        """参数为底层路径和FD；仅映射根下三个系统槽；返回映射路径。"""
        if parent is not None and str(path) in ("usr", "bin", "Library", "System"):
            info = original_fstat(parent)
            if (info.st_dev, info.st_ino) == (root_info.st_dev, root_info.st_ino):
                return fake / str(path)
        return path

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """底层open只映射synthetic系统槽；返回真实owned FD；OS错误原样。"""
        return original_open(mapped(path, dir_fd), flags, mode, dir_fd=dir_fd)

    def stat_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes] | int,
        *,
        dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> os.stat_result:
        """底层stat只注入明确合成owner；返回标准stat；OS错误原样。"""
        selected = path if isinstance(path, int) else mapped(path, dir_fd)
        info = original_stat(selected, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        return _p2_stat(info, 0, 0) if (info.st_dev, info.st_ino) in system_inodes else info

    def fstat_file(fd: int) -> os.stat_result:
        """底层fstat只注入同一synthetic owner；返回标准stat；OS错误原样。"""
        info = original_fstat(fd)
        return _p2_stat(info, 0, 0) if (info.st_dev, info.st_ino) in system_inodes else info

    monkeypatch.setattr(os, "open", open_file)
    monkeypatch.setattr(os, "stat", stat_file)
    monkeypatch.setattr(os, "fstat", fstat_file)


@pytest.fixture
def p2_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _P2World:
    """只提供owned sources和fake command能力；返回完整world；无真实manager查询。"""
    home = tmp_path.resolve() / "home"
    home.mkdir(mode=0o700)
    roots = (home / "units", home / "second-units")
    for root in (*roots, home / "Library/LaunchAgents"):
        root.mkdir(parents=True, mode=0o700)
    _p2_namespace(monkeypatch, home)
    monkeypatch.setattr(
        pwd,
        "getpwuid",
        lambda uid: pwd.struct_passwd(("synthetic", "x", uid, os.getgid(), "", str(home), "/bin/false")),
    )
    world = _P2World(
        home,
        roots,
        _P2Clock(),
        _P2Cancel(),
        "LINUX",
        {
            ("LINUX_MANAGER_ENV", None): "",
            ("LINUX_UNIT_PATHS", None): "".join(str(p) + "\n" for p in roots),
            ("LINUX_UNIT_FILES", None): "",
            ("LINUX_LOADED_UNITS", None): "",
            ("MAC_GUI_PRINT", None): f"gui/{os.getuid()} = {{\nservices = {{\n}}\n}}\n",
            ("MAC_GUI_DISABLED", None): "disabled services = {\n}\n",
        },
        [],
        {},
    )
    monkeypatch.setattr(p2_process, "run_official_launcher_manager_probe_v1", world.run)
    return world


def _p2_args(world: _P2World, label: str = "alpha", module: str = "dayu.wechat") -> tuple[str, ...]:
    """参数为owned world/身份；返回原合成argv；无I/O。"""
    return ("/usr/bin/python3", "-m", module, "run", "--base", str(world.home / "workspace"), "--label", label)


def _p2_definition(world: _P2World, name: str, args: tuple[str, ...], root: Path | None = None) -> Path:
    """参数为owned根/原argv；创建当前renderer合法定义；返回路径；文件错误原样。"""
    root = root or (world.home / "Library/LaunchAgents" if world.family == "MACOS" else world.roots[0])
    suffix = ".plist" if world.family == "MACOS" else ".service"
    path = root / (name if name.endswith(suffix) else name + suffix)
    spec = service_manager.ServiceSpec(
        backend="launchd" if world.family == "MACOS" else "systemd",
        label=name,
        definition_path=path,
        working_directory=world.home,
        program_arguments=args,
        environment_variables=(("SYNTHETIC_ONLY", "safe"),),
        stdout_path=world.home / "stdout",
        stderr_path=world.home / "stderr",
    )
    if world.family == "MACOS":
        path.write_bytes(
            plistlib.dumps(
                {
                    "Label": name,
                    "ProgramArguments": list(args),
                    "WorkingDirectory": str(world.home),
                    "RunAtLoad": True,
                    "StandardOutPath": str(world.home / "stdout"),
                    "StandardErrorPath": str(world.home / "stderr"),
                    "ProcessType": "Background",
                    "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", "SYNTHETIC_ONLY": "safe"},
                }
            )
        )
    else:
        path.write_text(service_manager._render_systemd_unit(spec))
    return path


def _p2_show(
    world: _P2World, name: str, path: Path, args: tuple[str, ...], *, state: str = "running", pid: int = 123
) -> None:
    """参数为合成manager字段；设置完整native fixture；无系统查询。"""
    if world.family == "MACOS":
        world.outputs[("MAC_SERVICE_PRINT", name)] = (
            f"gui/{os.getuid()}/{name} = {{\npath = {path}\nstate = {state}\nprogram = {args[0]}\narguments = {{\n"
            + "\n".join(args)
            + f"\n}}\nworking directory = {world.home}\npid = {pid}\n}}\n"
        )
        rows = "".join(f"{pid} - {n}\n" for op, n in world.outputs if op == "MAC_SERVICE_PRINT" and n is not None)
        world.outputs[("MAC_GUI_PRINT", None)] = f"gui/{os.getuid()} = {{\nservices = {{\n{rows}}}\n}}\n"
    else:
        import shlex

        executable = (
            "{ path="
            + args[0]
            + " ; argv[]="
            + shlex.join(args)
            + f" ; ignore_errors=no ; start_time=[n/a] ; stop_time=[n/a] ; pid={pid} ; code=(null) ; status=0/0 }}"
        )
        world.outputs[("LINUX_SERVICE_SHOW", name)] = "\n".join(
            (
                f"Id={name}",
                f"Names={name}",
                "LoadState=loaded",
                "ActiveState=active" if pid else "ActiveState=inactive",
                f"SubState={state}",
                f"MainPID={pid}",
                f"FragmentPath={path}",
                "DropInPaths=",
                "UnitFileState=disabled",
                f"ExecStart={executable}",
                "",
            )
        )
        names = [n for op, n in world.outputs if op == "LINUX_SERVICE_SHOW" and n is not None]
        world.outputs[("LINUX_UNIT_FILES", None)] = "".join(n + " disabled enabled\n" for n in sorted(names))
        world.outputs[("LINUX_LOADED_UNITS", None)] = "".join(
            n + f" loaded {'active' if pid else 'inactive'} {state} Synthetic\n" for n in sorted(names)
        )


@pytest.mark.parametrize("family", ["LINUX", "MACOS"])
def test_p2_complete_empty_roots(p2_world: _P2World, family: Literal["LINUX", "MACOS"]) -> None:
    """完整空来源正常成功，记录所有根而不触发任何真实manager。"""
    p2_world.family = family
    result = p2_world.observe()
    assert not result.candidates and not result.units
    assert len(result.roots) == (3 if family == "MACOS" else 2)
    assert len(result.probes) == (4 if family == "MACOS" else 8)


@pytest.mark.parametrize("family", ["LINUX", "MACOS"])
def test_p2_real_entry_mixed_domain(
    p2_world: _P2World, monkeypatch: pytest.MonkeyPatch, family: Literal["LINUX", "MACOS"]
) -> None:
    """M1真实入口同图保留WeChat及两个NON_DAYU，不用P1筛空catalog。"""
    p2_world.family = family
    for name, args in [
        ("com.dayu.wechat.alpha", _p2_args(p2_world)),
        ("unrelated", ("/usr/bin/python3", "-m", "unrelated.synthetic.module", "run")),
        ("native", ("/usr/bin/true",)),
    ]:
        path = _p2_definition(p2_world, name, args)
        _p2_show(p2_world, path.stem if family == "MACOS" else path.name, path, args)
    original = service_manager.parse_installed_wechat_runtime_identity_v1
    calls: list[tuple[str, ...]] = []

    def parse(
        *, program_arguments: tuple[str, ...], working_directory: Path | None
    ) -> WechatInstalledRuntimeIdentityV1:
        """记录真实P1调用，参数原样传给唯一parser；返回typed身份或原异常。"""
        calls.append(program_arguments)
        return original(program_arguments=program_arguments, working_directory=working_directory)

    monkeypatch.setattr(service_manager, "parse_installed_wechat_runtime_identity_v1", parse)
    result = p2_world.observe()
    assert [c.disposition for c in result.candidates].count("NON_DAYU") == 2
    assert len(result.units) == 1 and result.units[0].active_state == "RUNNING"
    assert calls == [_p2_args(p2_world)]
    assert len(set(c.classification_evidence_sha256 for c in result.candidates)) == 3


@pytest.mark.parametrize("disabled", [True, False, None])
def test_p2_unloaded_disabled_no_failure_print(p2_world: _P2World, disabled: bool | None) -> None:
    """M2三分支均不对未加载target发预期失败print。"""
    p2_world.family = "MACOS"
    _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    if disabled is not None:
        p2_world.outputs[("MAC_GUI_DISABLED", None)] = (
            f"disabled services = {{\ncom.dayu.wechat.alpha => {str(disabled).lower()}\n}}\n"
        )
    result = p2_world.observe()
    unit = result.units[0]
    assert (unit.load_state, unit.active_state, unit.main_pid, unit.disabled) == (
        "UNLOADED",
        "STOPPED",
        None,
        disabled is True,
    )
    assert all(op != "MAC_SERVICE_PRINT" for op, _ in p2_world.calls)


def test_p2_custom_root_is_held_after_origin_before_scan(p2_world: _P2World, monkeypatch: pytest.MonkeyPatch) -> None:
    """M3三默认根无目标，前置query真实导出唯一custom根再扫描。"""
    p2_world.family = "MACOS"
    custom = p2_world.home / "custom"
    custom.mkdir()
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args, custom)
    _p2_show(p2_world, path.stem, path, args)
    original = os.listdir

    def names(fd: int) -> list[str]:
        """底层listdir前验证已经执行origin query；返回真实owned名字；OS错误原样。"""
        assert ("MAC_SERVICE_PRINT", path.stem) in p2_world.calls
        return original(fd)

    monkeypatch.setattr(os, "listdir", names)
    result = p2_world.observe()
    assert result.roots[-1].path == custom
    assert result.roots[-1].source_operation == "MAC_SERVICE_PRINT"
    assert len([p for p in result.probes if p.operation == "MAC_SERVICE_PRINT"]) == 2


@pytest.mark.parametrize("family", ["LINUX", "MACOS"])
@pytest.mark.parametrize("freeform", ["x" * 4097, "e\u0301 with spaces", "two words"])
def test_p2_renderer_freeform_unchanged(p2_world: _P2World, family: Literal["LINUX", "MACOS"], freeform: str) -> None:
    """旧renderer合法长/NFD原词被真实P1保留，既非NFC改写也非截断。"""
    p2_world.family = family
    args = (*_p2_args(p2_world), "--fallback-prompt", freeform)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    _p2_show(p2_world, path.stem if family == "MACOS" else path.name, path, args)
    result = p2_world.observe()
    identity = result.candidates[0].runtime_identity
    assert identity is not None and identity.program_arguments[-1] == freeform


@pytest.mark.parametrize("family", ["MACOS", "LINUX"])
@pytest.mark.parametrize("kind", ["wrapper", "unknown-native", "bad-option", "bad-base", "relative-exe"])
def test_p2_unknown_definition_is_never_empty_success(
    p2_world: _P2World, family: Literal["LINUX", "MACOS"], kind: str
) -> None:
    """未知间接启动和坏WeChat保持来源错误，不以非prefix/MODULE_INVALID过滤。"""
    p2_world.family = family
    args = _p2_args(p2_world)
    if kind == "wrapper":
        args = ("/usr/bin/env", *args)
    elif kind == "unknown-native":
        args = ("/unverified/native", "synthetic")
    elif kind == "bad-option":
        args = (*args, "--unknown-flag")
    elif kind == "bad-base":
        args = (*args[:5], "relative-base", *args[6:])
    else:
        args = ("relative-python", *args[1:])
    _p2_definition(p2_world, "nonprefix", args)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.candidates and all(c.disposition != "NON_DAYU" for c in error.value.candidates)
    assert "synthetic" not in str(error.value)


@pytest.mark.parametrize(
    "kind", ["symlink", "directory", "hardlink", "unsafe-mode", "malformed", "duplicate", "binary", "oversize"]
)
def test_p2_unsafe_candidates_preserve_evidence(p2_world: _P2World, kind: str) -> None:
    """坏文件不被legacy reader吞掉，越预算也保留候选路径。"""
    p2_world.family = "MACOS"
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    if kind == "symlink":
        path.unlink()
        path.symlink_to(p2_world.home / "absent")
    elif kind == "directory":
        path.unlink()
        path.mkdir()
    elif kind == "hardlink":
        os.link(path, path.with_suffix(".alias"))
    elif kind == "unsafe-mode":
        path.chmod(0o666)
    elif kind == "malformed":
        path.write_bytes(b"<plist>unterminated")
    elif kind == "duplicate":
        path.write_bytes(
            path.read_bytes().replace(
                b"<key>Label</key>", b"<key>Label</key><string>duplicate</string><key>Label</key>", 1
            )
        )
    elif kind == "binary":
        path.write_bytes(
            plistlib.dumps({"Label": path.stem, "ProgramArguments": list(_p2_args(p2_world))}, fmt=plistlib.FMT_BINARY)
        )
    else:
        path.write_bytes(b" " * ((1 << 20) + 1))
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert any(c.path == path and c.disposition not in ("VALID", "NON_DAYU") for c in error.value.candidates)


@pytest.mark.parametrize(
    "mutation",
    [
        "Id=other.service",
        "Names=other.service",
        "MainPID=-1",
        "MainPID=true",
        "LoadState=error",
        "ActiveState=activating",
        "SubState=failed",
        "DropInPaths=/unverified/override.conf",
        "UnitFileState=enabled",
        "FragmentPath=/other/source.service",
    ],
)
def test_p2_systemd_hostile_properties(p2_world: _P2World, mutation: str) -> None:
    """完整入口拒绝native source/状态/argv与实际定义不一致。"""
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    _p2_show(p2_world, path.name, path, args)
    key = mutation.partition("=")[0]
    raw = p2_world.outputs[("LINUX_SERVICE_SHOW", path.name)]
    p2_world.outputs[("LINUX_SERVICE_SHOW", path.name)] = "\n".join(
        mutation if line.startswith(key + "=") else line for line in raw.split("\n")
    )
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        p2_world.observe()


@pytest.mark.parametrize(
    "mutation", ["duplicate", "missing", "extra", "exec-ambiguous", "bad-argv", "nonzero", "stderr"]
)
def test_p2_systemd_unknown_output(p2_world: _P2World, mutation: str) -> None:
    """source parser必须消费精确closed输出，权限/警告不得作absence。"""
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    _p2_show(p2_world, path.name, path, _p2_args(p2_world))
    key = ("LINUX_SERVICE_SHOW", path.name)
    raw = p2_world.outputs[key]
    if mutation == "duplicate":
        raw += "MainPID=123\n"
    elif mutation == "missing":
        raw = raw.replace("MainPID=123\n", "")
    elif mutation == "extra":
        raw += "Unexpected=value\n"
    elif mutation == "exec-ambiguous":
        raw = raw.replace(" ; pid=123", " ; pid=123 ; foreign=unknown")
    elif mutation == "bad-argv":
        raw = raw.replace("argv[]=/usr/bin/python3", "argv[]=/other/python")
    elif mutation == "nonzero":
        p2_world.failures[key] = (1, b"")
    else:
        p2_world.failures[key] = (0, b"synthetic warning")
    p2_world.outputs[key] = raw
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        p2_world.observe()


@pytest.mark.parametrize(
    "operation,text",
    [
        ("LINUX_MANAGER_ENV", "X=one\nX=two\n"),
        ("LINUX_MANAGER_ENV", "not an assignment\n"),
        ("LINUX_MANAGER_ENV", "XDG_RUNTIME_DIR=/wrong\n"),
        ("LINUX_MANAGER_ENV", "DBUS_SESSION_BUS_ADDRESS=wrong\n"),
        ("LINUX_MANAGER_ENV", "XDG_CONFIG_HOME=/bad/../slot\n"),
        ("LINUX_UNIT_PATHS", "/one\n/one\n"),
        ("LINUX_UNIT_PATHS", "/raw//alias\n"),
        ("LINUX_UNIT_PATHS", ""),
        ("LINUX_UNIT_FILES", "bad/name.service disabled\n"),
        ("LINUX_UNIT_FILES", "one.service invalid\n"),
        ("LINUX_UNIT_FILES", "one.service disabled invalid\n"),
        ("LINUX_UNIT_FILES", "1 unit files listed.\n"),
        ("LINUX_LOADED_UNITS", "one.service loaded active running\n"),
        ("LINUX_LOADED_UNITS", "one.service unknown active running desc\n"),
    ],
)
def test_p2_complete_catalog_cannot_be_partial(p2_world: _P2World, operation: str, text: str) -> None:
    """目录精确grammar/原路径词法错误不回退默认搜索根。"""
    p2_world.outputs[(operation, None)] = text
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        p2_world.observe()


@pytest.mark.parametrize(
    "kind",
    [
        "gui-duplicate",
        "gui-missing",
        "count",
        "status",
        "unknown",
        "disabled-duplicate",
        "disabled-unknown",
        "disabled-only",
    ],
)
def test_p2_mac_closed_catalog_and_disabled(p2_world: _P2World, kind: str) -> None:
    """mac目录/disabled未知和孤立disabled保守失败，不调用预期失败print猜path。"""
    p2_world.family = "MACOS"
    if kind.startswith("gui") or kind in ("count", "status", "unknown"):
        rows = "0 - unit\n"
        extra = ""
        if kind == "gui-duplicate":
            rows *= 2
        if kind == "gui-missing":
            p2_world.outputs[("MAC_GUI_PRINT", None)] = f"gui/{os.getuid()} = {{\n}}\n"
        else:
            if kind == "count":
                extra = "service count = 2\n"
            if kind == "status":
                rows = "0 unknown unit\n"
            if kind == "unknown":
                extra = "unknown = value\n"
            p2_world.outputs[("MAC_GUI_PRINT", None)] = f"gui/{os.getuid()} = {{\n{extra}services = {{\n{rows}}}\n}}\n"
    else:
        row = "unit => true\n"
        if kind == "disabled-duplicate":
            row *= 2
        if kind == "disabled-unknown":
            row = "unit => maybe\n"
        p2_world.outputs[("MAC_GUI_DISABLED", None)] = "disabled services = {\n" + row + "}\n"
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        p2_world.observe()
    assert not any(op == "MAC_SERVICE_PRINT" for op, _ in p2_world.calls)


@pytest.mark.parametrize("kind", ["pid", "path", "args", "state", "unknown", "nonzero"])
def test_p2_mac_loaded_source_never_falls_back(p2_world: _P2World, kind: str) -> None:
    """loaded声明与前置单位读取矛盾时失败，不从默认根推STOPPED。"""
    p2_world.family = "MACOS"
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    _p2_show(p2_world, path.stem, path, args)
    key = ("MAC_SERVICE_PRINT", path.stem)
    raw = p2_world.outputs[key]
    if kind == "pid":
        raw = raw.replace("pid = 123", "pid = 124")
    elif kind == "path":
        raw = raw.replace(f"path = {path}", "path = /unknown/definition.plist")
    elif kind == "args":
        raw = raw.replace("--label\nalpha", "--label\nother")
    elif kind == "state":
        raw = raw.replace("state = running", "state = waiting")
    elif kind == "unknown":
        raw = raw.replace("state = running", "unknown = value\nstate = running")
    else:
        p2_world.failures[key] = (2, b"synthetic unavailable")
    p2_world.outputs[key] = raw
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        p2_world.observe()


@pytest.mark.parametrize("kind", ["catalog", "path", "bytes", "names", "root", "definition"])
def test_p2_final_recheck_detects_all_source_changes(p2_world: _P2World, kind: str) -> None:
    """最终集合、path、文件内容、root和candidate漂移均不能返回成功。"""
    p2_world.family = "MACOS"
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    _p2_show(p2_world, path.stem, path, args)

    def change(operation: str, name: str | None, count: int) -> None:
        """只在最终合成query时改变测试owner数据；无系统副作用。"""
        if operation != "MAC_GUI_PRINT" or count != 2:
            return
        if kind == "catalog":
            p2_world.outputs[(operation, name)] = f"gui/{os.getuid()} = {{\nservices = {{\n}}\n}}\n"
        elif kind == "path":
            p2_world.outputs[("MAC_SERVICE_PRINT", path.stem)] = p2_world.outputs[
                ("MAC_SERVICE_PRINT", path.stem)
            ].replace(str(path), str(path.with_name("new.plist")))
        elif kind == "bytes":
            path.write_bytes(path.read_bytes().replace(b"Background", b"Synthetic!"))
        elif kind == "names":
            (path.parent / "new.plist").write_bytes(b"synthetic")
        elif kind == "root":
            path.parent.rename(path.parent.with_name("moved"))
        else:
            path.unlink()

    p2_world.mutate = change
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code in ("CATALOG_DRIFT", "ROOT_DRIFT", "ROOT_UNREADABLE")


@pytest.mark.parametrize("kind", ["cancel", "control", "clock", "epoch", "deadline"])
def test_p2_control_failure_at_real_phase(p2_world: _P2World, kind: str) -> None:
    """前置query返回后再坏控制能力，绝对预算/代不能重置或迟到成功。"""

    def change(operation: str, name: str | None, count: int) -> None:
        """合成底层阶段改变控制能力；不替换被测正常入口。"""
        del operation, name, count
        if kind == "cancel":
            p2_world.cancel.cancelled = True
        elif kind == "control":
            p2_world.cancel.broken = True
        elif kind == "clock":
            p2_world.clock.broken = True
        elif kind == "epoch":
            p2_world.clock.epoch = "b" * 64
        else:
            p2_world.clock.now = _P2_DEADLINE

    p2_world.mutate = change
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert (
        error.value.detail_code
        == {
            "cancel": "CANCELLED",
            "control": "CONTROL_FAILED",
            "clock": "CLOCK_INVALID",
            "epoch": "CLOCK_EPOCH_DRIFT",
            "deadline": "DEADLINE_EXCEEDED",
        }[kind]
    )


def test_p2_mid_scan_cancel_keeps_previously_observed_rows(p2_world: _P2World, monkeypatch: pytest.MonkeyPatch) -> None:
    """在第二个文件真实open后取消，先前候选仍在typed error中。"""
    p2_world.family = "MACOS"
    _p2_definition(p2_world, "com.dayu.wechat.a", _p2_args(p2_world, "a"))
    second = _p2_definition(p2_world, "com.dayu.wechat.b", _p2_args(p2_world, "b"))
    original = os.open

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """仅在测试owner第二定义open时取消；返回原始FD并保留真实清理。"""
        fd = original(path, flags, mode, dir_fd=dir_fd)
        if str(path) == second.name:
            p2_world.cancel.cancelled = True
        return fd

    monkeypatch.setattr(os, "open", open_file)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "CANCELLED"
    assert [c.label for c in error.value.candidates] == ["com.dayu.wechat.a"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("'two words' plain", ("two words", "plain")),
        ('"" value', ("", "value")),
        (r"a\sb \x41 \u00e9 \U0001f600", ("a b", "A", "é", "😀")),
    ],
)
def test_p2_independent_systemd_word_examples(text: str, expected: tuple[str, ...]) -> None:
    """独立语义样例，不以renderer和自写inverse循环充oracle。"""
    assert service_manager._m_lex_words(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "'unclosed",
        "prefix'quoted'",
        "'a'\"b\"",
        "trailing\\",
        r"\z",
        r"\x0",
        r"\u0000",
        r"\ud800",
        r"\U00110000",
        "raw\nnewline",
    ],
)
def test_p2_systemd_word_ambiguity_fails(text: str) -> None:
    """非native shell拼接、坏escape/control均不可静默当实际argv。"""
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
        service_manager._m_lex_words(text)


@pytest.mark.parametrize("state", ["inactive", "masked", "unloaded"])
def test_p2_systemd_valid_stopped_states(p2_world: _P2World, state: str) -> None:
    """完整static source与native stopped/not-found状态不等于uninstalled。"""
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    _p2_show(p2_world, path.name, path, args, state="dead", pid=0)
    key = ("LINUX_SERVICE_SHOW", path.name)
    text = p2_world.outputs[key]
    p2_world.outputs[("LINUX_LOADED_UNITS", None)] = path.name + " loaded inactive dead Synthetic\n"
    if state == "masked":
        text = text.replace("LoadState=loaded", "LoadState=masked").replace(
            "UnitFileState=disabled", "UnitFileState=masked"
        )
        p2_world.outputs[("LINUX_LOADED_UNITS", None)] = path.name + " masked inactive dead Synthetic\n"
        p2_world.outputs[("LINUX_UNIT_FILES", None)] = path.name + " masked enabled\n"
    elif state == "unloaded":
        text = text.replace("LoadState=loaded", "LoadState=not-found").replace(f"FragmentPath={path}", "FragmentPath=")
        text = "\n".join("ExecStart=" if line.startswith("ExecStart=") else line for line in text.split("\n"))
        p2_world.outputs[("LINUX_LOADED_UNITS", None)] = ""
        p2_world.outputs[("LINUX_UNIT_FILES", None)] = ""
    p2_world.outputs[key] = text
    result = p2_world.observe()
    assert result.units[0].active_state == "STOPPED" and result.units[0].main_pid is None
    assert result.units[0].load_state == {"inactive": "LOADED", "masked": "MASKED", "unloaded": "UNLOADED"}[state]


@pytest.mark.parametrize("family", ["MACOS", "LINUX"])
def test_p2_non_dayu_generic_state_does_not_enter_wechat_machine(
    p2_world: _P2World, family: Literal["MACOS", "LINUX"]
) -> None:
    """明确无关process的generic active/exited/failed不误走WeChat-only状态限制。"""
    p2_world.family = family
    args = ("/usr/bin/python3", "-m", "unrelated.synthetic.module", "run")
    path = _p2_definition(p2_world, "unrelated", args)
    _p2_show(p2_world, path.stem if family == "MACOS" else path.name, path, args, state="exited", pid=0)
    result = p2_world.observe()
    assert len(result.candidates) == 1 and result.candidates[0].disposition == "NON_DAYU"
    assert not result.units and result.probes


@pytest.mark.parametrize(
    "kind",
    ["duplicate-argv", "duplicate-section", "continuation", "duplicate-environment", "unknown-execution", "expansion"],
)
def test_p2_systemd_definition_hostile(p2_world: _P2World, kind: str) -> None:
    """重复/展开/未知执行层不允许用legacy最后值覆盖语义。"""
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    text = path.read_text()
    if kind == "duplicate-argv":
        text += "ExecStart=/bin/true\n"
    elif kind == "duplicate-section":
        text += "[Service]\nExecStart=/bin/true\n"
    elif kind == "continuation":
        text = text.replace("Type=simple", "Type=simple\\")
    elif kind == "duplicate-environment":
        text = text.replace(
            "Environment=PYTHONUNBUFFERED=1", "Environment=PYTHONUNBUFFERED=1\nEnvironment=PYTHONUNBUFFERED=2"
        )
    elif kind == "unknown-execution":
        text = text.replace("Type=simple", "ExecStartPre=/bin/true\nType=simple")
    else:
        text = text.replace("--base", "--base $EXPAND")
    path.write_text(text)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.candidates and all(c.disposition != "NON_DAYU" for c in error.value.candidates)


@pytest.mark.parametrize("kind", ["absent", "symlink", "wrong-kind", "permissions"])
def test_p2_roots_distinguish_absence_from_unsafe(p2_world: _P2World, kind: str) -> None:
    """只有双ENOENT允许ABSENT，其余root错误不会被筛成空来源。"""
    root = p2_world.roots[1]
    root.rmdir()
    if kind == "symlink":
        root.symlink_to(p2_world.roots[0], target_is_directory=True)
    elif kind == "wrong-kind":
        root.write_bytes(b"synthetic")
    elif kind == "permissions":
        root.mkdir(mode=0o777)
        root.chmod(0o777)
    if kind == "absent":
        result = p2_world.observe()
        assert result.roots[1].disposition == "ABSENT"
    else:
        with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1):
            p2_world.observe()


@pytest.mark.parametrize(
    "kind",
    [
        "ordinal",
        "root-metadata",
        "candidate-shape",
        "candidate-runtime",
        "unit-pid",
        "unit-state",
        "observation-roots",
        "observation-candidates",
    ],
)
def test_p2_public_dto_closed_shapes(p2_world: _P2World, kind: str) -> None:
    """公开对象不能表达partial成功/伪造NON_DAYU或矛盾状态。"""
    p2_world.family = "MACOS"
    _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    result = p2_world.observe()
    with pytest.raises(ValueError):
        if kind == "ordinal":
            replace(result.roots[0], ordinal=True)
        elif kind == "root-metadata":
            replace(result.roots[0], disposition="ABSENT")
        elif kind == "candidate-shape":
            replace(result.candidates[0], disposition="NON_DAYU")
        elif kind == "candidate-runtime":
            replace(result.candidates[0], runtime_identity=None)
        elif kind == "unit-pid":
            replace(result.units[0], active_state="RUNNING")
        elif kind == "unit-state":
            replace(result.units[0], load_state="foreign")
        elif kind == "observation-roots":
            replace(result, roots=(result.roots[0], result.roots[0]))
        else:
            replace(result, candidates=(result.candidates[0], result.candidates[0]))


_P2Json: TypeAlias = "str | int | bool | None | Sequence[_P2Json] | Mapping[str, _P2Json]"


def _p2_hash_json(domain: str, body: _P2Json) -> str:
    """独立stdlib oracle；参数为合成预像；返回SHA；编码错误原样抛出。"""
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(domain.encode("ascii") + b"\0" + struct.pack(">I", len(raw)) + raw).hexdigest()


def test_p2_generation_independent_preimage(p2_world: _P2World) -> None:
    """用独立JSON/word framing重算完整source generation，不调用任何生产hashhelper。"""
    p2_world.family = "MACOS"
    args = (*_p2_args(p2_world), "--fallback-prompt", "e\u0301" + "x" * 4097)
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", args)
    result = p2_world.observe()
    candidate = result.candidates[0]
    identity = candidate.file_identity
    runtime = candidate.runtime_identity
    assert identity is not None and runtime is not None
    digest = hashlib.sha256(struct.pack(">I", len(args)))
    for word in args:
        raw = word.encode("utf-8")
        digest.update(struct.pack(">I", len(raw)))
        digest.update(raw)
    words_digest = digest.hexdigest()
    file_body = asdict(identity)
    file_body["path"] = str(identity.path)
    assert identity.file_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    execution = {
        "program": args[0],
        "working_directory": str(p2_world.home),
        "arguments_sha256": words_digest,
        "execution_form": "DIRECT",
        "expansion_status": "RESOLVED",
    }
    evidence = {
        "verdict": "WECHAT",
        "basis": "WECHAT_DIRECT",
        "backend": "launchd",
        "label": candidate.label,
        "definition_file_sha256": identity.file_sha256,
        "definition_execution_sha256": _p2_hash_json("DAYU_F0_CORE_MANAGER_EXECUTION_V1", execution),
        "manager_execution_sha256": None,
        "executable_identity": None,
    }
    assert candidate.classification_evidence_sha256 == _p2_hash_json("DAYU_F0_CORE_MANAGER_CLASSIFICATION_V1", evidence)
    runtime_body = {
        "python_executable": str(runtime.python_executable),
        "workspace_root": str(runtime.workspace_root),
        "config_root": None,
        "instance_label": runtime.instance_label,
        "state_dir": str(runtime.state_dir),
        "program_arguments_sha256": words_digest,
    }
    candidate_body = {
        "root_ordinal": candidate.root_ordinal,
        "path": str(candidate.path),
        "backend": candidate.backend,
        "disposition": candidate.disposition,
        "file_identity": file_body,
        "label": candidate.label,
        "runtime_identity": runtime_body,
        "classification_basis": candidate.classification_basis,
        "classification_evidence_sha256": candidate.classification_evidence_sha256,
    }
    assert candidate.semantic_sha256 == _p2_hash_json(
        "DAYU_F0_CORE_MANAGER_OfficialLauncherDefinitionCandidate_V1", candidate_body
    )
    account = asdict(result.account)
    account["home"] = str(result.account.home)
    root_rows = []
    for root in result.roots:
        row = asdict(root)
        row["path"] = str(root.path)
        root_rows.append(row)
    unit_rows = []
    for unit in result.units:
        row = asdict(unit)
        row["definition_path"] = str(unit.definition_path)
        row["candidate_paths"] = [str(p) for p in unit.candidate_paths]
        unit_rows.append(row)
    probe_hashes = []
    for probe in result.probes:
        exe = asdict(probe.executable)
        exe["path"] = str(probe.executable.path)
        expected = _p2_hash_json(
            "DAYU_F0_CORE_MANAGER_PROBE_V1", {"operation": probe.operation, "executable": exe, "parsed_rows": []}
        )
        assert expected == probe.semantic_sha256
        probe_hashes.append(expected)
    complete_candidate = {**candidate_body, "semantic_sha256": candidate.semantic_sha256}
    preimage = {
        "account": account,
        "roots": root_rows,
        "candidates": [complete_candidate],
        "units": unit_rows,
        "probe_semantic_sha256": probe_hashes,
    }
    assert result.generation_sha256 == _p2_hash_json("DAYU_F0_CORE_MANAGER_OBSERVATION_V1", preimage)
    assert tuple(f.name for f in fields(service_manager.OfficialLauncherDefinitionCandidateV1)) == (
        "root_ordinal",
        "path",
        "backend",
        "disposition",
        "file_identity",
        "label",
        "runtime_identity",
        "classification_basis",
        "classification_evidence_sha256",
        "semantic_sha256",
    )


def test_p2_only_supported_diagnostic_changes_are_semantically_stable(p2_world: _P2World) -> None:
    """已支持diagnostic不打破generation；真正definition字节变化必须改变完整承诺。"""
    p2_world.family = "MACOS"
    path = _p2_definition(p2_world, "com.dayu.wechat.alpha", _p2_args(p2_world))
    before = p2_world.observe()
    key = ("MAC_GUI_PRINT", None)
    p2_world.outputs[key] = p2_world.outputs[key].replace("services = {", "active count = 2\nservices = {")
    diagnostic = p2_world.observe()
    assert before.generation_sha256 == diagnostic.generation_sha256
    assert before.probes[0].stdout_sha256 != diagnostic.probes[0].stdout_sha256
    path.write_bytes(path.read_bytes().replace(b"Background", b"Foreground"))
    after = p2_world.observe()
    assert after.generation_sha256 != before.generation_sha256


@pytest.mark.parametrize("fail_close", [False, True])
def test_p2_all_held_fds_close_even_when_close_reports_error(
    p2_world: _P2World, monkeypatch: pytest.MonkeyPatch, fail_close: bool
) -> None:
    """真实held资源在成功及close错误时都全部归零，不靠跳过异常完成。"""
    opened: set[int] = set()
    original_open, original_close = os.open, os.close
    failed = False

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """记录真实owned打开；原OS错误照抛。"""
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        opened.add(fd)
        return fd

    def close_file(fd: int) -> None:
        """先真实close再模拟一次报告错误，其余resource仍必须继续close。"""
        nonlocal failed
        original_close(fd)
        opened.discard(fd)
        if fail_close and not failed:
            failed = True
            raise OSError("synthetic close report")

    monkeypatch.setattr(os, "open", open_file)
    monkeypatch.setattr(os, "close", close_file)
    if fail_close:
        with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
            p2_world.observe()
        assert error.value.detail_code == "FD_CLOSE_FAILED"
    else:
        p2_world.observe()
    assert not opened


@pytest.fixture
def p2_fix_fd_guard(p2_world: _P2World, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """只跟踪本用例经os.open获得的owned FD；每个公开入口正反例退出后必须全部关闭。"""
    original_open, original_close = os.open, os.close
    opened: set[int] = set()

    def open_file(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        """仅登记本测试实际打开的FD，不枚举账户任何现有描述符。"""
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        opened.add(fd)
        return fd

    def close_file(fd: int) -> None:
        """关闭真实owned FD后移除登记；OS失败原样传播。"""
        original_close(fd)
        opened.discard(fd)

    monkeypatch.setattr(os, "open", open_file)
    monkeypatch.setattr(os, "close", close_file)
    yield
    assert not opened


@pytest.mark.parametrize("kind", ["origin", "drop-ins", "aliases", "file-state", "pid"])
def test_p2_fix_non_dayu_cannot_bypass_generic_evidence(p2_fix_fd_guard: None, p2_world: _P2World, kind: str) -> None:
    """H01无关模块仍须闭合真实origin、执行层和完整catalog，错误不返回空units成功。"""
    p2_world.family = "MACOS" if kind == "pid" else "LINUX"
    args = ("/usr/bin/python3", "-m", "unrelated.synthetic.module", "run")
    path = _p2_definition(p2_world, "unrelated", args)
    name = path.stem if p2_world.family == "MACOS" else path.name
    _p2_show(p2_world, name, path, args)
    key = ("MAC_SERVICE_PRINT" if p2_world.family == "MACOS" else "LINUX_SERVICE_SHOW", name)
    raw = p2_world.outputs[key]
    expected = "CATALOG_DRIFT"
    if kind == "origin":
        raw = raw.replace(f"FragmentPath={path}", f"FragmentPath={p2_world.roots[1] / path.name}")
        expected = "FRAGMENT_MISMATCH"
    elif kind == "drop-ins":
        raw = raw.replace("DropInPaths=", "DropInPaths=/synthetic/unsupported.conf")
        expected = "DEFINITION_UNKNOWN"
    elif kind == "aliases":
        raw = raw.replace(f"Names={name}", f"Names={name} synthetic-alias.service")
        expected = "DEFINITION_UNKNOWN"
    elif kind == "file-state":
        raw = raw.replace("UnitFileState=disabled", "UnitFileState=enabled")
    else:
        raw = raw.replace("pid = 123", "pid = 124")
    p2_world.outputs[key] = raw
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == expected
    assert error.value.candidates and error.value.candidates[0].disposition == "NON_DAYU"


@pytest.mark.parametrize("state", ["running", "dead"])
@pytest.mark.parametrize("module", ["dayu.wechat", "unrelated.synthetic.module"])
def test_p2_fix_loaded_requires_complete_exec_start(
    p2_fix_fd_guard: None, p2_world: _P2World, state: str, module: str
) -> None:
    """H02 loaded空ExecStart不能从无PID或NON_DAYU分类推已停止。"""
    args = _p2_args(p2_world, module=module)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.name, path, args, state=state, pid=123 if state == "running" else 0)
    key = ("LINUX_SERVICE_SHOW", path.name)
    p2_world.outputs[key] = "\n".join(
        "ExecStart=" if line.startswith("ExecStart=") else line for line in p2_world.outputs[key].split("\n")
    )
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "DEFINITION_UNKNOWN"


@pytest.mark.parametrize("missing", ["both", "loaded", "files"])
@pytest.mark.parametrize("module", ["dayu.wechat", "unrelated.synthetic.module"])
def test_p2_fix_loaded_must_agree_with_both_catalogs(
    p2_fix_fd_guard: None, p2_world: _P2World, missing: str, module: str
) -> None:
    """H01/H02完整目录absence不能与补查询的loaded结果同时成功，分类不能豁免。"""
    args = _p2_args(p2_world, module=module)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.name, path, args)
    if missing in ("both", "loaded"):
        p2_world.outputs[("LINUX_LOADED_UNITS", None)] = ""
    if missing in ("both", "files"):
        p2_world.outputs[("LINUX_UNIT_FILES", None)] = ""
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "CATALOG_DRIFT"
    assert error.value.candidates


def test_p2_fix_masked_can_have_empty_exec_start(p2_fix_fd_guard: None, p2_world: _P2World) -> None:
    """H02只在明确masked且完整目录共识成立时允许空执行层。"""
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.name, path, args, state="dead", pid=0)
    key = ("LINUX_SERVICE_SHOW", path.name)
    raw = p2_world.outputs[key].replace("LoadState=loaded", "LoadState=masked")
    raw = raw.replace("UnitFileState=disabled", "UnitFileState=masked")
    p2_world.outputs[key] = "\n".join("ExecStart=" if s.startswith("ExecStart=") else s for s in raw.split("\n"))
    p2_world.outputs[("LINUX_UNIT_FILES", None)] = path.name + " masked enabled\n"
    p2_world.outputs[("LINUX_LOADED_UNITS", None)] = path.name + " masked inactive dead Synthetic\n"
    result = p2_world.observe()
    assert result.units[0].load_state == "MASKED" and result.units[0].disabled


@pytest.mark.parametrize(
    "family,operation",
    [
        ("MACOS", "MAC_GUI_PRINT"),
        ("MACOS", "MAC_SERVICE_PRINT"),
        ("LINUX", "LINUX_UNIT_PATHS"),
        ("LINUX", "LINUX_SERVICE_SHOW"),
    ],
)
def test_p2_fix_tool_identity_must_match_ordered_replay(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    monkeypatch: pytest.MonkeyPatch,
    family: Literal["MACOS", "LINUX"],
    operation: str,
) -> None:
    """M01 raw语义不变但第二轮工具完整身份改变，公开入口仍必须拒绝。"""
    p2_world.family = family
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem if family == "MACOS" else path.name, path, args)

    def run(
        *,
        request: p2_process.OfficialLauncherManagerProbeRequestV1,
        deadline_monotonic_ns: int,
        monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
        cancellation: HostStoreQuiescenceCancellationV1,
    ) -> p2_process.OfficialLauncherManagerProbeOutputV1:
        """仅改合成底层工具身份，调用和source语义完整保留。"""
        output = p2_world.run(
            request=request,
            deadline_monotonic_ns=deadline_monotonic_ns,
            monotonic_clock=monotonic_clock,
            cancellation=cancellation,
        )
        if request.operation == operation and p2_world.calls.count((request.operation, request.unit_name)) == 2:
            return replace(output, executable=replace(output.executable, file_sha256="b" * 64))
        return output

    monkeypatch.setattr(p2_process, "run_official_launcher_manager_probe_v1", run)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "CATALOG_DRIFT"


@pytest.mark.parametrize("owner", ["uid", "gid"])
def test_p2_fix_definition_held_owner_is_authorized(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
) -> None:
    """M02首次外层stat后换owner，第二stat与held FD虽同源仍不能复用旧授权。"""
    p2_world.family = "MACOS"
    path = _p2_definition(p2_world, "synthetic", _p2_args(p2_world))
    inode = (path.stat().st_dev, path.stat().st_ino)
    original_stat, original_fstat = os.stat, os.fstat
    calls = 0

    def changed(info: os.stat_result) -> os.stat_result:
        """只向owned目标注入确定性wrongowner，其余metadata与原bytes不变。"""
        if calls >= 2 and (info.st_dev, info.st_ino) == inode:
            return _p2_stat(info, info.st_uid + (owner == "uid"), info.st_gid + (owner == "gid"))
        return info

    def stat_file(
        source: str | bytes | os.PathLike[str] | os.PathLike[bytes] | int,
        *,
        dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> os.stat_result:
        """第二次目标lstat起与FD同报新owner，模拟先授权后打开的边界。"""
        nonlocal calls
        info = original_stat(source, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if (info.st_dev, info.st_ino) == inode:
            calls += 1
        return changed(info)

    monkeypatch.setattr(os, "stat", stat_file)
    monkeypatch.setattr(os, "fstat", lambda fd: changed(original_fstat(fd)))
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert calls >= 2
    assert error.value.detail_code == "DEFINITION_UNKNOWN"
    assert error.value.candidates[0].disposition == "UNSUPPORTED"


@pytest.mark.parametrize("selected", [0, 1])
@pytest.mark.parametrize("module", ["dayu.wechat", "unrelated.synthetic.module"])
def test_p2_fix_fragment_must_select_first_search_root(
    p2_fix_fd_guard: None, p2_world: _P2World, selected: int, module: str
) -> None:
    """M03保留相同语义的两个独立inode，但native FragmentPath只可选root顺序首项。"""
    args = _p2_args(p2_world, module=module)
    paths = tuple(_p2_definition(p2_world, "synthetic", args, root) for root in p2_world.roots)
    assert paths[0].stat().st_ino != paths[1].stat().st_ino
    _p2_show(p2_world, paths[selected].name, paths[selected], args)
    if selected:
        with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
            p2_world.observe()
        assert error.value.detail_code == "FRAGMENT_MISMATCH"
        assert len(error.value.candidates) == 2
    else:
        result = p2_world.observe()
        assert len(result.candidates) == 2
        assert [r.ordinal for r in result.roots[:2]] == [0, 1]
        if module == "dayu.wechat":
            assert result.units[0].definition_path == paths[0]
        else:
            assert not result.units


@pytest.mark.parametrize("word", ["synthetic 50% or $literal", " with intentional whitespace ", "  "])
@pytest.mark.parametrize("indented", [False, True])
def test_p2_fix_launchd_exact_argument_words(
    p2_fix_fd_guard: None, p2_world: _P2World, word: str, indented: bool
) -> None:
    """M04 XML literal与native一行一词保留美元、百分号和首尾空白；不使用systemd展开规则。"""
    p2_world.family = "MACOS"
    args = (*_p2_args(p2_world), "--fallback-prompt", word)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    if indented:
        # 独立native profile：top字段一个tab，block每word再一个tab；词内容原样。
        p2_world.outputs[("MAC_SERVICE_PRINT", path.stem)] = (
            f"gui/{os.getuid()}/{path.stem} = {{\n\tpath = {path}\n\tstate = running\n"
            f"\tprogram = {args[0]}\n\targuments = {{\n"
            + "".join("\t\t" + arg + "\n" for arg in args)
            + f"\t}}\n\tworking directory = {p2_world.home}\n\tpid = 123\n}}\n"
        )
    result = p2_world.observe()
    identity = result.candidates[0].runtime_identity
    assert identity is not None and identity.program_arguments == args
    assert result.units[0].main_pid == 123


@pytest.mark.parametrize("kind", ["spaces-header", "mixed-prefix", "ambiguous-close"])
def test_p2_fix_launchd_ambiguous_word_boundaries_fail(p2_fix_fd_guard: None, p2_world: _P2World, kind: str) -> None:
    """M04结构缩进未知时不能猜测并strip掉真实argument空白。"""
    p2_world.family = "MACOS"
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    key = ("MAC_SERVICE_PRINT", path.stem)
    raw = p2_world.outputs[key]
    if kind == "spaces-header":
        raw = raw.replace("arguments = {", "  arguments = {")
    elif kind == "mixed-prefix":
        raw = raw.replace(args[0] + "\n-m", args[0] + "\n\t-m")
    else:
        raw = raw.replace("\n}\nworking directory", "\n} \nworking directory")
    p2_world.outputs[key] = raw
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "PROBE_FORMAT_UNKNOWN"


def test_p2_fix_identity_expansion_remains_unsupported(p2_fix_fd_guard: None, p2_world: _P2World) -> None:
    """M04修复launchd字面词不放宽systemd未证明的身份展开。"""
    args = (*_p2_args(p2_world)[:-3], str(p2_world.home / "$UNRESOLVED"), "--label", "alpha")
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.name, path, args)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.candidates and error.value.candidates[0].disposition == "UNSUPPORTED"


def test_p2_fix_supplemental_execution_is_bound_to_classification(p2_fix_fd_guard: None, p2_world: _P2World) -> None:
    """H01补query的完整执行层仍与静态分类同源，独立重算非null manager projection。"""
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.name, path, args, state="dead", pid=0)
    key = ("LINUX_SERVICE_SHOW", path.name)
    p2_world.outputs[key] = (
        p2_world.outputs[key]
        .replace("LoadState=loaded", "LoadState=not-found")
        .replace(f"FragmentPath={path}", "FragmentPath=")
    )
    p2_world.outputs[("LINUX_UNIT_FILES", None)] = ""
    p2_world.outputs[("LINUX_LOADED_UNITS", None)] = ""
    result = p2_world.observe()
    assert result.units[0].load_state == "UNLOADED"
    candidate = result.candidates[0]
    assert candidate.file_identity is not None
    raw_words = struct.pack(">I", len(args)) + b"".join(
        struct.pack(">I", len(arg.encode("utf-8"))) + arg.encode("utf-8") for arg in args
    )
    execution_sha = _p2_hash_json(
        "DAYU_F0_CORE_MANAGER_EXECUTION_V1",
        {
            "program": args[0],
            "working_directory": str(p2_world.home),
            "arguments_sha256": hashlib.sha256(raw_words).hexdigest(),
            "execution_form": "DIRECT",
            "expansion_status": "RESOLVED",
        },
    )
    expected = _p2_hash_json(
        "DAYU_F0_CORE_MANAGER_CLASSIFICATION_V1",
        {
            "verdict": "WECHAT",
            "basis": "WECHAT_DIRECT",
            "backend": "systemd",
            "label": path.name,
            "definition_file_sha256": candidate.file_identity.file_sha256,
            "definition_execution_sha256": execution_sha,
            "manager_execution_sha256": execution_sha,
            "executable_identity": None,
        },
    )
    assert candidate.classification_evidence_sha256 == expected


@pytest.mark.parametrize("owner", ["uid", "gid"])
@pytest.mark.parametrize("phase,threshold", [("initial-read", 2), ("final-read", 5)])
def test_p2_narrow_owner_is_checked_on_actual_reader_stat(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
    phase: str,
    threshold: int,
) -> None:
    """M02真正reader的最新fstat已坏owner时，目标零后续read；保留前授权和最终复核。"""
    p2_world.family = "MACOS"
    path = _p2_definition(p2_world, "synthetic", _p2_args(p2_world))
    info = path.stat()
    inode = (info.st_dev, info.st_ino)
    original_fstat, original_read = os.fstat, os.read
    checks = reads = unsafe_reads = 0
    unsafe = False

    def fstat_file(fd: int) -> os.stat_result:
        """只在owned目标的实际reader预检起报wrongowner，不改变任何真实文件。"""
        nonlocal checks, unsafe
        result = original_fstat(fd)
        if (result.st_dev, result.st_ino) == inode:
            checks += 1
            if checks >= threshold:
                unsafe = True
                return _p2_stat(result, result.st_uid + (owner == "uid"), result.st_gid + (owner == "gid"))
        return result

    def read_file(fd: int, count: int) -> bytes:
        """按真实owned FD统计已知unsafe之后的data/EOF read，不读账户FD清单。"""
        nonlocal reads, unsafe_reads
        result = original_fstat(fd)
        if (result.st_dev, result.st_ino) == inode:
            reads += 1
            if unsafe:
                unsafe_reads += 1
        return original_read(fd, count)

    monkeypatch.setattr(os, "fstat", fstat_file)
    monkeypatch.setattr(os, "read", read_file)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert checks >= threshold
    assert unsafe_reads == 0
    assert error.value.detail_code in ("DEFINITION_UNKNOWN", "DEFINITION_UNSAFE")
    assert reads == (0 if phase == "initial-read" else 2)
    assert error.value.candidates


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085"])
@pytest.mark.parametrize("indented", [False, True])
def test_p2_narrow_non_lf_cannot_create_an_argument_boundary(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    separator: str,
    indented: bool,
) -> None:
    """M04实际Unicode数据不能凭splitlines还原成磁盘上两个不同的argv词。"""
    p2_world.family = "MACOS"
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    key = ("MAC_SERVICE_PRINT", path.stem)
    if indented:
        p2_world.outputs[key] = (
            f"gui/{os.getuid()}/{path.stem} = {{\n\tpath = {path}\n\tstate = running\n"
            f"\tprogram = {args[0]}\n\targuments = {{\n"
            + "".join("\t\t" + arg + "\n" for arg in args)
            + f"\t}}\n\tworking directory = {p2_world.home}\n\tpid = 123\n}}\n"
        )
    boundary = "run\n\t\t--base" if indented else "run\n--base"
    assert boundary in p2_world.outputs[key]
    p2_world.outputs[key] = p2_world.outputs[key].replace(boundary, "run" + separator + "--base")
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "FRAGMENT_MISMATCH"


@pytest.mark.parametrize("codepoint", ["\u2028", "\u2029", "\u0085"])
@pytest.mark.parametrize("indented", [False, True])
def test_p2_narrow_unicode_inside_literal_word_is_preserved(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    codepoint: str,
    indented: bool,
) -> None:
    """M04合法freeform内部Unicode原词一致时两明确block profile都成功，不能改字节。"""
    p2_world.family = "MACOS"
    word = "literal-left" + codepoint + "literal-right"
    args = (*_p2_args(p2_world), "--fallback-prompt", word)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    if indented:
        p2_world.outputs[("MAC_SERVICE_PRINT", path.stem)] = (
            f"gui/{os.getuid()}/{path.stem} = {{\n\tpath = {path}\n\tstate = running\n"
            f"\tprogram = {args[0]}\n\targuments = {{\n"
            + "".join("\t\t" + arg + "\n" for arg in args)
            + f"\t}}\n\tworking directory = {p2_world.home}\n\tpid = 123\n}}\n"
        )
    result = p2_world.observe()
    identity = result.candidates[0].runtime_identity
    assert identity is not None and identity.program_arguments == args
    assert identity.program_arguments[-1].encode("utf-8") == word.encode("utf-8")


@pytest.mark.parametrize("separator", ["\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e"])
def test_p2_narrow_ascii_splitlines_controls_remain_rejected(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    separator: str,
) -> None:
    """M04 CR及其它ASCII splitlines控制码不因LF专用分行而进入合法words。"""
    p2_world.family = "MACOS"
    args = _p2_args(p2_world)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    key = ("MAC_SERVICE_PRINT", path.stem)
    p2_world.outputs[key] = p2_world.outputs[key].replace("run\n--base", "run" + separator + "--base")
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "PROBE_FORMAT_UNKNOWN"


@pytest.mark.parametrize("indented", [False, True])
def test_p2_narrow_arguments_scalar_cannot_impersonate_block(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    indented: bool,
) -> None:
    """M04即便单词native true可正面分类，arguments scalar仍非已支持block协议。"""
    p2_world.family = "MACOS"
    args = ("/usr/bin/true",)
    path = _p2_definition(p2_world, "synthetic", args)
    _p2_show(p2_world, path.stem, path, args)
    key = ("MAC_SERVICE_PRINT", path.stem)
    raw = p2_world.outputs[key]
    p2_world.outputs[key] = raw.replace(
        "arguments = {\n/usr/bin/true\n}", ("\t" if indented else "") + "arguments = /usr/bin/true"
    )
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "PROBE_FORMAT_UNKNOWN"


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085"])
@pytest.mark.parametrize("operation", ["MAC_GUI_PRINT", "MAC_GUI_DISABLED"])
def test_p2_narrow_only_lf_separates_catalog_structure(
    p2_fix_fd_guard: None,
    p2_world: _P2World,
    separator: str,
    operation: str,
) -> None:
    """M04同一native document/disabled协议也不能把非LF数据当结构行。"""
    p2_world.family = "MACOS"
    key = (operation, None)
    p2_world.outputs[key] = p2_world.outputs[key].replace("\n", separator)
    with pytest.raises(service_manager.OfficialLauncherManagerObservationErrorV1) as error:
        p2_world.observe()
    assert error.value.detail_code == "PROBE_FORMAT_UNKNOWN"
