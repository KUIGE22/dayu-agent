"""用合成 Q02 检查 FILL 配置的持久字节和三个来源全键。"""

from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_claim_economic_inputs as inputs
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = inputs._PLAN / "shadow-fill-config-source.sql"
_SOURCE_SHA = "2ffb7a2c69d220ddf4ff4fdb5fd5e49343abeb7b728cab2e932f820bb2bd0485"
_CONFIG_SCHEMA = "investment.shadow-fill-simulation-config"
_RECEIPT_SCHEMA = "investment.shadow-fill-simulation-config-receipt"
_PARENT_SCHEMAS = (
    ("MARKET_PRICE", "investment.market-price-input"),
    ("TRADABILITY", "investment.shadow-tradability-input"),
    ("CALENDAR", "investment.shadow-market-calendar"),
)
_STAMP = datetime(2026, 10, 25, 12, tzinfo=UTC)
_PROFILE = "b" * 64
_BODY = "a" * 64
_COST = "c375d09cc9e731b92c626c8772b370deba773cbabecaacc93e156771aab99902"
_INVALID = "SHADOW_FILL_CONFIG_SOURCE_INVALID"
_READ = text("""
    SELECT * FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        :tenant,:artifact,:version,CAST(:content_sha AS char(64)))
""")
_INSERT = text("""
    INSERT INTO dayu_platform.quant_artifacts (
        tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
        media_type,content_mode,inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,
        producer_receipt_bytes,producer_receipt_sha256,state,row_version,created_at,sealed_at
    ) VALUES (
        :tenant_id,:artifact_id,:artifact_version,:artifact_content_sha256,:schema_name,:schema_version,
        'application/json','INLINE',:inline_bytes,:producer_receipt_schema_name,:producer_receipt_schema_version,
        :producer_receipt_bytes,:producer_receipt_sha256,'SEALED',2,:stamp,:stamp
    )
""")


def _seed_tenant(conn: Connection, tenant: UUID) -> None:
    """创建隔离组织，数据库约束错误直接传播。"""
    conn.execute(text("""
        INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
        VALUES (:tenant,:slug,'Synthetic FILL config','active')
    """), {"tenant": tenant, "slug": f"fill-config-{tenant.hex}"})


def _seed_parent(conn: Connection, tenant: UUID, schema: str, *, wrong_content_sha: bool = False) -> dict[str, JsonValue]:
    """写入合成父行并返回原 10 键身份。父行只证明持久来源成员关系。"""
    artifact = uuid4()
    content = codec._canonical({"schema": schema, "tenant_id": str(tenant)})
    receipt = codec._canonical({"fixture_parent_artifact_id": str(artifact)})
    identity: dict[str, JsonValue] = {
        "tenant_id": str(tenant), "artifact_id": str(artifact), "artifact_version": 1,
        "artifact_content_sha256": "f" * 64 if wrong_content_sha else sha256(content).hexdigest(),
        "schema_name": schema, "schema_version": 1,
        "state": "SEALED", "producer_receipt_schema_name": "investment.artifact-producer-receipt",
        "producer_receipt_schema_version": 1, "producer_receipt_sha256": sha256(receipt).hexdigest(),
    }
    conn.execute(_INSERT, {**identity, "tenant_id": tenant, "artifact_id": artifact,
                           "inline_bytes": content, "producer_receipt_bytes": receipt, "stamp": _STAMP})
    return identity


def _source_set(tenant: UUID, roster: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    """按原 WholeSourceSet 字节独立重算当前配置来源根。"""
    sources: list[JsonValue] = list(roster)
    count = len(sources)
    root = codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical({
        "tenant_id": str(tenant), "enclosing_schema": market._schema(_CONFIG_SCHEMA),
        "field_path": [{"kind": "FIELD", "name": "source_set"}], "declared_count": count, "sources": sources,
    }))
    return {"declared_count": count, "sources_root_sha256": root, "sources": sources}


def _config(tenant: UUID, parents: list[dict[str, JsonValue]]) -> tuple[dict[str, JsonValue], list[dict[str, JsonValue]]]:
    """构造单独可复算的合成 FILL 配置及有序来源成员。"""
    roster = [{**parent, "role": role, "ordinal": index}
              for index, (parent, (role, _)) in enumerate(zip(parents, _PARENT_SCHEMAS, strict=True))]
    return {
        "schema": market._schema(_CONFIG_SCHEMA), "tenant_id": str(tenant), "config_version": 1,
        "producer": {"rule_version": 1, "body_sha256": _BODY, "cost_component_sha256": _COST,
                     "cost_rule": "TRADE_PRICE_FEE_EXPENSE_V1", "simulation_method": "REFERENCE_PRICE_SHADOW_V1"},
        "selection": {"max_quote_age_us": 2_000_000, "max_fill_quantity_per_event": 100,
                      "no_quote_behavior": "NO_FILL", "tradability_required": True,
                      "market_price_source": parents[0], "tradability_source": parents[1],
                      "quote_purpose": "OFFICIAL_UNADJUSTED_CLOSE", "calendar_session_id_scheme": "ISO_MARKET_DATE_V1"},
        "window": {"execution_window_id": str(uuid4()), "window_start": "2026-10-25T12:00:00.000000Z",
                   "window_end": "2026-10-25T12:01:00.000000Z", "knowledge_cutoff": "2026-10-25T12:00:30.000000Z"},
        "calendar": parents[2], "source_set": _source_set(tenant, roster),
        "settlement": {"deadline_after_open_us": 30_000_000},
    }, roster


def _seed_config(
    conn: Connection, tenant: UUID, document: dict[str, JsonValue], *, deviation: str = "none",
) -> tuple[Row, bytes, str]:
    """持久化测试配置及回执，返回精确读取键和独立预期的内容。"""
    artifact = uuid4()
    content = codec._canonical(document)
    config_hash = codec._domain_hash("DAYU_FILL_PRODUCER_CONFIG_V1", content)
    content_sha = sha256(content).hexdigest() if deviation != "content-hash" else "c" * 64
    identity: dict[str, JsonValue] = {
        "tenant_id": str(tenant), "artifact_id": str(artifact), "artifact_version": 1,
        "artifact_content_sha256": content_sha, **market._schema(_CONFIG_SCHEMA), "state": "SEALED",
    }
    receipt = codec._canonical({
        "schema": market._schema(_RECEIPT_SCHEMA), "tenant_id": str(tenant),
        "profile": {"profile_name": "SHADOW_FILL_CONFIG_V1", "profile_version": 1,
                    "profile_binding_sha256": _PROFILE, "producer_configuration_sha256": config_hash},
        "artifact": {**identity, "artifact_version": 2} if deviation == "receipt-identity" else identity,
        "producer_body_sha256": _BODY, "config_hash": config_hash,
    })
    receipt_sha = sha256(receipt).hexdigest() if deviation != "receipt-hash" else "d" * 64
    conn.execute(_INSERT, {**identity, "tenant_id": tenant, "artifact_id": artifact, "inline_bytes": content,
                           "producer_receipt_schema_name": _RECEIPT_SCHEMA, "producer_receipt_schema_version": 1,
                           "producer_receipt_bytes": receipt, "producer_receipt_sha256": receipt_sha, "stamp": _STAMP})
    return {"tenant": tenant, "artifact": artifact, "version": 1, "content_sha": content_sha}, content, config_hash


def test_read_sealed_fill_config_binds_exact_bytes_and_source_parents(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """按真实 Q02 读取验证配置字节、回执、成员和私有权限，漂移时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    tenant, other_tenant = uuid4(), uuid4()
    with admin.begin() as conn:
        for path, digest in ((market._SQL, market._SQL_SHA), (_SOURCE, _SOURCE_SHA)):
            conn.exec_driver_sql(codec._pinned(path, digest).decode(), execution_options=archive._NO_PARAMETERS)
        _seed_tenant(conn, tenant)
        _seed_tenant(conn, other_tenant)
        parents = [_seed_parent(conn, tenant, schema) for _, schema in _PARENT_SCHEMAS]
        valid_doc, roster = _config(tenant, parents)
        params, content, config_hash = _seed_config(conn, tenant, valid_doc)
        invalid = [_seed_config(conn, tenant, valid_doc, deviation=change)[0]
                   for change in ("content-hash", "receipt-hash", "receipt-identity")]
        producer = valid_doc["producer"]
        assert isinstance(producer, dict)
        invalid.append(_seed_config(conn, tenant, {**valid_doc, "producer": {
            **producer, "cost_component_sha256": "0" * 64,
        }})[0])
        invalid.append(_seed_config(conn, tenant, {**valid_doc, "unbound_extension": True})[0])
        source_set = _source_set(tenant, roster)
        invalid.append(_seed_config(conn, tenant, {**valid_doc, "source_set": {
            **source_set, "sources_root_sha256": "e" * 64,
        }})[0])
        # 重算变异后的清单根，仍须拒绝与配置三个实际来源槽不一致的成员。
        wrong_roster = [{**roster[0], "role": "TRADABILITY"}, *roster[1:]]
        invalid.append(_seed_config(conn, tenant, {**valid_doc, "source_set": _source_set(tenant, wrong_roster)})[0])
        # 逐字段替换仍为有效格式，但真实父行的回执身份不同。
        for parent in ({**parents[1], "producer_receipt_sha256": "f" * 64},
                       _seed_parent(conn, other_tenant, _PARENT_SCHEMAS[1][1])):
            wrong_doc, _ = _config(tenant, [parents[0], parent, parents[2]])
            invalid.append(_seed_config(conn, tenant, wrong_doc)[0])
        wrong_calendar = _seed_parent(conn, tenant, _PARENT_SCHEMAS[2][1], wrong_content_sha=True)
        wrong_doc, _ = _config(tenant, [*parents[:2], wrong_calendar])
        invalid.append(_seed_config(conn, tenant, wrong_doc)[0])

    v6._assert_rejected(app, _READ, params, "42501", "permission denied for function _read_sealed_shadow_fill_config_v1")
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_READ, params).one() == (content, config_hash, _PROFILE, roster)
        for attempt in [*invalid, {**params, "version": 2}, {**params, "content_sha": "0" * 64}]:
            with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                conn.execute(_READ, attempt).one()
            runtime._assert_rejection(denied.value, "23514", _INVALID)
        with pytest.raises(DBAPIError) as wrong_tenant, conn.begin_nested():
            conn.execute(_READ, {**params, "tenant": other_tenant}).one()
        runtime._assert_rejection(wrong_tenant.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
