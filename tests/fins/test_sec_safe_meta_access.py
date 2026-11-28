"""`sec_safe_meta_access` 真源模块测试。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from dayu.fins.domain.document_models import DocumentMeta
from dayu.fins.domain.file_history import NativeHistoryError, NativeHistoryErrorCode
from dayu.fins.storage import FsSourceDocumentRepository
from typing import Optional, cast

import pytest

from dayu.fins.domain.document_models import CompanyMeta
from dayu.fins.domain.enums import SourceKind
from dayu.fins.pipelines import sec_safe_meta_access
from dayu.fins.storage import (
    CompanyMetaRepositoryProtocol,
    ProcessedDocumentRepositoryProtocol,
    SourceDocumentRepositoryProtocol,
)


class _SpyCompanyRepository:
    """公司仓储桩。"""

    def __init__(self, meta: Optional[CompanyMeta]) -> None:
        """初始化仓储桩。"""

        self.meta = meta

    def get_company_meta(self, ticker: str) -> CompanyMeta:
        """按 ticker 返回公司元数据。"""

        if self.meta is None:
            raise FileNotFoundError(ticker)
        return self.meta


class _SpySourceRepository:
    """source 仓储桩。"""

    def __init__(
        self,
        *,
        source_meta: Optional[dict[str, object]] = None,
        source_error: Optional[type[Exception]] = None,
    ) -> None:
        """初始化 source 仓储桩。"""

        self.source_meta = source_meta
        self.source_error = source_error

    def get_source_meta(
        self,
        ticker: str,
        document_id: str,
        source_kind: SourceKind,
    ) -> dict[str, object]:
        """按需返回 source meta 或抛出异常。"""

        del ticker, document_id, source_kind
        if self.source_error is not None:
            raise self.source_error("boom")
        if self.source_meta is None:
            raise FileNotFoundError("missing")
        return self.source_meta


class _SpyProcessedRepository:
    """processed 仓储桩。"""

    def __init__(self, meta: Optional[dict[str, object]]) -> None:
        """初始化 processed 仓储桩。"""

        self.meta = meta

    def get_processed_meta(self, ticker: str, document_id: str) -> dict[str, object]:
        """按需返回 processed meta。"""

        del ticker, document_id
        if self.meta is None:
            raise FileNotFoundError("missing")
        return self.meta


@dataclass(frozen=True)
class _DummyCompanyMeta:
    """用于测试的 CompanyMeta 兼容桩。"""

    ticker: str
    company_id: str
    company_name: str
    market: str


@pytest.mark.unit
def test_safe_get_company_meta_returns_none_when_missing() -> None:
    """验证缺失公司元数据时返回 `None`。"""

    repository = cast(CompanyMetaRepositoryProtocol, _SpyCompanyRepository(meta=None))
    assert sec_safe_meta_access.safe_get_company_meta(repository, ticker="AAPL") is None


@pytest.mark.unit
def test_safe_get_filing_source_meta_swallows_value_error_and_os_error() -> None:
    """验证 filing source meta 读取会吞掉 staging 视图常见读取失败。"""

    value_error_repository = cast(
        SourceDocumentRepositoryProtocol,
        _SpySourceRepository(source_error=ValueError),
    )
    os_error_repository = cast(
        SourceDocumentRepositoryProtocol,
        _SpySourceRepository(source_error=OSError),
    )

    assert (
        sec_safe_meta_access.safe_get_filing_source_meta(
            value_error_repository,
            ticker="AAPL",
            document_id="fil_1",
        )
        is None
    )
    assert (
        sec_safe_meta_access.safe_get_filing_source_meta(
            os_error_repository,
            ticker="AAPL",
            document_id="fil_1",
        )
        is None
    )


@pytest.mark.unit
def test_safe_get_document_and_processed_meta_return_none_when_missing() -> None:
    """验证普通 source/processed meta 缺失时返回 `None`。"""

    source_repository = cast(SourceDocumentRepositoryProtocol, _SpySourceRepository(source_meta=None))
    processed_repository = cast(ProcessedDocumentRepositoryProtocol, _SpyProcessedRepository(meta=None))

    assert (
        sec_safe_meta_access.safe_get_document_meta(
            source_repository,
            ticker="AAPL",
            document_id="fil_1",
            source_kind=SourceKind.FILING,
        )
        is None
    )
    assert (
        sec_safe_meta_access.safe_get_processed_meta(
            processed_repository,
            ticker="AAPL",
            document_id="fil_1",
        )
        is None
    )


@pytest.mark.unit
def test_resolve_document_version_uses_increment_only_when_fingerprint_changes() -> None:
    """验证 document version 只在历史指纹变化时递增。"""

    increment_calls: list[str] = []

    def _increment(version: str) -> str:
        increment_calls.append(version)
        return "v9"

    assert (
        sec_safe_meta_access.resolve_document_version(
            None,
            "fp-1",
            increment_document_version=_increment,
        )
        == "v1"
    )
    assert increment_calls == []
    assert (
        sec_safe_meta_access.resolve_document_version(
            {"document_version": "v3", "source_fingerprint": "fp-1"},
            "fp-1",
            increment_document_version=_increment,
        )
        == "v3"
    )
    assert increment_calls == []
    assert (
        sec_safe_meta_access.resolve_document_version(
            {"document_version": "v3", "source_fingerprint": "fp-1"},
            "fp-2",
            increment_document_version=_increment,
        )
        == "v9"
    )
    assert increment_calls == ["v3"]


@pytest.mark.parametrize("code", [NativeHistoryErrorCode.MIGRATION_REQUIRED, NativeHistoryErrorCode.INVALID_RECORD])
def test_native_error_identity_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: NativeHistoryErrorCode
) -> None:
    """真实 source 仓储边界的新错误不得转为空值。

    Args:
        tmp_path: 隔离测试工作区。
        monkeypatch: 仓储错误注入工具。
        code: 固定历史错误代码。
    Returns:
        无。
    Raises:
        AssertionError: 原异常对象丢失。
    """
    repository = FsSourceDocumentRepository(tmp_path)
    original = NativeHistoryError(code)
    repository_error = _NativeMetaFailure(original)
    monkeypatch.setattr(repository, "get_source_meta", repository_error.read)
    with pytest.raises(NativeHistoryError) as failure:
        sec_safe_meta_access.safe_get_filing_source_meta(repository, ticker="AAPL", document_id="doc")
    assert failure.value is original


class _NativeMetaFailure:
    """持有唯一错误实例的明确 source 读取探针。"""

    def __init__(self, error: NativeHistoryError) -> None:
        """保存错误身份。

        Args:
            error: 应原样传播的错误对象。
        Returns:
            无。
        Raises:
            无。
        """
        self.error = error

    def read(self, ticker: str, document_id: str, source_kind: SourceKind) -> DocumentMeta:
        """从 source metadata 边界传播既定错误。

        Args:
            ticker: 股票代码。
            document_id: 文档身份。
            source_kind: 源文档类别。
        Returns:
            不返回。
        Raises:
            NativeHistoryError: 始终传播原错误对象。
        """
        raise self.error
