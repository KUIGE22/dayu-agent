"""在原 395 和真实 Q09 上复验冻结的完整策略语义匹配。"""

from base64 import b64decode
from dataclasses import asdict
from decimal import Decimal
from json import loads
from uuid import UUID

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.execution_math import ExecutionPrice, FeeSchedule, buy_cash_ceiling, price_band
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment.test_b0_shadow_buy_fee_math import _COMPONENTS, _DOMAIN, _SLIPPAGE_PPM
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_THRESHOLD = "full88-M1-NEW-threshold-policy-closed-context-SQL-v3-stage-20261027"
_SEMANTIC = "full88-M1-NEW-policy-semantic-digests-SQL-v4-stage-20261027"
_VECTORS = "full88-M1-NEW-policy-semantic-full34-match-fixtures-v2-stage-20261027"
_THRESHOLD_SHA = "4df6a36642489401f19cb50841a4422c3e8c060e867d2660ea9f48062a84dd92"
_SEMANTIC_SHA = "026d84a0715830c1d8a59e06ad0ca3b52645852489d58e9f28adaf61c1e36ab9"
_API_SHA = "42cd92cc877b483362d13537fd31ef4a639ebf0f1a5a698209ad8d159a1ff464"
_VECTOR_SHA = "f2f4c163ed32fc5be37f457eb68cb3022d701ea3c8a8b6a33a2a0f5da1e38d3f"
_MATRIX_SHA = "a1555b2a661ab892cdd678842cb989df6726f15c15f07515525fe0b84991cd3f"
_EXTRACTOR = "sources_pg_retained_execution_policy_input_v1"
_EXTRACTOR_SHA = "0487e09544880934e3043e14b188a640bd129285125f1be7354397226685bdaf"
_EXTRACTOR_DETAIL = (
    "EXACT_SOURCE_EXTRACTOR_UNBOUND:investment.execution-policy-input:threshold_policy exact context "
    "schema/decoder/source extractor; POLICY_SOURCE ordered independent component parents"
)
_POLICY_COLUMNS = (
    "lot_rounding", "caution_cap_ppm", "fee_tax_slippage_sha256", "risk_t1_fallback_sha256",
    "threshold_policy_version", "threshold_policy_sha256", "return_method_version", "return_window_seconds",
    "return_anchor_kind", "return_anchor_timezone", "brief_policy_version", "brief_policy_sha256",
    "billing_limitation_mode",
)
_FEE_KEYS = ("buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest")
_FUNCTION_CATALOG = text("""
    SELECT p.proname::text, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
    FROM pg_catalog.pg_proc p WHERE p.pronamespace='dayu_platform'::regnamespace
      AND p.proname::text=ANY(:names)
""")
_NATIVE_MATCH = text("""
    SELECT dayu_platform._m1_new_policy_semantic_match_candidate_v1(
             p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, CAST(:components AS bytea[]), p.policy_bytes
           ),
           dayu_platform._m1_new_policy_semantic_digest_candidate_v1(
             p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, CAST(:components AS bytea[])
           ),
           dayu_platform._m1_new_threshold_semantic_digest_candidate_v1(
             dayu_platform.decode_pg_retained_canonical_base64_v1(d.doc->'threshold_policy'->>'canonical_bytes_base64')
           ),
           p.policy_snapshot_sha256, p.threshold_policy_sha256, p.currency,
           p.fee_tax_slippage_sha256, dayu_platform.fee_policy_projection_json_v1(p),
           dayu_platform.fee_cumulative_v1(p, 'BUY', :quantity, :notional)
    FROM dayu_platform.quant_policy_snapshots p
    CROSS JOIN LATERAL (SELECT dayu_platform.parse_pg_retained_canonical_document_v1(p.policy_bytes) AS doc) d
    WHERE p.tenant_id=:tenant_id AND p.policy_snapshot_id=:policy_snapshot_id
      AND p.policy_snapshot_version=:policy_snapshot_version
      AND p.policy_snapshot_sha256=:policy_snapshot_sha256 AND p.state='SEALED'
""")
_ORIGINAL_EXTRACT = text(f"""
    SELECT dayu_platform.{_EXTRACTOR}(
        d.doc,
        pg_catalog.json_build_object('tenant_id', p.tenant_id),
        pg_catalog.json_build_object('producer', d.doc->'header'->'profile')
    )
    FROM dayu_platform.quant_policy_snapshots p
    CROSS JOIN LATERAL (SELECT dayu_platform.parse_pg_retained_canonical_document_v1(p.policy_bytes) AS doc) d
    WHERE p.tenant_id=:tenant_id AND p.policy_snapshot_id=:policy_snapshot_id
      AND p.policy_snapshot_version=:policy_snapshot_version
      AND p.policy_snapshot_sha256=:policy_snapshot_sha256 AND p.state='SEALED'
""")


def _definitions(source: bytes, first: bytes, end: bytes) -> str:
    """从已验证安装文件截取连续例程定义，找不到固定边界时抛异常。"""
    start_at = source.index(first)
    end_at = source.index(end, start_at)
    return source[start_at:end_at].decode()


def _install(conn: Connection) -> None:
    """在原 395 上安装两组固定定义并验证实际目录，摘要或数据库失配时抛异常。"""
    threshold = archive._archived_sql(f"{_THRESHOLD}/install.sql", _THRESHOLD_SHA)
    semantic = archive._archived_sql(f"{_SEMANTIC}/install.sql", _SEMANTIC_SHA)
    conn.exec_driver_sql(_definitions(
        threshold, b"CREATE FUNCTION dayu_platform._rr_t_shadow_threshold_policy_body_v1", b"DO $metadata_guard$",
    ), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(_definitions(
        semantic, b"CREATE FUNCTION dayu_platform._m1_new_policy_component_values_candidate_v1", b"DO $metadata_guard$",
    ), execution_options=archive._NO_PARAMETERS)
    api = loads(archive._archived_sql(f"{_SEMANTIC}/API.json", _API_SHA))
    dependencies = {item["name"]: item["body_sha256"] for item in api["dependencies"]}
    candidates = {item["name"]: item["body_sha256"] for item in api["functions"]}
    assert len(dependencies) == 126 and len(candidates) == 5
    expected = {**dependencies, **candidates, _EXTRACTOR: _EXTRACTOR_SHA}
    installed = conn.execute(_FUNCTION_CATALOG, {"names": list(expected)}).tuples().all()
    assert len(installed) == len(expected) and dict(installed) == expected
    assert conn.execute(text("""
        SELECT count(*) FROM pg_catalog.pg_proc p
        WHERE p.pronamespace='dayu_platform'::regnamespace AND p.proname::text=ANY(:names)
          AND (p.proowner <> 'dayu_platform_function_owner'::regrole
               OR pg_catalog.has_function_privilege('dayu_platform_app', p.oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('dayu_platform_audit', p.oid, 'EXECUTE')
               OR pg_catalog.has_function_privilege('dayu_platform_system_executor', p.oid, 'EXECUTE'))
    """), {"names": list(candidates)}).scalar_one() == 0


def _seed_q09(conn: Connection, policy_bytes: bytes, tenant: UUID, snapshot: UUID, digest: str) -> dict[str, SqlScalar]:
    """持久化合成策略的 Q09 行，返回完整键，原约束异常向上传播。"""
    doc = loads(policy_bytes)
    key: dict[str, SqlScalar] = {
        "tenant_id": tenant, "policy_snapshot_id": snapshot, "policy_snapshot_version": 1,
        "policy_snapshot_sha256": digest,
    }
    conn.execute(text("""
        INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
        VALUES (:tenant_id, 'synthetic-full34', 'Synthetic full34', 'active')
    """), key)
    phase._insert(conn, phase._POLICY, {
        **key, **{name: doc[name] for name in _POLICY_COLUMNS},
        "policy_bytes": policy_bytes, "currency": doc["currency_unit"]["currency"],
        "state": "SEALED", "row_version": 1, "created_at": phase._STAMP, "sealed_at": phase._STAMP,
    })
    return key


def test_full34_matches_persisted_q09_with_native_r19_and_original_source_denial(
    shadow_v6_pg: tuple[Engine, Engine],
) -> None:
    """重跑封存矩阵，在独立连接以同一 Q09 核验语义摘要、R19 和原来源拒绝。"""
    admin, _ = shadow_v6_pg
    vectors = loads(archive._archived_sql(f"{_VECTORS}/vectors.json", _VECTOR_SHA))
    matrix = archive._archived_sql(f"{_VECTORS}/run_full34_match_matrix.sql", _MATRIX_SHA)
    components = [b64decode(value, validate=True) for value in vectors["component_bytes_base64"]]
    policy = loads(b64decode(vectors["policy_bytes_base64"], validate=True))
    projection = loads(b64decode(vectors["expected_semantic_projection_base64"], validate=True))
    fee_component = loads(components[1])
    assert fee_component["kind"] == "FEE"
    fee_values = fee_component["values"]
    assert not fee_values["buy_fees"]
    for component in _COMPONENTS:
        item = asdict(component)
        item["maximum_minor"] = (
            {"kind": "NONE"} if component.maximum_minor is None
            else {"kind": "VALUE", "value": component.maximum_minor}
        )
        fee_values["buy_fees"].append(item)
    fee_values["slippage_ppm"] = _SLIPPAGE_PPM
    components[1] = codec._canonical(fee_component)
    policy.update(fee_values)
    projection.update(fee_values)
    # 冻结向量使用语法占位名，原 R19 要求原单位策略清单名称。
    policy["unit_policy_manifest"]["schema_name"] = "investment.execution-unit-policy-manifest"
    fee_wire = codec._canonical({name: policy[name] for name in _FEE_KEYS})
    fee_digest = codec._domain_hash(_DOMAIN, fee_wire)
    policy["fee_tax_slippage_sha256"] = fee_digest
    expected_s = codec._canonical(projection)
    expected_snapshot = codec._domain_hash("DAYU_SHADOW_POLICY_SNAPSHOT_SEMANTIC_V1", expected_s)
    expected_threshold = vectors["expected_threshold_semantic_digest"]
    assert expected_snapshot != vectors["expected_policy_semantic_digest"]
    currency = policy["currency_unit"]["currency"]
    # 市场报价与数量由另一个回归从原生请求读出，这里使用同值的合成 CNY 向量。
    reference = ExecutionPrice(137, currency)
    quantity = 2
    upper = price_band(reference, _SLIPPAGE_PPM).upper_minor
    notional = upper * quantity
    with admin.begin() as conn:
        _install(conn)
        key = _seed_q09(
            conn, codec._canonical(policy), UUID(vectors["tenant_id"]), UUID(vectors["policy_snapshot_id"]),
            expected_snapshot,
        )
    admin.dispose()
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        phase.snapshots._set_tenant(conn, key["tenant_id"])
        conn.exec_driver_sql(f"SET LOCAL ROLE {archive._OWNER}")
        conn.exec_driver_sql(matrix.decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql("RESET ROLE")
        params = {**key, "components": components, "quantity": quantity, "notional": notional}
        observed = conn.execute(_NATIVE_MATCH, params).one()
        assert tuple(observed[:8]) == (
            expected_s, expected_snapshot, expected_threshold, expected_snapshot, expected_threshold, currency,
            fee_digest, fee_wire.decode(),
        )
        native_fee = observed[8]
        assert isinstance(native_fee, Decimal) and (upper, notional, native_fee) == (141, 282, 8)
        ceiling = buy_cash_ceiling(FeeSchedule(currency, _COMPONENTS), quantity, reference, _SLIPPAGE_PPM)
        assert ceiling == notional + native_fee == 290
        mismatched_fee = loads(components[1])
        mismatched_fee["values"]["slippage_ppm"] = _SLIPPAGE_PPM + 1
        changed = [components[0], codec._canonical(mismatched_fee), *components[2:]]
        with pytest.raises(DBAPIError) as component_denied, conn.begin_nested():
            conn.execute(_NATIVE_MATCH, {**params, "components": changed})
        runtime._assert_rejection(component_denied.value, "23514", "M1_NEW_POLICY_SEMANTIC_CANDIDATE_INVALID")
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(_ORIGINAL_EXTRACT, key)
        runtime._assert_rejection(denied.value, "23514", "PG_RETAINED_RESOURCE_CLOSURE_INVALID")
        assert isinstance(denied.value.orig, CheckViolation)
        assert denied.value.orig.diag.message_detail == _EXTRACTOR_DETAIL
