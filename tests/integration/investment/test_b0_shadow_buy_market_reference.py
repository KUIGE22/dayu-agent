"""以原 395 校验器重算合成市场工件，核对首笔 BUY 的原生参考价路径。"""

from base64 import b64encode
from datetime import timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.execution_math import ExecutionPrice, buy_cash_ceiling, price_band
from dayu.investment.storage._shadow_buy_digests import read_and_verify_single_buy_digests
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_buy_fee_math as fees
from tests.integration.investment import test_b0_shadow_buy_population as population
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_b0_snapshot_storage_guards import _TIMESTAMP, _insert
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/buy-market-reference.sql"
_SQL_SHA = "0b0540dd838a6921e0bb7ef0d4fce8681790ac799b23286bfb022eed57af29dc"
_SCHEMA = "investment.market-price-input"
_RECEIPT = "investment.artifact-producer-receipt"
_PROFILE = "EXTERNAL_MARKET_PRICE_V1"
_PRICE = 137
_CUT = _TIMESTAMP.isoformat(timespec="microseconds").replace("+00:00", "Z")
_READ = text("SELECT * FROM dayu_shadow_execution._check_buy_market_reference_v1(:tenant, :request)")
_EXPECTED_ARTIFACT = text("""
    SELECT artifact_content_sha256
    FROM dayu_platform.quant_artifacts
    WHERE tenant_id=:tenant AND schema_name='investment.market-price-input'
""")
_FIXTURE_DOCUMENT = text("""
    SELECT i.data_snapshot_id, i.data_snapshot_version, i.data_snapshot_sha256,
           u.market_event_snapshot_id, u.market_event_snapshot_version, u.market_event_snapshot_sha256
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_input_snapshots i USING
        (tenant_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256)
    WHERE u.tenant_id=:tenant_id AND u.unit_id=:unit_id AND u.unit_version=:unit_version AND u.unit_sha256=:unit_sha256
""")
_FEE_INPUTS = text("""
    SELECT (population.risk).accepted_delta_quantity,
           (population.risk).tenant_id, (population.risk).unit_id,
           (population.risk).unit_version, (population.risk).unit_sha256
    FROM dayu_shadow_execution._read_single_buy_population_v1(:tenant, :request) AS population
""")


def _schema(name: str) -> dict[str, JsonValue]:
    """返回原 schema 类型描述，无额外异常。"""
    return {"schema_name": name, "schema_version": 1}


def _parent(tenant: str, label: str) -> dict[str, JsonValue]:
    """生成合成来源清单项，摘要来自固定标识；不签发父工件。"""
    return {
        "tenant_id": tenant, "artifact_id": str(uuid4()), "artifact_version": 1,
        "artifact_content_sha256": sha256(label.encode()).hexdigest(),
        **_schema(f"fixture.{label}"), "state": "SEALED",
        "producer_receipt_schema_name": _RECEIPT, "producer_receipt_schema_version": 1,
        "producer_receipt_sha256": sha256(f"synthetic {label}".encode()).hexdigest(),
    }


def _market_document(scope: dict[str, SqlScalar], deviation: str) -> tuple[dict[str, JsonValue], list[JsonValue], str]:
    """按原语法构造合成报价与有序清单，序列化错误时传播异常。"""
    tenant, security = str(scope["tenant_id"]), str(scope["security_id"])
    profile: dict[str, JsonValue] = {
        "profile_name": _PROFILE, "profile_version": 1,
        "profile_binding_sha256": "1" * 64, "producer_configuration_sha256": "2" * 64,
    }
    instrument, calendar, timezone = (_parent(tenant, kind) for kind in ("instrument", "calendar", "timezone"))
    calendar_digest = calendar["artifact_content_sha256"]
    assert isinstance(calendar_digest, str)
    roster: list[JsonValue] = [
        {**parent, "ordinal": index, "role": role}
        for index, (parent, role) in enumerate(
            ((instrument, "INSTRUMENT"), (calendar, "CALENDAR"), (timezone, "TIMEZONE_MATERIAL"))
        )
    ]
    raw = b'{"fixture":"official-close"}'
    raw_record: dict[str, JsonValue] = {
        "kind": "INLINE", "bytes_base64": b64encode(raw).decode(), "byte_length": len(raw),
        "raw_sha256": sha256(raw).hexdigest(),
    }
    source_record: dict[str, JsonValue] = {
        "record_ordinal": 0, "source_record_key": "fixture-close",
        "source_record_schema": _schema("fixture.quote"), "raw_record": raw_record,
    }
    quote: dict[str, JsonValue] = {
        "ordinal": 0, "security_id": security, "purpose": "OFFICIAL_UNADJUSTED_CLOSE",
        "price_minor": _PRICE if deviation != "price" else _PRICE + 1,
        "currency_unit": {"currency": "USD" if deviation != "currency" else "EUR", "minor_unit_exponent": 2},
        "quantity_unit": {"security_id": security, "unit_name": "fixture.share", "integer_unit_multiplier": 1},
        "instrument": {"source": instrument, "mapping_id": str(uuid4()), "mapping_version": 1, "record_ordinal": 0},
        "calendar_session": {"source": calendar, "calendar_session_id": "fixture-session", "record_ordinal": 0},
        "event_at": _CUT,
        "published_at": (
            (_TIMESTAMP + timedelta(seconds=1)).isoformat(timespec="microseconds").replace("+00:00", "Z")
            if deviation == "cutoff" else _CUT
        ),
        "source_record": source_record,
    }
    quotes: list[JsonValue] = [quote]
    if deviation == "duplicate":
        quotes.append({**quote, "ordinal": 1})
    root = codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical({
        "tenant_id": tenant, "enclosing_schema": _schema(_SCHEMA),
        "field_path": [{"kind": "FIELD", "name": "sources"}], "declared_count": len(roster), "sources": roster,
    }))
    return {
        "header": {"schema": _schema(_SCHEMA), "tenant_id": tenant, "profile": profile},
        "knowledge": {
            "as_of_at": _CUT, "cutoff_at": _CUT, "calendar": calendar,
            "timezone_name": "UTC", "timezone_material": timezone,
            "window": {
                "execution_window_id": str(uuid4() if deviation == "window" else scope["execution_window_id"]),
                "window_start": _CUT,
                "window_end": (_TIMESTAMP + timedelta(minutes=1)).isoformat(timespec="microseconds").replace("+00:00", "Z"),
            },
        },
        "coverage": {
            "coverage_schema": _schema("fixture.quote-coverage"), "source_profile": profile,
            "securities": [{"ordinal": 0, "security_id": security}], "time_ranges": [{"start": _CUT, "end": _CUT}],
            "complete_record_count": 1, "complete_records_root_sha256": "3" * 64,
            "records": [source_record], "coverage_assertion": raw_record,
        },
        "quotes": quotes,
        "sources": {"declared_count": len(roster), "sources_root_sha256": root, "sources": roster},
    }, roster, calendar_digest


def _seed_market(conn: Connection, scope: dict[str, SqlScalar], *, deviation: str) -> str:
    """写入完整合成 Q02 并将原 Q03、Q04、Q42 绑定到实际字节，约束异常由数据库返回。"""
    document, roster, calendar_digest = _market_document(scope, deviation)
    artifact_id = uuid4()
    prefix = {**_schema(_SCHEMA), "profile_name": _PROFILE, "profile_version": 1}
    artifact_sha = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    if deviation == "hash":
        artifact_sha = "a" * 64
    target: dict[str, str | int] = {
        "artifact_id": str(artifact_id), "artifact_version": 1, "artifact_content_sha256": artifact_sha,
        "schema_name": _SCHEMA, "schema_version": 1, "media_type": "application/json", "content_mode": "INLINE",
    }
    receipt = codec._canonical({
        "receipt_schema": {"name": _RECEIPT, "version": 1}, "tenant_id": str(scope["tenant_id"]),
        "artifact": dict(target),
        "producer": {"producer_id": str(uuid4()), "profile_name": _PROFILE, "profile_version": 1,
                     "profile_binding_sha256": "1" * 64, "producer_configuration_sha256": "2" * 64},
        "issued_at": _CUT, "source_refs": roster,
        "authentication": {
            "kind": "EXTERNAL_ED25519", "trust_binding_sha256": "4" * 64, "capability_binding_sha256": "5" * 64,
            "signing_key_id": "fixture.unverified", "signature_base64": b64encode(bytes(64)).decode(),
        },
    })
    _insert(conn, "quant_artifacts", {
        **target, "tenant_id": scope["tenant_id"], "artifact_id": artifact_id, "inline_bytes": codec._canonical(document),
        "producer_receipt_bytes": receipt, "producer_receipt_sha256": sha256(receipt).hexdigest(),
        "producer_receipt_schema_name": _RECEIPT, "producer_receipt_schema_version": 1,
        "state": "SEALED", "row_version": 2, "created_at": _TIMESTAMP, "sealed_at": _TIMESTAMP,
    })
    actual = dict(conn.execute(_FIXTURE_DOCUMENT, scope).mappings().one())
    params = {**scope, **actual, **target, "artifact_id": artifact_id, "calendar": calendar_digest}
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_data_snapshots
        SET artifact_id=:artifact_id, artifact_version=1, artifact_content_sha256=:artifact_content_sha256,
            calendar_snapshot_sha256=:calendar
        WHERE (tenant_id, data_snapshot_id, data_snapshot_version, data_snapshot_sha256) =
              (:tenant_id, :data_snapshot_id, :data_snapshot_version, :data_snapshot_sha256)
    """), params).rowcount == 1
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_market_event_snapshots SET calendar_snapshot_sha256=:calendar
        WHERE (tenant_id, market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256) =
              (:tenant_id, :market_event_snapshot_id, :market_event_snapshot_version, :market_event_snapshot_sha256)
    """), params).rowcount == 1
    if deviation == "none":
        fees.seed_nonzero_fee_projection(conn, scope)
    return c0._seal_fixture(conn, scope)


@pytest.mark.parametrize("deviation", ("none", "price", "cutoff", "currency", "duplicate", "hash", "window"))
def test_buy_reference_uses_exact_retained_market_artifact(
    shadow_v6_candidate_pg: tuple[Engine, Engine], deviation: str,
) -> None:
    """验证官方收盘候选的只读原生引用，以及独立报价、截点、币种、摘要拒绝。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        population._install(conn)
        conn.exec_driver_sql(codec._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
    params, _ = v6._seed_request(admin, seal_fixture=partial(_seed_market, deviation=deviation))
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    if deviation == "none":
        v6._assert_rejected(
            app, _READ, params, "42501", "permission denied for function _check_buy_market_reference_v1",
        )
    admin.dispose()
    with admin.begin() as conn:
        _assert_readback(conn, params, deviation)
    if deviation != "none":
        return
    admin.dispose()
    with admin.connect() as conn:
        with conn.begin():
            conn.exec_driver_sql("CREATE TEMP TABLE text (fixture integer)")
            v6._tenant(conn, params)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                conn.execute(_READ, params)
            runtime._assert_rejection(invalid.value, "55000", "SHADOW_MARKET_REFERENCE_SESSION_INVALID")


def _assert_readback(conn: Connection, params: dict[str, SqlScalar], deviation: str) -> None:
    """核对同一只读事务中的实际结果及负例，数据库拒绝或失配时抛异常。"""
    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    v6._tenant(conn, params)
    expected_artifact = conn.execute(_EXPECTED_ARTIFACT, params).scalar_one()
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    if deviation == "none":
        tenant, request = params["tenant"], params["request"]
        assert isinstance(tenant, UUID) and isinstance(request, UUID)
        read_and_verify_single_buy_digests(conn, tenant, request)
        digest, price, event = conn.execute(_READ, params).one()
        assert digest == expected_artifact
        assert isinstance(price, Decimal) and int(price) == _PRICE and event == _TIMESTAMP
        conn.exec_driver_sql("RESET ROLE")
        _assert_cash_ceiling(conn, params, price)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as wrong_tenant, conn.begin_nested():
            conn.execute(_READ, {**params, "tenant": uuid4()})
        runtime._assert_rejection(wrong_tenant.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
        assert tuple(conn.exec_driver_sql(population._WRITE_COUNTS).one()) == (0, 0, 0)
    else:
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_READ, params)
        runtime._assert_rejection(rejected.value, "23514", "SHADOW_MARKET_REFERENCE_MISMATCH")


def _assert_cash_ceiling(conn: Connection, params: dict[str, SqlScalar], price: Decimal) -> None:
    """用同一快照内的原 Q42 数量和 Q09 费用投影比较合成现金上限，失配时抛断言。"""
    quantity, tenant, unit, version, digest = conn.execute(_FEE_INPUTS, params).one()
    assert isinstance(quantity, Decimal) and quantity == 2
    assert isinstance(price, Decimal) and price == _PRICE
    quote = ExecutionPrice(int(price), fees._CURRENCY)
    upper = price_band(quote, fees._SLIPPAGE_PPM).upper_minor
    notional = int(quantity) * upper
    fee = conn.execute(fees._FEE, {
        "quantity": quantity, "notional": notional, "tenant_id": tenant,
        "unit_id": unit, "unit_version": version, "unit_sha256": digest,
    }).scalar_one()
    assert (upper, notional, fee) == (141, 282, 8)
    assert buy_cash_ceiling(fees._SCHEDULE, int(quantity), quote, fees._SLIPPAGE_PPM) == notional + fee == 290
