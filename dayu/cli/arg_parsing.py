"""CLI 参数定义模块。

模块职责：
- 定义命令行解析器（``DayuCliArgumentParser``）。
- 注册各子命令及其参数（interactive / prompt / write / download / upload_* / process* / host）。
- 提供 ``parse_arguments()`` 入口供 ``main()`` 调用。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from typing import NoReturn
from uuid import UUID

from dayu.cli.arguments import DayuCliArguments, PlatformWorkerQueue
from dayu.execution.cli_execution_options import add_execution_option_arguments
from dayu.redaction import RedactingArgumentParser

_SAFE_PLATFORM_LABEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
"""platform 进程标签允许的安全字符。"""

_SAFE_PLATFORM_LABEL_FORBIDDEN_SUBSTRINGS = (
    "://",
    "password",
    "secret",
    "token",
    "apikey",
    "api_key",
    "authorization",
)
"""platform 进程标签禁止携带的 URL 与敏感形态。"""

_MAX_PLATFORM_LABEL_LENGTH = 64
"""platform 进程标签最大长度。"""


class DayuCliArgumentParser(RedactingArgumentParser):
    """`dayu.cli` 顶层参数解析器。

    设计意图：
    - 统一固定 `python -m dayu.cli` 作为程序名，避免暴露 `__main__.py`。
    - 在缺少顶层子命令时输出完整帮助，而不是仅输出一行难读的 usage。
    - 继承 ``RedactingArgumentParser``，确保 error/usage/help 输出中
      的 secret-shaped 值（如 API key）被自动脱敏。
    """

    def error(self, message: str) -> NoReturn:
        """输出更适合人读的参数错误信息，并对 secret-shaped 值脱敏。

        Args:
            message: argparse 生成的错误文案。

        Returns:
            无。

        Raises:
            SystemExit: 参数解析失败时退出。
        """

        if "required: command" in message:
            self.print_help(sys.stderr)
            self.exit(2, "\n错误: 缺少子命令。请先选择一个子命令，再用 `--help` 查看该命令的具体参数。\n")
        else:
            super().error(message)


def _add_global_args(parser: argparse.ArgumentParser) -> None:
    """追加各子命令共享的全局参数。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    _add_workspace_args(parser)
    _add_logging_args(parser)


def _parse_canonical_tenant_id(value: str) -> str:
    """解析 canonical、非零 tenant UUID。

    Args:
        value: ``--tenant-id`` 原始参数。

    Returns:
        与输入逐字相同的 canonical UUID 字符串。

    Raises:
        argparse.ArgumentTypeError: 参数不是 lowercase canonical UUID，
            或者 UUID 为全零值时抛出；错误消息不回显原始值。
    """

    try:
        parsed = UUID(value)
    except (AttributeError, ValueError):
        raise argparse.ArgumentTypeError("tenant-id 必须是规范非零 UUID") from None
    if parsed.int == 0 or str(parsed) != value:
        raise argparse.ArgumentTypeError("tenant-id 必须是规范非零 UUID")
    return value


def _parse_safe_platform_label(value: str) -> str:
    """解析不含路径、URL、空白或敏感形态的 platform 进程标签。

    Args:
        value: ``--worker-id`` 或 ``--scheduler-id`` 原始参数。

    Returns:
        校验通过且保持原样的进程标签。

    Raises:
        argparse.ArgumentTypeError: 标签为空、过长、含非法字符或敏感
            形态时抛出；错误消息不回显原始值。
    """

    lowered = value.lower()
    if (
        not value
        or len(value) > _MAX_PLATFORM_LABEL_LENGTH
        or any(character not in _SAFE_PLATFORM_LABEL_CHARS for character in value)
        or any(marker in lowered for marker in _SAFE_PLATFORM_LABEL_FORBIDDEN_SUBSTRINGS)
    ):
        raise argparse.ArgumentTypeError("进程标识必须是安全标签")
    return value


def _add_workspace_args(parser: argparse.ArgumentParser) -> None:
    """追加工作区与配置目录参数。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument(
        "--base",
        "-b",
        "--workspace",
        type=str,
        default="./workspace",
        help="工作区根目录（默认 ./workspace）",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="配置目录（默认 workspace/config）",
    )


def _add_logging_args(parser: argparse.ArgumentParser) -> None:
    """追加日志等级参数。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    log_level_group = parser.add_mutually_exclusive_group()
    log_level_group.add_argument(
        "--log-level",
        type=str,
        choices=["debug", "verbose", "info", "warn", "error"],
        help="设置日志级别",
    )
    log_level_group.add_argument("--debug", action="store_true", help="日志级别设为 DEBUG")
    log_level_group.add_argument("--verbose", action="store_true", help="日志级别设为 VERBOSE")
    log_level_group.add_argument("--info", action="store_true", help="日志级别设为 INFO")
    log_level_group.add_argument("--quiet", action="store_true", help="日志级别设为 ERROR")


def _add_ticker_arg(
    parser: argparse.ArgumentParser,
    *,
    required: bool,
    help_text: str,
) -> None:
    """追加股票代码参数。

    Args:
        parser: 子命令解析器。
        required: 是否必填。
        help_text: 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument(
        "--ticker",
        type=str,
        required=required,
        default=None,
        help=help_text,
    )


def _add_fins_common_args(parser: argparse.ArgumentParser) -> None:
    """追加财报命令通用参数。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    _add_global_args(parser)


def _add_model_name_arg(parser: argparse.ArgumentParser, *, help_text: str) -> None:
    """追加模型名称参数。

    Args:
        parser: 子命令解析器。
        help_text: 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument(
        "--model-name",
        "-m",
        type=str,
        default=None,
        help=help_text,
    )


def _add_date_args(
    parser: argparse.ArgumentParser,
    *,
    filing_date_help: str,
    report_date_help: str,
) -> None:
    """追加披露日期与报告日期参数。

    Args:
        parser: 子命令解析器。
        filing_date_help: `--filing-date` 帮助文案。
        report_date_help: `--report-date` 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--filing-date", dest="filing_date", default=None, help=filing_date_help)
    parser.add_argument("--report-date", dest="report_date", default=None, help=report_date_help)


def _add_company_meta_args(
    parser: argparse.ArgumentParser,
    *,
    company_name_help: str,
    infer_help: str,
) -> None:
    """追加公司元信息与别名推断参数。

    Args:
        parser: 子命令解析器。
        company_name_help: `--company-name` 帮助文案。
        infer_help: `--infer` 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.set_defaults(company_id=None)
    parser.add_argument(
        "--company-name",
        dest="company_name",
        default=None,
        help=company_name_help,
    )
    parser.add_argument(
        "--infer",
        action="store_true",
        help=infer_help,
    )


def _add_overwrite_arg(parser: argparse.ArgumentParser, *, help_text: str) -> None:
    """追加覆盖开关参数。

    Args:
        parser: 子命令解析器。
        help_text: 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--overwrite", action="store_true", help=help_text)


def _add_reset_arg(parser: argparse.ArgumentParser, *, help_text: str) -> None:
    """追加重置开关参数。

    Args:
        parser: 子命令解析器。
        help_text: 帮助文案。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--reset", action="store_true", help=help_text)


def _record_import_semantic_occurrence(
    namespace: argparse.Namespace,
    dest: str,
    value: bool | str,
) -> None:
    """记录 import 语义参数的出现：首次写值，重复置 repeated 并递增 seen。

    argparse 的普通 ``store``/``store_true`` action 对重复参数静默取
    最后一个值或折叠为 ``True``，会掩盖 operator 的重复语义输入；本
    辅助函数在首次出现时把 ``value`` 写入 ``dest``，后续出现只把
    ``<dest>_repeated`` 置为 ``True`` 并把 ``<dest>_seen`` 计数递增，
    由 ``run_init_command`` 统一做 fail-closed 语义 gate。

    Args:
        namespace: 参数命名空间。
        dest: 目标字段名。
        value: 首次出现时写入 ``dest`` 的值（无值开关为 ``True``，
            带值参数为字符串值）。

    Returns:
        无。

    Raises:
        无。
    """

    seen = int(getattr(namespace, f"{dest}_seen", 0))
    if seen:
        setattr(namespace, f"{dest}_repeated", True)
    else:
        setattr(namespace, dest, value)
    setattr(namespace, f"{dest}_seen", seen + 1)


class _ImportSemanticFlag(argparse.Action):
    """import mode 无值开关 action：首次出现写 ``True`` 并记录重复。

    用于 ``--import-existing-workspace``。argparse 的普通
    ``store_true`` action 会把重复开关静默折叠为 ``True``，掩盖
    operator 的重复语义输入；本 action 首次出现写入 ``True``，后续
    出现只记录 ``<dest>_repeated`` 与 ``<dest>_seen``。
    """

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Sequence[str] | None,
        option_string: str | None = None,
    ) -> None:
        """记录无值开关出现并检测重复出现。

        Args:
            parser: 当前解析器。
            namespace: 参数命名空间。
            values: 无值开关的解析值；本 action 不使用，恒为 ``[]``
                或 ``None``。
            option_string: 命中的选项字符串。

        Returns:
            无。

        Raises:
            无。
        """

        del parser, values, option_string
        _record_import_semantic_occurrence(namespace, self.dest, True)


class _ImportSemanticValue(argparse.Action):
    """import mode 单字符串值参数 action：首次出现写值并记录重复。

    用于 ``--import-manifest`` 与 ``--target-tenant-id``。首次出现时
    把字符串值写入 ``dest``；后续出现只记录 ``<dest>_repeated`` 与
    ``<dest>_seen``。解析器传入非字符串值时 fail closed，本 action
    只接受单字符串值。
    """

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[str] | None,
        option_string: str | None = None,
    ) -> None:
        """记录单字符串值出现并检测重复出现。

        Args:
            parser: 当前解析器。
            namespace: 参数命名空间。
            values: 本次出现的值；只接受单字符串。
            option_string: 命中的选项字符串。

        Returns:
            无。

        Raises:
            argparse.ArgumentError: 解析器传入非字符串值时抛出。
        """

        if not isinstance(values, str):
            raise argparse.ArgumentError(
                self,
                f"{option_string or self.option_strings[0]} must be a single string value",
            )
        _record_import_semantic_occurrence(namespace, self.dest, values)


def _add_ci_arg(parser: argparse.ArgumentParser) -> None:
    """追加 CI 快照导出开关。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument("--ci", action="store_true", help="是否追加导出 search_document 与 query_xbrl_facts 快照")


def _add_fins_download_args(parser: argparse.ArgumentParser) -> None:
    """追加 `download` 子命令参数。"""

    _add_ticker_arg(
        parser,
        required=True,
        help_text="股票代码；支持 CSV，如 BABA,9988,9988.HK，其中第一个值为 canonical ticker",
    )
    parser.add_argument(
        "--forms",
        dest="form_type",
        nargs="+",
        default=None,
        help="可选 form 列表（支持简写，如 10Q 10K DEF14A）",
    )
    parser.add_argument("--start", dest="start_date", default=None, help="可选开始日期（YYYY/ YYYY-MM/ YYYY-MM-DD）")
    parser.add_argument("--end", dest="end_date", default=None, help="可选结束日期（YYYY/ YYYY-MM/ YYYY-MM-DD）")
    _add_overwrite_arg(parser, help_text="是否覆盖已存在结果")
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="是否基于本地已下载 filings 重建 meta/manifest（不重新下载）",
    )
    parser.add_argument(
        "--infer",
        action="store_true",
        help="使用 FMP 推断 ticker_aliases；infer 成功时与显式 CSV alias 合并，下载阶段还会继续与 SEC alias 合并，失败时回退到显式 CSV alias",
    )
    _add_fins_common_args(parser)


def _add_fins_upload_filing_args(parser: argparse.ArgumentParser) -> None:
    """追加 `upload_filing` 子命令参数。"""

    _add_ticker_arg(
        parser,
        required=True,
        help_text="股票代码；支持 CSV，如 BABA,9988,9988.HK，其中第一个值为 canonical ticker",
    )
    parser.add_argument(
        "--action",
        dest="action",
        default=None,
        choices=["create", "update", "delete"],
        help="财报动作类型（默认仅自动判定 create/update；delete 必须显式传入）",
    )
    parser.add_argument("--files", nargs="+", default=None, help="上传文件列表")
    parser.add_argument("--fiscal-year", dest="fiscal_year", type=int, required=True, help="财年")
    parser.add_argument(
        "--fiscal-period", dest="fiscal_period", required=True, help="财季或年度标识（Q1/Q2/Q3/Q4/FY/H1）"
    )
    parser.add_argument("--amended", action="store_true", help="财报是否修订版")
    _add_date_args(
        parser,
        filing_date_help="可选披露日期",
        report_date_help="可选报告日期",
    )
    _add_company_meta_args(
        parser,
        company_name_help="公司名称（仅在 meta.json 不存在时 create/update 必填；若显式传入，则优先于 --infer 返回值）",
        infer_help="使用 FMP 推断 ticker_aliases；成功时与显式 CSV alias 合并，且仅在未传 --company-name 时回退使用 FMP 公司名",
    )
    _add_overwrite_arg(parser, help_text="是否覆盖已存在结果")
    _add_fins_common_args(parser)


def _add_fins_upload_material_args(parser: argparse.ArgumentParser) -> None:
    """追加 `upload_material` 子命令参数。"""

    _add_ticker_arg(
        parser,
        required=True,
        help_text="股票代码；支持 CSV，如 BABA,9988,9988.HK，其中第一个值为 canonical ticker",
    )
    parser.add_argument(
        "--action",
        dest="action",
        default=None,
        choices=["create", "update", "delete"],
        help="材料动作类型（默认仅自动判定 create/update；delete 必须显式传入）",
    )
    parser.add_argument("--forms", dest="form_type", required=True, help="材料 form_type")
    parser.add_argument("--material-name", dest="material_name", required=True, help="材料名称")
    parser.add_argument("--files", nargs="+", default=None, help="上传文件列表")
    parser.add_argument(
        "--document-id",
        dest="document_id",
        default=None,
        help="文档 ID；若传入则必须与按 form_type/material_name/fiscal 生成的稳定 ID 一致",
    )
    parser.add_argument(
        "--internal-document-id",
        dest="internal_document_id",
        default=None,
        help="内部文档 ID；material 场景下与 document_id 恒等，若传入则必须与稳定 ID 一致",
    )
    parser.add_argument("--fiscal-year", dest="fiscal_year", type=int, default=None, help="可选财年")
    parser.add_argument("--fiscal-period", dest="fiscal_period", default=None, help="可选财期")
    _add_date_args(
        parser,
        filing_date_help="可选披露日期",
        report_date_help="可选报告日期",
    )
    _add_company_meta_args(
        parser,
        company_name_help="公司名称（仅在 meta.json 不存在时 create/update 必填；若显式传入，则优先于 --infer 返回值）",
        infer_help="使用 FMP 推断 ticker_aliases；成功时与显式 CSV alias 合并，且仅在未传 --company-name 时回退使用 FMP 公司名",
    )
    _add_overwrite_arg(parser, help_text="是否覆盖已存在结果")
    _add_fins_common_args(parser)


def _add_fins_upload_filings_from_args(parser: argparse.ArgumentParser) -> None:
    """追加 `upload_filings_from` 子命令参数。"""

    _add_ticker_arg(
        parser,
        required=True,
        help_text="股票代码；支持 CSV，如 BABA,9988,9988.HK，其中第一个值为 canonical ticker",
    )
    parser.add_argument("--from", dest="source_dir", required=True, help="待扫描文件目录")
    parser.add_argument(
        "--action",
        dest="action",
        default=None,
        choices=["create", "update"],
        help="可选生成脚本中的固定上传动作（默认留空，执行时自动判定）",
    )
    parser.add_argument(
        "--output", dest="output_script", default=None, help="输出脚本路径，默认写到 --base 指向的 workspace 根目录下"
    )
    parser.add_argument("--recursive", action="store_true", help="是否递归扫描子目录")
    parser.add_argument("--amended", action="store_true", help="生成命令时附加 --amended")
    _add_date_args(
        parser,
        filing_date_help="批量附加披露日期",
        report_date_help="批量附加报告日期",
    )
    _add_company_meta_args(
        parser,
        company_name_help="公司名称（仅在工作区缺少 meta.json 时用于首条生成命令；若显式传入，则优先于 --infer 返回值）",
        infer_help="使用 FMP 推断 ticker_aliases；成功时与显式 CSV alias 合并，且仅在未传 --company-name 时回退使用 FMP 公司名",
    )
    _add_overwrite_arg(parser, help_text="生成命令时附加 --overwrite")
    parser.add_argument(
        "--material-forms",
        dest="material_forms",
        default=None,
        help="强制覆盖 material 的 form_type；留空则按路由表自动识别",
    )
    _add_fins_common_args(parser)


def _add_fins_process_args(parser: argparse.ArgumentParser) -> None:
    """追加 `process` 子命令参数。"""

    _add_ticker_arg(parser, required=True, help_text="股票代码")
    parser.add_argument(
        "--document-id",
        dest="document_ids",
        action="append",
        default=None,
        help="仅处理指定文档 ID；可重复传入，也支持单个参数中用逗号分隔多个 ID",
    )
    _add_overwrite_arg(parser, help_text="是否覆盖已存在结果")
    _add_ci_arg(parser)
    _add_fins_common_args(parser)


def _add_fins_process_single_args(parser: argparse.ArgumentParser) -> None:
    """追加 `process_filing/process_material` 子命令参数。"""

    _add_ticker_arg(parser, required=True, help_text="股票代码")
    parser.add_argument("--document-id", dest="document_id", required=True, help="文档 ID")
    _add_overwrite_arg(parser, help_text="是否覆盖已存在结果")
    _add_ci_arg(parser)
    _add_fins_common_args(parser)


def _add_agent_args(parser: argparse.ArgumentParser) -> None:
    """追加 Agent 运行时参数（interactive / write 子命令共用，不含 --model-name）。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    add_execution_option_arguments(parser)


def _add_thinking_args(parser: argparse.ArgumentParser) -> None:
    """追加 thinking 回显开关。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument(
        "--thinking",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="是否回显 thinking 增量（默认: --no-thinking）",
    )


def _add_write_args(parser: argparse.ArgumentParser) -> None:
    """追加 write 子命令专用参数。

    Args:
        parser: 子命令解析器。

    Returns:
        无。

    Raises:
        无。
    """

    parser.add_argument(
        "--audit-model-name",
        type=str,
        default=None,
        help="审计模型配置名称（未传时使用 audit/confirm scene manifest 的 model.default_name）",
    )
    parser.add_argument(
        "--fallback-model-name",
        type=str,
        default=None,
        help="主写作模型仅在供应商可用性故障时使用的显式后备模型",
    )
    parser.add_argument(
        "--audit-fallback-model-name",
        type=str,
        default=None,
        help="审计模型仅在供应商可用性故障时使用的显式后备模型",
    )
    parser.add_argument(
        "--challenger-model-name",
        type=str,
        default=None,
        help="启用隔离 Challenger 运行，并覆盖其主写作场景模型名",
    )
    parser.add_argument(
        "--challenger-audit-model-name",
        type=str,
        default=None,
        help="启用隔离 Challenger 运行，并覆盖其审计场景模型名",
    )
    parser.add_argument(
        "--challenger-output",
        type=str,
        default=None,
        help="Challenger 输出目录（默认: Champion 输出目录同级的 <name>-challenger）",
    )
    template_group = parser.add_mutually_exclusive_group()
    template_group.add_argument(
        "--template",
        type=str,
        default=None,
        help="写作模板文件路径（默认: workspace/assets/定性分析模板.md，回退 dayu/assets/定性分析模板.md）",
    )
    template_group.add_argument(
        "--research-template",
        type=str,
        default=None,
        help="按名称使用研究模板（auto/common/consumer/cyclical/technology/financial）；auto 缺少 manifest 时先归因再写作",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="写作输出目录（默认: workspace/draft/{ticker}）",
    )
    parser.add_argument(
        "--write-max-retries",
        type=int,
        default=2,
        help="章节审计失败后的最大重写次数（默认: 2）",
    )
    parser.add_argument(
        "--write-max-model-requests",
        type=int,
        default=None,
        help="当前写作阶段允许的最大模型请求数；达到后阻止新的 Scene",
    )
    parser.add_argument(
        "--write-max-total-tokens",
        type=int,
        default=None,
        help="当前写作阶段允许的最大总 Token 数；达到后阻止新的 Scene",
    )
    parser.add_argument(
        "--write-max-estimated-cost",
        type=float,
        default=None,
        help="当前写作阶段允许的最大估算成本；必须同时指定预算币种",
    )
    parser.add_argument(
        "--write-budget-currency",
        type=str,
        default=None,
        help="估算成本预算币种（如 CNY/USD）",
    )
    parser.add_argument(
        "--chapter",
        type=str,
        default=None,
        help="仅写指定章节（如 '业务分析'），省略时执行全部章节",
    )
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否启用断点恢复（默认: --resume）",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="仅执行写作，不运行 audit/confirm/repair；全文和 --chapter 模式均生效",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="放宽第0章和第10章的 audit 前置门禁；全文和单章模式均生效",
    )
    parser.add_argument(
        "--infer",
        action="store_true",
        help="仅执行公司级 facet 归因并写回 manifest，不进入写作阶段",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="仅检查本次写作所需模型、scene 与环境变量，不创建 Host run 或写作产物",
    )
    parser.add_argument(
        "--materialize-research",
        action="store_true",
        help="写作成功后从最终 manifest 生成一致的 research bundle 与 workbook",
    )
    parser.add_argument(
        "--research-base",
        type=str,
        default=None,
        help="research 工件根目录（默认: workspace/<ticker>）",
    )
    parser.add_argument(
        "--overwrite-research",
        action="store_true",
        help="允许覆盖已存在的 research 生成工件",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="仅读取写作输出目录并打印上次写作流水线运行报告，不进入写作阶段",
    )
    parser.add_argument(
        "--reprice-costs",
        action="store_true",
        help="与 --summary 同用；按当前模型目录只读重估历史 usage 成本，不改写 run_summary.json",
    )
    parser.add_argument(
        "--routing-history-root",
        type=str,
        default=None,
        help=("与 --summary 同用；只读扫描目录下最近 20 份 run_summary.json，展示最近 5 次与基线的模型路由健康趋势"),
    )
    parser.add_argument(
        "--routing-proposal-input",
        type=str,
        default=None,
        help=("与 --summary 和 --routing-history-root 同用；只读验证已导出的 Challenger 提案是否仍绑定当前历史"),
    )
    parser.add_argument(
        "--routing-proposal-output",
        type=str,
        default=None,
        help=("与 --summary 和 --routing-history-root 同用；将带来源指纹的 Challenger 提案凭据原子写入指定 JSON 文件"),
    )
    parser.add_argument(
        "--overwrite-routing-proposal",
        action="store_true",
        help="允许覆盖内容不同的 Challenger 提案凭据；相同内容始终幂等",
    )
    parser.add_argument(
        "--challenger-promotion-proposal-output",
        type=str,
        default=None,
        help=("与 --summary 同用；从已完成双跑的原始比较产物不可变导出仅供人工审查的晋升提案"),
    )
    parser.add_argument(
        "--challenger-promotion-proposal-input",
        type=str,
        default=None,
        help=("与 --summary 同用；只读验证晋升提案绑定的运行摘要和比较产物是否仍保持当前"),
    )
    parser.add_argument(
        "--challenger-config-change-request-output",
        type=str,
        default=None,
        help=(
            "Use with --summary and a current promotion proposal input; "
            "immutably export a review-only scene routing change request"
        ),
    )
    parser.add_argument(
        "--challenger-config-change-request-input",
        type=str,
        default=None,
        help=(
            "Use with --summary; verify a configuration change request, "
            "or bind it when issuing a short-lived human approval"
        ),
    )
    parser.add_argument(
        "--challenger-config-change-approval-request",
        type=str,
        default=None,
        help=("Use with --summary and a change request input; read the human approval confirmation JSON"),
    )
    parser.add_argument(
        "--challenger-config-change-approval-output",
        type=str,
        default=None,
        help=(
            "Use with the approval request option; immutably write a "
            "short-lived credential without applying configuration"
        ),
    )
    parser.add_argument(
        "--challenger-config-change-approval-input",
        type=str,
        default=None,
        help=(
            "Use with --summary to verify an approval, or with "
            "--preflight-only and a pre-application plan operation. "
            "It is consumed only by the explicit configuration "
            "application mode"
        ),
    )
    parser.add_argument(
        "--write-routing-snapshot-output",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only; immutably export the currently "
            "resolved write-scene model routing without changing config"
        ),
    )
    parser.add_argument(
        "--write-live-smoke-plan-output",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only; immutably export one bounded "
            "single-chapter live smoke execution plan without calling models"
        ),
    )
    parser.add_argument(
        "--challenger-config-preapplication-plan-output",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only, an approval input, and a routing "
            "snapshot output; export an immutable rollback-complete plan"
        ),
    )
    parser.add_argument(
        "--challenger-config-preapplication-plan-input",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only and an approval input; verify a plan against a freshly resolved routing snapshot"
        ),
    )
    parser.add_argument(
        "--apply-write-model-configuration",
        action="store_true",
        help=(
            "Run only the single-use transactional configuration "
            "application gate; never starts writing or calls a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-application-plan-input",
        type=str,
        default=None,
        help=("Use only with --apply-write-model-configuration; read the rollback-complete pre-application plan"),
    )
    parser.add_argument(
        "--challenger-config-application-receipt-output",
        type=str,
        default=None,
        help=(
            "Use only with --apply-write-model-configuration; immutably "
            "record application, exact rollback, or recovery status"
        ),
    )
    parser.add_argument(
        "--challenger-config-application-receipt-input",
        type=str,
        default=None,
        help=(
            "Use only with --preflight-only; verify an application "
            "receipt against a freshly resolved full routing snapshot"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-plan-output",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only and an applied receipt; immutably export an exact-byte operator rollback plan"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-plan-input",
        type=str,
        default=None,
        help=(
            "Use with --preflight-only and an applied receipt to verify "
            "a plan, or with --rollback-write-model-configuration to "
            "execute its approved exact restore"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-approval-request",
        type=str,
        default=None,
        help=("Use with a verified rollback plan input; read explicit human approval confirmation JSON"),
    )
    parser.add_argument(
        "--challenger-config-rollback-approval-output",
        type=str,
        default=None,
        help=(
            "Use with the rollback approval request; immutably issue "
            "a short-lived single-use credential without rolling back"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-approval-input",
        type=str,
        default=None,
        help=(
            "Use with preflight to verify a short-lived approval, or "
            "with --rollback-write-model-configuration to consume it "
            "exactly once"
        ),
    )
    parser.add_argument(
        "--rollback-write-model-configuration",
        action="store_true",
        help=(
            "Run only the single-use transactional exact-byte operator rollback; never starts writing or calls a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-receipt-output",
        type=str,
        default=None,
        help=(
            "Use only with --rollback-write-model-configuration; "
            "immutably record rollback, applied-state recovery, or "
            "manual-recovery status"
        ),
    )
    parser.add_argument(
        "--challenger-config-rollback-receipt-input",
        type=str,
        default=None,
        help=(
            "Use only with --preflight-only; verify an operator "
            "rollback receipt against a freshly resolved full routing "
            "snapshot"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-receipt-input",
        type=str,
        default=None,
        help=(
            "Use only for a recovery_failed operator rollback receipt; "
            "inspect exact recovery evidence without preflight, model "
            "calls, approval consumption, or configuration mutation"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-evidence-output",
        type=str,
        default=None,
        help=(
            "Use with the manual recovery receipt input; immutably "
            "export exact known candidate bytes and observed target "
            "states for independent human review"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-evidence-input",
        type=str,
        default=None,
        help=(
            "Use only to plan an exact manual recovery; read immutable "
            "evidence previously exported from a recovery_failed receipt"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-selection-request",
        type=str,
        default=None,
        help=(
            "Use with manual recovery evidence input; read the explicit "
            "human applied-or-preapplication state selection JSON"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-plan-output",
        type=str,
        default=None,
        help=(
            "Use with evidence and selection inputs; immutably export an exact-byte plan without changing configuration"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-plan-input",
        type=str,
        default=None,
        help=(
            "Read an immutable manual recovery plan when issuing its "
            "independent approval or executing the approved recovery"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-approval-request",
        type=str,
        default=None,
        help=("Use with a manual recovery plan input; read independent short-lived approval confirmation JSON"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-approval-output",
        type=str,
        default=None,
        help=(
            "Use with the approval request; immutably issue a single-use "
            "manual recovery credential without changing configuration"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-approval-input",
        type=str,
        default=None,
        help=(
            "Use only with --recover-write-model-configuration; consume the exact manual recovery approval at most once"
        ),
    )
    parser.add_argument(
        "--recover-write-model-configuration",
        action="store_true",
        help=("Run only the selected exact-state manual recovery transaction; never starts writing or calls a model"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-receipt-output",
        type=str,
        default=None,
        help=(
            "Use only with --recover-write-model-configuration; "
            "immutably record recovery, exact starting-state restore, "
            "or manual-intervention status"
        ),
    )
    parser.add_argument(
        "--verify-write-model-configuration-manual-recovery",
        action="store_true",
        help=(
            "Independently verify one immutable manual recovery receipt "
            "and current configuration without mutation, approval "
            "consumption, or model calls"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-verification-receipt-input",
        type=str,
        default=None,
        help=(
            "Use only with "
            "--verify-write-model-configuration-manual-recovery; read "
            "the immutable manual recovery receipt to verify"
        ),
    )
    parser.add_argument(
        "--clear-write-model-configuration-manual-recovery",
        action="store_true",
        help=(
            "Independently clear the latest recovered configuration "
            "incident after a fresh current-state verification; never "
            "changes configuration, consumes approval, or calls a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-clearance-receipt-input",
        type=str,
        default=None,
        help=(
            "Use only with "
            "--clear-write-model-configuration-manual-recovery; read "
            "the exact latest manual recovery receipt"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-clearance-request",
        type=str,
        default=None,
        help=("Use only with manual recovery clearance; read the explicit independent human clearance request JSON"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-clearance-output",
        type=str,
        default=None,
        help=("Use only with manual recovery clearance; immutably export the durable normal-write clearance"),
    )
    parser.add_argument(
        "--revoke-write-model-configuration-manual-recovery-clearance",
        action="store_true",
        help=(
            "Immutably revoke the latest exact manual recovery "
            "clearance and block normal writes; never changes "
            "configuration, consumes approval, or calls a model"
        ),
    )
    parser.add_argument(
        ("--challenger-config-manual-recovery-clearance-revocation-receipt-input"),
        type=str,
        default=None,
        help=("Use only with manual recovery clearance revocation; read the exact latest manual recovery receipt"),
    )
    parser.add_argument(
        ("--challenger-config-manual-recovery-clearance-revocation-clearance-input"),
        type=str,
        default=None,
        help=("Use only with manual recovery clearance revocation; read the exact authoritative clearance"),
    )
    parser.add_argument(
        ("--challenger-config-manual-recovery-clearance-revocation-request"),
        type=str,
        default=None,
        help=("Use only with manual recovery clearance revocation; read the explicit human revocation request JSON"),
    )
    parser.add_argument(
        ("--challenger-config-manual-recovery-clearance-revocation-output"),
        type=str,
        default=None,
        help=("Use only with manual recovery clearance revocation; immutably export the durable revocation"),
    )
    parser.add_argument(
        ("--restart-write-model-configuration-manual-recovery-after-clearance-revocation"),
        action="store_true",
        help=(
            "Validate the latest exact revoked clearance and export "
            "fresh standard evidence for a new manual recovery "
            "transaction; never changes configuration, consumes "
            "approval, or calls a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-restart-receipt-input",
        type=str,
        default=None,
        help=("Use only with revoked-clearance recovery restart; read the exact latest manual recovery receipt"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-restart-clearance-input",
        type=str,
        default=None,
        help=("Use only with revoked-clearance recovery restart; read the exact authoritative clearance"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-restart-revocation-input",
        type=str,
        default=None,
        help=("Use only with revoked-clearance recovery restart; read the exact authoritative clearance revocation"),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-restart-evidence-output",
        type=str,
        default=None,
        help=(
            "Use only with revoked-clearance recovery restart; immutably export fresh standard manual recovery evidence"
        ),
    )
    parser.add_argument(
        "--check-write-model-configuration-manual-recovery-gate",
        action="store_true",
        help=(
            "Read and report the durable manual recovery gate without "
            "starting normal preflight, constructing Host dependencies, "
            "consuming approval, changing configuration, or calling a "
            "model"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-gate-output",
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery gate check; "
            "immutably export the timestamped, fingerprinted gate JSON "
            "outside the configuration root"
        ),
    )
    parser.add_argument(
        "--verify-write-model-configuration-manual-recovery-gate",
        action="store_true",
        help=(
            "Independently compare one exported manual recovery gate "
            "snapshot with a fresh local assessment without authorizing "
            "a write, constructing Host dependencies, changing "
            "configuration, consuming approval, or calling a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-gate-input",
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery gate "
            "verification; read one exact exported gate v4 snapshot "
            "outside the configuration root"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-gate-verification-output",
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery gate "
            "verification; immutably export the self-contained "
            "verification receipt outside the configuration root"
        ),
    )
    parser.add_argument(
        (
            "--revalidate-write-model-configuration-manual-recovery-"
            "gate-verification"
        ),
        action="store_true",
        help=(
            "Revalidate one saved manual recovery gate verification "
            "receipt, its exact bound gate snapshot, and the fresh local "
            "gate state without authorizing a write, constructing Host "
            "dependencies, changing configuration, consuming approval, "
            "or calling a model"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-gate-verification-"
            "input"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated gate-verification "
            "revalidation; read one exact saved verification receipt "
            "outside the configuration root"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-gate-verification-"
            "revalidation-output"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated gate-verification "
            "revalidation; immutably export the self-contained "
            "revalidation receipt outside the configuration root"
        ),
    )
    parser.add_argument(
        "--audit-write-model-configuration-manual-recovery-history",
        action="store_true",
        help=(
            "Build a strict read-only timeline of all internal manual "
            "recovery receipts, clearances, revocations, incomplete "
            "transactions, and the current gate without authorizing a "
            "write, constructing Host dependencies, changing "
            "configuration, consuming approval, or calling a model"
        ),
    )
    parser.add_argument(
        "--challenger-config-manual-recovery-audit-timeline-output",
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery history audit; "
            "immutably export the self-contained timeline outside "
            "configuration and authoritative evidence roots"
        ),
    )
    parser.add_argument(
        "--inspect-write-model-configuration-manual-recovery-incident",
        action="store_true",
        help=(
            "Build a self-contained read-only dossier for one exact "
            "manual recovery transaction from a fresh complete history "
            "audit without authorizing a write, constructing Host "
            "dependencies, changing configuration, consuming approval, "
            "or calling a model"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-incident-"
            "transaction-id"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery incident "
            "inspection; select one exact complete or incomplete "
            "transaction from the audited history"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-incident-"
            "dossier-output"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated manual recovery incident "
            "inspection; immutably export the self-contained dossier "
            "outside configuration and authoritative evidence roots"
        ),
    )
    parser.add_argument(
        (
            "--revalidate-write-model-configuration-manual-recovery-"
            "incident-dossier"
        ),
        action="store_true",
        help=(
            "Revalidate one saved manual recovery incident dossier "
            "against current strict recovery history without authorizing "
            "a write, constructing Host dependencies, changing "
            "configuration, consuming approval, or calling a model"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-incident-"
            "dossier-input"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated incident-dossier "
            "revalidation; read one exact saved incident dossier "
            "outside configuration and authoritative evidence roots"
        ),
    )
    parser.add_argument(
        (
            "--challenger-config-manual-recovery-incident-"
            "dossier-revalidation-output"
        ),
        type=str,
        default=None,
        help=(
            "Use only with the dedicated incident-dossier "
            "revalidation; immutably export the self-contained "
            "revalidation receipt outside configuration and "
            "authoritative evidence roots"
        ),
    )
    parser.add_argument(
        "--routing-preflight-approval-request",
        type=str,
        default=None,
        help=(
            "与 --summary、--routing-history-root 和 --routing-proposal-input 同用；读取人工 preflight 审批确认 JSON"
        ),
    )
    parser.add_argument(
        "--routing-preflight-approval-output",
        type=str,
        default=None,
        help=(
            "与 --routing-preflight-approval-request 同用；原子写入仅授权 Champion/Challenger 共同 preflight 的审批凭据"
        ),
    )
    parser.add_argument(
        "--routing-preflight-approval-input",
        type=str,
        default=None,
        help=(
            "与 --preflight-only、--routing-history-root、"
            "--routing-proposal-input 和 Challenger 模型覆盖参数同用；"
            "在 Host 初始化前验证并消费共同 preflight 审批凭据"
        ),
    )
    parser.add_argument(
        "--routing-challenger-run-plan-output",
        type=str,
        default=None,
        help=("与已审批且通过的共同 preflight 同用；原子导出完整双跑的精确模型、模板、输出和预算计划"),
    )
    parser.add_argument(
        "--routing-challenger-run-approval-request",
        type=str,
        default=None,
        help=("与已审批且通过的共同 preflight 同用；读取绑定精确运行计划的人工双跑授权请求"),
    )
    parser.add_argument(
        "--routing-challenger-run-approval-output",
        type=str,
        default=None,
        help=("与 --routing-challenger-run-approval-request 同用；原子写入仅允许一次隔离双跑的授权凭据"),
    )
    parser.add_argument(
        "--routing-challenger-run-approval-input",
        type=str,
        default=None,
        help=("完整 Challenger 双跑必选；在 Host 初始化前验证并原子消费一次性运行授权"),
    )


def _create_parser() -> argparse.ArgumentParser:
    """创建命令行解析器。

    Args:
        无。

    Returns:
        已配置参数的解析器。

    Raises:
        无。
    """

    parser = DayuCliArgumentParser(
        prog="python -m dayu.cli",
        description="公司财报分析工具",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    interactive_parser = subparsers.add_parser("interactive", help="多轮交互终端对话")
    _add_global_args(interactive_parser)
    _add_agent_args(interactive_parser)
    _add_model_name_arg(
        interactive_parser,
        help_text="LLM 配置名称（未传时使用 interactive scene manifest 的 model.default_name）",
    )
    _add_thinking_args(interactive_parser)
    interactive_session_group = interactive_parser.add_mutually_exclusive_group()
    interactive_session_group.add_argument(
        "--label",
        type=str,
        default=None,
        help="恢复或创建指定 label 的可复用对话。",
    )
    interactive_session_group.add_argument(
        "--new-session",
        action="store_true",
        help="删除当前 interactive 会话绑定，并从新会话开始。",
    )

    prompt_parser = subparsers.add_parser("prompt", help="执行单次 prompt 并输出结果")
    _add_global_args(prompt_parser)
    _add_ticker_arg(
        prompt_parser,
        required=False,
        help_text="公司股票代码（可选，指定时启用财报工具）",
    )
    _add_agent_args(prompt_parser)
    prompt_parser.add_argument(
        "prompt",
        type=str,
        help="单次执行的 prompt 文本",
    )
    prompt_parser.add_argument(
        "--label",
        type=str,
        default=None,
        help="把本次 prompt 绑定到指定 label 的可复用对话。",
    )
    _add_model_name_arg(
        prompt_parser,
        help_text="LLM 配置名称（未传时使用 interactive scene manifest 的 model.default_name）",
    )
    _add_thinking_args(prompt_parser)

    write_parser = subparsers.add_parser("write", help="逐章写作或打印上次写作报告")
    _add_global_args(write_parser)
    _add_ticker_arg(
        write_parser,
        required=False,
        help_text="公司股票代码（可选，指定时启用财报工具）",
    )
    _add_agent_args(write_parser)
    _add_model_name_arg(
        write_parser,
        help_text="主写作场景模型名（未传时使用各 scene manifest 的 model.default_name）",
    )
    _add_write_args(write_parser)

    download_parser = subparsers.add_parser("download", help="下载 filings")
    _add_fins_download_args(download_parser)

    upload_filing_parser = subparsers.add_parser("upload_filing", help="上传财报")
    _add_fins_upload_filing_args(upload_filing_parser)

    upload_filings_from_parser = subparsers.add_parser(
        "upload_filings_from",
        help="从目录批量识别财报并生成上传脚本",
    )
    _add_fins_upload_filings_from_args(upload_filings_from_parser)

    upload_material_parser = subparsers.add_parser("upload_material", help="上传材料")
    _add_fins_upload_material_args(upload_material_parser)

    process_parser = subparsers.add_parser("process", help="全量预处理")
    _add_fins_process_args(process_parser)

    process_filing_parser = subparsers.add_parser("process_filing", help="处理单个 filing")
    _add_fins_process_single_args(process_filing_parser)

    process_material_parser = subparsers.add_parser("process_material", help="处理单个 material")
    _add_fins_process_single_args(process_material_parser)

    # 初始化子命令
    init_parser = subparsers.add_parser("init", help="初始化工作区并配置模型供应商")
    init_parser.add_argument(
        "--base",
        "-b",
        type=str,
        default="./workspace",
        help="工作区根目录（默认 ./workspace）",
    )
    _add_reset_arg(
        init_parser,
        help_text="删除工作区下的 .dayu、config、assets 后重新初始化",
    )
    _add_overwrite_arg(init_parser, help_text="覆盖已有配置文件")
    init_parser.add_argument(
        "--import-existing-workspace",
        dest="import_existing_workspace",
        nargs=0,
        default=False,
        action=_ImportSemanticFlag,
        help="显式导入旧 workspace 的 identity/locator（需 --import-manifest 与 --target-tenant-id）",
    )
    init_parser.add_argument(
        "--import-manifest",
        dest="import_manifest",
        default=None,
        action=_ImportSemanticValue,
        help="strict operator manifest JSON 路径（必须位于 --base 指向的 source root 内）",
    )
    init_parser.add_argument(
        "--target-tenant-id",
        dest="target_tenant_id",
        default=None,
        action=_ImportSemanticValue,
        help="目标租户 UUID（当前只能为 default organization）",
    )

    _register_research_template_subcommands(subparsers)

    # 宿主管理子命令
    _register_host_subcommands(subparsers)
    _register_platform_subcommands(subparsers)

    return parser


def _register_platform_subcommands(
    subparsers: argparse._SubParsersAction[DayuCliArgumentParser],
) -> None:
    """注册单租户 durable platform Worker/Scheduler 命令。

    本函数只定义 argparse 结构，不导入 Host、Service、Redis 或 startup
    runtime，从而保持顶层帮助与非法参数路径的冷启动边界。

    Args:
        subparsers: 顶层子命令注册器。

    Returns:
        无。

    Raises:
        无。
    """

    platform_parser = subparsers.add_parser(
        "platform",
        help="运行 durable platform Worker 或 Scheduler",
    )
    platform_parser.set_defaults(worker_id=None, scheduler_id=None)
    platform_subparsers = platform_parser.add_subparsers(
        dest="platform_action",
        required=True,
    )

    worker_parser = platform_subparsers.add_parser(
        "worker",
        help="运行单租户 durable job Worker",
    )
    _add_global_args(worker_parser)
    worker_parser.add_argument(
        "--tenant-id",
        required=True,
        type=_parse_canonical_tenant_id,
        help="外部 operator 已授权的 canonical tenant UUID",
    )
    worker_parser.add_argument(
        "--worker-id",
        type=_parse_safe_platform_label,
        default=None,
        help="安全 Worker 标签；缺省时生成 worker_<12hex>",
    )
    worker_parser.add_argument(
        "--queue",
        dest="platform_worker_queue",
        type=PlatformWorkerQueue,
        choices=tuple(PlatformWorkerQueue),
        default=PlatformWorkerQueue.ORDINARY,
        help="选择普通作业、影子执行、隔离研究续接或隔离影子结算队列",
    )

    scheduler_parser = platform_subparsers.add_parser(
        "scheduler",
        help="运行单租户 durable schedule Scheduler",
    )
    _add_global_args(scheduler_parser)
    scheduler_parser.add_argument(
        "--tenant-id",
        required=True,
        type=_parse_canonical_tenant_id,
        help="外部 operator 已授权的 canonical tenant UUID",
    )
    scheduler_parser.add_argument(
        "--scheduler-id",
        type=_parse_safe_platform_label,
        default=None,
        help="安全 Scheduler 标签；缺省时生成 scheduler_<12hex>",
    )


def _register_research_template_subcommands(subparsers: argparse._SubParsersAction[DayuCliArgumentParser]) -> None:
    """Register local research template management commands."""

    template_parser = subparsers.add_parser(
        "research-template",
        help="管理本地买方研究模板",
        description="列出、预览或复制 Dayu 包内研究模板到 workspace/assets/research_templates。",
    )
    template_subparsers = template_parser.add_subparsers(dest="research_template_action", required=True)

    list_parser = template_subparsers.add_parser("list", help="列出可用研究模板")
    _add_global_args(list_parser)
    list_parser.add_argument("--json", action="store_true", help="以 JSON 输出模板清单")

    show_parser = template_subparsers.add_parser("show", help="打印指定研究模板")
    _add_global_args(show_parser)
    show_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")

    scorecard_parser = template_subparsers.add_parser("scorecard", help="打印研究模板评分卡定义")
    _add_global_args(scorecard_parser)
    scorecard_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")
    scorecard_parser.add_argument("--json", action="store_true", help="以 JSON 输出评分卡")

    evidence_parser = template_subparsers.add_parser("evidence", help="打印研究模板证据要求定义")
    _add_global_args(evidence_parser)
    evidence_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")
    evidence_parser.add_argument("--json", action="store_true", help="以 JSON 输出证据要求")

    schema_parser = template_subparsers.add_parser("schema", help="打印研究模板完整定义模式")
    _add_global_args(schema_parser)
    schema_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")
    schema_parser.add_argument("--json", action="store_true", help="以 JSON 输出完整定义")

    checklist_parser = template_subparsers.add_parser(
        "checklist",
        help="预览研究模板的分析师检查单（默认 Markdown，可选 JSON）",
    )
    _add_global_args(checklist_parser)
    checklist_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")
    checklist_parser.add_argument("--json", action="store_true", help="以 JSON 输出检查单")

    materialize_checklist_parser = template_subparsers.add_parser(
        "materialize-checklist",
        help="把研究模板检查单写入工作区 Markdown 文件",
    )
    _add_global_args(materialize_checklist_parser)
    materialize_checklist_parser.add_argument(
        "name",
        help="模板名称，如 common、consumer、cyclical、technology、financial",
    )
    materialize_checklist_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/{name}.checklist.md",
    )
    materialize_checklist_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的检查单文件")
    materialize_checklist_parser.add_argument("--json", action="store_true", help="以 JSON 输出物化结果")

    copy_parser = template_subparsers.add_parser("copy", help="复制指定模板到工作区")
    _add_global_args(copy_parser)
    copy_parser.add_argument("name", help="模板名称，如 common、consumer、cyclical、technology、financial")
    copy_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/{name}.md",
    )
    copy_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的模板文件")
    copy_parser.add_argument("--json", action="store_true", help="以 JSON 输出复制结果")

    compose_parser = template_subparsers.add_parser("compose", help="合成通用模板与行业模板")
    _add_global_args(compose_parser)
    compose_parser.add_argument("name", help="行业模板名称，如 consumer、cyclical、technology、financial")
    compose_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/common-plus-{name}.md",
    )
    compose_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的合成模板文件")
    compose_parser.add_argument("--json", action="store_true", help="以 JSON 输出合成结果")

    monitoring_rules_parser = template_subparsers.add_parser(
        "monitoring-rules",
        help="从研究模板提取监控变量规则草案",
    )
    _add_global_args(monitoring_rules_parser)
    monitoring_rules_parser.add_argument("name", help="模板名称，如 consumer、cyclical、technology、financial")
    monitoring_rules_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/{name}.monitoring-rules.json",
    )
    monitoring_rules_parser.add_argument("--write", action="store_true", help="写入默认规则草案文件")
    monitoring_rules_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的规则草案文件")

    research_workbook_parser = template_subparsers.add_parser(
        "research-workbook",
        help="把研究模板转换为可追踪的问题与证据工作簿",
    )
    _add_global_args(research_workbook_parser)
    research_workbook_parser.add_argument(
        "name",
        help="模板名称，如 common、consumer、cyclical、technology、financial",
    )
    research_workbook_parser.add_argument("--ticker", default="", help="研究对象证券代码")
    research_workbook_parser.add_argument("--company", default="", help="研究对象公司名称")
    research_workbook_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/{name}.research-workbook.json",
    )
    research_workbook_parser.add_argument("--write", action="store_true", help="写入默认研究工作簿")
    research_workbook_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的研究工作簿")

    validate_research_workbook_parser = template_subparsers.add_parser(
        "validate-research-workbook",
        help="校验研究工作簿结构、证据完整性和模板指纹",
    )
    _add_global_args(validate_research_workbook_parser)
    validate_research_workbook_parser.add_argument(
        "--workbook",
        required=True,
        help="research-workbook JSON 文件路径",
    )

    update_research_workbook_parser = template_subparsers.add_parser(
        "update-research-workbook",
        help="按 item ID 安全更新研究工作簿",
    )
    _add_global_args(update_research_workbook_parser)
    update_research_workbook_parser.add_argument("--workbook", required=True, help="research-workbook JSON 文件路径")
    update_research_workbook_parser.add_argument("--item-id", required=True, help="待更新的稳定 item ID")
    update_research_workbook_parser.add_argument(
        "--status",
        choices=("open", "in_progress", "answered", "blocked", "not_applicable"),
        default=None,
        help="新的研究项状态",
    )
    update_research_workbook_parser.add_argument("--response", default=None, help="研究回答文本")
    update_research_workbook_parser.add_argument("--analyst-notes", default=None, help="分析师备注")
    update_research_workbook_parser.add_argument(
        "--evidence-file",
        default=None,
        help="包含一条证据对象或证据对象数组的 JSON 文件",
    )
    update_research_workbook_parser.add_argument("--write", action="store_true", help="写入不可变备份后更新工作簿")

    rollback_research_workbook_parser = template_subparsers.add_parser(
        "rollback-research-workbook",
        help="预览或恢复研究工作簿的不可变更新备份",
    )
    _add_global_args(rollback_research_workbook_parser)
    rollback_research_workbook_parser.add_argument("--workbook", required=True, help="待恢复的 research-workbook JSON")
    rollback_research_workbook_parser.add_argument(
        "--backup",
        required=True,
        help="同目录 before-update 内容寻址备份路径",
    )
    rollback_research_workbook_parser.add_argument("--write", action="store_true", help="保存当前状态后恢复工作簿")

    source_map_parser = template_subparsers.add_parser(
        "source-map",
        help="生成监控规则数据源绑定草案",
    )
    _add_global_args(source_map_parser)
    source_map_parser.add_argument("name", help="模板名称，如 consumer、cyclical、technology、financial")
    source_map_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/{name}.source-map.json",
    )
    source_map_parser.add_argument("--write", action="store_true", help="写入默认 source-map 草案文件")
    source_map_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的 source-map 草案文件")

    validate_source_map_parser = template_subparsers.add_parser(
        "validate-source-map",
        help="校验 monitoring-rules 与 source-map 是否一致",
    )
    _add_global_args(validate_source_map_parser)
    validate_source_map_parser.add_argument("--rules", required=True, help="monitoring-rules JSON 文件路径")
    validate_source_map_parser.add_argument("--source-map", required=True, help="source-map JSON 文件路径")

    source_bindings_parser = template_subparsers.add_parser(
        "source-bindings",
        help="预览或写入经人工批准的 Dayu 数据源绑定",
    )
    _add_global_args(source_bindings_parser)
    source_bindings_parser.add_argument("--source-map", required=True, help="待绑定 source-map JSON 文件路径")
    source_bindings_parser.add_argument("--approval", required=True, help="source binding approval JSON 文件路径")
    source_bindings_parser.add_argument("--write", action="store_true", help="写入不可变备份后原地更新 source-map")

    rollback_source_bindings_parser = template_subparsers.add_parser(
        "rollback-source-bindings",
        help="预览或恢复由 source-bindings 创建的不可变备份",
    )
    _add_global_args(rollback_source_bindings_parser)
    rollback_source_bindings_parser.add_argument(
        "--source-map",
        required=True,
        help="待恢复的 source-map JSON 文件路径",
    )
    rollback_source_bindings_parser.add_argument(
        "--backup",
        required=True,
        help="同目录 before-bindings 或 before-rollback 内容寻址快照路径",
    )
    rollback_source_bindings_parser.add_argument(
        "--write",
        action="store_true",
        help="保存当前状态后原地恢复 source-map",
    )

    source_binding_history_parser = template_subparsers.add_parser(
        "source-binding-history",
        help="审计 source-map 旁的绑定与回滚快照",
    )
    _add_global_args(source_binding_history_parser)
    source_binding_history_parser.add_argument(
        "--source-map",
        required=True,
        help="待审计的 source-map JSON 文件路径",
    )

    package_manifest_parser = template_subparsers.add_parser(
        "package-manifest",
        help="生成研究模板包索引",
    )
    _add_global_args(package_manifest_parser)
    package_manifest_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认 workspace/assets/research_templates/research-template.manifest.json",
    )
    package_manifest_parser.add_argument("--write", action="store_true", help="写入默认模板包索引文件")
    package_manifest_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的模板包索引文件")

    materialize_parser = template_subparsers.add_parser(
        "materialize",
        help="一键生成指定研究模板的本地使用包",
    )
    _add_global_args(materialize_parser)
    materialize_parser.add_argument(
        "name",
        nargs="?",
        default=None,
        help="模板名称，如 consumer、cyclical、technology、financial；未提供时可配合 --manifest 自动推荐",
    )
    materialize_parser.add_argument(
        "--manifest",
        type=str,
        default=None,
        help="读取包含 company_facets 的 write manifest JSON 来自动选择模板",
    )
    materialize_parser.add_argument(
        "--ticker", type=str, default=None, help="研究对象股票代码；优先于 manifest.config.ticker"
    )
    materialize_parser.add_argument(
        "--company", type=str, default=None, help="研究对象公司名称；优先于 manifest.config.company"
    )
    materialize_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的本地使用包文件")

    refresh_workspace_parser = template_subparsers.add_parser(
        "refresh-workspace",
        help="预览或刷新 research workspace 的报告、计划、状态与 guide",
    )
    _add_global_args(refresh_workspace_parser)
    refresh_workspace_parser.add_argument("--bundle", required=True, help="目标 research bundle JSON 路径")
    refresh_workspace_parser.add_argument(
        "--write",
        action="store_true",
        help="事务式写入全部可重建派生工件；默认仅预览",
    )

    list_bundles_parser = template_subparsers.add_parser(
        "list-bundles",
        help="发现并检查 workspace 中的研究模板 bundle",
    )
    _add_global_args(list_bundles_parser)
    list_bundles_parser.add_argument("--json", action="store_true", help="以 JSON 输出 bundle 及其健康状态")
    list_bundles_parser.add_argument("--recursive", action="store_true", help="递归扫描各公司子目录")

    validate_bundle_parser = template_subparsers.add_parser(
        "validate-bundle",
        help="重新校验一个研究模板 bundle 及其本地工件",
    )
    _add_global_args(validate_bundle_parser)
    validate_bundle_parser.add_argument("--bundle", required=True, help="bundle JSON 文件路径")

    rebind_bundle_parser = template_subparsers.add_parser(
        "rebind-bundle",
        help="预览或刷新 bundle 的源 write manifest 绑定",
    )
    _add_global_args(rebind_bundle_parser)
    rebind_bundle_parser.add_argument("--bundle", required=True, help="bundle JSON 文件路径")
    rebind_bundle_parser.add_argument("--write", action="store_true", help="写入刷新后的绑定并保留不可变备份")

    rollback_bundle_rebind_parser = template_subparsers.add_parser(
        "rollback-bundle-rebind",
        help="预览或恢复 bundle rebind 的内容寻址备份",
    )
    _add_global_args(rollback_bundle_rebind_parser)
    rollback_bundle_rebind_parser.add_argument("--bundle", required=True, help="当前 bundle JSON 文件路径")
    rollback_bundle_rebind_parser.add_argument("--backup", required=True, help="待恢复的 before-rebind 备份路径")
    rollback_bundle_rebind_parser.add_argument("--write", action="store_true", help="恢复精确备份字节并保留当前状态")

    monitoring_plan_parser = template_subparsers.add_parser(
        "monitoring-plan",
        help="从健康 bundle 生成仅供复核的 dry-run 监控执行计划",
    )
    _add_global_args(monitoring_plan_parser)
    monitoring_plan_parser.add_argument("--bundle", required=True, help="bundle JSON 文件路径")
    monitoring_plan_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义计划输出路径；默认与 bundle 同目录",
    )
    monitoring_plan_parser.add_argument("--write", action="store_true", help="写入 monitoring-plan JSON 文件")
    monitoring_plan_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的 monitoring-plan 文件")

    validate_monitoring_plan_parser = template_subparsers.add_parser(
        "validate-monitoring-plan",
        help="校验 monitoring-plan 结构并检测输入文件是否变化",
    )
    _add_global_args(validate_monitoring_plan_parser)
    validate_monitoring_plan_parser.add_argument("--plan", required=True, help="monitoring-plan JSON 文件路径")

    list_monitoring_plans_parser = template_subparsers.add_parser(
        "list-monitoring-plans",
        help="发现并检查 workspace 中的 monitoring-plan",
    )
    _add_global_args(list_monitoring_plans_parser)
    list_monitoring_plans_parser.add_argument("--json", action="store_true", help="以 JSON 输出计划及健康状态")
    list_monitoring_plans_parser.add_argument("--recursive", action="store_true", help="递归扫描各公司子目录")

    monitoring_status_parser = template_subparsers.add_parser(
        "monitoring-status",
        help="汇总 workspace 中所有 monitoring-plan 的看板状态",
    )
    _add_global_args(monitoring_status_parser)
    monitoring_status_parser.add_argument("--recursive", action="store_true", help="递归汇总各公司子目录")
    monitoring_status_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义状态快照输出路径；默认写入 research_templates/monitoring-status.json",
    )
    monitoring_status_parser.add_argument("--write", action="store_true", help="写入 monitoring-status JSON 文件")
    monitoring_status_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的状态快照")

    workbook_status_parser = template_subparsers.add_parser(
        "workbook-status",
        help="汇总 workspace 或 portfolio 中的研究工作簿进度",
    )
    _add_global_args(workbook_status_parser)
    workbook_status_parser.add_argument("--recursive", action="store_true", help="递归汇总各公司子目录")
    workbook_status_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义输出路径；默认写入 research_templates/research-workbook-status.json",
    )
    workbook_status_parser.add_argument("--write", action="store_true", help="写入 workbook status JSON 文件")
    workbook_status_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的 workbook status 快照")

    workbook_report_parser = template_subparsers.add_parser(
        "workbook-report",
        help="把已校验研究工作簿渲染为 Markdown 进度报告",
    )
    _add_global_args(workbook_report_parser)
    workbook_report_parser.add_argument("--workbook", required=True, help="research-workbook JSON 文件路径")
    workbook_report_parser.add_argument("--output", default=None, help="自定义 Markdown 报告输出路径")
    workbook_report_parser.add_argument("--write", action="store_true", help="写入默认 research-progress.md")
    workbook_report_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的进度报告")

    validate_workbook_report_parser = template_subparsers.add_parser(
        "validate-workbook-report",
        help="校验 Markdown 进度报告完整性和 workbook 新鲜度",
    )
    _add_global_args(validate_workbook_report_parser)
    validate_workbook_report_parser.add_argument("--report", required=True, help="research-progress Markdown 路径")
    validate_workbook_report_parser.add_argument("--workbook", required=True, help="对应 research-workbook JSON 路径")

    workbook_report_status_parser = template_subparsers.add_parser(
        "workbook-report-status",
        help="汇总 workspace 或 portfolio 的研究进度报告健康状态",
    )
    _add_global_args(workbook_report_status_parser)
    workbook_report_status_parser.add_argument("--recursive", action="store_true", help="递归汇总各公司子目录")
    workbook_report_status_parser.add_argument(
        "--output",
        default=None,
        help="自定义输出路径；默认写入 research-workbook-report-status.json",
    )
    workbook_report_status_parser.add_argument("--write", action="store_true", help="写入 report status JSON")
    workbook_report_status_parser.add_argument("--overwrite", action="store_true", help="覆盖已有 report status 快照")

    materialize_portfolio_parser = template_subparsers.add_parser(
        "materialize-portfolio",
        help="按 portfolio manifest 批量生成公司研究 bundle 与 dry-run 计划",
    )
    _add_global_args(materialize_portfolio_parser)
    materialize_portfolio_parser.add_argument("--portfolio", required=True, help="portfolio manifest JSON 文件路径")
    materialize_portfolio_parser.add_argument(
        "--overwrite", action="store_true", help="覆盖目标 workspace 中已有生成物"
    )

    preview_portfolio_parser = template_subparsers.add_parser(
        "preview-portfolio",
        help="无写入预览 portfolio 批量物化与文件冲突",
    )
    _add_global_args(preview_portfolio_parser)
    preview_portfolio_parser.add_argument("--portfolio", required=True, help="portfolio manifest JSON 文件路径")
    preview_portfolio_parser.add_argument("--overwrite", action="store_true", help="按覆盖模式评估现有生成物")

    scheduler_manifest_parser = template_subparsers.add_parser(
        "scheduler-manifest",
        help="导出平台无关且默认禁用的监控调度任务清单",
    )
    _add_global_args(scheduler_manifest_parser)
    scheduler_manifest_parser.add_argument("--recursive", action="store_true", help="递归读取各 ticker 子目录计划")
    scheduler_manifest_parser.add_argument("--timezone", default="UTC", help="调度时区标识，默认 UTC")
    scheduler_manifest_parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="自定义清单输出路径；默认写入 research_templates/monitoring-scheduler.json",
    )
    scheduler_manifest_parser.add_argument("--write", action="store_true", help="写入 scheduler manifest JSON")
    scheduler_manifest_parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的 scheduler manifest")

    validate_scheduler_manifest_parser = template_subparsers.add_parser(
        "validate-scheduler-manifest",
        help="校验 scheduler manifest 安全约束与计划指纹",
    )
    _add_global_args(validate_scheduler_manifest_parser)
    validate_scheduler_manifest_parser.add_argument(
        "--manifest", required=True, help="scheduler manifest JSON 文件路径"
    )

    recommend_parser = template_subparsers.add_parser("recommend", help="根据公司 facet 推荐研究模板")
    _add_global_args(recommend_parser)
    recommend_parser.add_argument(
        "--manifest",
        type=str,
        default=None,
        help="读取包含 company_facets 的 write manifest JSON",
    )
    recommend_parser.add_argument(
        "--business-model-tag",
        dest="business_model_tags",
        action="append",
        default=[],
        help="追加主业务类型标签；可重复传入",
    )
    recommend_parser.add_argument(
        "--constraint-tag",
        dest="constraint_tags",
        action="append",
        default=[],
        help="追加关键约束标签；可重复传入",
    )
    recommend_parser.add_argument("--limit", type=int, default=3, help="最多输出推荐数量，默认 3")
    recommend_parser.add_argument("--json", action="store_true", help="以 JSON 输出推荐结果")


def _register_host_subcommands(subparsers: argparse._SubParsersAction[DayuCliArgumentParser]) -> None:
    """注册宿主管理子命令的参数定义。

    这里仅保留 argparse 结构，避免 ``--help``/``parse_args`` 阶段
    提前导入宿主运行时实现模块。

    Args:
        subparsers: 顶层子命令注册器。

    Returns:
        无。

    Raises:
        无。
    """

    sessions_parser = subparsers.add_parser("sessions", help="管理会话")
    _add_global_args(sessions_parser)
    sessions_parser.add_argument("--all", action="store_true", dest="show_all", help="列出全部会话（含已关闭）")
    sessions_parser.add_argument("--source", type=str, default=None, help="按 source 过滤会话")
    sessions_parser.add_argument("--scene", type=str, default=None, help="按 scene 过滤会话")
    sessions_subparsers = sessions_parser.add_subparsers(dest="sessions_action")
    close_parser = sessions_subparsers.add_parser("close", help="关闭会话")
    close_parser.add_argument("session_id", help="要关闭的 session ID")

    runs_parser = subparsers.add_parser("runs", help="管理运行记录")
    _add_global_args(runs_parser)
    runs_parser.add_argument("--all", action="store_true", dest="show_all", help="列出全部 run（含已完成）")
    runs_parser.add_argument("--session", dest="session_id", help="按 session 过滤")

    cancel_parser = subparsers.add_parser("cancel", help="取消运行")
    _add_global_args(cancel_parser)
    cancel_parser.add_argument("run_id", nargs="?", help="要取消的 run ID")
    cancel_parser.add_argument("--session", dest="session_id", help="取消 session 下所有活跃 run")

    host_parser = subparsers.add_parser("host", help="宿主维护")
    _add_global_args(host_parser)
    host_subparsers = host_parser.add_subparsers(dest="host_action")
    host_subparsers.add_parser("cleanup", help="清理孤儿 run 和过期 permit")
    host_subparsers.add_parser("status", help="显示宿主状态")

    conv_parser = subparsers.add_parser(
        "conv",
        help="管理带 label 的可恢复对话",
        description="管理 CLI label registry，查看哪些 label 当前可恢复。",
    )
    _add_global_args(conv_parser)
    conv_subparsers = conv_parser.add_subparsers(dest="conv_action", required=True)
    conv_list_parser = conv_subparsers.add_parser(
        "list",
        help="列出当前 active 的 label 对话",
        description="列出当前 workspace 下 active 的可恢复 label 对话。",
    )
    conv_list_parser.add_argument(
        "--all",
        action="store_true",
        dest="show_all",
        help="额外包含已关闭的 label 对话",
    )
    status_parser = conv_subparsers.add_parser(
        "status",
        help="查看指定 label 对话状态",
        description="查看指定 label 对话的明细状态。",
    )
    status_parser.add_argument("--label", required=True, help="要查看的对话 label")
    remove_parser = conv_subparsers.add_parser(
        "remove",
        help="移除指定 label 对话",
        description="关闭底层 session 并释放指定 label 的可恢复映射。",
    )
    remove_parser.add_argument("--label", required=True, help="要移除的对话 label")


def parse_arguments() -> DayuCliArguments:
    """解析命令行参数。

    Args:
        无。

    Returns:
        由解析器原位填充的 Dayu CLI 参数实例。

    Raises:
        SystemExit: 参数无效、请求帮助或解析器主动结束时抛出。
    """

    return _create_parser().parse_args(namespace=DayuCliArguments())


# ---------------------------------------------------------------------------
# CLI 参数解析共享工具函数
# ---------------------------------------------------------------------------

# 注：``parse_limits_override`` / ``parse_temperature_argument`` 已下沉到
# ``dayu/execution/cli_execution_options.py``，避免 execution/ 层反向依赖 UI 层。
