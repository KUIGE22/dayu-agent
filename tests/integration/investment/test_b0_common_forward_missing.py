"""验证 O41 原生 Q67 的受保护缺失分支与提交恢复。"""

from base64 import b64encode
from datetime import datetime
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-forward-return-missing.sql"
_PIN = "7100bd993bebd8ccce762215ccd04071d1169de3afed2981a51517ed18460ec3"
_CALL_ARGS = cuts._CUT_ARGS + ",:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64))"
_CALL = text(f"SELECT f.* FROM dayu_platform.seal_common_forward_return_snapshot_v1({_CALL_ARGS}) AS f")
_COMMON = text("""
    SELECT s.* FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_SCOPE_MATCH = """
    (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
      =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
"""
_COUNT = text("""
    SELECT count(*) FROM dayu_platform.common_forward_return_snapshots
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_ACK = "synthetic O41 commit acknowledgement loss"
_POLICY_NAMES = (
    "threshold_policy_version","threshold_policy_sha256","return_method_version","return_window_seconds",
    "return_anchor_kind","return_anchor_timezone","brief_policy_version","brief_policy_sha256","billing_limitation_mode",
)


def _coverage_quotes(
    quote: dict[str, JsonValue], benchmark: UUID, first: str, last: str, mode: str,
) -> list[JsonValue]:
    """构造只含合成原始报价的覆盖人口，返回原生报价数组。"""
    quantity = quote["quantity_unit"]
    assert isinstance(quantity, dict)
    if mode == "missing":
        return [quote]
    if mode == "potential-pair":
        record = quote["source_record"]
        assert isinstance(record, dict)
        return [quote, {**quote, "ordinal": 1, "security_id": str(benchmark),
                "quantity_unit": {**quantity, "security_id": str(benchmark)},
                "source_record": {**record, "record_ordinal": 1, "source_record_key": "synthetic-benchmark"}}]

    assert mode in {"endpoint", "duplicate-endpoint"}
    quotes: list[JsonValue] = []
    values = [(quote["security_id"], first, 137), (quote["security_id"], last, 154),
              (str(benchmark), first, 100), (str(benchmark), last, 103)]
    if mode == "duplicate-endpoint":
        values.append((str(benchmark), last, 104))
    for ordinal, (security, at, price) in enumerate(values):
        raw = codec._canonical({"fixture": "o41-raw-close", "security_id": security, "event_at": at, "price_minor": price})
        quotes.append({**quote, "ordinal": ordinal, "security_id": security, "price_minor": price,
            "event_at": at, "published_at": at, "quantity_unit": {**quantity, "security_id": security},
            "source_record": {"record_ordinal": ordinal, "source_record_key": f"synthetic-endpoint-{ordinal}",
                "source_record_schema": market._schema("fixture.quote"), "raw_record": {
                    "kind": "INLINE", "bytes_base64": b64encode(raw).decode(), "byte_length": len(raw),
                    "raw_sha256": sha256(raw).hexdigest(),
                }}})
    return quotes


def install_forward_missing_fixture(conn: Connection) -> None:
    """安装固定字节的 O41 候选。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _coverage(
    conn: Connection, context: Row, tenant: UUID, benchmark: UUID, *, mode: str,
) -> tuple[dict[str, JsonValue], dict[str, JsonValue], str, str]:
    """保留原市场工件与准确字节，只有合成目标证券具有实时记录。"""
    end, start = context["as_of_at"], context["return_observation_start_at"]
    assert isinstance(end, datetime) and isinstance(start, datetime)
    first, last = sources._wire_timestamp(start), sources._wire_timestamp(end)
    instrument, calendar, timezone = (
        sources._artifact(conn, tenant, f"fixture.o41-{kind}", codec._canonical({"kind": kind}))
        for kind in ("instrument", "calendar", "timezone")
    )
    document, _, _ = market._market_document({**context, "execution_window_id": uuid4()}, "none")
    knowledge, coverage, quotes, header = (
        document["knowledge"], document["coverage"], document["quotes"], document["header"]
    )
    assert isinstance(knowledge, dict) and isinstance(coverage, dict) and isinstance(quotes, list)
    assert isinstance(header, dict)
    quote = quotes[0]
    assert isinstance(quote, dict)
    instrument_ref, calendar_ref = quote["instrument"], quote["calendar_session"]
    assert isinstance(instrument_ref, dict) and isinstance(calendar_ref, dict)
    instrument_ref["source"], calendar_ref["source"] = instrument, calendar
    quote.update(event_at=first, published_at=first)
    window = knowledge["window"]
    assert isinstance(window, dict)
    window.update(window_start=first, window_end=last)
    knowledge.update(as_of_at=last, cutoff_at=last, calendar=calendar, timezone_material=timezone)
    assert not isinstance(context["security_id"], bytes)
    coverage.update(
        securities=[
            {"ordinal": 0, "security_id": str(context["security_id"])},
            {"ordinal": 1, "security_id": str(benchmark)},
        ],
        time_ranges=[{"start": first, "end": last}],
    )
    quotes = _coverage_quotes(quote, benchmark, first, last, mode)
    records = [item["source_record"] for item in quotes if isinstance(item, dict)]
    assert len(records) == len(quotes)
    document["quotes"] = quotes
    coverage["records"] = records
    coverage.update(
        complete_record_count=len(records),
        complete_records_root_sha256=codec._domain_hash(
            "DAYU_STAGED_FORWARD_COVERAGE_RECORDS_V1", codec._canonical(records),
        ),
    )
    roster: list[JsonValue] = [
        {**source, "ordinal": i, "role": role}
        for i, (source, role) in enumerate(
            ((instrument, "INSTRUMENT"), (calendar, "CALENDAR"), (timezone, "TIMEZONE_MATERIAL")),
        )
    ]
    document["sources"] = sources._source_set(tenant, market._SCHEMA, roster)
    raw = codec._canonical(document)
    content_sha = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\x00".join((
        codec._canonical({**market._schema(market._SCHEMA), "profile_name": market._PROFILE, "profile_version": 1}),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": roster}),
    )))
    artifact = uuid4()
    profile = header["profile"]
    assert isinstance(profile, dict)
    receipt = codec._canonical({
        "receipt_schema": {"name": market._RECEIPT, "version": 1}, "tenant_id": str(tenant),
        "artifact": {**market._schema(market._SCHEMA), "artifact_id": str(artifact), "artifact_version": 1,
                     "artifact_content_sha256": content_sha, "media_type": "application/json", "content_mode": "INLINE"},
        "producer": {"producer_id": str(uuid4()), **profile}, "issued_at": last, "source_refs": roster,
        "authentication": {"kind": "EXTERNAL_ED25519", "trust_binding_sha256": "4" * 64,
                           "capability_binding_sha256": "5" * 64, "signing_key_id": "synthetic.approved",
                           "signature_base64": b64encode(bytes(64)).decode()},
    })
    return (
        sources._artifact(conn, tenant, market._SCHEMA, raw, content_sha=content_sha, receipt=receipt, artifact=artifact),
        calendar, sha256(raw).hexdigest(), sha256(receipt).hexdigest(),
    )


def bind_forward_fixture(conn: Connection, keys: Row, *, mode: str = "missing") -> dict[str, JsonValue]:
    """绑定合成市场覆盖与真实基准，供未封存的实际 Q53 截点使用。"""
    common = dict(conn.execute(_COMMON, keys).mappings().one())
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    benchmark, company = uuid4(), uuid4()
    ctx: Row = {**keys, **common, "benchmark": benchmark, "company": company}
    assert common["snapshot_state"] == "DRAFT"
    conn.execute(text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:company,'Synthetic O41')"), ctx)
    conn.execute(text("""
        INSERT INTO dayu_platform.securities (id,company_id,ticker,exchange_mic,security_type,currency)
        VALUES (:benchmark,:company,:ticker,'XNYS','equity','USD')
    """), {**ctx, "ticker": f"O41-{benchmark.hex}"})
    artifact, calendar, raw_sha, receipt_sha = _coverage(conn, ctx, tenant, benchmark, mode=mode)
    q04 = {
        "market_event_snapshot_id": uuid4(), "market_event_snapshot_version": 1,
        "market_event_snapshot_sha256": codec._domain_hash("FIXTURE_FORWARD_Q04_V1", bytes.fromhex(raw_sha)),
    }
    bound = {
        **ctx, **q04, "market_artifact_id": artifact["artifact_id"], "artifact_sha": artifact["artifact_content_sha256"],
        "calendar_sha": calendar["artifact_content_sha256"], "market_bytes_sha256": raw_sha,
        "market_receipt_sha256": receipt_sha,
    }
    conn.execute(text("""
        INSERT INTO dayu_platform.quant_market_event_snapshots (
            tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256,
            artifact_id,artifact_version,artifact_content_sha256,as_of_at,cutoff_at,calendar_snapshot_sha256,
            event_policy_sha256,manifest_bytes,state,row_version,created_at,sealed_at)
        VALUES (:tenant_id,:market_event_snapshot_id,:market_event_snapshot_version,:market_event_snapshot_sha256,
            CAST(:market_artifact_id AS uuid),1,:artifact_sha,:as_of_at,:cutoff_at,:calendar_sha,
            :policy_snapshot_sha256,convert_to('[]','UTF8'),'SEALED',1,:as_of_at,:as_of_at)
    """), bound)
    assert conn.execute(text("""
        UPDATE dayu_platform.common_outcome_snapshots
        SET calendar_snapshot_sha256=:calendar_sha,market_snapshot_sha256=:market_event_snapshot_sha256
        WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
            =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version) AND snapshot_state='DRAFT'
    """), bound).rowcount == 1

    # Retain the exact original policy fields in the synthetic Q09 wire without adding a benchmark field.
    old_wire = conn.execute(text("""
        SELECT policy_bytes FROM dayu_platform.quant_policy_snapshots
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), bound).scalar_one()
    policy: JsonValue = loads(old_wire)
    assert isinstance(policy, dict)
    policy.update({name: common[name] for name in _POLICY_NAMES})
    wire = codec._canonical(policy)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:policy_bytes
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**bound, "policy_bytes": wire}).rowcount == 1
    conn.execute(text("""
        INSERT INTO dayu_platform.staged_forward_market_bindings_v1(
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,policy_bytes_sha256,
            benchmark_security_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256,
            calendar_snapshot_sha256,corporate_action_snapshot_sha256,fx_snapshot_sha256,
            market_bytes_sha256,market_receipt_sha256)
        VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
            :outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256,:policy_bytes_sha256,
            :benchmark,:market_event_snapshot_id,:market_event_snapshot_version,:market_event_snapshot_sha256,
            :calendar_sha,:corporate_action_snapshot_sha256,:fx_snapshot_sha256,
            :market_bytes_sha256,:market_receipt_sha256)
    """), {**bound, "policy_bytes_sha256": sha256(wire).hexdigest()})
    return artifact


def _native_draft(admin: Engine, *, mode: str) -> tuple[Row, dict[str, JsonValue]]:
    """安装原生经济历史并保留实际 O33 的三个截面，拒绝 DRAFT 提前写入。"""
    unit, boundary = cuts._install_and_seed(admin)
    with admin.begin() as conn:
        install_forward_missing_fixture(conn)
    with admin.begin() as conn:
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_forward_snapshot_count=1
            WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
                =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version) AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
        keys = {**unit, **boundary, "tenant": unit["tenant_id"]}
        artifact = bind_forward_fixture(conn, keys, mode=mode)
    return keys, artifact


def _reject(engine: Engine, keys: Row, state: str, primary: str) -> None:
    """验证受限入口的固定拒绝及事务回滚。"""
    with pytest.raises(DBAPIError) as failure, engine.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).one()
    original = failure.value.orig
    assert isinstance(original, Error)
    assert (original.sqlstate, original.diag.message_primary) == (state, primary)


def test_o41_seals_explicit_missing_and_replays_original_native_row_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从独立覆盖与原 CUT_SEALED 边界建立唯一 Q67，应用无法提前读取。"""
    admin, app = shadow_v6_candidate_pg
    keys, artifact = _native_draft(admin, mode="missing")
    v6._assert_rejected(
        app, _CALL, keys, "42501", "permission denied for function seal_common_forward_return_snapshot_v1",
    )
    with system.staged_system_engine(admin) as executor:
        _reject(executor, keys, "23514", "COMMON_FORWARD_BOUNDARY_INVALID")
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            before = cuts.owner_cut_rows(conn, keys)
        _reject(executor, {**keys, "unit_sha256": "0" * 64}, "23514", "COMMON_FORWARD_BOUNDARY_INVALID")
        _reject(executor, {**keys, "outcome_snapshot_sha256": "0" * 64}, "23514", "COMMON_FORWARD_BOUNDARY_INVALID")

        retained: Row = {}
        real_commit = executor.dialect.do_commit
        with executor.connect() as writer:
            physical = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """真实提交后只对指定连接丢失确认。"""
                real_commit(connection)
                if connection.driver_connection is physical:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(executor.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    retained.update(writer.execute(_CALL, keys).mappings().one())
            writer.invalidate()

        with executor.begin() as observer:
            v6._tenant(observer, keys)
            assert observer.connection.driver_connection is not physical
            assert dict(observer.execute(_CALL, keys).mappings().one()) == retained
        with app.begin() as client:
            v6._tenant(client, keys)
            assert client.execute(_COUNT, keys).scalar_one() == 0

    with admin.begin() as conn:
        common: Row = dict(conn.execute(_COMMON, keys).mappings().one())
        raw = retained["source_manifest_bytes"]
        assert isinstance(raw, bytes)
        manifest = loads(raw)
        assert manifest[0]["artifact"] == artifact
        assert retained["source_manifest_root_sha256"] == codec._domain_hash(
            "DAYU_STAGED_COMMON_FORWARD_SOURCES_V1", raw,
        )
        assert (retained["state"], retained["missing_reason"], retained["source_item_count"]) == (
            "SEALED", "FORWARD_SOURCE_ABSENT", 1,
        )
        assert (retained["observation_start_at"], retained["observation_end_at"]) == (
            common["return_observation_start_at"], common["return_observation_end_at"],
        )
        sealed_at, cut_at = retained["sealed_at"], before[0]["cut_observed_at"]
        assert isinstance(sealed_at, datetime) and isinstance(cut_at, datetime)
        assert retained["created_at"] == sealed_at and cut_at == common["cut_sealed_at"] and cut_at <= sealed_at
        assert conn.execute(_COUNT, keys).scalar_one() == 1
        # Detached Q09 wire drift cannot reuse a previously accepted Q67.
        with pytest.raises(DBAPIError) as drift, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.quant_policy_snapshots
                SET policy_bytes=convert_to('{}','UTF8')
                WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                    =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
            """), common)
            v6._tenant(conn, keys)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            conn.execute(text(f"SELECT dayu_platform._seal_common_forward_return_snapshot_v1({_CALL_ARGS})"), keys).one()
        assert isinstance(drift.value.orig, Error)
        assert (drift.value.orig.sqlstate, drift.value.orig.diag.message_primary) == (
            "23514", "COMMON_FORWARD_BOUNDARY_INVALID",
        )
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.common_forward_return_snapshots SET missing_reason=NULL
                WHERE (tenant_id,outcome_snapshot_id)=(:tenant_id,:outcome_snapshot_id)
            """), keys)
        assert isinstance(immutable.value.orig, Error)
        assert immutable.value.orig.sqlstate == "55000"


def test_o41_refuses_possible_present_pair_and_leaves_no_snapshot(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """覆盖已含两支及时输入时拒绝滥用 MISSING。"""
    admin, _ = shadow_v6_candidate_pg
    keys, _ = _native_draft(admin, mode="potential-pair")
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        assert len(cuts.owner_cut_rows(conn, keys)) == 3
    with system.staged_system_engine(admin) as executor:
        _reject(executor, keys, "55000", "COMMON_FORWARD_PRESENT_UNAVAILABLE")
    with admin.begin() as conn:
        assert conn.execute(_COUNT, keys).scalar_one() == 0
