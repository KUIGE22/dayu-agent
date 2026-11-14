"""为首笔 BUY 成交提供原格式的合成单元政策与独立来源审批。"""

from json import loads
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment.o28_research_parent import Row

_UNIT_POLICY = "investment.execution-unit-policy-manifest"
_PROFILE = "SEALED_EXECUTION_POLICY_V1"
_FEE_DOMAIN = "DAYU_FEE_TAX_SLIPPAGE_POLICY_V1"
_POLICY = text("""
    SELECT p.policy_bytes FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiment_units u USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
""")


def seed_buy_fill_unit_policy(
    conn: Connection, scope: Row, captures: dict[str, JsonValue | bytes], *, limit: int = 100,
    nonzero_fees: bool = False,
) -> None:
    """持久化原格式单位政策，更新 R19 摘要及配置来源审批夹具输入。"""
    tenant = scope["tenant_id"]
    document, identities, quote = captures["document"], captures["identities"], captures["quote"]
    assert isinstance(tenant, UUID) and isinstance(document, dict)
    assert isinstance(identities, list) and all(isinstance(item, dict) for item in identities)
    assert isinstance(quote, dict)
    calendar = document["calendar"]
    instrument = quote["instrument"]
    assert isinstance(calendar, dict) and isinstance(instrument, dict)
    timezone = next(
        item for item in identities if isinstance(item, dict)
        and item["schema_name"] == sources._TIMEZONE_SCHEMA
    )
    instrument_source = instrument["source"]
    assert isinstance(timezone, dict) and isinstance(instrument_source, dict)
    weights = sources._artifact(
        conn, tenant, "investment.strategy-weight-source", codec._canonical({"fixture": "synthetic strategy weights"}),
    )
    profile: dict[str, JsonValue] = {
        "profile_name": _PROFILE, "profile_version": 1,
        "profile_binding_sha256": "7" * 64, "producer_configuration_sha256": "8" * 64,
    }
    roster: list[JsonValue] = [
        {**identity, "ordinal": index, "role": role}
        for index, (role, identity) in enumerate((
            ("STRATEGY_WEIGHTS", weights), ("INSTRUMENT", instrument_source),
            ("CALENDAR", calendar), ("TIMEZONE_MATERIAL", timezone),
        ))
    ]
    config_window = document["window"]
    assert isinstance(config_window, dict)
    unit_row: dict[str, JsonValue] = {
        "ordinal": 0, "security_id": str(scope["security_id"]), "historical_instrument": instrument,
        "execution_instrument": instrument, "currency_unit": quote["currency_unit"], "quantity_unit": quote["quantity_unit"],
        "lot_size": 1, "execution_limits": {
            "maximum_target_quantity": 100, "maximum_incremental_buy_quantity": 100,
            "maximum_incremental_buy_cash_minor": 10000, "maximum_fill_quantity_per_event": limit,
        },
    }
    payload: dict[str, JsonValue] = {
        "header": {"schema": market._schema(_UNIT_POLICY), "tenant_id": str(tenant), "profile": profile},
        "knowledge": {
            "as_of_at": market._CUT, "cutoff_at": market._CUT, "calendar": calendar, "timezone_name": "UTC",
            "timezone_material": timezone, "window": {key: value for key, value in config_window.items()
                                                       if key != "knowledge_cutoff"},
        },
        "currency_unit": quote["currency_unit"], "strategy_weights_source": weights,
        "unit_policies": [unit_row], "sources": sources._source_set(tenant, _UNIT_POLICY, roster),
    }
    prefix = {**market._schema(_UNIT_POLICY), "profile_name": _PROFILE, "profile_version": 1}
    content_digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": payload, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    artifact_id = uuid4()
    receipt = codec._canonical({
        "receipt_schema": {"name": market._RECEIPT, "version": 1}, "tenant_id": str(tenant),
        "artifact": {
            **market._schema(_UNIT_POLICY), "artifact_id": str(artifact_id), "artifact_version": 1,
            "artifact_content_sha256": content_digest, "media_type": "application/json", "content_mode": "INLINE",
        },
        "producer": {"producer_id": str(uuid4()), **profile},
        "issued_at": market._CUT, "source_refs": roster,
        "authentication": {
            "kind": "INTERNAL_PRODUCER", "authority_route": "fixture.reviewed-unit-policy",
            "authority_binding_sha256": "9" * 64, "execution_schema_name": "fixture.synthetic-execution",
            "execution_schema_version": 1, "execution_bytes_base64": "e30=",
        },
    })
    identity = sources._artifact(conn, tenant, _UNIT_POLICY, codec._canonical(payload),
                                 content_sha=content_digest, receipt=receipt, artifact=artifact_id)
    identities.extend((weights, identity))
    captures["unit_policy_artifact"] = identity
    captures["unit_policy_limit"] = limit

    retained: JsonValue = loads(conn.execute(_POLICY, scope).scalar_one())
    assert isinstance(retained, dict)
    if nonzero_fees:
        retained["slippage_ppm"] = 25_000
        retained["buy_fees"] = [{
            "component_key": "commission", "notional_rate": {"numerator": 1, "denominator": 100},
            "quantity_rate": {"numerator": 3, "denominator": 2}, "fixed_minor": 2,
            "minimum_minor": 0, "maximum_minor": {"kind": "NONE"},
        }]
    retained["unit_policy_manifest"] = identity
    retained["unit_policy_count"] = 1
    # 原保留器验证工件语义哈希及有序 roster；保留同一摘要作合成 Q09 的实际绑定字段。
    retained["unit_policy_manifest_root_sha256"] = content_digest
    fees = {key: retained[key] for key in (
        "buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest",
    )}
    fee_digest = codec._domain_hash(_FEE_DOMAIN, codec._canonical(fees))
    retained["fee_tax_slippage_sha256"] = fee_digest
    echo = conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots p SET policy_bytes=:policy_bytes,fee_tax_slippage_sha256=:fee_sha
        FROM dayu_platform.quant_experiment_units u
        WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
          AND (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
        RETURNING dayu_platform.fee_policy_projection_json_v1(p)
    """), {**scope, "policy_bytes": codec._canonical(retained), "fee_sha": fee_digest}).scalar_one()
    assert echo.encode() == codec._canonical(fees)
