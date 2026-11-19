"""配置价格封存请求、规范文档及仓储结果的闭合合同。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from typing import Literal, TypeAlias
from uuid import UUID

from dayu.contracts.agent_canonical_json import CanonicalInteger, CanonicalRecord, parse_canonical_json
from dayu.investment.domain.agent_jobs import PricingKeyV1
from dayu.investment.domain.identifiers import TenantId, TenantScope
from dayu.investment.domain.jobs import CanonicalJobDocument, JobInputError, JsonValue, build_canonical_document

_SCHEMA_NAME = "investment.configured-pricing-snapshot"
_SCHEMA_VERSION = 1
_DOCUMENT_MAX_BYTES = 4_096
_CONFIG_MAX_BYTES = 16_384
_BIGINT_MAX = 2**63 - 1
_UTC_US_MAX = 253_402_300_799_999_999
_UUID_HEX = re.compile(r"[0-9a-f]{32}", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
_CURRENCY = re.compile(r"[A-Z]{3}", re.ASCII)
_RATE = re.compile(r"(?:0|[1-9][0-9]{0,19})\.[0-9]{18}", re.ASCII)
_UUID_FIELDS = ("tenant_id", "pricing_snapshot_id", "provider_billing_account_id")
_DIGEST_FIELDS = ("provider_account_digest", "route_digest", "config_source_sha256")
_RATE_FIELDS = (
    "uncached_input_rate_per_million",
    "cached_read_input_rate_per_million",
    "cache_creation_input_rate_per_million",
    "ordinary_output_rate_per_million",
    "reasoning_rate_per_million",
)
_TEXT_LIMITS = {"provider_code": 32, "logical_model": 96, "physical_model": 96}
_FIELDS = frozenset((
    *_UUID_FIELDS, *_DIGEST_FIELDS, *_RATE_FIELDS, *_TEXT_LIMITS,
    "pricing_snapshot_version", "provider_account_version", "currency", "currency_minor_exponent",
    "cache_creation_rate_mode", "formula_version", "effective_from_utc_us", "effective_until_utc_us",
))
_ConfiguredPricingScalar: TypeAlias = str | int
ConfiguredPricingResultKind: TypeAlias = Literal["SEALED", "EXACT_REPLAY"]


class ConfiguredPricingInputError(ValueError):
    """调用请求违反配置价格闭合合同。"""


class ConfiguredPricingIdentityConflictError(RuntimeError):
    """已定位的价格键对应不同的原始内容。"""


class ConfiguredPricingPredecessorError(RuntimeError):
    """存量账号、价格状态或时间不满足封存前置条件。"""


class ConfiguredPricingWindowConflictError(RuntimeError):
    """原生排斥约束拒绝重叠封存区间。"""


class ConfiguredPricingNotAuthorizedError(RuntimeError):
    """当前认证角色或租户上下文未获本次封存授权。"""


class ConfiguredPricingRepositoryError(RuntimeError):
    """未登记的仓储失败或返回形状漂移。"""


class ConfiguredPricingCommitUnknownError(ConfiguredPricingRepositoryError):
    """提交确认未知，调用者可用完整原请求在新连接重试。"""


@dataclass(frozen=True, slots=True)
class SealConfiguredPricingRequestV1:
    """封存定位键、原规范价格文档与原配置字节。"""

    pricing_snapshot_id: UUID
    pricing_snapshot_version: int
    document: CanonicalJobDocument = field(repr=False)
    config_source_bytes: bytes = field(repr=False)

    def __post_init__(self) -> None:
        """验证本次请求的闭合输入。

        Args:
            无。
        Returns:
            无。
        Raises:
            ConfiguredPricingInputError: 定位键或请求字节不合法。
        """
        _validate_request(self)


@dataclass(frozen=True, slots=True)
class ConfiguredPricingSealResultV1:
    """完成提交后的完整价格键、原规范文档与 UTC 封存时点。"""

    pricing_key: PricingKeyV1
    document: CanonicalJobDocument
    sealed_at: datetime
    result_kind: ConfiguredPricingResultKind


def build_configured_pricing_document(fields: Mapping[str, _ConfiguredPricingScalar]) -> CanonicalJobDocument:
    """从精确的 22 个业务标量编码固定 24 键文档。

    Args:
        fields: 原内容的 wire 标量，包含配置源 SHA 并省略固定 schema 元数据。
    Returns:
        已验证的配置价格规范文档与其裸 SHA-256。
    Raises:
        ConfiguredPricingInputError: 字段、表示或文档长度不合法。
    """
    values = dict(fields)
    _validate_fields(values)
    wire: dict[str, JsonValue] = {name: value for name, value in values.items()}
    wire.update(schema_name=_SCHEMA_NAME, schema_version=_SCHEMA_VERSION)
    try:
        document = build_canonical_document(wire, schema_name=_SCHEMA_NAME, schema_version=_SCHEMA_VERSION)
    except (JobInputError, UnicodeError):
        raise ConfiguredPricingInputError() from None
    if not 1 <= len(document.canonical_bytes) <= _DOCUMENT_MAX_BYTES:
        raise ConfiguredPricingInputError()
    return document


def _validate_fields(fields: Mapping[str, _ConfiguredPricingScalar]) -> None:
    """验证闭合业务键及规范标量语义。

    Args:
        fields: 去除 schema 元数据的价格对象。
    Returns:
        无。
    Raises:
        ConfiguredPricingInputError: 表示或业务约束不合法。
    """
    if any(type(key) is not str for key in fields) or fields.keys() != _FIELDS:
        raise ConfiguredPricingInputError()
    for name in _UUID_FIELDS:
        value = fields[name]
        if type(value) is not str or _UUID_HEX.fullmatch(value) is None or value == "0" * 32:
            raise ConfiguredPricingInputError()
    for names, pattern in ((_DIGEST_FIELDS, _DIGEST), (_RATE_FIELDS, _RATE), (("currency",), _CURRENCY)):
        for name in names:
            value = fields[name]
            if type(value) is not str or pattern.fullmatch(value) is None:
                raise ConfiguredPricingInputError()
    for name, limit in _TEXT_LIMITS.items():
        value = fields[name]
        if (
            type(value) is not str or not 1 <= len(value) <= limit or "\0" in value
            or not unicodedata.is_normalized("NFC", value)
        ):
            raise ConfiguredPricingInputError()
    for name in ("pricing_snapshot_version", "provider_account_version"):
        _bounded_int(fields[name], 1, _BIGINT_MAX)
    _bounded_int(fields["currency_minor_exponent"], 0, 6)
    _bounded_int(fields["formula_version"], 2, 2)
    starts = _bounded_int(fields["effective_from_utc_us"], 0, _UTC_US_MAX)
    ends = _bounded_int(fields["effective_until_utc_us"], 0, _UTC_US_MAX)
    mode = fields["cache_creation_rate_mode"]
    if starts >= ends or type(mode) is not str or mode not in ("INDEPENDENT", "SAME_AS_UNCACHED"):
        raise ConfiguredPricingInputError()
    if mode == "SAME_AS_UNCACHED" and fields["cache_creation_input_rate_per_million"] != fields["uncached_input_rate_per_million"]:
        raise ConfiguredPricingInputError()


def _bounded_int(value: _ConfiguredPricingScalar, minimum: int, maximum: int) -> int:
    """读取不允许 bool 或强制转换的有限整数。

    Args:
        value: 原始标量。
        minimum: 允许的最小整数。
        maximum: 允许的最大整数。
    Returns:
        经验证的原整数。
    Raises:
        ConfiguredPricingInputError: 类型或上下界不符。
    """
    if type(value) is not int or not minimum <= value <= maximum:
        raise ConfiguredPricingInputError()
    return value


def _document_fields(document: CanonicalJobDocument) -> dict[str, _ConfiguredPricingScalar]:
    """解析原字节并校验外层摘要、固定 schema 与闭合业务键。

    Args:
        document: 调用者保留的规范文档。
    Returns:
        经验证的原始业务标量。
    Raises:
        ConfiguredPricingInputError: UTF-8、编码、摘要或闭合字段不一致。
    """
    if (
        type(document) is not CanonicalJobDocument or type(document.schema_name) is not str
        or document.schema_name != _SCHEMA_NAME or type(document.schema_version) is not int
        or document.schema_version != _SCHEMA_VERSION or type(document.canonical_bytes) is not bytes
        or type(document.sha256) is not str
    ):
        raise ConfiguredPricingInputError()
    raw = document.canonical_bytes
    try:
        parsed = parse_canonical_json(raw, max_bytes=_DOCUMENT_MAX_BYTES, max_nodes=len(_FIELDS) + 3, max_depth=2)
    except ValueError:
        raise ConfiguredPricingInputError() from None
    if type(parsed) is not CanonicalRecord or sha256(raw).hexdigest() != document.sha256:
        raise ConfiguredPricingInputError()
    fields: dict[str, _ConfiguredPricingScalar] = {}
    for name, scalar in parsed.entries:
        if type(scalar) is str:
            fields[name] = scalar
        elif type(scalar) is CanonicalInteger and len(scalar.lexeme) <= len(str(_BIGINT_MAX)):
            fields[name] = int(scalar.lexeme)
        else:
            raise ConfiguredPricingInputError()
    if fields.pop("schema_name", None) != _SCHEMA_NAME or fields.pop("schema_version", None) != _SCHEMA_VERSION:
        raise ConfiguredPricingInputError()
    _validate_fields(fields)
    return fields


def _validate_request(request: SealConfiguredPricingRequestV1) -> dict[str, _ConfiguredPricingScalar]:
    """验证 exact 请求值、原配置范围和价格定位键。

    Args:
        request: 要封存或回读的完整原请求。
    Returns:
        经验证的原文档标量。
    Raises:
        ConfiguredPricingInputError: 输入类型、字节范围或定位键失配。
    """
    if (
        type(request) is not SealConfiguredPricingRequestV1 or type(request.pricing_snapshot_id) is not UUID
        or not request.pricing_snapshot_id.int or type(request.config_source_bytes) is not bytes
        or not 1 <= len(request.config_source_bytes) <= _CONFIG_MAX_BYTES
    ):
        raise ConfiguredPricingInputError()
    _bounded_int(request.pricing_snapshot_version, 1, _BIGINT_MAX)
    fields = _document_fields(request.document)
    if (fields["pricing_snapshot_id"], fields["pricing_snapshot_version"]) != (
        request.pricing_snapshot_id.hex, request.pricing_snapshot_version,
    ):
        raise ConfiguredPricingInputError()
    return fields


def validate_seal_configured_pricing_request(scope: TenantScope, request: SealConfiguredPricingRequestV1) -> UUID:
    """在借连接前重验 exact 租户、请求及原文档身份。

    Args:
        scope: 原请求受信租户范围。
        request: 原始封存请求。
    Returns:
        标准格式的非零租户 UUID，供同一原生调用绑定。
    Raises:
        ConfiguredPricingInputError: 形状、字节边界或租户/价格定位键不合法。
    """
    if type(scope) is not TenantScope or type(scope.tenant_id) is not TenantId or type(scope.tenant_id.value) is not str:
        raise ConfiguredPricingInputError()
    tenant_text = scope.tenant_id.value
    try:
        tenant = UUID(tenant_text)
    except ValueError:
        raise ConfiguredPricingInputError() from None
    fields = _validate_request(request)
    if not tenant.int or str(tenant) != tenant_text or fields["tenant_id"] != tenant.hex:
        raise ConfiguredPricingInputError()
    return tenant
