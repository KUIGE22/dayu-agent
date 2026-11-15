"""用真实 v6 请求读取独立获批的合成报价和可交易性原始记录。"""

from base64 import b64encode
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_digests as c0
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_buy_population as population
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_PLAN = binding._PLAN
_FILES = (
    ("shadow-fill-source-approvals.sql", "969f43d312cecdb2c18e2989f6024bab273b8788a25c0424e267292b118267dd"),
    ("shadow-fill-tradability-source.sql", "6311a1d228faddd24778780a6618a5980334f3d2a4a3e1c54084bebf6b7781ac"),
    ("shadow-fill-market-source.sql", "d187502c0f168619e60d4185d38149612722bda187d3bb6d7b01250d64a3b235"),
    ("shadow-fill-source-selection.sql", "a2609c282e529d7b989a2a417d4cba69a9d1edfe407ddfa18af5c980b749f67f"),
)
_FUNCTION = "dayu_shadow_execution._select_shadow_fill_sources_v1"
_BRIDGE = "dayu_shadow_execution._fixture_select_shadow_fill_sources"
_BRIDGE_ARGS = "(uuid,uuid,uuid,uuid,bigint,text)"
_DIRECT = text(f"SELECT * FROM {_FUNCTION}({preflight._ARGS})")
_READ = text(f"SELECT * FROM {_BRIDGE}({preflight._ARGS})")
_STAMP = market._TIMESTAMP
_NEXT_OPEN = _STAMP + timedelta(days=1, hours=9, minutes=30)
_TRADABILITY_SCHEMA = "investment.shadow-tradability-input"
_TRADABILITY_RAW = "investment.shadow-tradability-raw-record"
_CALENDAR_SCHEMA = "investment.shadow-market-calendar"
_INSTRUMENT_SCHEMA = "investment.shadow-instrument-map"
_TIMEZONE_SCHEMA = "investment.shadow-timezone-material"
_PREFIX = b"fixture raw prefix:"
_SUFFIX = b":fixture raw suffix"


def _wire_timestamp(value: datetime) -> str:
    """按原市场快照的精确 UTC 微秒文本返回时间。"""
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _artifact(
    conn: Connection, tenant: UUID, schema: str, content: bytes,
    *, content_sha: str | None = None, receipt: bytes | None = None, artifact: UUID | None = None,
    stamp: datetime | None = None, schema_version: int = 1,
) -> dict[str, JsonValue]:
    """将合成来源持久化为受原物理约束的 Q02 并返回完整身份。"""
    identity = artifact or uuid4()
    source_sha = content_sha or sha256(content).hexdigest()
    receipt = receipt or codec._canonical({"fixture_artifact_id": str(identity)})
    result: dict[str, JsonValue] = {
        "tenant_id": str(tenant), "artifact_id": str(identity), "artifact_version": 1,
        "artifact_content_sha256": source_sha, "schema_name": schema, "schema_version": schema_version,
        "state": "SEALED", "producer_receipt_schema_name": market._RECEIPT,
        "producer_receipt_schema_version": 1, "producer_receipt_sha256": sha256(receipt).hexdigest(),
    }
    conn.execute(config._INSERT, {**result, "tenant_id": tenant, "artifact_id": identity,
                                 "inline_bytes": content, "producer_receipt_bytes": receipt, "stamp": _STAMP if stamp is None else stamp})
    return result


def _source_set(tenant: UUID, schema: str, roster: list[JsonValue]) -> dict[str, JsonValue]:
    """独立构造原 whole-source-set 规范摘要。"""
    root = codec._domain_hash("DAYU_WHOLE_SOURCE_SET_V1", codec._canonical({
        "tenant_id": str(tenant), "enclosing_schema": market._schema(schema),
        "field_path": [{"kind": "FIELD", "name": "sources"}], "declared_count": len(roster), "sources": roster,
    }))
    return {"declared_count": len(roster), "sources_root_sha256": root, "sources": roster}


def _market_artifact(
    conn: Connection, tenant: UUID, scope: Row,
    instrument: dict[str, JsonValue], calendar: dict[str, JsonValue], timezone: dict[str, JsonValue],
) -> tuple[dict[str, JsonValue], dict[str, JsonValue], dict[str, JsonValue], bytes]:
    """重建原市场工件及保留回执，物化三个完整真实父工件身份。"""
    document, _, _ = market._market_document(scope, "none")
    knowledge, quotes = document["knowledge"], document["quotes"]
    assert isinstance(knowledge, dict) and isinstance(quotes, list) and isinstance(quotes[0], dict)
    quote = quotes[0]
    instrument_ref, calendar_ref, source_record = quote["instrument"], quote["calendar_session"], quote["source_record"]
    assert isinstance(instrument_ref, dict) and isinstance(calendar_ref, dict) and isinstance(source_record, dict)
    instrument_ref["source"] = instrument
    calendar_ref.update(source=calendar, calendar_session_id=_STAMP.date().isoformat())
    knowledge.update(calendar=calendar, timezone_material=timezone)
    roster: list[JsonValue] = [
        {**identity, "ordinal": ordinal, "role": role}
        for ordinal, (role, identity) in enumerate(
            (("INSTRUMENT", instrument), ("CALENDAR", calendar), ("TIMEZONE_MATERIAL", timezone))
        )
    ]
    document["sources"] = _source_set(tenant, market._SCHEMA, roster)
    payload = codec._canonical(document)
    prefix = {**market._schema(market._SCHEMA), "profile_name": market._PROFILE, "profile_version": 1}
    digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    artifact_id = uuid4()
    receipt = codec._canonical({
        "receipt_schema": {"name": market._RECEIPT, "version": 1}, "tenant_id": str(tenant),
        "artifact": {
            **market._schema(market._SCHEMA), "artifact_id": str(artifact_id), "artifact_version": 1,
            "artifact_content_sha256": digest, "media_type": "application/json", "content_mode": "INLINE",
        },
        "producer": {"producer_id": str(uuid4()), "profile_name": market._PROFILE, "profile_version": 1,
                     "profile_binding_sha256": "1" * 64, "producer_configuration_sha256": "2" * 64},
        "issued_at": market._CUT, "source_refs": roster,
        "authentication": {"kind": "EXTERNAL_ED25519", "trust_binding_sha256": "4" * 64,
                           "capability_binding_sha256": "5" * 64, "signing_key_id": "fixture.unverified",
                           "signature_base64": b64encode(bytes(64)).decode()},
    })
    identity = _artifact(conn, tenant, market._SCHEMA, payload, content_sha=digest, receipt=receipt, artifact=artifact_id)
    return identity, knowledge, quote, b'{"fixture":"official-close"}'


def _tradability_artifact(
    conn: Connection, tenant: UUID, scope: Row, knowledge: dict[str, JsonValue], *, tradable: bool,
    bad_slice: bool = False,
) -> tuple[dict[str, JsonValue], dict[str, JsonValue], bytes]:
    """以非零偏移在真实独立 Q02 载体中保留选中的原始记录。"""
    source_key = "fixture-tradability"
    raw = codec._canonical({
        "schema": market._schema(_TRADABILITY_RAW), "source_record_key": source_key,
        "security_id": str(scope["security_id"]), "execution_window_id": str(scope["execution_window_id"]),
        "tradable": tradable, "event_at": market._CUT, "published_at": market._CUT,
    })
    carrier = _artifact(conn, tenant, _TRADABILITY_RAW, _PREFIX + raw + _SUFFIX)
    raw_record: dict[str, JsonValue] = {
        "kind": "SOURCE_SLICE", "source": carrier, "byte_offset": len(_PREFIX) + int(bad_slice), "byte_length": len(raw),
        "raw_sha256": sha256(raw).hexdigest(),
    }
    record: dict[str, JsonValue] = {
        "ordinal": 0, "security_id": str(scope["security_id"]),
        "execution_window_id": str(scope["execution_window_id"]), "tradable": tradable,
        "event_at": market._CUT, "published_at": market._CUT,
        "source_record": {"record_ordinal": 0, "source_record_key": source_key,
                          "source_record_schema": market._schema(_TRADABILITY_RAW), "raw_record": raw_record},
    }
    calendar, timezone = knowledge["calendar"], knowledge["timezone_material"]
    assert isinstance(calendar, dict) and isinstance(timezone, dict)
    roster: list[JsonValue] = [
        {**identity, "role": role, "ordinal": ordinal}
        for ordinal, (role, identity) in enumerate(
            (("RAW_SOURCE", carrier), ("CALENDAR", calendar), ("TIMEZONE_MATERIAL", timezone))
        )
    ]
    document: dict[str, JsonValue] = {
        "schema": market._schema(_TRADABILITY_SCHEMA), "tenant_id": str(tenant),
        "knowledge": knowledge, "records": [record], "sources": _source_set(tenant, _TRADABILITY_SCHEMA, roster),
    }
    return _artifact(conn, tenant, _TRADABILITY_SCHEMA, codec._canonical(document)), carrier, raw


def _bind_snapshot_sources(conn: Connection, scope: Row, quote: dict[str, JsonValue], calendar: dict[str, JsonValue]) -> None:
    """将真实 Q03/Q04 以原外键绑到同一报价工件和日历摘要。"""
    actual = conn.execute(market._FIXTURE_DOCUMENT, scope).mappings().one()
    params = {**scope, **actual, "market_id": quote["artifact_id"], "market_sha": quote["artifact_content_sha256"],
              "calendar_sha": calendar["artifact_content_sha256"]}
    for relation, key in (("quant_data_snapshots", "data_snapshot"), ("quant_market_event_snapshots", "market_event_snapshot")):
        assert conn.execute(text(f"""
            UPDATE dayu_platform.{relation}
            SET artifact_id=CAST(:market_id AS uuid),artifact_version=1,artifact_content_sha256=:market_sha,
                calendar_snapshot_sha256=:calendar_sha
            WHERE (tenant_id,{key}_id,{key}_version,{key}_sha256)
                = (:tenant_id,:{key}_id,:{key}_version,:{key}_sha256)
            RETURNING {key}_id
        """), params).scalar_one() is not None


def _install(admin: Engine) -> None:
    """安装已固定的配置、来源和仅用于真实 app claim 的桥接。"""
    with admin.begin() as conn:
        population._install(conn)
        conn.exec_driver_sql(codec._pinned(preflight._SOURCE, preflight._SHA).decode(),
                             execution_options=archive._NO_PARAMETERS)
    binding._install(admin)
    with admin.begin() as conn:
        for name, digest in _FILES:
            conn.exec_driver_sql(codec._pinned(_PLAN / name, digest).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{_BRIDGE_ARGS}
            RETURNS TABLE(config_sha256 char(64),decision text,quote json,quote_raw_bytes bytea,market_artifact json,
                market_event_snapshot_sha256 char(64),tradability json,tradability_raw_bytes bytea,market_date date,
                next_open_at timestamptz,settlement_deadline_at timestamptz)
            LANGUAGE sql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
            AS $$ SELECT * FROM {_FUNCTION}($1,$2,$3,$4,$5,$6) $$;
            ALTER FUNCTION {_BRIDGE}{_BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{_BRIDGE_ARGS} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


def _approve(conn: Connection, tenant: UUID, config_sha: str, source: dict[str, JsonValue]) -> None:
    """以隔离管理身份从实际原生工件记录获批字节，不给 app 或发行者批准权限。"""
    assert conn.execute(text("""
        INSERT INTO dayu_fill_source.source_approvals_v1(
            tenant_id,config_hash,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
            producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,inline_bytes_sha256
        )
        SELECT tenant_id,:config_hash,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
               producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,
               pg_catalog.encode(pg_catalog.sha256(inline_bytes),'hex')
        FROM dayu_platform.quant_artifacts
        WHERE (tenant_id,artifact_id,artifact_version,artifact_content_sha256)
            = (:tenant,CAST(:artifact_id AS uuid),1,:artifact_content_sha256)
        RETURNING artifact_id
    """), {**source, "tenant": tenant, "config_hash": config_sha}).scalar_one() is not None


def _seal_sources(conn: Connection, scope: Row, *, captures: dict[str, JsonValue | bytes], mode: str, next_open: datetime = _NEXT_OPEN) -> str:
    """为尚未签发的合成请求创建同窗市场、可交易性、日历和原始载体。"""
    tenant = scope["tenant_id"]
    assert isinstance(tenant, UUID)
    calendar = _artifact(conn, tenant, _CALENDAR_SCHEMA, codec._canonical({
        "schema": "investment.shadow-market-calendar.v1", "timezone": "UTC",
        "days": [
            {"market_date": instant.date().isoformat(), "open_pg_us": codec._epoch_microseconds(instant)}
            for instant in (_STAMP, next_open)
        ],
    }))
    instrument = _artifact(conn, tenant, _INSTRUMENT_SCHEMA, b'{"fixture":"instrument"}')
    timezone = _artifact(conn, tenant, _TIMEZONE_SCHEMA, b'{"fixture":"UTC"}')
    quote, knowledge, expected_quote, quote_raw = _market_artifact(conn, tenant, scope, instrument, calendar, timezone)
    trading, carrier, trading_raw = _tradability_artifact(
        conn, tenant, scope, knowledge, tradable=mode != "tradability-no-fill", bad_slice=mode == "bad-slice",
    )
    _bind_snapshot_sources(conn, scope, quote, calendar)
    params = {**scope, "policy_bytes": b'{"reference_max_age_microseconds":2000000}'}
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots p
        SET policy_bytes=:policy_bytes
        FROM dayu_platform.quant_experiment_units u
        WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
          AND (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)
            = (:tenant_id,:unit_id,:unit_version,:unit_sha256)
        RETURNING p.policy_snapshot_id
    """), params).scalar_one() is not None
    document, _ = config._config(tenant, [quote, trading, calendar])
    if mode == "quote-no-fill":
        selection = document["selection"]
        assert isinstance(selection, dict)
        selection["quote_purpose"] = "MARK"
    window = knowledge["window"]
    assert isinstance(window, dict)
    document["window"] = {**window, "knowledge_cutoff": market._CUT}
    captures.update(
        document=document, identities=[quote, trading, calendar, instrument, timezone, carrier],
        quote=expected_quote, quote_raw=quote_raw, trading_raw=trading_raw, market_artifact=quote, raw_source=carrier,
    )
    return c0._seal_fixture(conn, scope)


def _issue_and_claim(app: Engine, params: Row) -> Row:
    """以真正的 v6 应用角色签发请求，再走原 JobStore 的真实领取。"""
    tenant = params["tenant"]
    assert isinstance(tenant, UUID)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    worker = "synthetic-fill-source-selection"
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id=worker).to_scope()
    claim = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True).claim(scope, worker)
    assert claim is not None and claim.job_id == params["job"] and claim.descriptor == v6._DESCRIPTOR
    return {**params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token}


@pytest.mark.parametrize("mode", ("candidate", "tradability-no-fill", "quote-no-fill", "bad-slice"))
def test_live_claim_selects_only_bound_config_and_approved_source_records(
    shadow_v6_candidate_pg: tuple[Engine, Engine], mode: str,
) -> None:
    """实际来源读回与绑定、篡改和无副作用回归。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    captures: dict[str, JsonValue | bytes] = {}
    params, _ = v6._seed_request(admin, seal_fixture=partial(_seal_sources, captures=captures, mode=mode))
    tenant = params["tenant"]
    assert isinstance(tenant, UUID)
    document, identities = captures["document"], captures["identities"]
    assert isinstance(document, dict) and isinstance(identities, list)
    with binding._publisher_engine(admin) as (publisher, login):
        with admin.begin() as conn:
            first = binding._release(conn, tenant, login, document, version=1)
            second = binding._release(conn, tenant, login, document, version=2)
            assert isinstance(first["config_hash"], str)
            for source in identities:
                assert isinstance(source, dict)
                _approve(conn, tenant, first["config_hash"], source)
        with publisher.begin() as conn:
            binding._scope_publisher(conn, first)
            conn.execute(binding._PUBLISH, first).one()
            conn.execute(binding._ACTIVATE, binding._activate_params(first, expected=(None, None, None))).one()
        claim = _issue_and_claim(app, params)
        with publisher.begin() as conn:
            binding._scope_publisher(conn, second)
            conn.execute(binding._PUBLISH, second).one()
            conn.execute(binding._ACTIVATE, binding._activate_params(second, expected=(1, 1, 1))).one()

    before = binding._snapshot(admin)
    v6._assert_rejected(app, _DIRECT, claim, "42501", "permission denied for function _select_shadow_fill_sources_v1")
    try:
        if mode == "bad-slice":
            v6._assert_rejected(app, _READ, claim, "23514", "SHADOW_FILL_TRADABILITY_SOURCE_INVALID")
            assert binding._snapshot(admin) == before
            return
        with app.begin() as conn:
            v6._tenant(conn, claim)
            result = conn.execute(_READ, claim).mappings().one()
        assert result["config_sha256"] == first["config_hash"] != second["config_hash"]
        assert result["decision"] == ("CANDIDATE" if mode == "candidate" else "NO_FILL")
        assert result["market_artifact"] == captures["market_artifact"]
        assert result["tradability"]["tradable"] is (mode != "tradability-no-fill")
        assert result["tradability_raw_bytes"] == captures["trading_raw"]
        if mode == "quote-no-fill":
            assert all(result[key] is None for key in (
                "quote", "quote_raw_bytes", "market_date", "next_open_at", "settlement_deadline_at",
            ))
        else:
            assert result["quote"] == captures["quote"] and result["quote_raw_bytes"] == captures["quote_raw"]
            assert result["market_date"] == _STAMP.date() and result["next_open_at"] == _NEXT_OPEN
            assert result["settlement_deadline_at"] == _NEXT_OPEN + timedelta(seconds=30)
        with admin.begin() as conn:
            assert conn.execute(text("""
                SELECT market_event_snapshot_sha256 FROM dayu_platform.quant_market_event_snapshots
                WHERE tenant_id=:tenant
            """), claim).scalar_one() == result["market_event_snapshot_sha256"]
        app.dispose()
        with app.begin() as conn:
            v6._tenant(conn, claim)
            assert conn.execute(_READ, claim).mappings().one() == result

        raw_source, raw = captures["raw_source"], captures["trading_raw"]
        assert isinstance(raw_source, dict) and isinstance(raw, bytes)
        tamper = text("""
            UPDATE dayu_platform.quant_artifacts SET inline_bytes=:bytes
            WHERE (tenant_id,artifact_id,artifact_version)=(:tenant,CAST(:artifact AS uuid),1)
            RETURNING artifact_id
        """)
        keys = {"tenant": tenant, "artifact": raw_source["artifact_id"]}
        with admin.begin() as conn:
            assert conn.execute(tamper, {**keys, "bytes": _PREFIX + b"?" + raw[1:] + _SUFFIX}).scalar_one() is not None
        try:
            v6._assert_rejected(app, _READ, claim, "23514", "SHADOW_FILL_TRADABILITY_SOURCE_INVALID")
        finally:
            with admin.begin() as conn:
                assert conn.execute(tamper, {**keys, "bytes": _PREFIX + raw + _SUFFIX}).scalar_one() is not None
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {_BRIDGE}{_BRIDGE_ARGS} RESTRICT")
    assert binding._snapshot(admin) == before
