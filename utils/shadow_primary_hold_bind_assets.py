"""校验并渲染隔离 PRIMARY HOLD 与 BOUND 安装的原 SQL 资产。"""

from base64 import b64encode
from dataclasses import dataclass, field
from hashlib import sha256
from json import loads
from pathlib import Path
from typing import cast
from uuid import UUID

from dayu.investment.domain.agent_jobs import encode_job_descriptor_v1
from dayu.investment.domain.jobs import CanonicalJobDocument, JsonValue, _encode_canonical
from dayu.investment.domain.primary_hold_bind import PrimaryHoldBindDeliveryV1, _decode_delivery
from utils.install_shadow_research_staging import ShadowResearchInstallError, _read_sql

OWNERS_SQL_SHA256 = "0aa5ae83c490023dbbf237d084ce4e5b680d87f68cc6316811b932847055acba"
BRIDGE_TEMPLATE_SHA256 = "d8a515aa31f92adbd3bdae9bfff5911beba049038c48946adb5f9fcd69d51136"
_SQL_ROOT = Path(__file__).resolve().parents[1] / "docs/plans/shadow-execution-owner-20261114"
_OWNERS_SQL = _SQL_ROOT / "staged-primary-hold-bind-owners.sql"
_BRIDGE_SQL = _SQL_ROOT / "staged-primary-hold-bind.sql"
_LITERAL_MARKER = "/* PRIMARY_HOLD_BIND_DELIVERY_LITERALS */"
_DELIVERIES_HEADER = (
    "CREATE FUNCTION dayu_platform._staged_primary_bind_deliveries_v1() RETURNS bytea[]\n"
    "LANGUAGE SQL IMMUTABLE PARALLEL SAFE\n"
    "SET search_path = pg_catalog\n"
    "AS $sql$"
)
_DELIVERIES_FOOTER = "$sql$;"


@dataclass(frozen=True, slots=True)
class PrimaryHoldBindInstallation:
    """一租户的原安装语句、审批原字节及独立可核对的摘要。"""

    tenant_id: UUID
    owners_sql: str = field(repr=False)
    bridge_sql: str = field(repr=False)
    ordered_delivery_bytes: tuple[bytes, ...] = field(repr=False)
    delivery_sha256s: tuple[str, ...]
    ordered_deliveries_sha256: str
    deliveries_prosrc_sha256: str
    bridge_sql_sha256: str


def _document_node(document: CanonicalJobDocument) -> JsonValue:
    """把已核验的原文档投影为四字段审批节点。

    Args:
        document: 原 Job 负载或审批文档。
    Returns:
        含标准 Base64 原字节及原摘要的节点。
    Raises:
        无。
    """
    return {
        "schema_name": document.schema_name,
        "schema_version": document.schema_version,
        "canonical_bytes": b64encode(document.canonical_bytes).decode("ascii"),
        "sha256": document.sha256,
    }


def _job_key(delivery: PrimaryHoldBindDeliveryV1) -> tuple[UUID, UUID, str]:
    """返回原定序和去重所用的完整稳定 Job 键。

    Args:
        delivery: 已通过原审批解码的 Delivery。
    Returns:
        租户、Job 与幂等键。
    Raises:
        无。
    """
    return delivery.tenant_id, delivery.job_run_id, delivery.idempotency_key


def _delivery_bytes(delivery: PrimaryHoldBindDeliveryV1) -> bytes:
    """编码原 SQL 解析器接收的九字段审批。

    Args:
        delivery: 已通过原审批解码的 Delivery。
    Returns:
        与原安装器一致的 canonical UTF-8 JSON。
    Raises:
        ValueError: 原描述符或文本编码失配。
    """
    descriptor = cast(JsonValue, loads(encode_job_descriptor_v1(delivery.registered_descriptor)))
    return _encode_canonical({
        "tenant_id": delivery.tenant_id.hex,
        "job_run_id": delivery.job_run_id.hex,
        "definition_id": delivery.definition_id.hex,
        "idempotency_key": delivery.idempotency_key,
        "registered_descriptor": descriptor,
        "job_payload": _document_node(delivery.payload),
        "request_fingerprint": delivery.request_fingerprint,
        "grant_document": _document_node(delivery.grant),
        "grant_sha256": delivery.grant.sha256,
    })


def load_primary_hold_bind_installation(
    deliveries: tuple[PrimaryHoldBindDeliveryV1, ...],
) -> PrimaryHoldBindInstallation:
    """从签核的合成审批和固定 SQL 资产构建精确安装输入。

    Args:
        deliveries: 同一租户的非空合成审批批次。
    Returns:
        原执行顺序所需的 owners SQL、渲染后的 bridge SQL，以及审批及正文摘要。
    Raises:
        PrimaryHoldBindInputError: 原审批解码拒绝。
        ShadowResearchInstallError: 批次、资产字节或正文锚点失配。
        ValueError: 原描述符或文本编码失配。
    """
    if type(deliveries) is not tuple or not deliveries:
        raise ShadowResearchInstallError("PRIMARY 安装需要非空审批元组")
    for delivery in deliveries:
        _decode_delivery(delivery)

    tenant = deliveries[0].tenant_id
    if any(delivery.tenant_id != tenant for delivery in deliveries):
        raise ShadowResearchInstallError("PRIMARY 安装审批必须属于同一租户")
    if len({_job_key(delivery) for delivery in deliveries}) != len(deliveries):
        raise ShadowResearchInstallError("PRIMARY 安装审批的原 Job 全键重复")
    ordered = tuple(_delivery_bytes(delivery) for delivery in sorted(deliveries, key=_job_key))

    owners = _read_sql(_OWNERS_SQL, OWNERS_SQL_SHA256)
    template = _read_sql(_BRIDGE_SQL, BRIDGE_TEMPLATE_SHA256)
    _, opening, routine_tail = template.partition(_DELIVERIES_HEADER)
    source, closing, _ = routine_tail.partition(_DELIVERIES_FOOTER)
    if not opening or not closing or source.count(_LITERAL_MARKER) != 1 or template.count(_LITERAL_MARKER) != 1:
        raise ShadowResearchInstallError("PRIMARY 安装批准例程正文锚点失配")

    literals = "".join(f", pg_catalog.decode('{raw.hex()}','hex')" for raw in ordered)
    bridge = template.replace(_LITERAL_MARKER, literals)
    return PrimaryHoldBindInstallation(
        tenant_id=tenant,
        owners_sql=owners,
        bridge_sql=bridge,
        ordered_delivery_bytes=ordered,
        delivery_sha256s=tuple(sha256(raw).hexdigest() for raw in ordered),
        ordered_deliveries_sha256=sha256(b"[" + b",".join(ordered) + b"]").hexdigest(),
        deliveries_prosrc_sha256=sha256(source.replace(_LITERAL_MARKER, literals).encode("utf-8")).hexdigest(),
        bridge_sql_sha256=sha256(bridge.encode("utf-8")).hexdigest(),
    )
