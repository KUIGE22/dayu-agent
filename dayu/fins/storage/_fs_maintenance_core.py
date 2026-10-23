"""文件系统仓储 — 拒绝注册表与清理操作 mixin。"""

from __future__ import annotations

from dayu.fins.domain.document_models import DocumentMeta

from dayu.fins.domain.file_history import NativeFileLocationKind, NativeHistoryError, NativeHistoryErrorCode
from dayu.fins.domain.file_metadata import validate_file_metadata
from ._fs_storage_utils import _read_file_metadata

import shutil
from pathlib import Path
from typing import BinaryIO, Optional

from dayu.fins.domain.document_models import (
    BatchToken,
    FileObjectMeta,
    RejectedFilingArtifact,
    RejectedFilingArtifactUpsertRequest,
    now_iso8601,
)
from dayu.log import Log

from ._fs_storage_infra import BatchAdmission, _FsStorageInfra, _NATIVE_DOCUMENT_ID
from ._fs_storage_utils import (
    _REJECTED_FILINGS_DIRNAME,
    _SOURCE_META_FILENAME,
    _list_directory_names,
    _normalize_ticker,
    _read_json_object,
    _write_json,
)


class _FsMaintenanceMixin(_FsStorageInfra):
    """拒绝注册表与清理操作 mixin。"""

    # ========== 下载拒绝注册表 ==========

    def load_download_rejection_registry(self, ticker: str) -> dict[str, dict[str, str]]:
        """读取下载拒绝注册表。

        Args:
            ticker: 股票代码。

        Returns:
            `document_id -> rejection payload` 映射；不存在或内容非法时返回空字典。

        Raises:
            OSError: 底层读取失败时抛出。
        """

        path = self._download_rejections_path_for_read(_normalize_ticker(ticker))
        if not path.exists():
            return {}
        try:
            data = _read_json_object(path)
        except NativeHistoryError:
            raise
        except (ValueError, OSError):
            return {}
        result: dict[str, dict[str, str]] = {}
        for document_id, payload in data.items():
            if not isinstance(document_id, str) or not isinstance(payload, dict):
                continue
            normalized_payload: dict[str, str] = {}
            for key, value in payload.items():
                if not isinstance(key, str):
                    continue
                normalized_payload[key] = str(value)
            result[document_id] = normalized_payload
        return result

    def save_download_rejection_registry(
        self,
        ticker: str,
        registry: dict[str, dict[str, str]],
    ) -> None:
        """保存下载拒绝注册表。

        Args:
            ticker: 股票代码。
            registry: `document_id -> rejection payload` 映射。

        Returns:
            无。

        Raises:
            OSError: 写入失败时抛出。
        """
        with self._acquire_workspace_fence():

            self._execute_with_auto_batch(
                ticker,
                self._save_download_rejection_registry_impl,
                ticker,
                registry,
                admission=BatchAdmission.AUTO_ATOMIC_ALLOWED,
            )

    def _save_download_rejection_registry_impl(
        self,
        ticker: str,
        registry: dict[str, dict[str, str]],
    ) -> None:
        """执行下载拒绝注册表持久化（内部实现）。

        Args:
            ticker: 股票代码。
            registry: `document_id -> rejection payload` 映射。

        Returns:
            无。

        Raises:
            OSError: 写入失败时抛出。
        """

        normalized_ticker = _normalize_ticker(ticker)
        path = self._download_rejections_path(normalized_ticker)
        _write_json(path, registry)

    # ========== rejected filing artifact ==========

    def store_rejected_filing_file(
        self,
        ticker: str,
        document_id: str,
        filename: str,
        data: BinaryIO,
        *,
        content_type: Optional[str] = None,
        metadata: Optional[dict[str, str]] = None,
    ) -> FileObjectMeta:
        """写入 rejected filing 的文件对象。

        Args:
            ticker: 股票代码。
            document_id: rejected filing 文档 ID。
            filename: 文件名。
            data: 文件字节流。
            content_type: 可选内容类型。
            metadata: 可选扩展元数据。

        Returns:
            文件对象元数据。

        Raises:
            OSError: 写入失败时抛出。
            ValueError: 文件名为空时抛出。
        """
        with self._acquire_workspace_fence():

            normalized_ticker = _normalize_ticker(ticker)
            normalized_filename = str(filename).strip()
            if not normalized_filename:
                raise ValueError("filename 不能为空")
            key = (
                self._native_rejected_key(ticker, document_id, filename)
                if self._native_policy is not None
                else f"{normalized_ticker}/filings/{_REJECTED_FILINGS_DIRNAME}/{document_id}/{normalized_filename}"
            )
            if self._is_s3_mode():
                token = self._active_batches.get(normalized_ticker)
                if token is None:
                    raise RuntimeError("s3_write_requires_batch")
                return self._stage_publish(
                    token,
                    final_key=key,
                    data=data,
                    content_type=content_type,
                    metadata=metadata,
                )
            file_store = self._build_file_store(normalized_ticker)
            return file_store.put_object(
                key,
                data,
                content_type=content_type,
                metadata=metadata,
            )

    def upsert_rejected_filing_artifact(
        self,
        req: RejectedFilingArtifactUpsertRequest,
    ) -> RejectedFilingArtifact:
        """写入或更新 rejected filing artifact。

        Args:
            req: artifact 写入请求。

        Returns:
            写回后的 artifact。

        Raises:
            OSError: 写入失败时抛出。
        """
        with self._acquire_workspace_fence():

            return self._execute_with_auto_batch(
                req.ticker,
                self._upsert_rejected_filing_artifact_impl,
                req,
                admission=BatchAdmission.AUTO_ATOMIC_ALLOWED,
            )

    def _upsert_rejected_filing_artifact_impl(
        self,
        req: RejectedFilingArtifactUpsertRequest,
    ) -> RejectedFilingArtifact:
        """执行 rejected filing artifact 写入。

        Args:
            req: artifact 写入请求。

        Returns:
            写回后的 artifact。

        Raises:
            OSError: 写入失败时抛出。
        """

        normalized_ticker = _normalize_ticker(req.ticker)
        if self._native_policy is not None and (
            req.ticker != normalized_ticker or not _NATIVE_DOCUMENT_ID.fullmatch(req.document_id)
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
        meta_path = (
            self._rejected_filing_meta_path_for_read(normalized_ticker, req.document_id)
            if self._native_policy is not None
            else self._rejected_filing_meta_path(normalized_ticker, req.document_id)
        )
        now = now_iso8601()
        previous_meta: DocumentMeta = (
            _read_file_metadata(meta_path, NativeFileLocationKind.SOURCE) if meta_path.exists() else {}
        )
        artifact = RejectedFilingArtifact(
            ticker=normalized_ticker,
            document_id=req.document_id,
            internal_document_id=req.internal_document_id,
            accession_number=req.accession_number,
            company_id=req.company_id,
            form_type=req.form_type,
            filing_date=req.filing_date,
            report_date=req.report_date,
            primary_document=req.primary_document,
            selected_primary_document=req.selected_primary_document,
            rejection_reason=req.rejection_reason,
            rejection_category=req.rejection_category,
            classification_version=req.classification_version,
            source_fingerprint=req.source_fingerprint,
            files=req.files,
            fiscal_year=req.fiscal_year,
            fiscal_period=req.fiscal_period,
            report_kind=req.report_kind,
            amended=req.amended,
            has_xbrl=req.has_xbrl,
            ingest_method=req.ingest_method,
            rejected_at=str(previous_meta.get("rejected_at", "")).strip() or now,
            created_at=str(previous_meta.get("created_at", "")).strip() or now,
            updated_at=now,
        )
        payload = artifact.to_meta_dict()
        validate_file_metadata(payload, location_kind=NativeFileLocationKind.REJECTED)
        if self._native_policy is not None:
            token = self._active_batches.get(normalized_ticker)
            if token is None:
                raise RuntimeError("s3_write_requires_batch")
            retained = {entry.name for entry in req.files}
            self._native_delete_preflight(
                token,
                frozenset(
                    self._native_rejected_key(normalized_ticker, req.document_id, entry["name"])
                    for entry in previous_meta.get("files", [])
                    if entry["name"] not in retained
                ),
            )
        _write_json(meta_path, payload)
        return artifact

    def get_rejected_filing_artifact(
        self,
        ticker: str,
        document_id: str,
    ) -> RejectedFilingArtifact:
        """读取 rejected filing artifact。

        Args:
            ticker: 股票代码。
            document_id: 文档 ID。

        Returns:
            artifact 对象。

        Raises:
            FileNotFoundError: meta 不存在时抛出。
            ValueError: meta 内容非法时抛出。
        """

        normalized_ticker = _normalize_ticker(ticker)
        meta: DocumentMeta = _read_file_metadata(
            self._rejected_filing_meta_path_for_read(normalized_ticker, document_id), NativeFileLocationKind.REJECTED
        )
        return RejectedFilingArtifact.from_meta_dict(meta)

    def list_rejected_filing_artifacts(
        self,
        ticker: str,
    ) -> list[RejectedFilingArtifact]:
        """列出某个 ticker 下的 rejected filing artifacts。

        Args:
            ticker: 股票代码。

        Returns:
            artifact 列表，按 document_id 升序。

        Raises:
            OSError: 读取目录失败时抛出。
        """

        normalized_ticker = _normalize_ticker(ticker)
        result: list[RejectedFilingArtifact] = []
        for document_id in _list_directory_names(self._rejected_filings_root_for_read(normalized_ticker)):
            try:
                result.append(self.get_rejected_filing_artifact(normalized_ticker, document_id))
            except (FileNotFoundError, ValueError) as exc:
                Log.warn(
                    (
                        "跳过损坏的 rejected filing artifact: "
                        f"ticker={normalized_ticker} document_id={document_id} error={exc}"
                    ),
                    module=self.MODULE,
                )
                continue
        return result

    def read_rejected_filing_file_bytes(
        self,
        ticker: str,
        document_id: str,
        filename: str,
    ) -> bytes:
        """读取 rejected filing 的文件内容。

        Args:
            ticker: 股票代码。
            document_id: 文档 ID。
            filename: 文件名。

        Returns:
            文件二进制内容。

        Raises:
            FileNotFoundError: 文件不存在时抛出。
            IsADirectoryError: 目标是目录时抛出。
            OSError: 读取失败时抛出。
        """

        if self._native_policy is not None:
            return self._read_native_rejected_bytes(ticker, document_id, filename)
        if self._is_s3_mode():
            return self._read_rejected_filing_file_bytes_s3(ticker, document_id, filename)
        path = self._rejected_filing_file_path_for_read(_normalize_ticker(ticker), document_id, filename)
        if not path.exists():
            raise FileNotFoundError(f"rejected filing 文件不存在: {path}")
        if path.is_dir():
            raise IsADirectoryError(f"目标是目录，无法按文件读取: {path}")
        return path.read_bytes()

    def _read_rejected_filing_file_bytes_s3(
        self,
        ticker: str,
        document_id: str,
        filename: str,
    ) -> bytes:
        """S3 模式经 FileStore 读取 rejected filing 文件内容。

        Args:
            ticker: 股票代码。
            document_id: 文档 ID。
            filename: 文件名。

        Returns:
            文件二进制内容。

        Raises:
            FileNotFoundError: 对象缺失时抛出。
            OSError: 读取或校验失败时抛出。
        """

        normalized_filename = str(filename).strip()
        if not normalized_filename:
            raise ValueError("filename 不能为空")
        normalized_ticker = _normalize_ticker(ticker)
        key = f"{normalized_ticker}/filings/{_REJECTED_FILINGS_DIRNAME}/{document_id}/{normalized_filename}"
        file_store = self._file_store
        assert file_store is not None
        stream = file_store.get_object(key)
        try:
            return stream.read()
        finally:
            stream.close()

    # ========== filing 目录清理 ==========

    def clear_filing_documents(self, ticker: str) -> None:
        """清空某个 ticker 下的 filings 目录内容。

        Args:
            ticker: 股票代码。

        Returns:
            无。

        Raises:
            OSError: 清理失败时抛出。
        """
        with self._acquire_workspace_fence():

            self._execute_with_auto_batch(
                ticker,
                self._clear_filing_documents_impl,
                ticker,
                admission=BatchAdmission.AUTO_ATOMIC_ALLOWED,
            )

    def _clear_filing_documents_impl(self, ticker: str) -> None:
        """执行 filings 目录清理（内部实现）。

        Args:
            ticker: 股票代码。

        Returns:
            无。

        Raises:
            OSError: 清理失败时抛出。
        """

        normalized_ticker = _normalize_ticker(ticker)
        if self._native_policy is not None:
            token = self._active_batches.get(normalized_ticker)
            if token is None:
                raise RuntimeError("s3_write_requires_batch")
            # 同一 filings 前缀覆盖 active filing 与 rejected 的五段位置。
            self._native_delete_prefix_preflight(token, (f"{normalized_ticker}/filings/",))
        filings_dir = self._ticker_dir_for_write(normalized_ticker) / "filings"
        if not filings_dir.exists():
            return
        for child in sorted(filings_dir.iterdir()):
            if child.is_dir() and (child / _SOURCE_META_FILENAME).exists():
                _read_file_metadata(child / _SOURCE_META_FILENAME, NativeFileLocationKind.SOURCE)
        if self._is_s3_mode():
            self._stage_delete_filings_dir(normalized_ticker, filings_dir)
        for child in filings_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
                continue
            child.unlink(missing_ok=True)

    def _stage_delete_filings_dir(self, ticker: str, filings_dir: Path) -> None:
        """S3 模式：逐个 filing 子目录从 meta.files 记录 delete intents。

        Args:
            ticker: 股票代码。
            filings_dir: filings 根目录路径。

        Returns:
            无。

        Raises:
            OSError: journal 写入失败时抛出。
        """

        token = self._active_batches.get(ticker)
        if token is None:
            raise RuntimeError("s3_write_requires_batch")
        if self._native_policy is not None:
            return
        for child in sorted(filings_dir.iterdir(), key=lambda item: item.name):
            if not child.is_dir():
                continue
            meta_path = child / _SOURCE_META_FILENAME
            if not meta_path.exists():
                continue
            try:
                meta: DocumentMeta = _read_file_metadata(meta_path, NativeFileLocationKind.SOURCE)
            except NativeHistoryError:
                raise
            except (ValueError, OSError):
                continue
            files = meta.get("files", [])
            if not isinstance(files, list):
                continue
            for item in files:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                self._stage_delete_one_key(
                    token,
                    f"{ticker}/filings/{child.name}/{name}",
                )

    def cleanup_stale_filing_documents(
        self,
        ticker: str,
        *,
        active_form_types: set[str],
        valid_document_ids: set[str],
    ) -> int:
        """清理窗口内已过期的 filing 文档与 manifest 条目。

        Args:
            ticker: 股票代码。
            active_form_types: 本轮下载窗口覆盖的 form_type 集合。
            valid_document_ids: 本轮仍应保留的 document_id 集合。

        Returns:
            实际清理的文档数量。

        Raises:
            OSError: 清理或 manifest 更新失败时抛出。
            ValueError: 元数据或 manifest 内容非法时抛出。
        """
        with self._acquire_workspace_fence():

            return self._execute_with_auto_batch(
                ticker,
                self._cleanup_stale_filing_documents_impl,
                ticker,
                active_form_types,
                valid_document_ids,
                admission=BatchAdmission.AUTO_ATOMIC_ALLOWED,
            )

    def _cleanup_stale_filing_documents_impl(
        self,
        ticker: str,
        active_form_types: set[str],
        valid_document_ids: set[str],
    ) -> int:
        """执行窗口内过期 filing 清理（内部实现）。

        Args:
            ticker: 股票代码。
            active_form_types: 本轮下载窗口覆盖的 form_type 集合。
            valid_document_ids: 本轮仍应保留的 document_id 集合。

        Returns:
            实际清理的文档数量。

        Raises:
            OSError: 清理或 manifest 更新失败时抛出。
            ValueError: 元数据或 manifest 内容非法时抛出。
        """

        normalized_ticker = _normalize_ticker(ticker)
        filings_dir = (
            self._ticker_dir_for_read(normalized_ticker)
            if self._native_policy is not None
            else self._ticker_dir_for_write(normalized_ticker)
        ) / "filings"
        if not filings_dir.exists() or not active_form_types:
            return 0

        stale_document_ids: list[str] = []
        for child in filings_dir.iterdir():
            if not child.is_dir() or not child.name.startswith("fil_"):
                continue
            meta_path = child / _SOURCE_META_FILENAME
            if not meta_path.exists():
                continue
            try:
                meta: DocumentMeta = _read_file_metadata(meta_path, NativeFileLocationKind.SOURCE)
            except NativeHistoryError:
                raise
            except (ValueError, OSError):
                continue
            form_type = str(meta.get("form_type", "")).strip()
            if form_type not in active_form_types:
                continue
            if child.name in valid_document_ids:
                continue
            stale_document_ids.append(child.name)

        if not stale_document_ids:
            return 0

        stale_document_ids.sort()
        if self._native_policy is not None:
            if any(not _NATIVE_DOCUMENT_ID.fullmatch(document_id) for document_id in stale_document_ids):
                raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
            token = self._active_batches.get(normalized_ticker)
            if token is None:
                raise RuntimeError("s3_write_requires_batch")
            self._native_delete_prefix_preflight(
                token, tuple(f"{normalized_ticker}/filings/{document_id}/" for document_id in stale_document_ids)
            )
        self._remove_manifest_items(
            self._filing_manifest_path(normalized_ticker),
            normalized_ticker,
            stale_document_ids,
        )
        if self._is_s3_mode():
            token = self._active_batches.get(normalized_ticker)
            if token is not None:
                for document_id in stale_document_ids:
                    self._stage_delete_filing_document_keys(
                        token,
                        normalized_ticker,
                        document_id,
                    )
        for document_id in stale_document_ids:
            shutil.rmtree(filings_dir / document_id)
        return len(stale_document_ids)

    def _stage_delete_filing_document_keys(
        self,
        token: BatchToken,
        ticker: str,
        document_id: str,
    ) -> None:
        """S3 模式：从单个 filing 的 meta.files 记录 delete intents。

        Args:
            token: 批处理 token。
            ticker: 股票代码。
            document_id: 文档 ID。

        Returns:
            无。

        Raises:
            OSError: journal 写入失败时抛出。
        """

        if self._native_policy is not None:
            return
        filings_dir = self._ticker_dir_for_write(ticker) / "filings"
        meta_path = filings_dir / document_id / _SOURCE_META_FILENAME
        if not meta_path.exists():
            return
        try:
            meta: DocumentMeta = _read_file_metadata(meta_path, NativeFileLocationKind.SOURCE)
        except NativeHistoryError:
            raise
        except (ValueError, OSError):
            return
        files = meta.get("files", [])
        if not isinstance(files, list):
            return
        for item in files:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            self._stage_delete_one_key(
                token,
                f"{ticker}/filings/{document_id}/{name}",
            )
