"""工作区迁移统一入口。

所有一次性修复脚本在这里串联。新增规则只需：

1. 在 ``dayu/cli/workspace_migrations/`` 下新建模块；
2. 暴露一个幂等函数；
3. 在 :func:`apply_all_workspace_migrations` 里按顺序调用并打印结果。

**不要**把规则写回 ``init.py``；也不要在此文件里做除"调度 + 汇报"以外的事。

失败语义：任一迁移内部抛错（``OSError`` / ``sqlite3.Error`` / ``json.JSONDecodeError``
等）将原样向上传播，由 ``dayu-cli init`` 命令显式失败。运行 ``init`` 时调用方
负责持有 workspace advisory lock，确保不会有第二个 init 在同一目录上并发改动。
"""

from __future__ import annotations

from pathlib import Path

from dayu.cli.workspace_migrations.conversation_archive_init import (
    migrate_conversation_archive_init,
)
from dayu.cli.workspace_migrations.host_store_rename_concurrency_lane import (
    migrate_host_store_rename_concurrency_lane,
)
from dayu.cli.workspace_migrations.host_store_strip_max_output_tokens import (
    migrate_host_store_strip_max_output_tokens,
)
from dayu.cli.workspace_migrations.platform_jobs import migrate_platform_jobs
from dayu.cli.workspace_migrations.human_sessions import migrate_human_sessions
from dayu.cli.workspace_migrations.o20_profile_schema import migrate_o20_profile_schema
from dayu.cli.workspace_migrations.run_json_write_chapter_lane import (
    migrate_run_json_add_write_chapter_lane,
)
from dayu.cli.workspace_migrations.run_json_market_download_lanes import (
    migrate_run_json_add_market_download_lanes,
)
from dayu.host.host_store import check_legacy_host_store_path
from dayu.workspace_paths import build_host_store_default_path


def apply_all_workspace_migrations(*, base_dir: Path, config_dir: Path) -> None:
    """按顺序执行全部已登记的工作区迁移，并把结果打印到 stdout。

    Args:
        base_dir: 工作区根目录，用于解析 Host SQLite 数据库位置。
        config_dir: 工作区配置目录（通常是 ``base_dir / "config"``）。

    Returns:
        无。

    Raises:
        LegacyHostStoreAdmissionError: 已切换或未知版本的 HostStore 拒绝旧迁移。
        OSError: 文件 I/O 失败时由迁移函数原样抛出。
        sqlite3.Error: SQLite 操作失败时由迁移函数原样抛出。
        json.JSONDecodeError: JSON 解析失败时由迁移函数原样抛出。
    """

    host_db_path = build_host_store_default_path(base_dir)
    check_legacy_host_store_path(host_db_path)

    # Fins 只在实际 init 调度时加载，避免 CLI cold import 提前加载仓储。
    from dayu.cli.workspace_migrations.fins_native_file_history import migrate_fins_native_file_history

    fins_rewritten = migrate_fins_native_file_history(base_dir)
    if fins_rewritten > 0:
        print(f"✓ 工作区迁移: Fins 文件历史格式已升级（共 {fins_rewritten} 个 metadata）")

    if migrate_run_json_add_write_chapter_lane(config_dir):
        print("✓ 工作区迁移: run.json 已补齐 host_config.lane.write_chapter=5")

    if migrate_run_json_add_market_download_lanes(config_dir):
        print("✓ 工作区迁移: run.json 已补齐 host_config.lane.cn_download=1 / hk_download=1")

    rewritten = migrate_host_store_rename_concurrency_lane(host_db_path)
    if rewritten > 0:
        print(
            "✓ 工作区迁移: Host SQLite pending turn 快照 "
            f"concurrency_lane → business_concurrency_lane（共 {rewritten} 行）"
        )

    stripped = migrate_host_store_strip_max_output_tokens(host_db_path)
    if stripped > 0:
        print("✓ 工作区迁移: Host SQLite pending turn 快照已剥离 " f"max_output_tokens 字段（共 {stripped} 行）")

    archive_rewritten = migrate_conversation_archive_init(base_dir)
    if archive_rewritten > 0:
        print(
            "✓ 工作区迁移: 旧 conversation transcript 已升级为 "
            f"ConversationSessionArchive（共 {archive_rewritten} 个会话）"
        )

    if migrate_platform_jobs():
        print("✓ 工作区迁移: 平台库已升级到最新 Alembic head（durable jobs schema）")
    if migrate_human_sessions():
        print("✓ 工作区迁移: M3 独立 schema 已升级并核验，原平台 head 不变")
    if migrate_o20_profile_schema():
        print("✓ 工作区迁移: P-REAL O20 profile 已按签发身份安装并核验")
