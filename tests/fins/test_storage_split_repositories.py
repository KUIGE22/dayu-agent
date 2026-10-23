"""窄仓储拆分后的文件系统实现测试。"""

from __future__ import annotations

import shutil
import asyncio
import os
import threading
from datetime import datetime
from typing import BinaryIO
from uuid import UUID
import stat
from io import BytesIO
from dataclasses import replace
from pathlib import Path

import pytest

from dayu.fins.domain.document_models import (
    BatchToken,
    CompanyMeta,
    FileObjectMeta,
    ProcessedDeleteRequest,
    ProcessedHandle,
    ProcessedUpdateRequest,
    SourceHandle,
    DocumentQuery,
    ProcessedCreateRequest,
    RejectedFilingArtifactUpsertRequest,
    SourceFileEntry,
    SourceDocumentStateChangeRequest,
    SourceDocumentUpsertRequest,
    now_iso8601,
)
from dayu.fins.domain.enums import SourceKind
from dayu.fins.domain.file_history import (
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeReadBudget,
    NativeHistoryPolicy,
    NativeTargetState,
)
from dayu.fins.domain.file_metadata import PROCESSED_META_FILENAME
from dayu.fins.storage.s3_file_store import S3FileStore
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from dayu.fins.storage.native_history_journal import NativeHistoryJournalStore
from dayu.fins.storage.writer_lease import WriterLeaseError, acquire_writer_lease
import dayu.fins.storage.writer_lease as position_lease_module
import dayu.fins.storage._fs_storage_infra as position_infra_module
from dayu.fins.storage._fs_storage_infra import _FsStorageInfra
from dayu.fins.storage._fs_native_history import _NativeWriterBundle, _NativePublicationOwner, _NativeRecoveryAdmission
from dayu.fins.storage.fs_batching_repository import FsBatchingRepository
from tests.fins.test_native_history_repository_integration import (
    _IntegrationHarness,
    _IntegrationS3Client,
    _IntegrationPut,
    _integration_entry,
    _integration_source_upsert,
    _integration_stage_source,
    native_repository_integration as native_repository_integration,
)
from dayu.fins.storage._fs_repository_factory import build_fs_repository_set
from dayu.fins.storage.fs_company_meta_repository import FsCompanyMetaRepository
from dayu.fins.storage.fs_document_blob_repository import FsDocumentBlobRepository
from dayu.fins.storage.fs_filing_maintenance_repository import FsFilingMaintenanceRepository
from dayu.fins.storage.fs_processed_document_repository import FsProcessedDocumentRepository
from dayu.fins.storage.fs_source_document_repository import FsSourceDocumentRepository


@pytest.fixture
def fs_repositories(tmp_path: Path) -> tuple[
    FsCompanyMetaRepository,
    FsSourceDocumentRepository,
    FsProcessedDocumentRepository,
    FsDocumentBlobRepository,
    FsFilingMaintenanceRepository,
]:
    """构建共享 core 的窄仓储集合。"""

    repository_set = build_fs_repository_set(workspace_root=tmp_path)
    return (
        FsCompanyMetaRepository(tmp_path, repository_set=repository_set),
        FsSourceDocumentRepository(tmp_path, repository_set=repository_set),
        FsProcessedDocumentRepository(tmp_path, repository_set=repository_set),
        FsDocumentBlobRepository(tmp_path, repository_set=repository_set),
        FsFilingMaintenanceRepository(tmp_path, repository_set=repository_set),
    )


def test_company_meta_repository_roundtrip(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证公司元数据窄仓储可独立读写。"""

    company_repository, _, _, _, _ = fs_repositories
    meta = CompanyMeta(
        company_id="320193",
        company_name="Apple Inc.",
        ticker="AAPL",
        market="US",
        resolver_version="test",
        updated_at=now_iso8601(),
        ticker_aliases=["AAPL"],
    )
    company_repository.upsert_company_meta(meta)
    loaded = company_repository.get_company_meta("AAPL")
    assert loaded.company_id == "320193"
    assert loaded.company_name == "Apple Inc."


def test_company_meta_repository_scan_inventory_records_skipped_directories(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证公司目录扫描会记录隐藏目录、缺失 meta 与可用公司。

    Args:
        fs_repositories: 共享 core 的窄仓储集合。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    company_repository, _, _, _, _ = fs_repositories
    workspace_root = company_repository._repository_set.core.workspace_root
    (workspace_root / ".dayu" / "repo_batches").mkdir(parents=True, exist_ok=True)
    (workspace_root / "portfolio" / "NO_META").mkdir(parents=True, exist_ok=True)
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="320193",
            company_name="Apple Inc.",
            ticker="AAPL",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
        )
    )

    entries = company_repository.scan_company_meta_inventory()
    by_name = {entry.directory_name: entry for entry in entries}

    assert by_name[".dayu"].status == "hidden_directory"
    assert by_name["NO_META"].status == "missing_meta"
    assert by_name["AAPL"].status == "available"
    assert by_name["AAPL"].company_meta is not None


def test_company_meta_repository_resolves_existing_ticker_via_alias_and_detects_conflicts(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证公司元数据仓储会按 alias 解析 ticker，并在 alias 冲突时显式失败。"""

    company_repository, _, _, _, _ = fs_repositories
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="320193",
            company_name="Apple Inc.",
            ticker="AAPL",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
            ticker_aliases=["AAPL", "APC"],
        )
    )
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="0002969",
            company_name="Air Products",
            ticker="APD",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
            ticker_aliases=["APD", "APC"],
        )
    )

    assert company_repository.resolve_existing_ticker(["aapl"]) == "AAPL"
    with pytest.raises(ValueError, match="命中多个公司目录"):
        company_repository.resolve_existing_ticker(["apc"])


def test_company_meta_core_private_helpers_cover_cache_meta_scan_and_active_batch_view(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证公司元数据 core helper 的缓存、alias 索引与 batch 读视图。"""

    company_repository, _, _, _, _ = fs_repositories
    core = company_repository._repository_set.core
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="320193",
            company_name="Apple Inc.",
            ticker="AAPL",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
            ticker_aliases=["AAPL", "APPLE"],
        )
    )
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="9988",
            company_name="Alibaba Group",
            ticker="BABA",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
            ticker_aliases=["BABA", "9988.HK"],
        )
    )

    alias_index = core._build_company_alias_index()
    cached_meta = core._get_cached_company_meta("AAPL")
    built_alias_index = core._build_company_alias_index_from_meta(
        {
            "AAPL": CompanyMeta(
                company_id="320193",
                company_name="Apple Inc.",
                ticker="AAPL",
                market="US",
                resolver_version="test",
                updated_at=now_iso8601(),
                ticker_aliases=["APPLE"],
            )
        }
    )
    scanned_meta = core._scan_company_meta_by_ticker()

    token = core.begin_batch("MSFT")
    company_repository.upsert_company_meta(
        CompanyMeta(
            company_id="789019",
            company_name="Microsoft",
            ticker="MSFT",
            market="US",
            resolver_version="test",
            updated_at=now_iso8601(),
            ticker_aliases=["MSFT", "MICROSOFT"],
        )
    )
    readable_dirs = core._collect_readable_ticker_dirs()
    scanned_with_batch = core._scan_company_meta_by_ticker()
    core.rollback_batch(token)

    assert alias_index["APPLE"] == ["AAPL"]
    assert alias_index["9988"] == ["BABA"]
    assert cached_meta is not None
    assert cached_meta.company_name == "Apple Inc."
    assert built_alias_index == {"AAPL": ["AAPL"], "APPLE": ["AAPL"]}
    assert sorted(scanned_meta) == ["AAPL", "BABA"]
    assert readable_dirs["MSFT"] == token.staging_ticker_dir
    assert scanned_with_batch["MSFT"].company_name == "Microsoft"


def test_source_document_repository_supports_generic_create_delete_restore(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证源文档窄仓储支持统一的 create/delete/restore 接口。

    Args:
        fs_repositories: 共享同一 core 的测试仓储集合。

    Returns:
        无。

    Raises:
        AssertionError: 行为不满足断言时抛出。
    """

    _, source_repository, _, _, _ = fs_repositories
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_1",
            internal_document_id="0001",
            form_type="10-K",
            primary_document="main.html",
            file_entries=[{"native_history": None, "name": "main.html", "uri": "local://AAPL/fil_1/main.html"}],
            meta={"fiscal_year": 2024, "fiscal_period": "FY"},
        ),
        source_kind=SourceKind.FILING,
    )
    meta = source_repository.get_source_meta("AAPL", "fil_1", SourceKind.FILING)
    assert meta["internal_document_id"] == "0001"

    source_repository.delete_source_document(
        SourceDocumentStateChangeRequest(
            ticker="AAPL",
            document_id="fil_1",
            source_kind=SourceKind.FILING.value,
        )
    )
    deleted_meta = source_repository.get_source_meta("AAPL", "fil_1", SourceKind.FILING)
    assert deleted_meta["is_deleted"] is True

    source_repository.restore_source_document(
        SourceDocumentStateChangeRequest(
            ticker="AAPL",
            document_id="fil_1",
            source_kind=SourceKind.FILING.value,
        )
    )
    restored_meta = source_repository.get_source_meta("AAPL", "fil_1", SourceKind.FILING)
    assert restored_meta["is_deleted"] is False


def test_document_blob_repository_can_store_and_read_source_file(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证文件对象窄仓储可对源文档读写二进制内容。"""

    _, source_repository, _, blob_repository, _ = fs_repositories
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_blob",
            internal_document_id="blob-1",
            form_type="10-Q",
            primary_document="main.txt",
            meta={},
        ),
        source_kind=SourceKind.FILING,
    )
    handle = source_repository.get_source_handle("AAPL", "fil_blob", SourceKind.FILING)
    blob_repository.store_file(
        handle=handle,
        filename="main.txt",
        data=BytesIO(b"hello world"),
        content_type="text/plain",
    )
    assert blob_repository.read_file_bytes(handle, "main.txt") == b"hello world"


def test_source_document_repository_can_resolve_primary_file_and_source(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证源文档仓储可解析主文件元数据并返回指定文件 Source。

    Args:
        fs_repositories: 共享 core 的窄仓储集合。

    Returns:
        无。

    Raises:
        无。
    """

    _, source_repository, _, blob_repository, _ = fs_repositories
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_source",
            internal_document_id="source-1",
            form_type="10-K",
            primary_document="main.txt",
            meta={},
        ),
        source_kind=SourceKind.FILING,
    )
    handle = source_repository.get_source_handle("AAPL", "fil_source", SourceKind.FILING)
    stored_file = blob_repository.store_file(
        handle=handle,
        filename="main.txt",
        data=BytesIO(b"primary source body"),
        content_type="text/plain",
    )
    source_repository.update_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_source",
            internal_document_id="source-1",
            form_type="10-K",
            primary_document="main.txt",
            meta={},
            files=[stored_file],
        ),
        source_kind=SourceKind.FILING,
    )

    primary_file = source_repository.get_primary_file("AAPL", "fil_source", SourceKind.FILING)
    assert primary_file.uri.endswith("main.txt")

    source = source_repository.get_source("AAPL", "fil_source", SourceKind.FILING, "main.txt")
    with source.open() as stream:
        assert stream.read() == b"primary source body"


def test_source_document_repository_exposes_storage_root_and_xbrl_instance_fact(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证源文档仓储统一承载 filing 根目录与 XBRL instance 存在性事实。"""

    _, source_repository, _, blob_repository, _ = fs_repositories
    assert source_repository.has_source_storage_root("AAPL", SourceKind.FILING) is False

    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_xbrl",
            internal_document_id="xbrl-1",
            form_type="10-K",
            primary_document="main.htm",
            meta={},
        ),
        source_kind=SourceKind.FILING,
    )
    handle = source_repository.get_source_handle("AAPL", "fil_xbrl", SourceKind.FILING)
    blob_repository.store_file(
        handle=handle,
        filename="sample_htm.xml",
        data=BytesIO(b"<xbrl></xbrl>"),
        content_type="application/xml",
    )

    assert source_repository.has_source_storage_root("AAPL", SourceKind.FILING) is True
    assert source_repository.has_filing_xbrl_instance("AAPL", "fil_xbrl") is True


def test_processed_document_repository_uses_explicit_processed_listing(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证 processed 窄仓储通过显式 list_processed_documents 查询。"""

    _, _, processed_repository, _, _ = fs_repositories
    processed_repository.create_processed(
        ProcessedCreateRequest(
            ticker="AAPL",
            document_id="fil_proc_1",
            internal_document_id="proc-1",
            source_kind=SourceKind.FILING.value,
            form_type="10-K",
            meta={"fiscal_year": 2024, "fiscal_period": "FY"},
            sections=[{"ref": "s1", "title": "Overview"}],
            tables=[],
            financials=None,
        )
    )
    summaries = processed_repository.list_processed_documents("AAPL", DocumentQuery())
    assert [summary.document_id for summary in summaries] == ["fil_proc_1"]

    processed_repository.mark_processed_reprocess_required("AAPL", "fil_proc_1", True)
    processed_meta = processed_repository.get_processed_meta("AAPL", "fil_proc_1")
    assert processed_meta["reprocess_required"] is True


def test_filing_maintenance_repository_persists_rejection_registry(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证 filing 维护仓储可保存与读取 rejection registry。"""

    _, _, _, _, maintenance_repository = fs_repositories
    registry = {
        "fil_1": {
            "reason": "filtered",
            "category": "test",
            "form_type": "6-K",
            "filing_date": "2024-01-01",
        }
    }
    maintenance_repository.save_download_rejection_registry("AAPL", registry)
    assert maintenance_repository.load_download_rejection_registry("AAPL") == registry


def test_filing_maintenance_repository_roundtrip_rejected_artifact(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证 filing 维护仓储可独立保存 rejected artifact。"""

    company_repository, _, _, _, maintenance_repository = fs_repositories
    maintenance_repository.upsert_rejected_filing_artifact(
        RejectedFilingArtifactUpsertRequest(
            ticker="AAPL",
            document_id="fil_rej_1",
            internal_document_id="0001",
            accession_number="0001",
            company_id="320193",
            form_type="6-K",
            filing_date="2025-01-01",
            report_date="2024-12-31",
            primary_document="cover.htm",
            selected_primary_document="ex99.htm",
            rejection_reason="6k_filtered",
            rejection_category="NO_MATCH",
            classification_version="sec_pipeline_download_v1.1.0",
            source_fingerprint="fp-1",
            files=[
                SourceFileEntry(
                    name="cover.htm",
                    uri="local://AAPL/filings/.rejections/fil_rej_1/cover.htm",
                )
            ],
        )
    )

    artifact = maintenance_repository.get_rejected_filing_artifact("AAPL", "fil_rej_1")
    listed = maintenance_repository.list_rejected_filing_artifacts("AAPL")

    assert artifact.document_id == "fil_rej_1"
    assert artifact.rejection_reason == "6k_filtered"
    assert artifact.files[0].name == "cover.htm"
    assert [item.document_id for item in listed] == ["fil_rej_1"]
    manifest_path = (
        company_repository._repository_set.core.workspace_root
        / "portfolio"
        / "AAPL"
        / "filings"
        / "filing_manifest.json"
    )
    assert manifest_path.exists() is False


def test_source_document_repository_meta_and_listing_error_paths(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证源文档仓储的缺失 meta、替换与过滤列表分支。"""

    _, source_repository, processed_repository, _, _ = fs_repositories
    source_core = source_repository._repository_set.core
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="mat_1",
            internal_document_id="mat-1",
            form_type="PRESENTATION",
            primary_document="deck.pdf",
            meta={},
        ),
        source_kind=SourceKind.MATERIAL,
    )
    processed_repository.create_processed(
        ProcessedCreateRequest(
            ticker="AAPL",
            document_id="fil_proc_filtered",
            internal_document_id="proc-filtered",
            source_kind=SourceKind.FILING.value,
            form_type="10-Q",
            meta={"fiscal_year": 2024, "fiscal_period": "Q2"},
            sections=[],
            tables=[],
            financials=None,
        )
    )

    material_meta = source_core.get_document_meta("AAPL", "mat_1")
    source_repository.replace_source_meta(
        "AAPL",
        "mat_1",
        SourceKind.MATERIAL,
        {**material_meta, "custom": "updated"},
    )
    replaced_meta = source_repository.get_source_meta("AAPL", "mat_1", SourceKind.MATERIAL)
    filtered_documents = source_core.list_documents(
        "AAPL",
        DocumentQuery(source_kind=SourceKind.FILING, form_type="10-Q", fiscal_years=[2024], fiscal_periods=["Q2"]),
    )

    assert replaced_meta["custom"] == "updated"
    assert [item.document_id for item in filtered_documents] == ["fil_proc_filtered"]

    with pytest.raises(FileNotFoundError, match="meta.json"):
        source_core.get_document_meta("AAPL", "missing_doc")
    with pytest.raises(FileNotFoundError, match="material"):
        source_repository.get_source_meta("AAPL", "missing_doc", SourceKind.MATERIAL)
    with pytest.raises(FileNotFoundError, match="material"):
        source_repository.replace_source_meta("AAPL", "missing_doc", SourceKind.MATERIAL, {})


def test_source_document_repository_directory_and_filing_checks_cover_errors(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证根目录和 filing 目录的异常分支。"""

    _, source_repository, _, _, _ = fs_repositories
    workspace_root = source_repository._repository_set.core.workspace_root
    filing_root = workspace_root / "portfolio" / "AAPL" / "filings"
    filing_root.parent.mkdir(parents=True, exist_ok=True)
    filing_root.write_text("not-a-directory", encoding="utf-8")

    with pytest.raises(NotADirectoryError, match="source root"):
        source_repository.has_source_storage_root("AAPL", SourceKind.FILING)

    filing_root.unlink()
    filing_dir = filing_root / "fil_missing"
    filing_dir.parent.mkdir(parents=True, exist_ok=True)
    filing_dir.write_text("not-a-directory", encoding="utf-8")

    with pytest.raises(NotADirectoryError, match="filing 路径不是目录"):
        source_repository.has_filing_xbrl_instance("AAPL", "fil_missing")
    filing_dir.unlink()
    with pytest.raises(FileNotFoundError, match="filing 目录不存在"):
        source_repository.has_filing_xbrl_instance("AAPL", "fil_missing")


def test_source_document_repository_reset_source_document_removes_directory_and_manifest_entry(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证单文档重置会删除目录并同步清理 manifest 条目。

    Args:
        fs_repositories: 共享 core 的窄仓储集合。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    _, source_repository, _, _, _ = fs_repositories
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_reset_dir",
            internal_document_id="reset-dir-1",
            form_type="10-K",
            primary_document="main.pdf",
            meta={},
        ),
        source_kind=SourceKind.FILING,
    )
    workspace_root = source_repository._repository_set.core.workspace_root
    document_dir = workspace_root / "portfolio" / "AAPL" / "filings" / "fil_reset_dir"

    source_repository.reset_source_document("AAPL", "fil_reset_dir", SourceKind.FILING)

    assert document_dir.exists() is False
    assert source_repository.list_source_document_ids("AAPL", SourceKind.FILING) == []
    with pytest.raises(FileNotFoundError, match="filing"):
        source_repository.get_source_meta("AAPL", "fil_reset_dir", SourceKind.FILING)


def test_source_document_repository_reset_source_document_unlinks_file_target(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证单文档重置在目标路径是文件时会直接 unlink 并清理 manifest。

    Args:
        fs_repositories: 共享 core 的窄仓储集合。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    _, source_repository, _, _, _ = fs_repositories
    source_repository.create_source_document(
        SourceDocumentUpsertRequest(
            ticker="AAPL",
            document_id="fil_reset_file",
            internal_document_id="reset-file-1",
            form_type="10-Q",
            primary_document="main.pdf",
            meta={},
        ),
        source_kind=SourceKind.FILING,
    )
    workspace_root = source_repository._repository_set.core.workspace_root
    document_path = workspace_root / "portfolio" / "AAPL" / "filings" / "fil_reset_file"
    shutil.rmtree(document_path)
    document_path.write_text("not-a-directory", encoding="utf-8")

    source_repository.reset_source_document("AAPL", "fil_reset_file", SourceKind.FILING)

    assert document_path.exists() is False
    assert source_repository.list_source_document_ids("AAPL", SourceKind.FILING) == []


def test_source_document_repository_reset_source_document_tolerates_missing_target(
    fs_repositories: tuple[
        FsCompanyMetaRepository,
        FsSourceDocumentRepository,
        FsProcessedDocumentRepository,
        FsDocumentBlobRepository,
        FsFilingMaintenanceRepository,
    ],
) -> None:
    """验证单文档重置在目录与 manifest 都不存在时保持幂等。

    Args:
        fs_repositories: 共享 core 的窄仓储集合。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    _, source_repository, _, _, _ = fs_repositories

    source_repository.reset_source_document("AAPL", "fil_missing_reset", SourceKind.FILING)

    assert source_repository.list_source_document_ids("AAPL", SourceKind.FILING) == []


def _tree_entries(root: Path) -> dict[str, tuple[str, int]]:
    """收集目录下全部 entry 的 (类型, mtime_ns) 快照。

    Args:
        root: 待快照的目录。

    Returns:
        相对路径 -> (类型, mtime_ns) 映射。

    Raises:
        OSError: 遍历失败时抛出。
    """

    snapshot: dict[str, tuple[str, int]] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        try:
            entry_stat = path.lstat()
        except OSError:
            continue
        entry_type = "dir" if stat.S_ISDIR(entry_stat.st_mode) else "file"
        if stat.S_ISLNK(entry_stat.st_mode):
            entry_type = "symlink"
        snapshot[relative] = (entry_type, entry_stat.st_mtime_ns)
    return snapshot


def test_company_meta_repository_no_create_directories_leaves_tree_untouched(tmp_path: Path) -> None:
    """no-create 模式构造 company 仓储不创建任何目录。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    before = _tree_entries(tmp_path)
    company_repository = FsCompanyMetaRepository(tmp_path, create_directories=False)
    entries = company_repository.scan_company_meta_inventory()
    after = _tree_entries(tmp_path)
    assert entries == []
    assert before == after
    assert not (tmp_path / "portfolio").exists()
    assert not (tmp_path / ".dayu").exists()


def test_company_meta_repository_no_create_scans_existing_tree_without_writes(tmp_path: Path) -> None:
    """no-create 模式扫描已有 tree 不写 portfolio/.dayu、不触发 recovery。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 断言失败时抛出。
    """

    ticker_dir = tmp_path / "portfolio" / "AAPL"
    ticker_dir.mkdir(parents=True)
    meta = CompanyMeta(
        company_id="AAPL_US",
        company_name="Apple Inc.",
        ticker="AAPL",
        market="US",
        resolver_version="test",
        updated_at=now_iso8601(),
        ticker_aliases=["AAPL"],
    )
    (ticker_dir / "meta.json").write_text(
        _meta_json(meta),
        encoding="utf-8",
    )
    before = _tree_entries(tmp_path)
    company_repository = FsCompanyMetaRepository(tmp_path, create_directories=False)
    entries = company_repository.scan_company_meta_inventory()
    after = _tree_entries(tmp_path)
    available = [entry for entry in entries if entry.status == "available"]
    assert len(available) == 1
    assert available[0].company_meta is not None
    assert available[0].company_meta.company_id == "AAPL_US"
    assert before == after
    assert not (tmp_path / ".dayu").exists()


def _meta_json(meta: CompanyMeta) -> str:
    """序列化 CompanyMeta 为 meta.json 文本。

    Args:
        meta: 公司元数据。

    Returns:
        JSON 文本。

    Raises:
        无。
    """

    import json

    return json.dumps(meta.to_dict(), ensure_ascii=False)


def _position_stage_tree(token: BatchToken) -> dict[str, bytes]:
    """读取完整 staging 字节证据。参数：实际 token。返回：相对路径到 bytes。异常：读取错误。"""

    return {
        str(path.relative_to(token.staging_root_dir)): path.read_bytes()
        for path in token.staging_root_dir.rglob("*")
        if path.is_file()
    }


def _position_forbid_list(store: S3FileStore, prefix: str) -> list[FileObjectMeta]:
    """拒绝 native latest 目录补全。参数：store 与 prefix。返回：无。异常：断言失败。"""

    raise AssertionError("native inventory must not list remote objects")


def _position_forbid_stat(store: S3FileStore, key: str) -> FileObjectMeta:
    """拒绝 native latest HEAD 补全。参数：store 与 key。返回：无。异常：断言失败。"""

    raise AssertionError("native inventory must not stat remote objects")


def test_native_position_empty_readonly_inventory_needs_no_writer_ready(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """独立当前盘点在 writer bootstrap 前零 mkdir/SDK。参数：harness 和替换器。返回：无。异常：无。"""

    harness = native_repository_integration
    monkeypatch.setattr(S3FileStore, "list_objects", _position_forbid_list)
    monkeypatch.setattr(S3FileStore, "stat_object", _position_forbid_stat)
    readonly = harness.readonly()
    source = SourceHandle("AAPL", "missing_doc", SourceKind.FILING.value)
    processed = ProcessedHandle("AAPL", "missing_doc")
    assert readonly.blobs.list_entries(source) == []
    assert readonly.blobs.list_entries(processed) == []
    assert not readonly.sources.has_filing_xbrl_instance("AAPL", "missing_doc")
    assert not harness.history_root.exists() and not (harness.workspace / "portfolio").exists()
    assert harness.native.put_calls == harness.native.get_calls == harness.native.copy_calls == []


def test_native_position_metadata_inventory_and_current_exact_ref_reads(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """source/processed 盘点只读 metadata，当前 bytes 经固定ref。参数：harness 与替换器。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    handle = SourceHandle("AAPL", "integration_doc", SourceKind.FILING.value)
    stored = harness.blobs.store_file(handle, "instance_ins.xml", BytesIO(b"instance"), content_type="application/xml")
    _integration_source_upsert(harness, SourceKind.FILING, [_integration_entry("instance_ins.xml", stored)])
    harness.processed.create_processed(
        ProcessedCreateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, sections=[])
    )
    harness.batches.commit_batch(token)
    monkeypatch.setattr(S3FileStore, "list_objects", _position_forbid_list)
    monkeypatch.setattr(S3FileStore, "stat_object", _position_forbid_stat)
    readonly = harness.readonly()
    processed = ProcessedHandle("AAPL", "processed_doc")
    assert [item.name for item in readonly.blobs.list_entries(handle)] == ["instance_ins.xml"]
    assert [item.name for item in readonly.blobs.list_entries(processed)] == ["sections.json"]
    assert readonly.sources.has_filing_xbrl_instance("AAPL", "integration_doc")
    files = readonly.blobs.list_files(processed)
    assert len(files) == 1 and files[0].native_history is not None
    assert files[0].size == 2 and files[0].content_type == "application/json"
    assert readonly.blobs.read_file_bytes(handle, "instance_ins.xml") == b"instance"
    assert readonly.blobs.read_file_bytes(processed, "sections.json") == b"[]"
    source = readonly.sources.get_source("AAPL", "integration_doc", SourceKind.FILING, "instance_ins.xml")
    with source.open() as stream:
        assert stream.read() == b"instance"
    with pytest.raises(FileNotFoundError):
        readonly.blobs.read_file_bytes(handle, "absent.txt")
    with pytest.raises(NativeHistoryError) as reserved:
        readonly.blobs.read_file_bytes(processed, PROCESSED_META_FILENAME)
    assert reserved.value.code is NativeHistoryErrorCode.CONFLICT


@pytest.mark.parametrize("mutation", ["reset", "clear_filings", "clear_processed", "delete_processed", "stale_group"])
def test_native_position_whole_delete_preflight_blocks_unmetadata_target_without_local_change(
    native_repository_integration: _IntegrationHarness,
    mutation: str,
) -> None:
    """完整受影响前缀含未写metadata的target也整体拒。参数：harness及入口。返回：无。异常：无。"""

    harness = native_repository_integration
    first = harness.batches.begin_batch("AAPL")
    handle = _integration_stage_source(harness)
    if mutation in {"clear_processed", "delete_processed"}:
        harness.processed.create_processed(
            ProcessedCreateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, sections=[])
        )
    elif mutation == "stale_group":
        handle = SourceHandle("AAPL", "fil_stale", SourceKind.FILING.value)
        stored = harness.blobs.store_file(handle, "old.txt", BytesIO(b"old"))
        harness.sources.create_source_document(
            SourceDocumentUpsertRequest(
                "AAPL",
                "fil_stale",
                "internal",
                form_type="10-K",
                file_entries=[_integration_entry("old.txt", stored).to_dict()],
            ),
            SourceKind.FILING,
        )
    harness.batches.commit_batch(first)
    token = harness.batches.begin_batch("AAPL")
    if mutation == "clear_filings":
        harness.maintenance.store_rejected_filing_file("AAPL", "zz_unmetadata", "pending.txt", BytesIO(b"pending"))
    elif mutation in {"clear_processed", "delete_processed"}:
        harness.blobs.store_file(ProcessedHandle("AAPL", "processed_doc"), "pending.json", BytesIO(b"{}"))
    else:
        harness.blobs.store_file(handle, "pending.txt", BytesIO(b"pending"))
    operation = harness.operation(token)
    tree = _position_stage_tree(token)
    calls = (len(harness.native.put_calls), len(harness.native.copy_calls), len(harness.native.get_calls))
    with pytest.raises(NativeHistoryError) as caught:
        if mutation == "reset":
            harness.sources.reset_source_document("AAPL", handle.document_id, SourceKind.FILING)
        elif mutation == "clear_filings":
            harness.maintenance.clear_filing_documents("AAPL")
        elif mutation == "clear_processed":
            harness.processed.clear_processed_documents("AAPL")
        elif mutation == "delete_processed":
            harness.processed.delete_processed(ProcessedDeleteRequest("AAPL", "processed_doc"))
        else:
            harness.maintenance.cleanup_stale_filing_documents(
                "AAPL", active_form_types={"10-K"}, valid_document_ids=set()
            )
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert _position_stage_tree(token) == tree and harness.operation(token) == operation
    assert calls == (len(harness.native.put_calls), len(harness.native.copy_calls), len(harness.native.get_calls))
    harness.batches.rollback_batch(token)


@pytest.mark.parametrize("layout", ["source", "processed"])
def test_native_position_delete_entry_updates_inventory_and_preserves_fixed_history(
    native_repository_integration: _IntegrationHarness,
    layout: str,
) -> None:
    """删除当前条目仅改投影，原ref仍独立可读。参数：harness与布局。返回：无。异常：无。"""

    harness = native_repository_integration
    first = harness.batches.begin_batch("AAPL")
    handle: SourceHandle | ProcessedHandle
    name: str
    if layout == "source":
        handle = _integration_stage_source(harness, b"old source")
        name = "main.txt"
    else:
        harness.processed.create_processed(
            ProcessedCreateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, sections=[])
        )
        handle, name = ProcessedHandle("AAPL", "processed_doc"), "sections.json"
    harness.batches.commit_batch(first)
    old = harness.blobs.list_files(handle)[0]
    assert old.native_history is not None
    second = harness.batches.begin_batch("AAPL")
    harness.blobs.delete_entry(handle, name)
    assert harness.blobs.list_entries(handle) == [] and harness.blobs.list_files(handle) == []
    with pytest.raises(FileNotFoundError):
        harness.blobs.read_file_bytes(handle, name)
    harness.batches.commit_batch(second)
    operation = harness.operation(second)
    assert len(operation.delete_targets) == 1 and operation.targets == ()
    assert harness.blobs.read_historical_file_bytes(
        handle, name, old.native_history, budget=NativeReadBudget(harness.policy.read_limits)
    ) == (b"old source" if layout == "source" else b"[]")


def test_native_position_processed_contraction_checks_old_target_before_new_put(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """financials删除命中本批target时其它新PUT不得先执行。参数：harness。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    harness.processed.create_processed(
        ProcessedCreateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, financials={"x": 1})
    )
    operation, tree = harness.operation(token), _position_stage_tree(token)
    calls = len(harness.native.put_calls)
    with pytest.raises(NativeHistoryError) as caught:
        harness.processed.update_processed(
            ProcessedUpdateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, sections=[])
        )
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert len(harness.native.put_calls) == calls
    assert harness.operation(token) == operation and _position_stage_tree(token) == tree
    harness.batches.rollback_batch(token)


def test_native_position_source_contraction_checks_whole_removed_set_before_json_write(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """source整体替换命中末尾durable target时metadata原样保留。参数：harness。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    handle = _integration_stage_source(harness)
    metadata = harness.sources.get_source_meta("AAPL", handle.document_id, SourceKind.FILING)
    changed = dict(metadata)
    changed["files"] = []
    operation, tree = harness.operation(token), _position_stage_tree(token)
    with pytest.raises(NativeHistoryError) as caught:
        harness.sources.replace_source_meta("AAPL", handle.document_id, SourceKind.FILING, changed)
    assert caught.value.code is NativeHistoryErrorCode.CONFLICT
    assert harness.operation(token) == operation and _position_stage_tree(token) == tree
    harness.batches.rollback_batch(token)


@pytest.mark.parametrize("field", ["size", "sha256", "content_type", "uri", "null_ref"])
def test_native_position_current_source_meta_mismatch_never_falls_back(
    native_repository_integration: _IntegrationHarness,
    field: str,
) -> None:
    """携ref的当前Source必须核URI/L/H/MIME且不读latest。参数：harness与坏字段。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    handle = _integration_stage_source(harness)
    harness.batches.commit_batch(token)
    current = harness.blobs.list_files(handle)[0]
    if field == "size":
        invalid = replace(current, size=999)
    elif field == "sha256":
        invalid = replace(current, sha256="0" * 64)
    elif field == "content_type":
        invalid = replace(current, content_type="application/wrong")
    elif field == "uri":
        invalid = replace(current, uri=current.uri + "wrong")
    else:
        invalid = replace(current, native_history=None)
    gets = len(harness.native.get_calls)
    with pytest.raises(NativeHistoryError) as caught:
        harness.sources._repository_set.core.get_source(handle, invalid)
    assert caught.value.code is (
        NativeHistoryErrorCode.MIGRATION_REQUIRED
        if field == "null_ref"
        else NativeHistoryErrorCode.INVALID_RECORD if field == "uri" else NativeHistoryErrorCode.CONFLICT
    )
    assert len(harness.native.get_calls) == gets and harness.ordinary.get_calls == []


def test_native_position_rejected_current_read_and_historical_facade_use_same_core(
    native_repository_integration: _IntegrationHarness,
) -> None:
    """rejected当前读取核真实artifact ref且显式历史委托同core。参数：harness。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    stored = harness.maintenance.store_rejected_filing_file(
        "AAPL", "reject_doc", "main.txt", BytesIO(b"rejected"), content_type="text/plain"
    )
    harness.maintenance.upsert_rejected_filing_artifact(
        RejectedFilingArtifactUpsertRequest(
            "AAPL",
            "reject_doc",
            "internal",
            "accession",
            "company",
            "6-K",
            "2026-10-23",
            None,
            "main.txt",
            "main.txt",
            "filtered",
            "NO_MATCH",
            "test-v1",
            "fingerprint",
            files=[_integration_entry("main.txt", stored)],
        )
    )
    harness.batches.commit_batch(token)
    readonly = harness.readonly()
    entry = readonly.maintenance.get_rejected_filing_artifact("AAPL", "reject_doc").files[0]
    assert entry.native_history is not None
    assert readonly.maintenance.read_rejected_filing_file_bytes("AAPL", "reject_doc", "main.txt") == b"rejected"
    assert (
        readonly.maintenance.read_historical_rejected_filing_file_bytes(
            "AAPL", "reject_doc", "main.txt", entry.native_history, budget=NativeReadBudget(harness.policy.read_limits)
        )
        == b"rejected"
    )
    gets = len(harness.native.get_calls)
    with pytest.raises(FileNotFoundError):
        readonly.maintenance.read_rejected_filing_file_bytes("AAPL", "reject_doc", "absent.txt")
    assert len(harness.native.get_calls) == gets and harness.ordinary.get_calls == []


@pytest.mark.parametrize(
    "mutation",
    ["source_create", "source_reset", "source_replace", "processed_create", "processed_delete", "rejected_upsert"],
)
def test_native_position_invalid_document_identity_rejects_before_local_namespace_change(
    native_repository_integration: _IntegrationHarness,
    mutation: str,
) -> None:
    """非规范document不能先构造/修改本地命名空间。参数：harness与入口。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    operation, tree = harness.operation(token), _position_stage_tree(token)
    directories = {
        str(path.relative_to(token.staging_root_dir)) for path in token.staging_root_dir.rglob("*") if path.is_dir()
    }
    with pytest.raises(NativeHistoryError) as caught:
        if mutation == "source_create":
            harness.sources.create_source_document(
                SourceDocumentUpsertRequest("AAPL", "../escape", "internal"), SourceKind.FILING
            )
        elif mutation == "source_reset":
            harness.sources.reset_source_document("AAPL", "../escape", SourceKind.FILING)
        elif mutation == "source_replace":
            harness.sources.replace_source_meta("AAPL", "../escape", SourceKind.FILING, {"files": []})
        elif mutation == "processed_create":
            harness.processed.create_processed(
                ProcessedCreateRequest("AAPL", "../escape", "internal", SourceKind.FILING.value)
            )
        elif mutation == "processed_delete":
            harness.processed.delete_processed(ProcessedDeleteRequest("AAPL", "../escape"))
        else:
            harness.maintenance.upsert_rejected_filing_artifact(
                RejectedFilingArtifactUpsertRequest(
                    "AAPL",
                    "../escape",
                    "internal",
                    "accession",
                    "company",
                    "6-K",
                    "2026-10-23",
                    None,
                    "main.txt",
                    "main.txt",
                    "filtered",
                    "NO_MATCH",
                    "test-v1",
                    "fingerprint",
                )
            )
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    assert _position_stage_tree(token) == tree and harness.operation(token) == operation
    assert directories == {
        str(path.relative_to(token.staging_root_dir)) for path in token.staging_root_dir.rglob("*") if path.is_dir()
    }
    assert harness.native.put_calls == harness.native.copy_calls == harness.native.get_calls == []
    harness.batches.rollback_batch(token)


@pytest.mark.parametrize(
    "invalid",
    [
        SourceHandle("AAPL", "../escape", "filing"),
        SourceHandle("aapl", "doc", "filing"),
        SourceHandle("AAPL", "doc", "unknown"),
        ProcessedHandle("AAPL", "../escape"),
    ],
)
def test_native_position_inventory_rejects_noncanonical_context_before_metadata_read(
    native_repository_integration: _IntegrationHarness,
    invalid: SourceHandle | ProcessedHandle,
) -> None:
    """独立inventory不可把无效context改写成其它位置。参数：harness与句柄。返回：无。异常：无。"""

    harness = native_repository_integration
    readonly = harness.readonly()
    with pytest.raises(NativeHistoryError) as caught:
        readonly.blobs.list_entries(invalid)
    assert caught.value.code is NativeHistoryErrorCode.INVALID_RECORD
    with pytest.raises(NativeHistoryError):
        readonly.blobs.list_files(invalid)
    assert not harness.history_root.exists() and not (harness.workspace / "portfolio").exists()
    assert harness.native.put_calls == harness.native.copy_calls == harness.native.get_calls == []


@pytest.mark.parametrize("layout", ["source", "processed"])
def test_native_position_uncommitted_current_target_requires_candidate_path(
    native_repository_integration: _IntegrationHarness,
    layout: str,
) -> None:
    """本批target尚未提交时普通当前读拒NOT_PUBLISHED且零GET。参数：harness与布局。返回：无。异常：无。"""

    harness = native_repository_integration
    token = harness.batches.begin_batch("AAPL")
    handle: SourceHandle | ProcessedHandle
    if layout == "source":
        handle = _integration_stage_source(harness)
        name = "main.txt"
        with pytest.raises(NativeHistoryError) as caught:
            harness.sources.get_source("AAPL", handle.document_id, SourceKind.FILING, name)
        assert caught.value.code is NativeHistoryErrorCode.NOT_PUBLISHED
    else:
        harness.processed.create_processed(
            ProcessedCreateRequest("AAPL", "processed_doc", "internal", SourceKind.FILING.value, sections=[])
        )
        handle, name = ProcessedHandle("AAPL", "processed_doc"), "sections.json"
    assert [entry.name for entry in harness.blobs.list_entries(handle)] == [name]
    with pytest.raises(NativeHistoryError) as caught:
        harness.blobs.read_file_bytes(handle, name)
    assert caught.value.code is NativeHistoryErrorCode.NOT_PUBLISHED
    assert harness.native.get_calls == harness.native.copy_calls == []
    harness.batches.rollback_batch(token)


def test_native_factory_delivers_before_true_owners_and_bootstraps_actual_roles_once(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实factory先交set，首次publicrecover才建立固定True角色。参数：harness与替换器。返回：无。异常：无。"""

    harness = native_repository_integration
    workspace = harness.workspace / "factory-observed"
    workspace.mkdir()
    lease = acquire_writer_lease(workspace)
    records_created: list[NativeHistoryRecordStore] = []
    journals_created: list[NativeHistoryJournalStore] = []
    constructors: list[str] = []
    mkdir_calls: list[Path] = []
    fsync_calls: list[int] = []
    original_records = NativeHistoryRecordStore.__init__
    original_journal = NativeHistoryJournalStore.__init__
    original_mkdir, original_fsync = Path.mkdir, os.fsync

    def observe_records(
        store: NativeHistoryRecordStore, root: Path, policy: NativeHistoryPolicy, *, create_directories: bool
    ) -> None:
        """观察实际S1构造。参数：原构造参数。返回：无。异常：原错误。"""
        constructors.append("records-true" if create_directories else "records-false")
        original_records(store, root, policy, create_directories=create_directories)
        if create_directories:
            records_created.append(store)

    def observe_journal(
        store: NativeHistoryJournalStore, root: Path, current_policy: NativeHistoryPolicy, *, create_directories: bool
    ) -> None:
        """观察实际journal构造。参数：原构造参数。返回：无。异常：原错误。"""
        constructors.append("journal-true" if create_directories else "journal-false")
        original_journal(store, root, current_policy, create_directories=create_directories)
        if create_directories:
            journals_created.append(store)

    def observe_mkdir(path: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        """观察真实mkdir且不改变结果。参数：原目录参数。返回：无。异常：原错误。"""
        mkdir_calls.append(path)
        original_mkdir(path, mode=mode, parents=parents, exist_ok=exist_ok)

    def observe_fsync(descriptor: int) -> None:
        """观察真实fsync。参数：实际fd。返回：无。异常：原错误。"""
        fsync_calls.append(descriptor)
        original_fsync(descriptor)

    monkeypatch.setattr(NativeHistoryRecordStore, "__init__", observe_records)
    monkeypatch.setattr(NativeHistoryJournalStore, "__init__", observe_journal)
    monkeypatch.setattr(Path, "mkdir", observe_mkdir)
    monkeypatch.setattr(os, "fsync", observe_fsync)
    try:
        repositories = build_fs_repository_set(
            workspace_root=workspace,
            file_store=harness.store,
            native_history_policy=harness.policy,
            native_writer_lease=lease,
        )
        batches = FsBatchingRepository(workspace, repository_set=repositories)
        blobs = FsDocumentBlobRepository(workspace, repository_set=repositories)
        core = repositories.core
        readonly_records = core._native_read_records
        assert readonly_records is not None and not readonly_records._create_directories
        assert core._native_writer_bundle is None and core._native_writer_bootstrap is None
        assert blobs._repository_set is repositories and batches._repository_set is repositories
        assert records_created == journals_created == []
        assert mkdir_calls == fsync_calls == []
        assert harness.native.put_calls == harness.native.get_calls == harness.native.copy_calls == []
        assert batches.recover_orphan_batches(dry_run=True) == ()
        assert records_created == journals_created == [] and mkdir_calls == fsync_calls == []
        with pytest.raises(NativeHistoryError):
            readonly_records.publish_policy_once(harness.policy)
        assert batches.recover_orphan_batches() == ()
        bundle = core._native_writer_bundle
        assert bundle is not None
        assert bundle.records is records_created[0] and bundle.journal is journals_created[0]
        assert bundle.core is core and bundle.store is harness.store and bundle.lease is lease
        assert bundle.records._create_directories and bundle.journal._create_directories
        assert bundle.records is not readonly_records and core._native_read_records is readonly_records
        assert bundle.records.read_policy(harness.policy.policy_id) == harness.policy
        assert core._native_admission is _NativeRecoveryAdmission.READY and core._batch_recovery_completed
        assert core._native_writer_bootstrap is None
        assert constructors.index("records-true") < constructors.index("journal-true")
        assert len(records_created) == 2 and len(journals_created) == 1
        assert mkdir_calls and fsync_calls
        counts = (len(records_created), len(journals_created))
        assert batches.recover_orphan_batches() == ()
        assert core._native_writer_bundle is bundle and counts == (len(records_created), len(journals_created))
        with pytest.raises(NativeHistoryError):
            readonly_records.publish_policy_once(harness.policy)
        writes = (len(mkdir_calls), len(fsync_calls))
        with pytest.raises(WriterLeaseError):
            build_fs_repository_set(
                workspace_root=workspace,
                file_store=harness.store,
                native_history_policy=harness.policy,
                native_writer_lease=lease,
            )
        assert writes == (len(mkdir_calls), len(fsync_calls))
        assert harness.native.put_calls == harness.native.copy_calls == harness.native.get_calls == []
    finally:
        lease.release()


@pytest.mark.parametrize(
    "stage",
    ["records_ctor", "journal_ctor", "policy_publish", "policy_readback", "candidate_bind", "publication_owner"],
)
@pytest.mark.parametrize(
    "error_type", [RuntimeError, KeyboardInterrupt, SystemExit, GeneratorExit, asyncio.CancelledError]
)
def test_native_bootstrap_fault_keeps_actual_slots_blocked_and_never_reinitializes(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    error_type: type[BaseException],
) -> None:
    """真实资源逐窗故障保留bootstrap强槽与原控制对象。参数：harness、出生窗及错误。返回：无。异常：无。"""

    harness = native_repository_integration
    core = harness.batches._repository_set.core
    false_records = core._native_read_records
    failure = error_type("bootstrap injected")
    created_records: list[NativeHistoryRecordStore] = []
    created_journals: list[NativeHistoryJournalStore] = []
    calls: list[str] = []
    original_records = NativeHistoryRecordStore.__init__
    original_journal = NativeHistoryJournalStore.__init__
    original_publish = NativeHistoryRecordStore.publish_policy_once
    original_read = NativeHistoryRecordStore.read_policy
    original_bind = NativeHistoryJournalStore._bind_native_core

    def records_ctor(
        store: NativeHistoryRecordStore, root: Path, policy: NativeHistoryPolicy, *, create_directories: bool
    ) -> None:
        """真实S1或构造前故障。参数：原参数。返回：无。异常：原错误或注入对象。"""
        calls.append("records-true" if create_directories else "records-false")
        if create_directories and stage == "records_ctor":
            raise failure
        original_records(store, root, policy, create_directories=create_directories)
        if create_directories:
            created_records.append(store)

    def journal_ctor(
        store: NativeHistoryJournalStore, root: Path, current_policy: NativeHistoryPolicy, *, create_directories: bool
    ) -> None:
        """真实journal或其构造前故障。参数：原参数。返回：无。异常：原错误或注入对象。"""
        calls.append("journal-true" if create_directories else "journal-false")
        if create_directories and stage == "journal_ctor":
            raise failure
        original_journal(store, root, current_policy, create_directories=create_directories)
        if create_directories:
            created_journals.append(store)

    def publish_policy(store: NativeHistoryRecordStore, policy: NativeHistoryPolicy) -> str:
        """真实policy落盘后故障。参数：owner与policy。返回：原hash。异常：注入对象或原错误。"""
        result = original_publish(store, policy)
        calls.append("policy-published")
        if stage == "policy_publish":
            raise failure
        return result

    def read_policy(store: NativeHistoryRecordStore, policy_id: UUID) -> NativeHistoryPolicy:
        """真实policy回读后故障。参数：owner与ID。返回：原policy。异常：注入对象或原错误。"""
        result = original_read(store, policy_id)
        calls.append("policy-read")
        if stage == "policy_readback":
            raise failure
        return result

    def bind_candidate(store: NativeHistoryJournalStore, owner: _FsStorageInfra) -> None:
        """真实candidate journal绑定后故障。参数：原journal/core。返回：无。异常：注入对象或原错误。"""
        original_bind(store, owner)
        calls.append("candidate-bound")
        if stage == "candidate_bind":
            raise failure

    def publication_owner(bundle: _NativeWriterBundle) -> _NativePublicationOwner:
        """已发布bundle后的角色构造故障。参数：真实bundle。返回：无。异常：原注入对象。"""
        raise failure

    monkeypatch.setattr(NativeHistoryRecordStore, "__init__", records_ctor)
    monkeypatch.setattr(NativeHistoryJournalStore, "__init__", journal_ctor)
    monkeypatch.setattr(NativeHistoryRecordStore, "publish_policy_once", publish_policy)
    monkeypatch.setattr(NativeHistoryRecordStore, "read_policy", read_policy)
    monkeypatch.setattr(NativeHistoryJournalStore, "_bind_native_core", bind_candidate)
    if stage == "publication_owner":
        monkeypatch.setattr(position_infra_module, "_NativePublicationOwner", publication_owner)
    with pytest.raises(error_type) as caught:
        harness.batches.recover_orphan_batches()
    assert caught.value is failure
    bootstrap = core._native_writer_bootstrap
    assert bootstrap is not None and bootstrap.phase == "BLOCKED"
    assert bootstrap.core is core and bootstrap.lease is harness.lease and bootstrap.store is harness.store
    assert core._native_poisoned and core._native_admission is _NativeRecoveryAdmission.BLOCKED
    assert (
        core._native_read_records is false_records
        and false_records is not None
        and not false_records._create_directories
    )
    if stage == "records_ctor":
        assert bootstrap.records_slot is None and bootstrap.journal_slot is None
    else:
        records_slot = bootstrap.records_slot
        assert records_slot is not None and records_slot is created_records[0] and records_slot._create_directories
        if stage == "journal_ctor":
            assert bootstrap.journal_slot is None
        else:
            journal_slot = bootstrap.journal_slot
            assert journal_slot is not None and journal_slot is created_journals[0] and journal_slot._create_directories
    if stage in {"candidate_bind", "publication_owner"}:
        candidate = bootstrap.candidate_bundle
        assert (
            candidate is not None
            and candidate.records is bootstrap.records_slot
            and candidate.journal is bootstrap.journal_slot
        )
    else:
        assert bootstrap.candidate_bundle is None
    bundle = core._native_writer_bundle
    if stage == "publication_owner":
        assert bundle is bootstrap.candidate_bundle
    else:
        assert bundle is None
    before = tuple(calls)
    with pytest.raises(NativeHistoryError):
        harness.batches.recover_orphan_batches()
    with pytest.raises(NativeHistoryError):
        harness.batches.begin_batch("AAPL")
    assert core._native_writer_bootstrap is bootstrap and core._native_writer_bundle is bundle
    assert tuple(calls) == before
    assert not core._active_batches and not core._active_batch_cleanup_progress
    assert harness.native.put_calls == harness.native.get_calls == harness.native.copy_calls == []


def test_native_public_stage_finishes_staged_while_other_thread_release_waits(
    native_repository_integration: _IntegrationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实PUT内启动关停，既有guard仍完成STAGED，后续写拒。参数：harness与替换器。返回：无。异常：无。"""

    harness = native_repository_integration
    core = harness.batches._repository_set.core
    token = harness.batches.begin_batch("AAPL")
    release_seen, released = threading.Event(), threading.Event()
    release_errors: list[BaseException] = []
    owner = harness.lease._creator_owner()
    original_put = _IntegrationS3Client.put_object

    def release_thread() -> None:
        """实际后台释放且保留错误。参数：无。返回：无。异常：收集原对象。"""
        try:
            harness.lease.release()
        except BaseException as error:
            release_errors.append(error)
        finally:
            released.set()

    worker = threading.Thread(target=release_thread)

    def observed_ident() -> int:
        """只观察release线程真实身份查询，不改变其值。参数：无。返回：真实thread ID。异常：无。"""
        identity = threading.get_ident()
        if threading.current_thread() is worker:
            release_seen.set()
        return identity

    def put_with_waiting_release(
        client: _IntegrationS3Client,
        *,
        Bucket: str,
        Key: str,
        Body: BinaryIO,
        ContentLength: int,
        Metadata: dict[str, str],
        ChecksumAlgorithm: str,
        ChecksumSHA256: str,
        ObjectLockMode: str,
        ObjectLockRetainUntilDate: datetime,
        ContentType: str | None = None,
    ) -> _IntegrationPut:
        """真实SDK fake PUT期间让另线程release登记等待。参数：完整原SDK请求。返回：真实版本响应。异常：原错误。"""
        assert client is harness.native
        worker.start()
        assert release_seen.wait(5)
        # Event发生在release持state mutex查询身份时；取得同锁后登记已完成。
        with owner.state_lock:
            assert owner.release_started and owner.guard_depth > 0
        assert not released.is_set() and not harness.lease.lock_stream.closed
        result = original_put(
            client,
            Bucket=Bucket,
            Key=Key,
            Body=Body,
            ContentLength=ContentLength,
            Metadata=Metadata,
            ChecksumAlgorithm=ChecksumAlgorithm,
            ChecksumSHA256=ChecksumSHA256,
            ObjectLockMode=ObjectLockMode,
            ObjectLockRetainUntilDate=ObjectLockRetainUntilDate,
            ContentType=ContentType,
        )
        assert not released.is_set()
        return result

    monkeypatch.setattr(position_lease_module, "get_ident", observed_ident)
    monkeypatch.setattr(_IntegrationS3Client, "put_object", put_with_waiting_release)
    try:
        stored = harness.blobs.store_file(
            SourceHandle("AAPL", "release_doc", SourceKind.FILING.value),
            "main.txt",
            BytesIO(b"release interlock"),
            content_type="text/plain",
        )
        assert stored.size == len(b"release interlock") and stored.native_history is None
        worker.join(5)
        assert released.is_set() and not release_errors and harness.lease.lock_stream.closed
        operation = harness.operation(token)
        assert len(operation.targets) == 1 and operation.targets[0].target_state is NativeTargetState.STAGED
        assert core._active_batches["AAPL"] is token
        assert len(harness.native.put_calls) == 1 and harness.native.copy_calls == harness.native.get_calls == []
        with pytest.raises((NativeHistoryError, WriterLeaseError)):
            harness.blobs.store_file(
                SourceHandle("AAPL", "release_doc", SourceKind.FILING.value), "new.txt", BytesIO(b"forbidden")
            )
        assert len(harness.native.put_calls) == 1 and harness.operation(token) == operation
    finally:
        if worker.ident is not None:
            worker.join(5)
        # 仅收测试进程的真实本地锁；不改持久STAGED或伪造commit/ABORTED。
        core._release_ticker_lock(token.ticker)
        core._active_batch_fence_handles[token.token_id].release()


def test_position_coverage_ordinary_staged_clear_uses_authoritative_processed_inventory(tmp_path: Path) -> None:
    """真实普通staged仓储先按metadata登记整组删除，再在commit删远端。参数：独立workspace。返回：无。异常：断言失败。"""
    from tests.fins.test_storage_batch_recovery import _FakeStagedStore

    store = _FakeStagedStore()
    repositories = build_fs_repository_set(workspace_root=tmp_path, file_store=store)
    batches = FsBatchingRepository(tmp_path, repository_set=repositories)
    processed = FsProcessedDocumentRepository(tmp_path, repository_set=repositories)
    first = batches.begin_batch("AAPL")
    processed.create_processed(
        ProcessedCreateRequest(
            "AAPL",
            "processed_clear",
            "internal",
            SourceKind.FILING.value,
            sections=[{"ref": "one"}],
            tables=[{"ref": "table"}],
            financials={"currency": "USD"},
        )
    )
    batches.commit_batch(first)
    expected = {
        f"AAPL/processed/processed_clear/{name}" for name in ("sections.json", "tables.json", "financials.json")
    }
    assert expected.issubset(store.objects)
    assert set(processed.get_processed_meta("AAPL", "processed_clear")["files"]) == {
        "sections.json",
        "tables.json",
        "financials.json",
    }
    second = batches.begin_batch("AAPL")
    staged_root = second.staging_ticker_dir / "processed"
    (staged_root / "without-metadata").mkdir()
    (staged_root / "loose-marker").write_bytes(b"local only")
    processed.clear_processed_documents(" aapl ")
    assert list(staged_root.iterdir()) == []
    assert expected.issubset(store.objects)
    batches.commit_batch(second)
    assert not (expected & store.objects.keys())
    assert processed.list_processed_documents("AAPL", DocumentQuery()) == []
    assert not list((tmp_path / "portfolio" / "AAPL" / "processed").iterdir())


def test_position_coverage_local_processed_financial_inventory_contracts_and_public_errors(tmp_path: Path) -> None:
    """本地financials显式收缩删除旧bytes，公开CRUD缺席及重复保持准确错误。参数：workspace。返回：无。异常：断言失败。"""
    processed = FsProcessedDocumentRepository(tmp_path)
    request = ProcessedCreateRequest(
        "AAPL",
        "local_financials",
        "internal",
        SourceKind.FILING.value,
        sections=[{"ref": "one"}],
        tables=[],
        financials={"currency": "USD"},
    )
    processed.create_processed(request)
    financials = tmp_path / "portfolio" / "AAPL" / "processed" / "local_financials" / "financials.json"
    assert financials.is_file() and processed.get_processed_meta("AAPL", "local_financials")["has_xbrl"] is True
    with pytest.raises(FileExistsError):
        processed.create_processed(request)
    processed.update_processed(
        ProcessedUpdateRequest("AAPL", "local_financials", "internal", SourceKind.FILING.value, financials=None)
    )
    metadata = processed.get_processed_meta("AAPL", "local_financials")
    assert not financials.exists() and metadata["has_xbrl"] is False
    assert "financials.json" not in metadata["files"] and "financials.json" not in metadata["file_history"]
    assert metadata["section_count"] == 1 and metadata["table_count"] == 0
    with pytest.raises(FileNotFoundError):
        processed.update_processed(ProcessedUpdateRequest("AAPL", "absent_update", "internal", SourceKind.FILING.value))
    with pytest.raises(FileNotFoundError):
        processed.delete_processed(ProcessedDeleteRequest("AAPL", "absent_delete"))
    with pytest.raises(FileNotFoundError):
        processed.get_processed_meta("AAPL", "absent_meta")
    processed.mark_processed_reprocess_required("AAPL", "absent_mark", True)
    assert not (tmp_path / "portfolio" / "AAPL" / "processed" / "absent_mark" / PROCESSED_META_FILENAME).exists()
    processed.delete_processed(ProcessedDeleteRequest("AAPL", "local_financials"))
    assert not financials.parent.exists()
