"""Fins 测试用文件系统仓储装配辅助。"""

from __future__ import annotations

from dayu.fins.domain.document_models import ProcessedManifestItem
from dayu.fins.domain.enums import SourceKind
from dayu.fins.domain.processed_snapshot import (
    ProcessedSnapshotPublication,
    SnapshotStoredFile,
    SnapshotSourceIdentity,
    SnapshotParserIdentity,
    SnapshotFinancialFacts,
    SnapshotQueryPlan,
    build_snapshot_tool_names,
)

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dayu.fins.storage import (
    FsCompanyMetaRepository,
    FsDocumentBlobRepository,
    FsFilingMaintenanceRepository,
    FsProcessedDocumentRepository,
    FsSourceDocumentRepository,
)
from dayu.fins.storage._fs_repository_factory import build_fs_repository_set


@dataclass(frozen=True)
class FsStorageTestContext:
    """测试用文件系统仓储上下文。

    该上下文仅供测试准备数据时复用同一底层 core，避免每个测试重复手写
    `repository_set` 装配逻辑。
    """

    core: Any
    company_repository: FsCompanyMetaRepository
    source_repository: FsSourceDocumentRepository
    processed_repository: FsProcessedDocumentRepository
    blob_repository: FsDocumentBlobRepository
    filing_maintenance_repository: FsFilingMaintenanceRepository


def build_fs_storage_test_context(workspace_root: Path) -> FsStorageTestContext:
    """构建测试用文件系统仓储上下文。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        共享同一底层 core 的测试仓储上下文。

    Raises:
        OSError: 底层仓储初始化失败时抛出。
    """

    repository_set = build_fs_repository_set(workspace_root=workspace_root)
    return FsStorageTestContext(
        core=repository_set.core,
        company_repository=FsCompanyMetaRepository(
            workspace_root,
            repository_set=repository_set,
        ),
        source_repository=FsSourceDocumentRepository(
            workspace_root,
            repository_set=repository_set,
        ),
        processed_repository=FsProcessedDocumentRepository(
            workspace_root,
            repository_set=repository_set,
        ),
        blob_repository=FsDocumentBlobRepository(
            workspace_root,
            repository_set=repository_set,
        ),
        filing_maintenance_repository=FsFilingMaintenanceRepository(
            workspace_root,
            repository_set=repository_set,
        ),
    )


def build_storage_core(workspace_root: Path) -> Any:
    """构建测试用底层文件系统存储 core。

    Args:
        workspace_root: 工作区根目录。

    Returns:
        共享文件系统存储 core。

    Raises:
        OSError: 底层仓储初始化失败时抛出。
    """

    return build_fs_storage_test_context(workspace_root).core


def build_snapshot_publication_fixture(
    *,
    ticker: str,
    document_id: str,
    source_kind: SourceKind,
    market: str,
    form_type: str | None,
    ci: bool,
    files: tuple[SnapshotStoredFile, ...],
) -> ProcessedSnapshotPublication:
    """为显式新建快照提供完整类型化测试请求。

    Args:
        ticker: 规范股票代码。
        document_id: 文档身份。
        source_kind: 文档来源。
        market: 市场代码。
        form_type: 表单类型。
        ci: 是否 CI 工具集合。
        files: 本次真实 body 写入结果。
    Returns:
        完整快照发布请求。
    Raises:
        无。
    """
    return ProcessedSnapshotPublication(
        SnapshotSourceIdentity(ticker, document_id, source_kind, market, "v1", "fp", form_type, "annual_report"),
        SnapshotParserIdentity("ci" if ci else "offline", "sig", "sig", "2026-10-21"),
        SnapshotFinancialFacts(False, False, "not_available", False, False, False),
        SnapshotQueryPlan("fixture", "v1", ("query",) if ci else (), (), ("income",), build_snapshot_tool_names(ci=ci)),
        files,
        ProcessedManifestItem(document_id, document_id, source_kind.value, form_type=form_type),
    )
