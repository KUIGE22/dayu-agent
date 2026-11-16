"""在隔离库用原 G02 形状生成合成资金和开仓工件。"""

from base64 import b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_shadow_fill_source_selection as artifacts
from tests.integration.investment.o28_research_parent import Row

_FUNDING = "investment.shadow-funding-snapshot"
_OPENING = "investment.shadow-opening-manifest"
_RECEIPT = "investment.artifact-producer-receipt"
_PROFILE_BINDINGS = {
    "SHADOW_FUNDING_V1": "fd5e8b3b48f0bc688958c621db720cd6d60915506f0b6b7d14ae484aff11de87",
    "SHADOW_OPENING_V1": "b77bdae639945dabfcc4afdaadaf5224945a4fae0cf7013a8c4892a7d82dc852",
}
_TYPES = {
    "authorized-shadow-funding-declaration": "450b59efa89ab74939c8aa96f12617f9703f040a306fb128f013c9a376946dee",
    "shadow-funding-cash-facts": "d17fb55fbcfd7dcffdd288925d6d59c114935a2801217cb47712af99bb9cf6dc",
    "shadow-funding-lot-facts": "271c6d8af5d80e33a01e0ba1138c507e49db8f35ccf94cc780cb39c1d29a8729",
    "shadow-opening-cash-facts": "38b60305da49380079c5d57c3e5d8c6400a536bf9d54e5e1fae92678ee7d732e",
    "shadow-opening-lot-facts": "4b1a17c220d4a3695f3dcd6e040264f522c32cb1eeadf291f7d307e9868d0bb7",
}


@dataclass(frozen=True, slots=True)
class OpeningLot:
    """先于原生账本首写确定的合成持仓与分录。"""

    lot: UUID
    transaction: UUID
    quantity: int = 10
    days_before_cutoff: int = 0
    security_id: UUID | None = None

    def acquired_on(self, market_date: str) -> str:
        """按合成截点日期返回取得日。日期格式非法时抛 ValueError。"""
        return (date.fromisoformat(market_date) - timedelta(days=self.days_before_cutoff)).isoformat()


@dataclass(frozen=True, slots=True)
class OpeningResourceIds:
    """原开仓清单用的合成现金账户、分录和有序持仓。"""

    cash: UUID
    cash_transaction: UUID
    lots: tuple[OpeningLot, ...]


def _payload(kind: str, facts: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """将指定 G02 内嵌类型及合成事实编码为原封套。返回完整字节前像，类型未知时抛异常。"""
    schema: dict[str, JsonValue] = {"schema_name": f"investment.{kind}", "schema_version": 1}
    raw = codec._canonical({"schema": schema, **facts})
    return {
        "schema": schema, "semantic_schema_binding_sha256": _TYPES[kind],
        "canonical_bytes_base64": b64encode(raw).decode(), "byte_length": len(raw), "raw_sha256": sha256(raw).hexdigest(),
    }


def _lines(
    domain: str, tenant: UUID, scope: dict[str, JsonValue], cash: dict[str, JsonValue], lots: list[JsonValue],
) -> dict[str, JsonValue]:
    """编码原有序现金和持仓及两个来源根，返回 G02 负载字段，序列化失败时传播异常。"""
    population: tuple[tuple[str, list[JsonValue]], ...] = (("cash", [cash]), ("lot", lots))
    return {
        **{f"{kind}_count": len(items) for kind, items in population},
        "cash_lines": [cash], "lot_lines": lots,
        **{
            f"{kind}_root_sha256": codec._domain_hash(
                f"DAYU_SHADOW_{domain}_{kind.upper()}_ITEMS_V1",
                codec._canonical({"tenant_id": str(tenant), "scope": scope, "declared_count": len(items), "items": items}),
            )
            for kind, items in population
        },
    }


def _persist(
    conn: Connection, tenant: UUID, schema: str, profile: str, authority: str, stamp: datetime,
    body: dict[str, JsonValue], roster: list[JsonValue],
) -> tuple[dict[str, JsonValue], bytes]:
    """按指定合成授权域写入类型化 Q02，返回身份和原始字节，数据库约束错误时传播异常。"""
    header: dict[str, JsonValue] = {"schema_name": schema, "schema_version": 1}
    producer: dict[str, JsonValue] = {
        "profile_name": profile, "profile_version": 1,
        "profile_binding_sha256": _PROFILE_BINDINGS[profile], "producer_configuration_sha256": authority,
    }
    document: dict[str, JsonValue] = {
        "header": {"schema": header, "tenant_id": str(tenant), "profile": producer}, **body,
        "sources": artifacts._source_set(tenant, schema, roster),
    }
    payload = codec._canonical(document)
    digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\0".join((
        codec._canonical({**header, "profile_name": profile, "profile_version": 1}),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    artifact = uuid4()
    receipt = codec._canonical({
        "receipt_schema": {"name": _RECEIPT, "version": 1}, "tenant_id": str(tenant),
        "artifact": {**header, "artifact_id": str(artifact), "artifact_version": 1, "artifact_content_sha256": digest,
                     "media_type": "application/json", "content_mode": "INLINE"},
        "producer": {**producer, "producer_id": str(uuid4())}, "issued_at": artifacts._wire_timestamp(stamp),
        "source_refs": roster,
        "authentication": {"kind": "INTERNAL_PRODUCER", "authority_route": "investment.staged-o16-opening",
                           "authority_binding_sha256": authority,
                           "execution_schema_name": "investment.staged-o16-opening-execution",
                           "execution_schema_version": 1,
                           "execution_bytes_base64": b64encode(codec._canonical([str(tenant), schema, authority])).decode()},
    })
    return artifacts._artifact(
        conn, tenant, schema, payload, content_sha=digest, receipt=receipt, artifact=artifact, stamp=stamp,
    ), payload


def stage_typed_opening_map(
    conn: Connection, portfolio: Row, ids: OpeningResourceIds, stamp: datetime, security: UUID, market_date: str,
    *, balance: int, shared_funding: dict[str, JsonValue] | None = None,
) -> Row:
    """在 Q15 首写前构造资金与开仓完整工件。

    Args:
        conn: 隔离合成写入事务。
        portfolio: 将使用的租户、实验、臂、组合原生父键。
        ids: 开仓后必须出现的真实合成 Q16/Q17/Q19 UUID。
        stamp: 原 Q15 首写时点。
        security: 唯一合成开仓证券。
        market_date: 持仓取得的市场日期。
        balance: 合成资金清单余额。
        shared_funding: 同一实验已封存的原资金身份，各臂开仓仍有独立资源。
    Returns:
        绑定 Q15 的两个实际持久化工件和独立开仓根。
    Raises:
        AssertionError: 字段类型或原父身份不匹配。
        SQLAlchemyError: 原数据库约束拒绝。
    """
    assert isinstance(tenant := portfolio["tenant_id"], UUID)
    scope: dict[str, JsonValue] = {}
    for key in genesis._IDENTITY:
        if key != "portfolio_sha256":
            item = portfolio[key]
            assert isinstance(item, (UUID, int, str))
            scope[key] = str(item) if isinstance(item, UUID) else item
    currency: dict[str, JsonValue] = {"currency": "USD", "minor_unit_exponent": 2}
    cash: dict[str, JsonValue] = {"funding_ordinal": 0, "currency_unit": currency, "balance_minor": balance}
    lots: list[dict[str, JsonValue]] = [{
        "funding_ordinal": ordinal, "security_id": str(entry.security_id or security), "currency_unit": currency,
        "quantity_unit": {"security_id": str(entry.security_id or security), "unit_name": "SHARE", "integer_unit_multiplier": 1},
        "quantity": entry.quantity, "settled_quantity": entry.quantity, "unit_cost_minor": 137,
        "acquired_market_date": entry.acquired_on(market_date),
    } for ordinal, entry in enumerate(ids.lots)]
    funding_scope = codec._domain_hash("DAYU_STAGED_O16_FUNDING_SCOPE_V1", codec._canonical([str(tenant)]))
    funding = shared_funding
    if funding is None:
        funding, _ = _persist(conn, tenant, _FUNDING, "SHADOW_FUNDING_V1", funding_scope, stamp, {
            "funding_declaration": _payload("authorized-shadow-funding-declaration", {
                "tenant_id": str(tenant), "mode": "AUTHORIZED_SIMULATION_ROOT", "cash_items": [cash], "lot_items": list(lots),
            }),
            **_lines("FUNDING", tenant, {"tenant_id": str(tenant)},
                     {**cash, "creation_facts": _payload("shadow-funding-cash-facts", {"item": cash})},
                     [{**lot, "creation_facts": _payload("shadow-funding-lot-facts", {"item": lot})} for lot in lots]),
        }, [])
    common: dict[str, JsonValue] = {"created_at_native": codec._epoch_microseconds(stamp), "scope": scope, "funding": funding}
    cash_facts = _payload("shadow-opening-cash-facts", {
        **common, "account_id": str(ids.cash), "item": cash, "transaction_plan": {
            "funding_ordinal": 0, "ledger_transaction_id": str(ids.cash_transaction), "transaction_version": 1,
            "branch": "OPENING_CASH", "currency": "USD", "amount_minor": balance, "resource_id": str(ids.cash),
            "security_id": {"kind": "NONE"},
        },
    })
    opening_lots: list[JsonValue] = []
    for entry, lot in zip(ids.lots, lots, strict=True):
        facts = _payload("shadow-opening-lot-facts", {
            **common, "lot_id": str(entry.lot), "item": lot, "transaction_plan": {
                "funding_ordinal": lot["funding_ordinal"], "ledger_transaction_id": str(entry.transaction),
                "transaction_version": 1, "branch": "OPENING_POSITION", "currency": "USD",
                "amount_minor": entry.quantity, "resource_id": str(entry.lot),
                "security_id": {"kind": "VALUE", "value": lot["security_id"]},
            },
        })
        opening_lots.append({**lot, "lot_id": str(entry.lot), "reserved_quantity": 0, "creation_facts": facts})
    opening_scope = codec._domain_hash("DAYU_STAGED_O16_OPENING_SCOPE_V1", codec._canonical(scope))
    opening, raw = _persist(conn, tenant, _OPENING, "SHADOW_OPENING_V1", opening_scope, stamp, {
        "scope": scope, "funding": funding,
        **_lines("OPENING", tenant, scope,
                 {**cash, "account_id": str(ids.cash), "reserved_minor": 0, "creation_facts": cash_facts},
                 opening_lots),
    }, [{**funding, "ordinal": 0, "role": "FUNDING"}])
    result: Row = {"opening_manifest_sha256": codec._domain_hash("DAYU_SHADOW_OPENING_MANIFEST_V1", raw)}
    for prefix, source in (("funding", funding), ("opening", opening)):
        assert isinstance(artifact_id := source["artifact_id"], str)
        result[f"{prefix}_artifact_id"] = UUID(artifact_id)
        for key in ("artifact_version", "artifact_content_sha256", "schema_name", "schema_version", "state"):
            value = source[key]
            assert isinstance(value, (str, int))
            suffix = "artifact_state" if key == "state" else key
            result[f"{prefix}_{suffix}"] = value
    return result


def read_typed_funding_identity(conn: Connection, portfolio: Row) -> dict[str, JsonValue]:
    """从同一 Q15 原生键读取已封存资金的完整来源身份，缺行时抛异常。"""
    identity = conn.execute(text("""
        SELECT to_jsonb(a) FROM (
            SELECT tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state,
                   producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256
            FROM dayu_platform.quant_artifacts
            WHERE (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state)
                =(:tenant_id,:funding_artifact_id,:funding_artifact_version,:funding_artifact_content_sha256,
                  'investment.shadow-funding-snapshot',1,'SEALED')
        ) a
    """), portfolio).scalar_one()
    assert isinstance(identity, dict)
    return identity


def read_typed_opening_manifests(conn: Connection, portfolio: Row) -> tuple[bytes, bytes]:
    """按 Q15 两个精确类型键读取将交原 O44 的原字节。缺行、重复或失配时抛异常。"""
    read = text("""
        SELECT inline_bytes FROM dayu_platform.quant_artifacts
        WHERE (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state)
            = (:tenant_id,:id,:version,:sha,:schema,1,'SEALED')
          AND content_mode='INLINE' AND media_type='application/json'
    """)
    raw = []
    for prefix, schema in (("funding", _FUNDING), ("opening", _OPENING)):
        item = conn.execute(read, {
            "tenant_id": portfolio["tenant_id"], "id": portfolio[f"{prefix}_artifact_id"],
            "version": portfolio[f"{prefix}_artifact_version"],
            "sha": portfolio[f"{prefix}_artifact_content_sha256"], "schema": schema,
        }).scalar_one()
        assert isinstance(item, bytes) and item
        raw.append(item)
    funding, opening = raw
    return funding, opening
