"""真实仓储的快照 owner、历史 fail closed 和静态别名测试。"""

from __future__ import annotations

import json
import os
import shutil
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pytest
from pytest_mock import MockerFixture
from dayu.engine.processors.processor_registry import ProcessorRegistry
from dayu.fins.pipelines.sec_pipeline import SecPipeline
from dayu.fins.pipelines.cn_pipeline import CnPipeline
from dayu.fins.storage.workspace_migration_fence import acquire_workspace_exclusive_fence

from dayu.fins.domain.document_models import BatchToken, ProcessedHandle, ProcessedManifestItem
from dayu.fins.domain.enums import SourceKind
from dayu.fins.domain.file_history import NativeFileVersionReference, NativeHistoryError, NativeHistoryErrorCode
from dayu.fins.domain.file_metadata import PROCESSED_META_FILENAME
from dayu.fins.domain.processed_snapshot import (
    ProcessedSnapshotPublication,
    SnapshotSourceIdentity,
    SnapshotParserIdentity,
    SnapshotFinancialFacts,
    SnapshotQueryPlan,
    SnapshotStoredFile,
    build_snapshot_tool_names,
)
from tests.fins.storage_testkit import build_fs_storage_test_context
from dayu.fins.storage.local_file_store import LocalFileStore


def _publication(files: tuple[SnapshotStoredFile, ...], has_xbrl: bool = False) -> ProcessedSnapshotPublication:
    """建立明确新格式发布请求。

    Args:
        files: 本次实际 body 写入结果。
        has_xbrl: 财务能力标记。
    Returns:
        完整发布请求。
    Raises:
        无。
    """
    return ProcessedSnapshotPublication(
        SnapshotSourceIdentity("AAPL", "doc", SourceKind.FILING, "US", "", "", "10-K", "annual_report"),
        SnapshotParserIdentity("offline", "parser", "expected", "2026-10-21"),
        SnapshotFinancialFacts(True, has_xbrl, "structured_data_available", True, True, True),
        SnapshotQueryPlan("offline_disabled", "v1", (), (), ("income",), build_snapshot_tool_names(ci=False)),
        files,
        ProcessedManifestItem(
            "doc", "internal", "filing", form_type="10-K", document_version="", has_financials=has_xbrl
        ),
    )


@pytest.mark.parametrize("has_xbrl", [False, True])
def test_publication_reuse_preserves_control(tmp_path: Path, has_xbrl: bool) -> None:
    """发布一次 control，复用只修复 manifest。

    Args:
        tmp_path: 隔离工作区。
        has_xbrl: 财务能力标记。
    Returns:
        无。
    Raises:
        AssertionError: owner 或复用语义失真。
    """
    ctx = build_fs_storage_test_context(tmp_path)
    handle = ProcessedHandle("AAPL", "doc")
    files = tuple(
        SnapshotStoredFile(
            f"tool_snapshot_{tool}.json",
            ctx.blob_repository.store_file(handle, f"tool_snapshot_{tool}.json", BytesIO(b"{}")),
        )
        for tool in build_snapshot_tool_names(ci=False)
    )
    ctx.processed_repository.publish_processed_snapshot(_publication(files, has_xbrl))
    control = tmp_path / "portfolio/AAPL/processed/doc" / PROCESSED_META_FILENAME
    original = control.read_bytes()
    meta = ctx.processed_repository.get_processed_meta("AAPL", "doc")
    assert len(meta["files"]) == 7 and PROCESSED_META_FILENAME not in meta["file_history"]
    assert meta["has_financials"] is has_xbrl
    assert not control.with_name("financials.json").exists()
    ctx.processed_repository.ensure_processed_snapshot_manifest("AAPL", "doc")
    assert control.read_bytes() == original
    assert len(ctx.blob_repository.list_files(handle)) == 7
    for entry in ctx.blob_repository.list_entries(handle):
        assert entry.name != PROCESSED_META_FILENAME


@pytest.mark.parametrize("alias", ["symlink", "dangling", "hardlink"])
@pytest.mark.parametrize("operation", ["read", "store", "delete", "list", "cleanup"])
@pytest.mark.parametrize("explicit", [False, True])
def test_static_alias_dual_view(
    tmp_path: Path, alias: str, operation: str, explicit: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显式 begin 复制不能消除 committed 别名拒绝证据。

    Args:
        tmp_path: 隔离工作区。
        alias: 静态别名种类。
        operation: body 操作。
        explicit: 是否先建立真实 batch。
        monkeypatch: 在预检后的 body 边界设置失败探针。
    Returns:
        无。
    Raises:
        AssertionError: 别名未拒绝或 control 被改动。
    """
    from dayu.fins.pipelines.processed_snapshot_helpers import cleanup_processed_snapshot_dir

    ctx = build_fs_storage_test_context(tmp_path)
    directory = tmp_path / "portfolio/AAPL/processed/doc"
    directory.mkdir(parents=True, exist_ok=True)
    control = directory / PROCESSED_META_FILENAME
    control.write_text('{"files":[],"file_history":{}}')
    target = directory / "alias.json"
    if alias == "hardlink":
        os.link(control, target)
    else:
        target.symlink_to(control if alias == "symlink" else directory / "missing")
    identity, content = control.stat().st_ino, control.read_bytes()
    if explicit and alias == "dangling":
        with pytest.raises(shutil.Error):
            ctx.core.begin_batch("AAPL")
        assert control.stat().st_ino == identity and control.read_bytes() == content
        assert not ctx.core._active_batches
        staging = tmp_path / ".dayu/repo_batches"
        assert not staging.exists() or not list(staging.iterdir())
        with acquire_workspace_exclusive_fence(tmp_path):
            pass
        return
    token = ctx.core.begin_batch("AAPL") if explicit else None
    monkeypatch.setattr(ctx.core, "_resolve_handle_child_path", _forbid_body_resolution)
    monkeypatch.setattr(ctx.core, "_build_file_store", _forbid_body_store)
    monkeypatch.setattr(ctx.core, "_stage_delete_one_key", _forbid_body_intent)
    handle = ProcessedHandle("AAPL", "doc")
    try:
        with pytest.raises(ValueError, match="processed_body_control_or_alias"):
            if operation == "read":
                ctx.blob_repository.read_file_bytes(handle, "alias.json")
            elif operation == "store":
                ctx.blob_repository.store_file(handle, "alias.json", BytesIO(b"bad"))
            elif operation == "delete":
                ctx.blob_repository.delete_entry(handle, "alias.json")
            elif operation == "list":
                ctx.blob_repository.list_entries(handle)
            else:
                cleanup_processed_snapshot_dir(
                    repository=ctx.blob_repository, ticker="AAPL", document_id="doc", allowed_files=set()
                )
        assert control.stat().st_ino == identity and control.read_bytes() == content
    finally:
        if token is not None:
            ctx.core.rollback_batch(token)


def test_processed_native_ref_fails_before_body(tmp_path: Path) -> None:
    """非空 processed ref 在 S4 前固定拒绝普通历史读取。

    Args:
        tmp_path: 隔离工作区。
    Returns:
        无。
    Raises:
        AssertionError: 非空引用未关闭读取。
    """
    ctx = build_fs_storage_test_context(tmp_path)
    path = tmp_path / "portfolio/AAPL/processed/doc" / PROCESSED_META_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    ref = NativeFileVersionReference(UUID(int=1), UUID(int=2), "a" * 64)
    path.write_text(
        json.dumps(
            {
                "files": ["missing"],
                "file_history": {
                    "missing": {
                        "repository_id": str(ref.repository_id),
                        "file_version_id": str(ref.file_version_id),
                        "record_sha256": ref.record_sha256,
                    }
                },
            }
        )
    )
    handle = ProcessedHandle("AAPL", "doc")
    for operation in ("list", "read"):
        with pytest.raises(NativeHistoryError) as error:
            if operation == "list":
                ctx.blob_repository.list_files(handle)
            else:
                ctx.blob_repository.read_file_bytes(handle, "missing")
        assert error.value.code == NativeHistoryErrorCode.NOT_PUBLISHED


def _forbid_body_resolution(handle: ProcessedHandle, name: str) -> Path:
    """别名拒绝必须先于实际 body 路径解析。

    Args:
        handle: processed 句柄。
        name: 请求名称。
    Returns:
        不返回。
    Raises:
        AssertionError: 预检后边界被错误调用。
    """
    raise AssertionError("body_resolution_executed")


def _forbid_body_store(ticker: str) -> LocalFileStore:
    """别名拒绝必须先于 body FileStore 构造。

    Args:
        ticker: 股票代码。
    Returns:
        不返回。
    Raises:
        AssertionError: FileStore 被错误调用。
    """
    raise AssertionError("body_store_executed")


def _forbid_body_intent(token: BatchToken, key: str) -> None:
    """别名拒绝必须先于删除 intent。

    Args:
        token: 批处理 token。
        key: body key。
    Returns:
        不返回。
    Raises:
        AssertionError: intent 被错误调用。
    """
    raise AssertionError("body_intent_executed")


@pytest.mark.parametrize("pipeline_kind", ["sec", "cn"])
@pytest.mark.parametrize("alias", ["symlink", "hardlink"])
def test_real_producer_begin_then_cleanup_rejects_committed_alias(
    tmp_path: Path, mocker: MockerFixture, pipeline_kind: str, alias: str
) -> None:
    """真实 SEC/CN wrapper 先 begin 后 cleanup 仍保留 committed 别名证据。

    Args:
        tmp_path: 隔离工作区。
        mocker: 真实方法调用计数探针。
        pipeline_kind: 生产管线类型。
        alias: 原始 committed 别名类型。
    Returns:
        无。
    Raises:
        AssertionError: 实际顺序、资源终结或零 body 调用不满足合同。
    """
    context = build_fs_storage_test_context(tmp_path)
    directory = tmp_path / "portfolio/AAPL/processed/doc"
    directory.mkdir(parents=True, exist_ok=True)
    control = directory / PROCESSED_META_FILENAME
    control.write_text('{"files":[],"file_history":{}}')
    entry = directory / "alias.json"
    if alias == "symlink":
        entry.symlink_to(control)
    else:
        os.link(control, entry)
    identity, raw = control.stat().st_ino, control.read_bytes()
    begin = mocker.spy(context.core, "begin_batch")
    put = mocker.spy(context.blob_repository, "store_file")
    get = mocker.spy(context.blob_repository, "read_file_bytes")
    intent = mocker.spy(context.core, "_stage_delete_one_key")
    if pipeline_kind == "sec":
        pipeline = SecPipeline(
            workspace_root=tmp_path,
            processor_registry=ProcessorRegistry(),
            company_repository=context.company_repository,
            source_repository=context.source_repository,
            processed_repository=context.processed_repository,
            blob_repository=context.blob_repository,
            filing_maintenance_repository=context.filing_maintenance_repository,
            batching_repository=context.core,
        )
    else:
        pipeline = CnPipeline(
            workspace_root=tmp_path,
            processor_registry=ProcessorRegistry(),
            company_repository=context.company_repository,
            source_repository=context.source_repository,
            processed_repository=context.processed_repository,
            blob_repository=context.blob_repository,
            filing_maintenance_repository=context.filing_maintenance_repository,
            batching_repository=context.core,
        )
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        pipeline._export_tool_snapshot_for_document(
            ticker="AAPL",
            document_id="doc",
            source_kind=SourceKind.FILING,
            source_meta={"document_version": "v1", "source_fingerprint": "fp"},
            ci=False,
            expected_parser_signature="sig",
        )
    assert begin.call_count == 1 and isinstance(begin.spy_return, BatchToken)
    assert put.call_count == get.call_count == intent.call_count == 0
    assert not context.core._active_batches
    assert control.stat().st_ino == identity and control.read_bytes() == raw
    with acquire_workspace_exclusive_fence(tmp_path):
        pass


@pytest.mark.parametrize(
    "quality, rows, expected_statement, expected_xbrl",
    [
        ("extracted", True, True, False),
        ("xbrl", True, True, True),
        ("xbrl", False, False, True),
        ("none", False, False, False),
    ],
)
def test_financial_projection_publication_and_reuse(
    tmp_path: Path, quality: str, rows: bool, expected_statement: bool, expected_xbrl: bool
) -> None:
    """四种财务输入的 publication 和 reuse 均按 has_xbrl 投影 manifest。

    Args:
        tmp_path: 隔离工作区。
        quality: 财务调用质量标记。
        rows: 是否存在有效行。
        expected_statement: 预期财报能力。
        expected_xbrl: 预期 XBRL 标记。
    Returns:
        无。
    Raises:
        AssertionError: 财务投影失真或创建 dummy body。
    """
    from dataclasses import replace
    from dayu.fins.pipelines.tool_snapshot_export import _analyze_financial_statement_capability

    flags = _analyze_financial_statement_capability(
        financial_statement_calls=[
            {"response": {"data_quality": quality, "rows": [{"value": 1}] if rows else [], "periods": []}}
        ]
    )
    assert flags[0] is expected_statement and flags[1] is expected_xbrl
    context = build_fs_storage_test_context(tmp_path)
    handle = ProcessedHandle("AAPL", "doc")
    files = tuple(
        SnapshotStoredFile(
            f"tool_snapshot_{tool}.json",
            context.blob_repository.store_file(handle, f"tool_snapshot_{tool}.json", BytesIO(b"{}")),
        )
        for tool in build_snapshot_tool_names(ci=False)
    )
    request = _publication(files, expected_xbrl)
    request = replace(request, financial=SnapshotFinancialFacts(*flags))
    context.processed_repository.publish_processed_snapshot(request)
    context.processed_repository.ensure_processed_snapshot_manifest("AAPL", "doc")
    manifest = tmp_path / "portfolio/AAPL/processed/manifest.json"
    assert json.loads(manifest.read_text())["documents"][0]["has_financials"] is expected_xbrl
    assert not (manifest.parent / "doc/financials.json").exists()


@pytest.mark.parametrize("family", ["filings", "materials", "processed"])
@pytest.mark.parametrize("s3_mode", [False, True])
@pytest.mark.parametrize("name,requested_name", [("a.json", "A.JSON"), ("é.json", "e\u0301.json")])
def test_native_logical_name_alias_rejected_before_current_body(
    tmp_path: Path, mocker: MockerFixture, family: str, s3_mode: bool, name: str, requested_name: str
) -> None:
    """逻辑名别名必须在当前路径、stat与远端读取之前拒绝。

    Args:
        tmp_path: 隔离工作区。
        mocker: 替身工具。
        family: 文件位置角色。
        s3_mode: 是否验证远端模式。
        name: 已登记的规范名称。
        requested_name: 大小写或分解形式请求。
    Returns:
        无。
    Raises:
        AssertionError: 非空历史位置触及当前文件边界。
    """
    from dayu.fins.domain.document_models import SourceHandle

    ctx = build_fs_storage_test_context(tmp_path)
    directory = tmp_path / "portfolio/AAPL" / family / "doc"
    directory.mkdir(parents=True)
    reference = {"repository_id": str(UUID(int=1)), "file_version_id": str(UUID(int=2)), "record_sha256": "a" * 64}
    if family == "processed":
        handle = ProcessedHandle("AAPL", "doc")
        metadata = {"files": [name], "file_history": {name: reference}}
        control = directory / PROCESSED_META_FILENAME
    else:
        handle = SourceHandle("AAPL", "doc", SourceKind.FILING if family == "filings" else SourceKind.MATERIAL)
        metadata = {"files": [{"name": name, "uri": "local://body", "native_history": reference}]}
        control = directory / "meta.json"
    control.write_text(json.dumps(metadata))
    (directory / name).write_bytes(b"CURRENT-BODY")
    mocker.patch.object(ctx.core, "_is_s3_mode", return_value=s3_mode)
    guard = mocker.patch.object(ctx.core, "_guard_processed_entries", side_effect=AssertionError("body_guard_stat"))
    resolve = mocker.patch.object(ctx.core, "_resolve_handle_child_path", side_effect=AssertionError("current_path"))
    remote = mocker.patch.object(ctx.core, "_read_file_bytes_s3", side_effect=AssertionError("body_get"))
    with pytest.raises(NativeHistoryError) as error:
        ctx.blob_repository.read_file_bytes(handle, requested_name)
    assert error.value.code == NativeHistoryErrorCode.NOT_PUBLISHED
    guard.assert_not_called()
    resolve.assert_not_called()
    remote.assert_not_called()


@pytest.mark.parametrize("document_id", ["doc", "doc/."])
@pytest.mark.parametrize("alias_kind", ["symlink", "hardlink"])
def test_injected_local_store_blocks_body_alias_from_handle(tmp_path: Path, document_id: str, alias_kind: str) -> None:
    """真实注入store在规范及冗余句柄下保护自己的control。

    Args:
        tmp_path: 隔离工作区。
        document_id: 正常或包含点组件的文档句柄。
        alias_kind: 末组件静态别名类型。
    Returns:
        无。
    Raises:
        AssertionError: 注入store控制内容或inode改变。
    """
    from dayu.fins.storage.fs_document_blob_repository import FsDocumentBlobRepository

    store_root = tmp_path / "injected"
    store = LocalFileStore(store_root)
    control = store_root / "AAPL/processed/doc" / PROCESSED_META_FILENAME
    control.parent.mkdir(parents=True)
    control.write_bytes(b"CONTROL")
    alias = control.parent / "body.json"
    if alias_kind == "symlink":
        alias.symlink_to(control.name)
    else:
        os.link(control, alias)
    inode = control.stat().st_ino
    repository = FsDocumentBlobRepository(tmp_path / "workspace", file_store=store)
    stream = BytesIO(b"BODY")
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        repository.store_file(ProcessedHandle("AAPL", document_id), "body.json", stream)
    assert stream.tell() == 0
    key = f"AAPL/processed/{document_id}/body.json"
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        store.get_object(key)
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        store.stat_object(key)
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        store.delete_object(key)
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        store.put_object(key, stream)
    assert stream.tell() == 0
    assert control.read_bytes() == b"CONTROL" and control.stat().st_ino == inode
    assert not (control.parent / "body.json.part").exists()
    with pytest.raises(ValueError, match="processed_body_control_or_alias"):
        store.list_objects("AAPL//processed/doc/./")


@pytest.mark.parametrize("family", ["filings", "processed"])
@pytest.mark.parametrize("registered", [False, True])
@pytest.mark.parametrize("s3_mode", [False, True])
def test_null_or_unregistered_body_request_keeps_original_key(
    tmp_path: Path, mocker: MockerFixture, family: str, registered: bool, s3_mode: bool
) -> None:
    """null及未登记body维持普通读取且不重写远端请求名称。

    Args:
        tmp_path: 隔离工作区。
        mocker: 替身工具。
        family: 文件位置角色。
        registered: 是否登记显式null引用。
        s3_mode: 是否验证远端key不改写。
    Returns:
        无。
    Raises:
        AssertionError: 普通body被拒绝或请求名改写。
    """
    from dayu.fins.domain.document_models import SourceHandle

    ctx = build_fs_storage_test_context(tmp_path)
    directory = tmp_path / "portfolio/AAPL" / family / "doc"
    directory.mkdir(parents=True)
    if family == "processed":
        handle = ProcessedHandle("AAPL", "doc")
        metadata = {"files": ["a.json"] if registered else [], "file_history": {"a.json": None} if registered else {}}
        control = directory / PROCESSED_META_FILENAME
    else:
        handle = SourceHandle("AAPL", "doc", SourceKind.FILING)
        metadata = {"files": [{"name": "a.json", "uri": "local://body", "native_history": None}] if registered else []}
        control = directory / "meta.json"
    control.write_text(json.dumps(metadata))
    (directory / "A.JSON").write_bytes(b"BODY")
    mocker.patch.object(ctx.core, "_is_s3_mode", return_value=s3_mode)
    remote = mocker.patch.object(ctx.core, "_read_file_bytes_s3", return_value=b"BODY")
    assert ctx.blob_repository.read_file_bytes(handle, "A.JSON") == b"BODY"
    if s3_mode:
        remote.assert_called_once_with(handle, "A.JSON")
    else:
        remote.assert_not_called()
