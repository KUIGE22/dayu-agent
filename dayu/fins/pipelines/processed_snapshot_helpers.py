"""processed 快照仓储辅助函数。

该模块封装 `processed/{document_id}` 目录的仓储访问，避免 pipeline
直接依赖真实文件系统路径。当前职责包括：
- 校验快照文件集合是否匹配当前导出模式
- 清理非目标快照文件
- 安全读取 `tool_snapshot_meta.json`
- 清空某个 ticker 的全部 processed 产物
"""

from __future__ import annotations

from typing import Any, Optional

from dayu.fins.domain.document_models import ProcessedHandle
from dayu.fins.domain.processed_snapshot import validate_snapshot_header
from dayu.fins.storage import (
    DocumentBlobRepositoryProtocol,
    ProcessedDocumentRepositoryProtocol,
)

from dayu.fins.domain.processed_snapshot import build_snapshot_file_names
from dayu.fins.domain.file_metadata import PROCESSED_META_FILENAME


def match_snapshot_files(
    *,
    processed_repository: ProcessedDocumentRepositoryProtocol,
    repository: DocumentBlobRepositoryProtocol,
    ticker: str,
    document_id: str,
    ci: bool,
) -> bool:
    """校验快照文件集合是否与当前模式严格一致。

    Args:
        processed_repository: 权威 processed metadata 仓储。
        repository: 文档文件对象仓储。
        ticker: 股票代码。
        document_id: 文档 ID。
        ci: 是否 CI 模式。

    Returns:
        文件集合完全匹配时返回 `True`，否则返回 `False`。

    Raises:
        OSError: 仓储读取失败时抛出。
    """

    meta = safe_read_snapshot_meta(repository=processed_repository, ticker=ticker, document_id=document_id)
    if meta is None:
        return False
    validate_snapshot_header(meta)
    if meta.get("reprocess_required", False) or meta["mode"] != ("ci" if ci else "offline"):
        return False
    expected_files = set(build_snapshot_file_names(ci=ci)) - {PROCESSED_META_FILENAME}
    if set(meta["files"]) != expected_files:
        return False
    handle = ProcessedHandle(ticker=ticker, document_id=document_id)
    entries = repository.list_entries(handle)
    return all(entry.is_file for entry in entries) and {entry.name for entry in entries} == expected_files


def cleanup_processed_snapshot_dir(
    *,
    repository: DocumentBlobRepositoryProtocol,
    ticker: str,
    document_id: str,
    allowed_files: set[str],
) -> None:
    """清理 `processed/{document_id}` 中非目标快照条目。

    Args:
        repository: 文档文件对象仓储。
        ticker: 股票代码。
        document_id: 文档 ID。
        allowed_files: 允许保留的文件名集合。

    Returns:
        无。

    Raises:
        OSError: 仓储删除失败时抛出。
    """

    handle = ProcessedHandle(ticker=ticker, document_id=document_id)
    for entry in repository.list_entries(handle):
        if entry.name in allowed_files:
            continue
        repository.delete_entry(handle, entry.name)


def safe_read_snapshot_meta(
    *,
    repository: ProcessedDocumentRepositoryProtocol,
    ticker: str,
    document_id: str,
) -> Optional[dict[str, Any]]:
    """安全读取 `tool_snapshot_meta.json`。

    Args:
        repository: 文档文件对象仓储。
        ticker: 股票代码。
        document_id: 文档 ID。

    Returns:
        JSON 字典；仅文件真正不存在时返回 `None`。

    Raises:
        OSError: 仓储底层读取失败且不属于可恢复场景时抛出。
    """

    try:
        return repository.get_processed_meta(ticker, document_id)
    except FileNotFoundError:
        return None


def clear_processed_documents(
    *,
    repository: ProcessedDocumentRepositoryProtocol,
    ticker: str,
) -> None:
    """清空某个 ticker 下的全部 processed 产物。

    Args:
        repository: processed 文档仓储。
        ticker: 股票代码。

    Returns:
        无。

    Raises:
        OSError: 仓储清理失败时抛出。
    """

    repository.clear_processed_documents(ticker)
