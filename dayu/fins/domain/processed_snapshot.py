"""工具快照的类型化发布请求、文件命名与唯一 header 编码。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from dayu.fins.domain.document_models import FileObjectMeta, ProcessedManifestItem
from dayu.fins.domain.enums import SourceKind
from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_metadata import PROCESSED_META_FILENAME, validate_file_metadata
from dayu.fins.domain.file_history import NativeFileLocationKind, NativeHistoryError, NativeHistoryErrorCode

TOOL_SNAPSHOT_SCHEMA_VERSION = "tool_snapshot_v1.0.0"
TOOL_SNAPSHOT_FILE_PREFIX = "tool_snapshot_"
TOOL_SNAPSHOT_OFFLINE_TOOLS = (
    "list_documents",
    "get_document_sections",
    "read_section",
    "list_tables",
    "get_table",
    "get_page_content",
    "get_financial_statement",
)
TOOL_SNAPSHOT_CI_EXTRA_TOOLS = ("search_document", "query_xbrl_facts")
SNAPSHOT_HEADER_KEYS = frozenset(
    {
        "snapshot_type",
        "snapshot_schema_version",
        "mode",
        "market",
        "parser_signature",
        "expected_parser_signature",
        "document_type",
        "has_financial_statement",
        "financial_statement_availability",
        "has_structured_financial_statements",
        "has_financial_statement_sections",
        "has_financial_data",
        "search_queries",
        "search_query_pack_name",
        "search_query_pack_version",
        "search_query_count",
        "xbrl_concepts",
        "statement_types",
        "tools",
        "written_files",
        "generated_at",
    }
)


@dataclass(frozen=True, slots=True)
class SnapshotSourceIdentity:
    """快照源文档身份。"""

    ticker: str
    document_id: str
    source_kind: SourceKind
    market: str
    source_document_version: str
    source_fingerprint: str
    form_type: str | None
    document_type: str | None


@dataclass(frozen=True, slots=True)
class SnapshotParserIdentity:
    """快照解析器身份与生成时间。"""

    mode: Literal["offline", "ci"]
    parser_signature: str
    expected_parser_signature: str
    generated_at: str


@dataclass(frozen=True, slots=True)
class SnapshotFinancialFacts:
    """快照财务能力投影。"""

    has_financial_statement: bool
    has_xbrl: bool
    financial_statement_availability: str | None
    has_structured_financial_statements: bool
    has_financial_statement_sections: bool
    has_financial_data: bool


@dataclass(frozen=True, slots=True)
class SnapshotQueryPlan:
    """查询包与工具顺序。"""

    search_query_pack_name: str
    search_query_pack_version: str
    search_queries: tuple[str, ...]
    xbrl_concepts: tuple[str, ...]
    statement_types: tuple[str, ...]
    tools: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SnapshotStoredFile:
    """本次实际完成的 body 存储结果。"""

    name: str
    metadata: FileObjectMeta


@dataclass(frozen=True, slots=True)
class ProcessedSnapshotPublication:
    """单次快照发布的明确请求。"""

    source: SnapshotSourceIdentity
    parser: SnapshotParserIdentity
    financial: SnapshotFinancialFacts
    queries: SnapshotQueryPlan
    files: tuple[SnapshotStoredFile, ...]
    manifest_item: ProcessedManifestItem


def build_snapshot_tool_names(*, ci: bool) -> tuple[str, ...]:
    """构建模式对应的工具顺序。

    Args:
        ci: 是否使用 CI 模式。
    Returns:
        工具名元组。
    Raises:
        无。
    """
    return TOOL_SNAPSHOT_OFFLINE_TOOLS + (TOOL_SNAPSHOT_CI_EXTRA_TOOLS if ci else ())


def build_snapshot_file_names(*, ci: bool) -> list[str]:
    """构建 body 与 control 文件名。

    Args:
        ci: 是否使用 CI 模式。
    Returns:
        有序文件名清单。
    Raises:
        无。
    """
    return [f"{TOOL_SNAPSHOT_FILE_PREFIX}{name}.json" for name in build_snapshot_tool_names(ci=ci)] + [
        PROCESSED_META_FILENAME
    ]


def is_snapshot_file_name(file_name: str) -> bool:
    """判断名称是否属于快照名字域。

    Args:
        file_name: 文件名。
    Returns:
        是否属于快照名字域。
    Raises:
        无。
    """
    return file_name.strip().startswith(TOOL_SNAPSHOT_FILE_PREFIX)


def encode_snapshot_header(request: ProcessedSnapshotPublication) -> dict[str, JsonValue]:
    """校验请求并编码现有平铺 header。

    Args:
        request: 明确发布请求。
    Returns:
        通过严格类型验证的 header。
    Raises:
        ValueError: 身份、工具或 manifest 语义不一致。
    """
    source, parser, financial, queries = request.source, request.parser, request.financial, request.queries
    if not isinstance(source.source_kind, SourceKind):
        raise ValueError("snapshot_source_kind_invalid")
    manifest = request.manifest_item
    if (
        manifest.document_id != source.document_id
        or manifest.source_kind != source.source_kind.value
        or manifest.form_type != source.form_type
        or manifest.document_version != source.source_document_version
        or manifest.has_financials is not financial.has_xbrl
        or type(manifest.section_count) is not int
        or manifest.section_count != 0
        or type(manifest.table_count) is not int
        or manifest.table_count != 0
    ):
        raise ValueError("snapshot_manifest_mismatch")
    payload: dict[str, JsonValue] = {
        "snapshot_type": "snapshot_meta",
        "schema_version": TOOL_SNAPSHOT_SCHEMA_VERSION,
        "snapshot_schema_version": TOOL_SNAPSHOT_SCHEMA_VERSION,
        "ticker": source.ticker,
        "document_id": source.document_id,
        "source_kind": source.source_kind.value,
        "market": source.market,
        "source_document_version": source.source_document_version,
        "source_fingerprint": source.source_fingerprint,
        "form_type": source.form_type,
        "document_type": source.document_type,
        "mode": parser.mode,
        "parser_signature": parser.parser_signature,
        "expected_parser_signature": parser.expected_parser_signature,
        "generated_at": parser.generated_at,
        "has_financial_statement": financial.has_financial_statement,
        "has_xbrl": financial.has_xbrl,
        "financial_statement_availability": financial.financial_statement_availability,
        "has_structured_financial_statements": financial.has_structured_financial_statements,
        "has_financial_statement_sections": financial.has_financial_statement_sections,
        "has_financial_data": financial.has_financial_data,
        "search_query_pack_name": queries.search_query_pack_name,
        "search_query_pack_version": queries.search_query_pack_version,
        "search_queries": list(queries.search_queries),
        "search_query_count": len(queries.search_queries),
        "xbrl_concepts": list(queries.xbrl_concepts),
        "statement_types": list(queries.statement_types),
        "tools": list(queries.tools),
        "written_files": [item.name for item in request.files],
    }
    validate_snapshot_header(payload)
    return payload


def validate_snapshot_header(payload: dict[str, JsonValue]) -> None:
    """验证完整 snapshot header，供发布与 manifest 复用共享。

    Args:
        payload: 已解析的 metadata。
    Returns:
        无。
    Raises:
        NativeHistoryError: header 类型、固定值或工具对应关系非法。
    """
    required_text = (
        "ticker",
        "document_id",
        "source_kind",
        "market",
        "parser_signature",
        "expected_parser_signature",
        "generated_at",
        "search_query_pack_name",
        "search_query_pack_version",
    )
    for key in required_text:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    for key in ("source_document_version", "source_fingerprint"):
        if not isinstance(payload.get(key), str):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    for key in ("form_type", "document_type", "financial_statement_availability"):
        value = payload.get(key)
        if key not in payload or (value is not None and not isinstance(value, str)):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    for key in (
        "has_financial_statement",
        "has_xbrl",
        "has_structured_financial_statements",
        "has_financial_statement_sections",
        "has_financial_data",
    ):
        if type(payload.get(key)) is not bool:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if (
        payload.get("snapshot_type") != "snapshot_meta"
        or any(
            payload.get(key) != TOOL_SNAPSHOT_SCHEMA_VERSION for key in ("schema_version", "snapshot_schema_version")
        )
        or payload.get("mode") not in ("offline", "ci")
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    if payload["source_kind"] not in tuple(item.value for item in SourceKind):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    for key in ("search_queries", "xbrl_concepts", "statement_types", "tools", "written_files"):
        values = payload.get(key)
        if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    count = payload.get("search_query_count")
    search = payload["search_queries"]
    if type(count) is not int or not isinstance(search, list) or count != len(search):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    ci = payload["mode"] == "ci"
    expected = build_snapshot_file_names(ci=ci)[:-1]
    if payload["tools"] != list(build_snapshot_tool_names(ci=ci)) or payload["written_files"] != expected:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    validate_file_metadata(
        {"files": expected, "file_history": {name: None for name in expected}},
        location_kind=NativeFileLocationKind.PROCESSED,
    )


def validate_snapshot_metadata(payload: dict[str, JsonValue]) -> None:
    """验证 header 与完整持久 body inventory 的一致性。

    Args:
        payload: 权威快照 metadata。
    Returns:
        无。
    Raises:
        NativeHistoryError: header 与 inventory 语义不一致。
        NativeHistoryError: inventory 或引用不合法。
    """
    validate_snapshot_header(payload)
    validate_file_metadata(payload, location_kind=NativeFileLocationKind.PROCESSED)
    if payload["files"] != payload["written_files"]:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _optional_snapshot_text(payload: dict[str, JsonValue], key: str) -> str | None:
    """读取 manifest 的可空文本。

    Args:
        payload: 已严格读取的 metadata。
        key: 明确字段名。
    Returns:
        文本或空值。
    Raises:
        NativeHistoryError: 字段类型不合法。
    """
    value = payload.get(key)
    if value is not None and not isinstance(value, str):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    return value


def snapshot_manifest_from_metadata(payload: dict[str, JsonValue]) -> ProcessedManifestItem:
    """从权威快照完整投影 manifest，不生成财务 body。

    Args:
        payload: 完整快照 metadata。
    Returns:
        明确 manifest DTO。
    Raises:
        NativeHistoryError: manifest 字段类型或计数非法。
    """
    validate_snapshot_metadata(payload)
    if type(payload.get("has_financials")) is not bool or payload["has_financials"] != payload["has_xbrl"]:
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    document = payload["document_id"]
    internal = payload.get("internal_document_id")
    source_kind = payload["source_kind"]
    version = payload["source_document_version"]
    xbrl = payload["has_xbrl"]
    fiscal_year = payload.get("fiscal_year")
    amended = payload.get("amended", False)
    deleted = payload.get("is_deleted", False)
    quality = payload.get("quality", "full")
    if (
        not isinstance(document, str)
        or not isinstance(internal, str)
        or not internal
        or not isinstance(source_kind, str)
        or not isinstance(version, str)
        or not isinstance(xbrl, bool)
        or not isinstance(amended, bool)
        or not isinstance(deleted, bool)
        or not isinstance(quality, str)
        or (fiscal_year is not None and (not isinstance(fiscal_year, int) or isinstance(fiscal_year, bool)))
    ):
        raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    for key in ("section_count", "table_count"):
        count = payload.get(key)
        if type(count) is not int or count != 0:
            raise NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)
    return ProcessedManifestItem(
        document_id=document,
        internal_document_id=internal,
        source_kind=source_kind,
        form_type=_optional_snapshot_text(payload, "form_type"),
        material_name=_optional_snapshot_text(payload, "material_name"),
        fiscal_year=fiscal_year,
        fiscal_period=_optional_snapshot_text(payload, "fiscal_period"),
        report_date=_optional_snapshot_text(payload, "report_date"),
        filing_date=_optional_snapshot_text(payload, "filing_date"),
        amended=amended,
        is_deleted=deleted,
        document_version=version,
        quality=quality,
        has_financials=xbrl,
        section_count=0,
        table_count=0,
    )
