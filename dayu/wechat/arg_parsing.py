"""WeChat CLI 参数定义与轻量上下文解析。"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NoReturn, TypeAlias

from dayu.execution.cli_execution_options import (
    add_execution_option_arguments,
    build_execution_options_from_args,
)
from dayu.log import Log, set_level_from_flags
from dayu.workspace_paths import DEFAULT_WECHAT_INSTANCE_LABEL, build_wechat_state_dir

if TYPE_CHECKING:
    from dayu.execution.options import ExecutionOptions

MODULE = "APP.WECHAT.MAIN"
DEFAULT_TYPING_INTERVAL_SEC = 8.0
DEFAULT_WECHAT_DELIVERY_MAX_ATTEMPTS = 3
_WECHAT_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

_WechatIdentityDetailV1: TypeAlias = Literal[
    "ARGV_INVALID", "MODULE_INVALID", "OPTION_UNKNOWN", "OPTION_DUPLICATE",
    "OPTION_VALUE_MISSING", "PATH_INVALID", "LABEL_INVALID",
]
_IDENTITY_DETAILS = (
    "ARGV_INVALID", "MODULE_INVALID", "OPTION_UNKNOWN", "OPTION_DUPLICATE",
    "OPTION_VALUE_MISSING", "PATH_INVALID", "LABEL_INVALID",
)
_INSTALLED_RUNTIME_ARGUMENT_LIMIT = 256
_INSTALLED_IDENTITY_LABEL_BYTES_MAX = 1024
_INSTALLED_RUN_FLAGS = frozenset((
    "--debug", "--verbose", "--info", "--quiet", "--debug-sse", "--debug-tool-delta", "--enable-tool-trace",
))
_INSTALLED_RUN_VALUES = frozenset((
    "--base", "--config", "--label", "--typing-interval-sec", "--delivery-max-attempts", "--log-level",
    "--model-name", "--web-provider", "--temperature", "--debug-sse-sample-rate", "--debug-sse-throttle-sec",
    "--tool-timeout-seconds", "--tool-trace-dir", "--max-iterations", "--fallback-mode", "--fallback-prompt",
    "--max-consecutive-failed-tool-batches", "--max-duplicate-tool-calls", "--duplicate-tool-hint-prompt",
    "--doc-limits-json", "--fins-limits-json",
))
_INSTALLED_LOG_FLAGS = frozenset(("--debug", "--verbose", "--info", "--quiet"))


class WechatRuntimeIdentityErrorV1(ValueError):
    """已安装运行定义的有限身份解析错误，不泄漏原始参数。"""

    def __init__(self, *, detail_code: _WechatIdentityDetailV1) -> None:
        """保存固定诊断；参数为闭集detail，返回无，非法值抛ValueError。"""
        if type(detail_code) is not str or detail_code not in _IDENTITY_DETAILS:
            raise ValueError("INVALID_IDENTITY_DETAIL")
        self._detail_code = detail_code
        super().__init__(detail_code)

    @property
    def detail_code(self) -> _WechatIdentityDetailV1:
        """返回只读诊断；无参数，无异常。"""
        return self._detail_code


@dataclass(frozen=True, slots=True, kw_only=True)
class WechatInstalledRuntimeIdentityV1:
    """纯词法运行身份；不声称执行体或目录已经实际观测。"""

    python_executable: Path
    workspace_root: Path
    config_root: Path | None
    instance_label: str
    state_dir: Path
    program_arguments: tuple[str, ...]


def _installed_identity_path(raw: str) -> Path:
    """验证绝对词法路径；参数为原文本，返回Path，坏路径抛身份错误。"""
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeError:
        raise WechatRuntimeIdentityErrorV1(detail_code="PATH_INVALID") from None
    if (
        not raw.startswith("/") or unicodedata.normalize("NFC", raw) != raw
        or "\\" in raw or any(ord(char) < 32 or ord(char) == 127 for char in raw)
        or (raw != "/" and any(part in ("", ".", "..") for part in raw[1:].split("/")))
    ):
        raise WechatRuntimeIdentityErrorV1(detail_code="PATH_INVALID")
    return Path(raw)


def _installed_run_options(arguments: tuple[str, ...]) -> dict[str, str]:
    """按固定arity读取long options；返回原值，非法grammar抛身份错误。"""
    values: dict[str, str] = {}
    seen: set[str] = set()
    index = 0
    while index < len(arguments):
        token = arguments[index]
        name, equal, inline = token.partition("=")
        if name not in _INSTALLED_RUN_FLAGS and name not in _INSTALLED_RUN_VALUES:
            raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_UNKNOWN")
        if name in seen or (name in _INSTALLED_LOG_FLAGS and seen & _INSTALLED_LOG_FLAGS):
            raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_DUPLICATE")
        seen.add(name)
        if name in _INSTALLED_RUN_FLAGS:
            if equal:
                raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_UNKNOWN")
        else:
            if equal:
                value = inline
            else:
                index += 1
                if index >= len(arguments) or arguments[index].startswith("--"):
                    raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_VALUE_MISSING")
                value = arguments[index]
            if not value:
                raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_VALUE_MISSING")
            values[name] = value
        index += 1
    return values


def parse_installed_wechat_runtime_identity_v1(
    *, program_arguments: tuple[str, ...], working_directory: Path | None,
) -> WechatInstalledRuntimeIdentityV1:
    """纯解析已安装WeChat run身份，不读取文件、配置或当前环境。

    Args:
        program_arguments: 保留原token的完整安装argv。
        working_directory: 定义中可选的绝对词法工作目录。
    Returns:
        不可变的workspace、label及state路径身份。
    Raises:
        WechatRuntimeIdentityErrorV1: 参数、模块或身份词法不符合闭集grammar。
    """
    if (
        type(program_arguments) is not tuple or not 4 <= len(program_arguments) <= _INSTALLED_RUNTIME_ARGUMENT_LIMIT
        or any(type(token) is not str for token in program_arguments)
    ):
        raise WechatRuntimeIdentityErrorV1(detail_code="ARGV_INVALID")
    python = _installed_identity_path(program_arguments[0])
    if working_directory is not None:
        if not isinstance(working_directory, Path):
            raise WechatRuntimeIdentityErrorV1(detail_code="PATH_INVALID")
        _installed_identity_path(str(working_directory))
    index = 1
    if program_arguments[index:index + 2] == ("-I", "-B"):
        index += 2
    elif program_arguments[index] in ("-B", "-I"):
        index += 1
    if program_arguments[index:index + 3] != ("-m", "dayu.wechat", "run"):
        raise WechatRuntimeIdentityErrorV1(detail_code="MODULE_INVALID")
    values = _installed_run_options(program_arguments[index + 3:])
    if "--base" not in values:
        raise WechatRuntimeIdentityErrorV1(detail_code="OPTION_VALUE_MISSING")
    workspace = _installed_identity_path(values["--base"])
    config = _installed_identity_path(values["--config"]) if "--config" in values else None
    label = values.get("--label", DEFAULT_WECHAT_INSTANCE_LABEL)
    if _WECHAT_LABEL_PATTERN.fullmatch(label) is None or len(label) > _INSTALLED_IDENTITY_LABEL_BYTES_MAX:
        raise WechatRuntimeIdentityErrorV1(detail_code="LABEL_INVALID")
    return WechatInstalledRuntimeIdentityV1(
        python_executable=python, workspace_root=workspace, config_root=config, instance_label=label,
        state_dir=build_wechat_state_dir(workspace, label=label), program_arguments=program_arguments,
    )


@dataclass(frozen=True)
class ResolvedWechatContext:
    """WeChat 命令解析后的共享上下文。"""

    workspace_root: Path
    config_root: Path | None
    state_dir: Path
    execution_options: "ExecutionOptions"
    delivery_max_attempts: int = DEFAULT_WECHAT_DELIVERY_MAX_ATTEMPTS
    instance_label: str = DEFAULT_WECHAT_INSTANCE_LABEL


class DayuWechatArgumentParser(argparse.ArgumentParser):
    """`dayu.wechat` 顶层参数解析器。"""

    def error(self, message: str) -> NoReturn:
        """输出更适合人读的参数错误信息。

        Args:
            message: argparse 生成的错误文案。

        Returns:
            无。

        Raises:
            SystemExit: 参数解析失败时退出。
        """

        if "required: command" in message:
            self.print_help(sys.stderr)
            self.exit(2, "\n错误: 缺少命令。请先选择一个命令，再用 `--help` 查看该命令的具体参数。\n")
        super().error(message)


def _add_log_level_args(parser: argparse.ArgumentParser) -> None:
    """为 parser 添加日志参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    level_group = parser.add_mutually_exclusive_group()
    parser.add_argument("--log-level", choices=["debug", "verbose", "info", "warn", "error"], default=None)
    level_group.add_argument("--debug", action="store_true", default=False)
    level_group.add_argument("--verbose", action="store_true", default=False)
    level_group.add_argument("--info", action="store_true", default=False)
    level_group.add_argument("--quiet", action="store_true", default=False)


def _add_agent_args(parser: argparse.ArgumentParser) -> None:
    """添加与 interactive 对齐的 Agent 覆盖参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--model-name", default=None, help="覆盖 wechat scene 的模型配置名称")
    add_execution_option_arguments(parser)


def _parse_wechat_label_argument(raw_label: str) -> str:
    """解析并校验 WeChat 实例标签。

    Args:
        raw_label: 原始标签字符串。

    Returns:
        归一化后的实例标签。

    Raises:
        argparse.ArgumentTypeError: 当标签为空或包含非法字符时抛出。
    """

    normalized_label = raw_label.strip()
    if not normalized_label:
        raise argparse.ArgumentTypeError("`--label` 不能为空")
    if _WECHAT_LABEL_PATTERN.fullmatch(normalized_label) is None:
        raise argparse.ArgumentTypeError("`--label` 只允许字母、数字、下划线和连字符，且必须以字母或数字开头")
    return normalized_label


def _add_base_args(parser: argparse.ArgumentParser) -> None:
    """添加工作区与 WeChat 实例参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--base", default="./workspace", help="工作区根目录，默认 ./workspace")
    parser.add_argument("--config", default=None, help="配置目录，默认 <base>/config")
    parser.add_argument(
        "--label",
        default=None,
        type=_parse_wechat_label_argument,
        help="WeChat 实例标签，默认 default；状态目录映射到 <base>/.dayu/wechat-<label>",
    )


def _add_login_args(parser: argparse.ArgumentParser) -> None:
    """添加登录相关参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--relogin", action="store_true", default=False, help="忽略缓存 token，强制重新扫码登录")
    parser.add_argument("--qrcode-timeout-sec", type=float, default=None, help="扫码登录超时秒数")


def _add_run_args(parser: argparse.ArgumentParser) -> None:
    """添加运行相关参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--typing-interval-sec", type=float, default=DEFAULT_TYPING_INTERVAL_SEC, help="发送 typing 的间隔秒数")
    parser.add_argument(
        "--delivery-max-attempts",
        type=int,
        default=DEFAULT_WECHAT_DELIVERY_MAX_ATTEMPTS,
        help="微信 reply delivery 的最大发送次数",
    )


def _add_service_identity_args(parser: argparse.ArgumentParser) -> None:
    """添加 service 控制命令所需的实例参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--base", default="./workspace", help="工作区根目录，默认 ./workspace")
    parser.add_argument(
        "--label",
        default=None,
        type=_parse_wechat_label_argument,
        help="WeChat 实例标签，默认 default；状态目录映射到 <base>/.dayu/wechat-<label>",
    )


def _add_service_list_args(parser: argparse.ArgumentParser) -> None:
    """添加 `service list` 所需的工作区参数。

    Args:
        parser: 待扩展的参数解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--base", default="./workspace", help="工作区根目录，默认 ./workspace")


def _create_parser() -> argparse.ArgumentParser:
    """创建 WeChat CLI 参数解析器。

    Args:
        无。

    Returns:
        顶层 WeChat CLI 参数解析器。

    Raises:
        无。
    """

    parser = DayuWechatArgumentParser(
        prog="python -m dayu.wechat",
        description="Dayu WeChat CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    login_parser = subparsers.add_parser("login", help="扫码登录 WeChat ClawBot")
    _add_base_args(login_parser)
    _add_login_args(login_parser)
    _add_log_level_args(login_parser)

    run_parser = subparsers.add_parser("run", help="使用现有登录态运行 WeChat daemon")
    _add_base_args(run_parser)
    _add_run_args(run_parser)
    _add_log_level_args(run_parser)
    _add_agent_args(run_parser)

    service_parser = subparsers.add_parser("service", help="管理当前平台的用户级系统 service")
    service_subparsers = service_parser.add_subparsers(dest="service_command", required=True)

    service_install_parser = service_subparsers.add_parser("install", help="安装当前平台的 service 定义")
    _add_base_args(service_install_parser)
    _add_run_args(service_install_parser)
    _add_log_level_args(service_install_parser)
    _add_agent_args(service_install_parser)

    service_start_parser = service_subparsers.add_parser("start", help="启动已安装的系统 service")
    _add_service_identity_args(service_start_parser)
    _add_log_level_args(service_start_parser)

    service_restart_parser = service_subparsers.add_parser("restart", help="重启已安装的系统 service")
    _add_service_identity_args(service_restart_parser)
    _add_log_level_args(service_restart_parser)

    service_stop_parser = service_subparsers.add_parser("stop", help="停止已安装的系统 service")
    _add_service_identity_args(service_stop_parser)
    _add_log_level_args(service_stop_parser)

    service_status_parser = service_subparsers.add_parser("status", help="查看系统 service 状态")
    _add_service_identity_args(service_status_parser)
    _add_log_level_args(service_status_parser)

    service_list_parser = service_subparsers.add_parser("list", help="列出当前 workspace 下已安装的系统 service")
    _add_service_list_args(service_list_parser)
    _add_log_level_args(service_list_parser)

    service_uninstall_parser = service_subparsers.add_parser("uninstall", help="卸载系统 service 定义")
    _add_service_identity_args(service_uninstall_parser)
    _add_log_level_args(service_uninstall_parser)

    return parser



def _build_execution_options(args: argparse.Namespace) -> "ExecutionOptions":
    """构建 WeChat 命令的请求级执行选项。

    Args:
        args: 命令行参数对象。

    Returns:
        请求级执行选项。

    Raises:
        SystemExit: 当工具 limits 或 temperature 参数非法时抛出。
    """

    return build_execution_options_from_args(args)


def _resolve_workspace_root(raw_base: str) -> Path:
    """解析工作区根目录。

    Args:
        raw_base: 原始工作区路径。

    Returns:
        归一化后的工作区根目录。

    Raises:
        SystemExit: 当目录不存在或不是目录时抛出。
    """

    workspace_root = Path(raw_base).expanduser().resolve()
    if not workspace_root.exists():
        Log.error(f"工作区目录不存在: {workspace_root}", module=MODULE)
        raise SystemExit(1)
    if not workspace_root.is_dir():
        Log.error(f"工作区路径不是目录: {workspace_root}", module=MODULE)
        raise SystemExit(1)
    return workspace_root


def _resolve_config_root(workspace_root: Path, raw_config_root: str | None) -> Path | None:
    """解析配置目录。

    Args:
        workspace_root: 已解析的工作区根目录。
        raw_config_root: 原始配置目录覆盖值。

    Returns:
        归一化后的配置目录；未显式提供时回退到 ``<workspace>/config``。

    Raises:
        无。
    """

    if raw_config_root:
        return Path(raw_config_root).expanduser().resolve()
    return (workspace_root / "config").resolve()


def _resolve_instance_label(raw_label: str | None) -> str:
    """解析 WeChat 实例标签。

    Args:
        raw_label: 原始实例标签。

    Returns:
        归一化后的实例标签。

    Raises:
        SystemExit: 当标签非法时抛出。
    """

    if raw_label is None:
        return DEFAULT_WECHAT_INSTANCE_LABEL
    try:
        return _parse_wechat_label_argument(raw_label)
    except argparse.ArgumentTypeError as error:
        Log.error(str(error), module=MODULE)
        raise SystemExit(2) from error


def _resolve_state_dir(workspace_root: Path, instance_label: str) -> Path:
    """根据实例标签解析 WeChat 状态目录。

    Args:
        workspace_root: 工作区根目录。
        instance_label: 已解析的实例标签。

    Returns:
        当前实例对应的状态目录路径。

    Raises:
        无。
    """

    return build_wechat_state_dir(workspace_root, label=instance_label).resolve()


def _resolve_command_context(args: argparse.Namespace) -> ResolvedWechatContext:
    """解析 WeChat 命令的共享上下文。

    Args:
        args: 命令行参数对象。

    Returns:
        共享上下文对象。

    Raises:
        SystemExit: 当工作区、标签或执行选项非法时抛出。
    """

    workspace_root = _resolve_workspace_root(args.base)
    instance_label = _resolve_instance_label(getattr(args, "label", None))
    return ResolvedWechatContext(
        workspace_root=workspace_root,
        config_root=_resolve_config_root(workspace_root, getattr(args, "config", None)),
        state_dir=_resolve_state_dir(workspace_root, instance_label),
        execution_options=_build_execution_options(args),
        delivery_max_attempts=int(
            getattr(args, "delivery_max_attempts", DEFAULT_WECHAT_DELIVERY_MAX_ATTEMPTS)
        ),
        instance_label=instance_label,
    )


def setup_loglevel(args: argparse.Namespace) -> None:
    """设置日志级别。

    Args:
        args: 命令行参数对象。

    Returns:
        无。

    Raises:
        无。
    """

    set_level_from_flags(
        log_level=getattr(args, "log_level", None),
        debug=bool(getattr(args, "debug", False)),
        verbose=bool(getattr(args, "verbose", False)),
        info=bool(getattr(args, "info", False)),
        quiet=bool(getattr(args, "quiet", False)),
    )


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """解析 WeChat CLI 参数。

    Args:
        argv: 可选参数列表；为空时读取进程命令行。

    Returns:
        解析后的命令行参数对象。

    Raises:
        SystemExit: 当参数非法时抛出。
    """

    return _create_parser().parse_args(argv)


__all__ = [
    "WechatInstalledRuntimeIdentityV1",
    "WechatRuntimeIdentityErrorV1",
    "parse_installed_wechat_runtime_identity_v1",
    "DEFAULT_TYPING_INTERVAL_SEC",
    "DEFAULT_WECHAT_DELIVERY_MAX_ATTEMPTS",
    "DayuWechatArgumentParser",
    "MODULE",
    "ResolvedWechatContext",
    "parse_arguments",
    "setup_loglevel",
]
