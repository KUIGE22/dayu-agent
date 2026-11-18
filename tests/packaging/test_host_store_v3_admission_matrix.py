"""以合成维护槽位验证官方启动/迁移真实入口和唯一 SQLite 前置准入。"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
import sqlite3
import sys
from types import ModuleType
from typing import NoReturn, TextIO

import pytest

from dayu.cli.arg_parsing import parse_arguments
from dayu.cli.commands import host as host_command
from dayu.cli.commands import init as init_command
from dayu.cli.commands import platform as platform_command
from dayu.cli.commands import prompt as prompt_command
from dayu.cli.workspace_migrations import runner as migration_runner
from dayu.cli.workspace_migrations.host_store_rename_concurrency_lane import migrate_host_store_rename_concurrency_lane
from dayu.cli.workspace_migrations.host_store_strip_max_output_tokens import migrate_host_store_strip_max_output_tokens
from dayu.host import host_store
from dayu.host import host_store_v3_quiescence as q
from dayu.fins.service_runtime import DefaultFinsRuntime
from dayu.fins.storage._fs_repository_factory import _FsRepositorySet
from dayu.fins.pipelines.cn_download_pdf_gate import CnDownloadPdfGateProtocol
from dayu.investment.config import PlatformDeploymentProfile, PlatformSettings
from dayu.investment.composition import PlatformOwnedLifecycleProtocol
from dayu.log import Log
from dayu.services import startup_preparation as startup
from dayu.startup.platform import PlatformCompositionProviderProtocol
from dayu.web import streamlit_app as web
from dayu.wechat.main import main as run_wechat_main
from dayu.wechat.state_store import FileWeChatStateStore, WeChatDaemonState
from dayu.workspace_paths import build_host_store_default_path


_ROOT = Path(__file__).resolve().parents[2]
_TENANT = "11111111-1111-4111-8111-111111111111"
_STORE_GATE = ("initialize_schema", "get_connection", "create_host_store_connection", "require_host_store_connection_admission")
_RUNTIME_GATE = ("_prepare_host_runtime_after_queue_admission", *_STORE_GATE)


class _Entry(StrEnum):
    """计划明确指定的实际入口和同入口有不同副作用的分支。"""

    PROMPT = "prompt"
    LABELED_PROMPT = "labeled_prompt"
    WORKER = "worker"
    SCHEDULER = "scheduler"
    WEB = "web"
    WECHAT = "wechat"
    SESSIONS = "sessions"
    CLEANUP = "cleanup"
    INIT = "init"
    INIT_RESET = "init_reset"
    MIGRATIONS = "migrations"
    RENAME = "rename"
    STRIP = "strip"


_ROUTES: dict[_Entry, tuple[str, ...]] = {
    _Entry.PROMPT: ("run_prompt_command", "_run_one_shot_prompt_command", "_prepare_cli_host_dependencies", "prepare_host_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.LABELED_PROMPT: ("run_prompt_command", "_run_labeled_prompt_command", "_prepare_cli_host_dependencies", "prepare_host_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.WORKER: ("run_platform_command", "prepare_platform_queue_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.SCHEDULER: ("run_platform_command", "prepare_platform_queue_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.WEB: ("main", "_prepare_host_runtime", "prepare_host_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.WECHAT: ("main", "_dispatch_command", "run_run_command", "_run_run_command", "_create_run_daemon", "_prepare_wechat_host_dependencies", "prepare_host_runtime_dependencies", *_RUNTIME_GATE),
    _Entry.SESSIONS: ("run_host_command", "_run_sessions_command", "_build_host_runtime", "prepare_host_admin_dependencies", "_build_default_host_components", *_STORE_GATE),
    _Entry.CLEANUP: ("run_host_command", "_run_host_command", "_build_host_runtime", "prepare_host_admin_dependencies", "_build_default_host_components", *_STORE_GATE),
    _Entry.INIT: ("run_init_command", "check_legacy_host_store_path", "require_host_store_connection_admission"),
    _Entry.INIT_RESET: ("run_init_command", "check_legacy_host_store_path", "require_host_store_connection_admission"),
    _Entry.MIGRATIONS: ("apply_all_workspace_migrations", "check_legacy_host_store_path", "require_host_store_connection_admission"),
    _Entry.RENAME: ("migrate_host_store_rename_concurrency_lane", "create_host_store_connection", "require_host_store_connection_admission"),
    _Entry.STRIP: ("migrate_host_store_strip_max_output_tokens", "create_host_store_connection", "require_host_store_connection_admission"),
}


def _route_errors(entry: _Entry, route: tuple[str, ...]) -> list[str]:
    """按实际调用顺序要求公开入口到同一 gate 的全部关键帧。

    Args:
        entry: 入口身份。
        route: 真实 traceback 的帧名序列。
    Returns:
        缺失路径的错误列表。
    Raises:
        无。
    """
    remaining = iter(route)
    return ["OFFICIAL_ENTRY_ROUTE_INCOMPLETE"] if not all(any(actual == required for actual in remaining) for required in _ROUTES[entry]) else []


@dataclass(slots=True)
class _ObservedDenial:
    """从真实异常 traceback 观察 gate，不替换任何受测 admission 函数。"""

    errors: list[q.HostStoreConnectionAdmissionDenied] = field(default_factory=list)
    routes: list[tuple[str, ...]] = field(default_factory=list)
    scopes: list[q.HostStoreMaintenanceScopeV1] = field(default_factory=list)
    sqlite_calls: int = 0

    def capture(self, error: BaseException | None) -> None:
        """记录同一真实 gate 的异常和帧中已验证 scope。

        Args:
            error: 入口抛出或 UI 正在处理的异常。
        Returns:
            无。
        Raises:
            AssertionError: 被捕获异常不是期望的真实维护拒绝。
        """
        assert isinstance(error, q.HostStoreConnectionAdmissionDenied), type(error).__name__
        route: list[str] = []
        gate_count = 0
        trace = error.__traceback__
        # labeled prompt 在命令内捕获错误，traceback 尚未越过公开 caller；
        # 只读真实栈祖先补齐该入口，不改受测函数或制造一个 gate wrapper。
        if trace is not None:
            ancestor = trace.tb_frame.f_back
            while ancestor is not None:
                route.append(ancestor.f_code.co_name)
                ancestor = ancestor.f_back
            route.reverse()
        while trace is not None:
            frame = trace.tb_frame
            route.append(frame.f_code.co_name)
            if frame.f_code is q.require_host_store_connection_admission.__code__:
                gate_count += 1
                scope = frame.f_locals["scope"]
                assert isinstance(scope, q.HostStoreMaintenanceScopeV1)
                assert frame.f_locals["request"] is q.HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1
                self.scopes.append(scope)
            trace = trace.tb_next
        assert gate_count == 1
        self.errors.append(error)
        self.routes.append(tuple(route))

    def capture_print(self, message: str, *, file: TextIO | None = None) -> None:
        """捕获 CLI 在 except 内输出的真实异常，不以 exit code 代替 gate。

        Args:
            message: CLI 安全文案。
            file: CLI 输出流，仅作为显示边界忽略。
        Returns:
            无。
        Raises:
            AssertionError: CLI 捕获的是其它失败。
        """
        self.capture(sys.exception())

    def capture_log(self, message: str, *, module: str) -> None:
        """捕获 WeChat main 的真实 except，不启动 transport。

        Args:
            message: 安全日志文案。
            module: 日志所属模块。
        Returns:
            无。
        Raises:
            AssertionError: 登录或其它错误冒充 gate 拒绝。
        """
        self.capture(sys.exception())

    def reject_sqlite(
        self, database: str | Path, *, timeout: float = 5.0,
        check_same_thread: bool = True, isolation_level: str | None = "", uri: bool = False,
    ) -> NoReturn:
        """任何 SQLite 打开都使测试失败。

        Args:
            database: 候选数据库路径。
            timeout: SQLite 超时。
            check_same_thread: SQLite 线程策略。
            isolation_level: SQLite 事务策略。
            uri: 是否 URI。
        Returns:
            无正常返回。
        Raises:
            AssertionError: gate 之前或之后发生 SQLite 打开。
        """
        self.sqlite_calls += 1
        raise AssertionError("SQLITE_SENTINEL_REACHED")


class _UiStopped(RuntimeError):
    """合成 Streamlit stop，不运行 UI server。"""


@dataclass(slots=True)
class _SyntheticStreamlit:
    """仅实现 main 在拒绝前实际消费的 UI 方法。"""

    observed: _ObservedDenial
    session_state: dict[str, bool | None] = field(default_factory=dict)

    def set_page_config(self, *, page_title: str, page_icon: str, layout: str, initial_sidebar_state: str) -> None:
        """接受纯展示配置。

        Args:
            page_title: 标题。
            page_icon: 图标。
            layout: 布局。
            initial_sidebar_state: 侧栏状态。
        Returns:
            无。
        Raises:
            无。
        """

    def error(self, message: str) -> None:
        """从真实 main except 观察维护拒绝。

        Args:
            message: UI 文案。
        Returns:
            无。
        Raises:
            AssertionError: 未到 gate 的错误。
        """
        self.observed.capture(sys.exception())

    def stop(self) -> NoReturn:
        """停止合成 UI 流程。

        Args:
            无。
        Returns:
            无正常返回。
        Raises:
            _UiStopped: 正常 UI 短路信号。
        """
        raise _UiStopped


@dataclass(slots=True)
class _BodyTripwire:
    """拒绝后继 Fins、迁移、重置、配置复制和 HostAdmin 清理 body。"""

    calls: list[str] = field(default_factory=list)

    def no_arguments(self) -> NoReturn:
        """禁止无需路径的迁移或清理 body。

        Args:
            无。
        Returns:
            无正常返回。
        Raises:
            AssertionError: 后继 body 被执行。
        """
        self.calls.append("NO_ARGUMENT_BODY")
        raise AssertionError("BODY_PRECEDES_ADMISSION")

    def path_argument(self, path: Path) -> NoReturn:
        """禁止路径型迁移和重置 body。

        Args:
            path: 合成路径。
        Returns:
            无正常返回。
        Raises:
            AssertionError: 后继 body 被执行。
        """
        self.calls.append("PATH_BODY")
        raise AssertionError("BODY_PRECEDES_ADMISSION")

    def copy(self, base_dir: Path, *, overwrite: bool) -> NoReturn:
        """禁止 init 的配置和 assets 复制。

        Args:
            base_dir: 合成工作区。
            overwrite: init 参数。
        Returns:
            无正常返回。
        Raises:
            AssertionError: 复制发生在 gate 拒绝前。
        """
        self.calls.append("INIT_COPY")
        raise AssertionError("BODY_PRECEDES_ADMISSION")

    def fins(
        self, *, workspace_root: Path, repository_set: _FsRepositorySet | None = None,
        cn_download_pdf_gate: CnDownloadPdfGateProtocol | None = None,
    ) -> NoReturn:
        """隔离后继 FinsRuntime factory，保证绝不创建真实仓储。

        Args:
            workspace_root: 合成工作区。
            repository_set: 仅保持原签名。
            cn_download_pdf_gate: 仅保持原签名。
        Returns:
            无正常返回。
        Raises:
            AssertionError: Fins 在维护拒绝前被创建。
        """
        self.calls.append("FINS_RUNTIME")
        raise AssertionError("BODY_PRECEDES_ADMISSION")


def _synthetic_login(state_store: FileWeChatStateStore) -> WeChatDaemonState:
    """提供无外部效力的合成登录状态，仅放行到真实 Host 准入。

    Args:
        state_store: 未读取的测试状态仓储。
    Returns:
        无实际凭据的合成状态。
    Raises:
        无。
    """
    return WeChatDaemonState(bot_token="SYNTHETIC_ONLY_NOT_A_CREDENTIAL")


def _bounded_provider(
    settings: PlatformSettings, queue_admission: startup._PreparedQueueAdmission,
    explicit_provider: PlatformCompositionProviderProtocol | None,
) -> tuple[PlatformCompositionProviderProtocol | None, PlatformOwnedLifecycleProtocol | None, startup._PlatformPreparation | None]:
    """隔离与 SQLite 无关的 PG/service composition，保留真实 startup root。

    Args:
        settings: 已验证合成平台设置。
        queue_admission: 真实内存 POSTGRES_ONLY/NOT_REQUIRED admission。
        explicit_provider: 当前入口的可空 provider。
    Returns:
        不持有外部资源的 provider 空三元组。
    Raises:
        无。
    """
    return None, None, None


@dataclass(frozen=True, slots=True)
class _SettingsLoader:
    """固定合成设置，不读取当前进程真实平台环境。"""

    settings: PlatformSettings

    def __call__(self, env: Mapping[str, str]) -> PlatformSettings:
        """返回合成配置。

        Args:
            env: 不读取的环境接口。
        Returns:
            已校验的合成设置。
        Raises:
            无。
        """
        return self.settings


def _confirm_reset(workspace: Path) -> bool:
    """只确认合成 workspace 的 reset，后续删除必须被 gate 拦住。

    Args:
        workspace: 测试目录。
    Returns:
        True。
    Raises:
        无。
    """
    return True


def _no_stream_reconfiguration() -> None:
    """隔离 WeChat console stream 配置。

    Args:
        无。
    Returns:
        无。
    Raises:
        无。
    """


@dataclass(frozen=True, slots=True)
class _Fixture:
    """完整合成槽位及拒绝前配置。"""

    workspace: Path
    database: Path
    scope: q.HostStoreMaintenanceScopeV1
    marker_bytes: bytes


@pytest.fixture
def maintenance_workspace(tmp_path: Path) -> _Fixture:
    """预置 ACTIVE canonical 字节，不调用 production publisher。

    Args:
        tmp_path: 私有合成工作区根。
    Returns:
        可由官方入口重新解析的同一槽位。
    Raises:
        OSError: 测试目录写入失败。
    """
    workspace = tmp_path / "workspace"
    config = workspace / "config"
    config.mkdir(parents=True, mode=0o700)
    (config / "run.json").write_text("{}", encoding="utf-8")
    database = build_host_store_default_path(workspace)
    database.parent.mkdir(parents=True, mode=0o700)
    database.write_bytes(b"")
    database.chmod(0o600)
    scope = q.resolve_host_store_maintenance_scope(str(database), filesystem_limits=q.HOST_STORE_FILESYSTEM_LIMITS_V1)
    marker = q.build_host_store_maintenance_marker_v1(
        scope_sha256=scope.scope_sha256, cutover_execution_id=b"\x11" * 16,
        request_nonce_sha256="1" * 64, p0_accepted_implementation_sha256="2" * 64,
        f0_core_accepted_implementation_sha256="3" * 64,
        f0_deployment_accepted_implementation_sha256="4" * 64,
        f0_deployment_install_receipt_sha256="5" * 64,
        created_at_utc_us=1, expires_at_utc_us=2,
    )
    marker_bytes = q.encode_host_store_maintenance_marker_v1(marker)
    scope.marker_path.write_bytes(marker_bytes)
    scope.marker_path.chmod(0o600)
    return _Fixture(workspace, database, scope, marker_bytes)


def _invoke_entry(entry: _Entry, fixture: _Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """调用真实命令或主入口，禁止以 prepare helper 冒充入口。

    Args:
        entry: 明确的官方入口。
        fixture: 合成槽位。
        monkeypatch: 临时 CLI argv/显示替身。
    Returns:
        无。
    Raises:
        HostStoreConnectionAdmissionDenied: 无 UI 捕获层的真实拒绝。
        _UiStopped: Web 已显示拒绝并 stop。
    """
    base = ["--base", str(fixture.workspace)]
    if entry is _Entry.WEB:
        web.main()
        return
    if entry is _Entry.WECHAT:
        assert run_wechat_main(["run", *base]) == 1
        return
    if entry is _Entry.MIGRATIONS:
        migration_runner.apply_all_workspace_migrations(base_dir=fixture.workspace, config_dir=fixture.workspace / "config")
        return
    if entry is _Entry.RENAME:
        migrate_host_store_rename_concurrency_lane(fixture.database)
        return
    if entry is _Entry.STRIP:
        migrate_host_store_strip_max_output_tokens(fixture.database)
        return
    if entry in (_Entry.WORKER, _Entry.SCHEDULER):
        argv = ["platform", entry.value, *base, "--tenant-id", _TENANT]
    elif entry in (_Entry.PROMPT, _Entry.LABELED_PROMPT):
        argv = ["prompt", "synthetic question", *base]
        if entry is _Entry.LABELED_PROMPT:
            argv.extend(("--label", "synthetic_case"))
    elif entry is _Entry.SESSIONS:
        argv = ["sessions", *base]
    elif entry is _Entry.CLEANUP:
        argv = ["host", *base, "cleanup"]
    else:
        argv = ["init", *base]
        if entry is _Entry.INIT_RESET:
            argv.append("--reset")
    monkeypatch.setattr(sys, "argv", ["dayu-cli", *argv])
    args = parse_arguments()
    if entry in (_Entry.WORKER, _Entry.SCHEDULER):
        assert platform_command.run_platform_command(args) == 2
    elif entry in (_Entry.PROMPT, _Entry.LABELED_PROMPT):
        prompt_command.run_prompt_command(args)
    elif entry in (_Entry.SESSIONS, _Entry.CLEANUP):
        host_command.run_host_command(args)
    else:
        assert init_command.run_init_command(args) == 1


@pytest.mark.parametrize("entry", tuple(_Entry))
def test_official_entry_rejects_active_marker_before_any_sqlite(
    maintenance_workspace: _Fixture, monkeypatch: pytest.MonkeyPatch, entry: _Entry,
) -> None:
    """每个真实入口必须有同一 gate 的维护拒绝证据和零 SQLite 调用。

    Args:
        maintenance_workspace: 合成 marker 槽位。
        monkeypatch: 仅隔离 PG/config/UI/login/输出和 SQLite sentinel。
        entry: 本轮真实入口。
    Returns:
        无。
    Raises:
        AssertionError: 提前配置失败、绕 gate、scope 错配或 SQLite 打开。
    """
    fixture = maintenance_workspace
    observed = _ObservedDenial()
    bodies = _BodyTripwire()
    assert host_store.require_host_store_connection_admission is q.require_host_store_connection_admission
    assert startup.HostStore is host_store.HostStore
    settings = PlatformSettings(
        enabled=entry in (_Entry.WORKER, _Entry.SCHEDULER),
        profile=PlatformDeploymentProfile.INTEGRATION if entry in (_Entry.WORKER, _Entry.SCHEDULER) else PlatformDeploymentProfile.DEVELOPMENT,
        postgres_dsn_env="SYNTHETIC_DSN_NAME" if entry in (_Entry.WORKER, _Entry.SCHEDULER) else None,
    )
    monkeypatch.setattr(startup, "load_platform_settings", _SettingsLoader(settings))
    monkeypatch.setattr(startup, "_default_provider_or_fail", _bounded_provider)
    monkeypatch.setattr(DefaultFinsRuntime, "create", bodies.fins)
    monkeypatch.setattr(startup.HostAdminService, "cleanup", bodies.no_arguments)
    monkeypatch.setattr(init_command, "_reset_workspace_init_targets", bodies.path_argument)
    monkeypatch.setattr(init_command, "_copy_config", bodies.copy)
    monkeypatch.setattr(init_command, "_copy_assets", bodies.copy)
    monkeypatch.setattr(migration_runner, "migrate_conversation_archive_init", bodies.path_argument)
    monkeypatch.setattr(migration_runner, "migrate_platform_jobs", bodies.no_arguments)
    monkeypatch.setattr(migration_runner, "migrate_run_json_add_write_chapter_lane", bodies.path_argument)
    monkeypatch.setattr(migration_runner, "migrate_run_json_add_market_download_lanes", bodies.path_argument)
    # runner 的 history import 本来就在 gate 之后；若回归越过 gate，
    # 仅加载一个合成模块并触发 tripwire，不导入真实仓储迁移 owner。
    history = ModuleType("dayu.cli.workspace_migrations.fins_native_file_history")
    setattr(history, "migrate_fins_native_file_history", bodies.path_argument)
    monkeypatch.setitem(sys.modules, history.__name__, history)
    monkeypatch.setattr(sqlite3, "connect", observed.reject_sqlite)
    monkeypatch.setattr(platform_command, "print", observed.capture_print, raising=False)
    monkeypatch.setattr(init_command, "print", observed.capture_print, raising=False)
    monkeypatch.setattr(init_command, "_confirm_workspace_reset", _confirm_reset)
    monkeypatch.setattr(Log, "error", observed.capture_log)
    monkeypatch.setattr(FileWeChatStateStore, "load", _synthetic_login)
    monkeypatch.setattr(sys.modules["dayu.wechat.main"], "configure_standard_streams_for_console_output", _no_stream_reconfiguration)
    monkeypatch.setattr(web, "st", _SyntheticStreamlit(observed))
    monkeypatch.setenv("DAYU_WORKSPACE", str(fixture.workspace))
    try:
        _invoke_entry(entry, fixture, monkeypatch)
    except q.HostStoreConnectionAdmissionDenied as error:
        observed.capture(error)
    except _UiStopped:
        assert entry is _Entry.WEB
    assert len(observed.errors) == 1
    assert (observed.errors[0].code, observed.errors[0].detail_code) == ("HOST_STORE_CONNECTION_ADMISSION_DENIED", "LEGACY_MARKER_PRESENT")
    assert observed.scopes == [fixture.scope]
    assert observed.errors[0].scope_sha256 == fixture.scope.scope_sha256
    assert observed.sqlite_calls == 0
    assert bodies.calls == []
    assert fixture.database.read_bytes() == b""
    assert fixture.scope.marker_path.read_bytes() == fixture.marker_bytes
    route = observed.routes[0]
    assert _route_errors(entry, route) == []
    if entry in (_Entry.WORKER, _Entry.SCHEDULER, _Entry.WEB, _Entry.WECHAT, _Entry.PROMPT, _Entry.LABELED_PROMPT):
        assert "_prepare_host_runtime_after_queue_admission" in route
        assert "initialize_schema" in route and "create_host_store_connection" in route
        assert "_build_default_host_components" not in route
    elif entry in (_Entry.SESSIONS, _Entry.CLEANUP):
        assert "prepare_host_admin_dependencies" in route and "_build_default_host_components" in route
    elif entry in (_Entry.INIT, _Entry.INIT_RESET, _Entry.MIGRATIONS):
        assert "check_legacy_host_store_path" in route
    else:
        assert "create_host_store_connection" in route


_CALLS: dict[str, tuple[tuple[str, str], ...]] = {
    "dayu/cli/commands/prompt.py": (("run_prompt_command", "_run_one_shot_prompt_command"), ("run_prompt_command", "_run_labeled_prompt_command"), ("_run_one_shot_prompt_command", "_prepare_cli_host_dependencies"), ("_run_labeled_prompt_command", "_prepare_cli_host_dependencies")),
    "dayu/cli/dependency_setup.py": (("_prepare_cli_host_dependencies", "prepare_host_runtime_dependencies"),),
    "dayu/cli/commands/platform.py": (("run_platform_command", "prepare_platform_queue_runtime_dependencies"),),
    "dayu/web/streamlit_app.py": (("main", "_prepare_host_runtime"), ("_prepare_host_runtime", "prepare_host_runtime_dependencies")),
    "dayu/wechat/main.py": (("main", "_dispatch_command"), ("_dispatch_command", "run_run_command")),
    "dayu/wechat/commands/run.py": (("run_run_command", "_run_run_command"), ("_run_run_command", "_create_run_daemon")),
    "dayu/wechat/runtime.py": (("_create_run_daemon", "_prepare_wechat_host_dependencies"), ("_prepare_wechat_host_dependencies", "prepare_host_runtime_dependencies")),
    "dayu/cli/commands/host.py": (("run_host_command", "_run_sessions_command"), ("run_host_command", "_run_host_command"), ("_run_sessions_command", "_build_host_runtime"), ("_run_host_command", "_build_host_runtime"), ("_build_host_runtime", "prepare_host_admin_dependencies")),
    "dayu/services/startup_preparation.py": (("prepare_host_runtime_dependencies", "_prepare_host_runtime_after_queue_admission"), ("prepare_platform_queue_runtime_dependencies", "_prepare_host_runtime_after_queue_admission"), ("_prepare_host_runtime_after_queue_admission", "HostStore"), ("_prepare_host_runtime_after_queue_admission", "pdf_gate_host_store.initialize_schema"), ("_prepare_host_runtime_after_queue_admission", "Host"), ("prepare_host_admin_dependencies", "Host")),
    "dayu/host/host.py": (("Host.__init__", "_build_default_host_components"), ("_build_default_host_components", "HostStore"), ("_build_default_host_components", "host_store.initialize_schema")),
    "dayu/host/host_store.py": (("HostStore.initialize_schema", "self.get_connection"), ("HostStore.get_connection", "create_host_store_connection"), ("create_host_store_connection", "require_host_store_connection_admission"), ("create_host_store_connection", "sqlite3.connect"), ("check_legacy_host_store_path", "require_host_store_connection_admission"), ("check_legacy_host_store_path", "sqlite3.connect")),
    "dayu/cli/commands/init.py": (("run_init_command", "check_legacy_host_store_path"), ("run_init_command", "apply_all_workspace_migrations")),
    "dayu/cli/workspace_migrations/runner.py": (("apply_all_workspace_migrations", "check_legacy_host_store_path"), ("apply_all_workspace_migrations", "migrate_fins_native_file_history"), ("apply_all_workspace_migrations", "migrate_conversation_archive_init"), ("apply_all_workspace_migrations", "migrate_platform_jobs")),
    "dayu/cli/workspace_migrations/host_store_rename_concurrency_lane.py": (("migrate_host_store_rename_concurrency_lane", "create_host_store_connection"),),
    "dayu/cli/workspace_migrations/host_store_strip_max_output_tokens.py": (("migrate_host_store_strip_max_output_tokens", "create_host_store_connection"),),
}


def _call_name(expression: ast.expr) -> str:
    """解析固定 callsite 的静态限定名。

    Args:
        expression: AST 调用目标。
    Returns:
        名字或固定未知标识。
    Raises:
        无。
    """
    if isinstance(expression, ast.Name):
        return expression.id
    if isinstance(expression, ast.Attribute):
        return _call_name(expression.value) + "." + expression.attr
    return "<expression>"


def _functions(module: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """索引模块函数及限定类方法，避免 __init__ 名字碰撞。

    Args:
        module: 合成或真实模块 AST。
    Returns:
        精确 owner 到函数映射。
    Raises:
        无。
    """
    result: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    result[node.name + "." + method.name] = method
    return result


def _ordered_calls(calls: tuple[tuple[str, int], ...], names: tuple[str, ...]) -> bool:
    """缺失调用也以错误返回，核固定关键调用的词法顺序。

    Args:
        calls: 一个真实 owner 的调用位置。
        names: 期待先后顺序。
    Returns:
        所有调用均存在并严格按序时为 True。
    Raises:
        无。
    """
    positions: list[int] = []
    for name in names:
        lines = [line for callee, line in calls if callee == name]
        if not lines:
            return False
        positions.append(min(lines))
    return all(before < after for before, after in zip(positions, positions[1:]))


def _sqlite_owner_errors(
    node: ast.AST, *, path: str, owner: str, allowed: bool, openers: frozenset[str],
) -> list[str]:
    """逐语法作用域检查 opener，定义期表达式不继承函数 body 权限。

    Args:
        node: 当前 AST 节点。
        path: 固定生产路径。
        owner: 当前词法 owner。
        allowed: 是否为两个既定 HostStore 函数的真正运行 body。
        openers: sqlite3 模块及其明确 import aliases 的 connect 名。
    Returns:
        不归既定运行 body 所有的 opener 错误。
    Raises:
        无。
    """
    errors: list[str] = []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        # defaults/decorators 在定义时求值；即使挂在合法 factory 下也不获准。
        definitions: list[ast.AST] = [*node.args.defaults, *(value for value in node.args.kw_defaults if value is not None)]
        arguments = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
        definitions.extend(argument.annotation for argument in arguments if argument.annotation is not None)
        definitions.extend(argument.annotation for argument in (node.args.vararg, node.args.kwarg) if argument is not None and argument.annotation is not None)
        if not isinstance(node, ast.Lambda):
            definitions.extend(node.decorator_list)
            if node.returns is not None:
                definitions.append(node.returns)
        for expression in definitions:
            errors.extend(_sqlite_owner_errors(expression, path=path, owner=owner + ":definition", allowed=False, openers=openers))
        name = "<lambda>" if isinstance(node, ast.Lambda) else node.name
        qualified = name if owner == "<module>" else owner + "." + name
        body_allowed = (
            path == "dayu/host/host_store.py" and owner == "<module>"
            and not isinstance(node, ast.Lambda)
            and name in ("create_host_store_connection", "check_legacy_host_store_path")
        )
        body = (node.body,) if isinstance(node, ast.Lambda) else node.body
        for statement in body:
            errors.extend(_sqlite_owner_errors(statement, path=path, owner=qualified, allowed=body_allowed, openers=openers))
        return errors
    if isinstance(node, ast.ClassDef):
        for expression in (*node.decorator_list, *node.bases, *(keyword.value for keyword in node.keywords)):
            errors.extend(_sqlite_owner_errors(expression, path=path, owner=owner + ":class-definition", allowed=False, openers=openers))
        qualified = node.name if owner == "<module>" else owner + "." + node.name
        for statement in node.body:
            errors.extend(_sqlite_owner_errors(statement, path=path, owner=qualified, allowed=False, openers=openers))
        return errors
    if isinstance(node, ast.Call) and _call_name(node.func) in openers and not allowed:
        errors.append(f"UNOWNED_SQLITE_OPENER:{path}:{owner}")
    for child in ast.iter_child_nodes(node):
        errors.extend(_sqlite_owner_errors(child, path=path, owner=owner, allowed=allowed, openers=openers))
    return errors


def _source_contract_errors(sources: Mapping[str, str]) -> list[str]:
    """核固定入口闭包、唯一 SQLite owner 和关键 gate 先后关系。

    Args:
        sources: 只读真实或合成替换源。
    Returns:
        缺失调用、旁路 opener 或先后错误。
    Raises:
        SyntaxError: 候选不是合法 Python。
    """
    errors: list[str] = []
    for path, required in _CALLS.items():
        module = ast.parse(sources[path])
        functions = _functions(module)
        calls = {name: tuple((_call_name(node.func), node.lineno) for node in ast.walk(function) if isinstance(node, ast.Call)) for name, function in functions.items()}
        for owner, callee in required:
            if callee not in {name for name, line in calls.get(owner, ())}:
                errors.append(f"REQUIRED_CALL_MISSING:{path}:{owner}:{callee}")
        opener_names = {"sqlite3.connect"}
        opener_names.update(alias.asname or alias.name for node in ast.walk(module) if isinstance(node, ast.ImportFrom) and node.module == "sqlite3" for alias in node.names if alias.name == "connect")
        opener_names.update((alias.asname or alias.name) + ".connect" for node in ast.walk(module) if isinstance(node, ast.Import) for alias in node.names if alias.name == "sqlite3")
        errors.extend(_sqlite_owner_errors(module, path=path, owner="<module>", allowed=False, openers=frozenset(opener_names)))
        if path == "dayu/host/host_store.py":
            for owner in ("create_host_store_connection", "check_legacy_host_store_path"):
                if not _ordered_calls(calls.get(owner, ()), ("require_host_store_connection_admission", "sqlite3.connect")):
                    errors.append("SQLITE_PRECEDES_ADMISSION")
        if path == "dayu/services/startup_preparation.py":
            if not _ordered_calls(calls.get("_prepare_host_runtime_after_queue_admission", ()), ("HostStore", "pdf_gate_host_store.initialize_schema", "Host")):
                errors.append("FIRST_HOSTSTORE_GATE_ORDER_INVALID")
        if path == "dayu/cli/workspace_migrations/runner.py":
            if any(not _ordered_calls(calls.get("apply_all_workspace_migrations", ()), ("check_legacy_host_store_path", callee)) for callee in ("migrate_fins_native_file_history", "migrate_conversation_archive_init", "migrate_platform_jobs")):
                errors.append("MIGRATION_PRECEDES_PREFLIGHT")
        if path == "dayu/cli/commands/init.py":
            if any(not _ordered_calls(calls.get("run_init_command", ()), ("check_legacy_host_store_path", callee)) for callee in ("_reset_workspace_init_targets", "_copy_config", "_copy_assets", "apply_all_workspace_migrations")):
                errors.append("INIT_MUTATION_PRECEDES_PREFLIGHT")
    return errors


def test_real_entry_callsite_closure_and_sqlite_owner() -> None:
    """真实入口闭包包含 gate，且副作用顺序与真实矩阵一致。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 源码出现旁路或顺序漂移。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    assert _source_contract_errors(sources) == []


@pytest.mark.parametrize("poison", (
    "import sqlite3\ndef bypass(path: str) -> None:\n    sqlite3.connect(path)\n",
    "import sqlite3 as independent_sqlite\ndef bypass(path: str) -> None:\n    independent_sqlite.connect(path)\n",
    "from sqlite3 import connect as independent_connect\ndef bypass(path: str) -> None:\n    independent_connect(path)\n",
))
def test_callsite_oracle_rejects_independent_sqlite_openers(poison: str) -> None:
    """独立 direct opener 不能绕过闭包；负例只解析，不执行。

    Args:
        poison: 合成旁路源码。
    Returns:
        无。
    Raises:
        AssertionError: 新独立 SQLite opener 未被拒绝。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    sources["dayu/services/startup_preparation.py"] += "\n" + poison
    assert any(error.startswith("UNOWNED_SQLITE_OPENER:") for error in _source_contract_errors(sources))


@pytest.mark.parametrize("poison", (
    "import sqlite3\nsqlite3.connect('SYNTHETIC_AST_ONLY')\n",
    "import sqlite3\nclass Extra:\n    sqlite3.connect('SYNTHETIC_AST_ONLY')\n",
    "import sqlite3 as independent_sqlite\nindependent_sqlite.connect('SYNTHETIC_AST_ONLY')\n",
    "from sqlite3 import connect as independent_connect\nclass Extra:\n    independent_connect('SYNTHETIC_AST_ONLY')\n",
    "import sqlite3\ndef extra(value=sqlite3.connect('SYNTHETIC_AST_ONLY')):\n    pass\n",
    "import sqlite3\n@sqlite3.connect('SYNTHETIC_AST_ONLY')\ndef extra():\n    pass\n",
    "import sqlite3\nclass Extra(sqlite3.connect('SYNTHETIC_AST_ONLY')):\n    pass\n",
    "import sqlite3\nclass Extra(metaclass=sqlite3.connect('SYNTHETIC_AST_ONLY')):\n    pass\n",
    "import sqlite3\nclass Extra:\n    def method(self, value=sqlite3.connect('SYNTHETIC_AST_ONLY')):\n        pass\n",
    "import sqlite3\nextra = lambda: sqlite3.connect('SYNTHETIC_AST_ONLY')\n",
))
def test_c4_m1_rejects_module_class_and_definition_time_openers(poison: str) -> None:
    """M1定义期位置及直接别名 opener 均只解析并拒绝。

    Args:
        poison: 合成候选源码，不执行任何调用。
    Returns:
        无。
    Raises:
        AssertionError: 定义期或独立 owner 的 opener 被放行。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    sources["dayu/services/startup_preparation.py"] += "\n" + poison
    assert any(error.startswith("UNOWNED_SQLITE_OPENER:") for error in _source_contract_errors(sources))


@pytest.mark.parametrize("owner", ("create_host_store_connection", "check_legacy_host_store_path"))
@pytest.mark.parametrize("position", ("default", "decorator", "nested"))
def test_c4_m1_legal_owner_name_does_not_authorize_definition_or_nested_opener(owner: str, position: str) -> None:
    """合法函数名字仅授权真正 runtime body，不授权定义求值或内嵌 owner。

    Args:
        owner: 两个合法 HostStore owner。
        position: 默认值、装饰器或嵌套函数。
    Returns:
        无。
    Raises:
        AssertionError: 名字相同掩盖了定义期或独立 owner。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    module = ast.parse(sources["dayu/host/host_store.py"])
    function = _functions(module)[owner]
    if position == "default":
        function.args.defaults.append(ast.parse("sqlite3.connect('SYNTHETIC_AST_ONLY')", mode="eval").body)
    elif position == "decorator":
        function.decorator_list.append(ast.parse("sqlite3.connect('SYNTHETIC_AST_ONLY')", mode="eval").body)
    else:
        function.body.extend(ast.parse("def extra():\n    sqlite3.connect('SYNTHETIC_AST_ONLY')").body)
    sources["dayu/host/host_store.py"] = ast.unparse(module)
    assert any(error.startswith("UNOWNED_SQLITE_OPENER:") for error in _source_contract_errors(sources))


def test_callsite_oracle_rejects_helper_only_prompt_entry() -> None:
    """用 helper 替换真实命令体时，独立闭包必须拒绝。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: helper-only 冒充真实入口。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    module = ast.parse(sources["dayu/cli/commands/prompt.py"])
    function = _functions(module)["run_prompt_command"]
    function.body = ast.parse("_prepare_cli_host_dependencies()\nreturn 0").body
    sources["dayu/cli/commands/prompt.py"] = ast.unparse(module)
    assert any(error.startswith("REQUIRED_CALL_MISSING:dayu/cli/commands/prompt.py:run_prompt_command:") for error in _source_contract_errors(sources))


@pytest.mark.parametrize("owner", ("create_host_store_connection", "check_legacy_host_store_path"))
def test_callsite_oracle_rejects_sqlite_before_gate(owner: str) -> None:
    """把合法 opener 移到 gate 之前的合成候选也必须失败。

    Args:
        owner: 两个唯一合法 SQLite owner。
    Returns:
        无。
    Raises:
        AssertionError: 同 owner 内的先开库后 gate 被接受。
    """
    sources = {path: (_ROOT / path).read_text(encoding="utf-8") for path in _CALLS}
    module = ast.parse(sources["dayu/host/host_store.py"])
    function = _functions(module)[owner]
    function.body.insert(0, ast.parse("sqlite3.connect('synthetic_only')").body[0])
    sources["dayu/host/host_store.py"] = ast.unparse(module)
    assert "SQLITE_PRECEDES_ADMISSION" in _source_contract_errors(sources)


@pytest.mark.parametrize("entry", tuple(_Entry))
def test_route_oracle_rejects_helper_only_coverage(entry: _Entry) -> None:
    """即使 helper/gate 真实执行，也不能缺少该官方入口帧。

    Args:
        entry: 每个官方调用面。
    Returns:
        无。
    Raises:
        AssertionError: 缺入口的 helper-only 证据被接受。
    """
    assert _route_errors(entry, _ROUTES[entry]) == []
    assert _route_errors(entry, _ROUTES[entry][1:])
    assert _route_errors(entry, ("require_host_store_connection_admission",))
