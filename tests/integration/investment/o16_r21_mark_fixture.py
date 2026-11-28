"""为隔离 PostgreSQL 准备与执行参考价独立的合成 Q02 估值记录。"""

from base64 import b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_shadow_fill_source_selection as approvals
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o08_native_buy_execution_fixture import NativeBuyMarket, _read_source
from tests.integration.investment.o28_research_parent import Row

_APPROVE = text("""
    INSERT INTO dayu_platform.staged_r21_mark_approvals_v1 (
        tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
        values_sha256,market_bytes_sha256,source_roster_sha256,approved_at
    ) VALUES (
        :tenant_id,:valuation_snapshot_id,:valuation_snapshot_version,:valuation_snapshot_sha256,
        :values_sha256,:market_bytes_sha256,:source_roster_sha256,clock_timestamp()
    )
""")
_APPROVE_REFERENCE = text("""
    INSERT INTO dayu_platform.staged_r21_reference_approvals_v1 (
        tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256,
        manifest_sha256,market_bytes_sha256,source_roster_sha256,approved_at
    )
    SELECT d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256,
           :manifest_sha256,:market_bytes_sha256,:source_roster_sha256,clock_timestamp()
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_input_snapshots i USING
        (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d USING
        (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
""")


@dataclass(frozen=True, slots=True)
class R21MarkFixture:
    """Q06 选择字节、独立 Q02 及其审查摘要。"""

    values: bytes
    identity: dict[str, JsonValue]
    market_bytes_sha256: str
    source_roster_sha256: str
    raw: bytes


@dataclass(frozen=True, slots=True)
class R21ReferenceFixture:
    """Q03 原始收盘报价、完整日历和独立审核摘要。"""

    artifact: Row
    manifest: bytes
    close_at: datetime
    schedule: dict[str, JsonValue]
    market_bytes_sha256: str
    source_roster_sha256: str
    raw: bytes


def _stage_quote(
    admin: Engine, market: NativeBuyMarket, *, purpose: str, event_time: datetime, price_minor: int, record_schema: str,
    add_later_quote: bool = False, reference_coverage_at: datetime | None = None, incomplete_coverage: bool = False,
    misproject_reference: bool = False,
) -> tuple[dict[str, JsonValue], str, str, bytes]:
    """参数为隔离引擎、市场模板及选定记录值；返回封存身份与审核摘要，持久化失败时传播异常。"""
    assert isinstance(tenant := market.quote["tenant_id"], UUID)
    assert isinstance(template := market.quote["inline_bytes"], bytes)
    assert isinstance(template_receipt := market.quote["producer_receipt_bytes"], bytes)
    document = loads(template)
    receipt = loads(template_receipt)
    quotes = document["quotes"]
    [quote] = quotes
    event_at = quote["published_at"] if reference_coverage_at is not None else approvals._wire_timestamp(event_time)
    quote.update(purpose=purpose, price_minor=price_minor, event_at=event_at)
    document["coverage"]["time_ranges"] = [{"start": event_at, "end": quote["published_at"]}]
    raw = codec._canonical({
        "security_id": str(market.security_id), "currency": "USD", "price_minor": price_minor,
        "event_at": approvals._wire_timestamp(reference_coverage_at)
        if misproject_reference and reference_coverage_at is not None else quote["event_at"],
        "published_at": quote["published_at"],
    })
    raw_record = {"kind": "INLINE", "bytes_base64": b64encode(raw).decode(),
                  "byte_length": len(raw), "raw_sha256": sha256(raw).hexdigest()}
    record = {**quote["source_record"], "source_record_key": record_schema,
              "source_record_schema": {"schema_name": record_schema, "schema_version": 1},
              "raw_record": raw_record}
    quote["source_record"] = record
    records: list[JsonValue] = [record]
    if add_later_quote:
        newer = quote["published_at"]
        later = codec._canonical({
            "security_id":str(market.security_id), "currency":"USD", "price_minor":999,
            "event_at":newer, "published_at":newer,
        })
        later_record = {**record, "record_ordinal": 1, "source_record_key": f"{record_schema}.later",
                        "raw_record": {"kind": "INLINE", "bytes_base64": b64encode(later).decode(),
                                       "byte_length": len(later), "raw_sha256": sha256(later).hexdigest()}}
        quotes.append({**quote, "ordinal": 1, "price_minor": 999, "event_at": newer, "source_record": later_record})
        records.append(later_record)
    document["coverage"].update(
        records=records, coverage_assertion=raw_record, complete_record_count=len(records),
        complete_records_root_sha256=codec._domain_hash(
            "DAYU_STAGED_Q06_R21_COVERAGE_RECORDS_V1", codec._canonical(records),
        ),
    )
    if reference_coverage_at is not None:
        cutoff = document["knowledge"]["cutoff_at"]
        reference_at = approvals._wire_timestamp(reference_coverage_at)
        document["coverage"]["time_ranges"] = [
            {"start": event_at if incomplete_coverage else reference_at, "end": cutoff},
        ]
        assertion = codec._canonical({
            "schema_name": "investment.staged-r21-prior-close-coverage", "schema_version": 1,
            "tenant_id": str(tenant), "security_id": str(market.security_id), "purpose": purpose,
            "reference_at": reference_at, "knowledge": document["knowledge"], "records_count": len(records),
            "records_root_sha256": document["coverage"]["complete_records_root_sha256"],
        })
        document["coverage"]["coverage_assertion"] = {
            "kind": "INLINE", "bytes_base64": b64encode(assertion).decode(),
            "byte_length": len(assertion), "raw_sha256": sha256(assertion).hexdigest(),
        }
    sources = document["sources"]["sources"]
    header = document["header"]
    prefix = {**header["schema"], "profile_name": header["profile"]["profile_name"], "profile_version": 1}
    market_digest = codec._domain_hash("DAYU_PG_RETAINED_BUSINESS_CONTENT_V1", b"\0".join((
        codec._canonical(prefix),
        codec._canonical({"logical_document": document, "storage": {"kind": "INLINE"}, "source_refs": sources}),
    )))
    artifact = uuid4()
    receipt["artifact"].update(artifact_id=str(artifact), artifact_content_sha256=market_digest)
    market_bytes = codec._canonical(document)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        identity = approvals._artifact(
            conn, tenant, header["schema"]["schema_name"], market_bytes, content_sha=market_digest,
            receipt=codec._canonical(receipt), artifact=artifact, stamp=stamp,
        )
        roster: list[JsonValue] = []
        for source in sources:
            retained = _read_source(conn, tenant, source)
            assert isinstance(parent_bytes := retained["inline_bytes"], bytes)
            roster.append([source, sha256(parent_bytes).hexdigest()])
    return (
        identity, sha256(market_bytes).hexdigest(),
        codec._domain_hash("DAYU_STAGED_Q06_R21_SOURCE_ROSTER_V1", codec._canonical(roster)), raw,
    )


def stage_r21_market_mark(admin: Engine, market: NativeBuyMarket) -> R21MarkFixture:
    """用合成报价来源物化独立的 MARK 记录。

    Args:
        admin: 隔离 PostgreSQL 管理引擎。
        market: 既有实际时钟、证券与三个来源父键。
    Returns:
        估值 Q02、Q06 选价清单及可独立写入的审核摘要。
    Raises:
        AssertionError: 既有合成源与原编解码器不匹配。
        SQLAlchemyError: 数据库拒绝持久化。
    """
    identity, wire_sha, roster_sha, raw = _stage_quote(
        admin, market, purpose="MARK", event_time=market.cutoff_at, price_minor=200,
        record_schema="investment.staged-r21-mark-record",
    )
    values = codec._canonical({
        "schema_name": "investment.staged-r21-mark-selection", "schema_version": 1,
        "market_artifact": identity,
        "marks": [{"security_id": str(market.security_id), "quote_ordinal": 0, "raw_sha256": sha256(raw).hexdigest()}],
    })
    return R21MarkFixture(values, identity, wire_sha, roster_sha, raw)


def approve_r21_mark(conn: Connection, scope: Row, mark: R21MarkFixture, *, drift: bool = False) -> None:
    """参数为管理事务、已封存 Q06 及估值来源，写入一次审核，数据库拒绝时传播异常。"""
    row = conn.execute(_APPROVE, {
        **scope, "values_sha256": sha256(mark.values).hexdigest(), "market_bytes_sha256": mark.market_bytes_sha256,
        "source_roster_sha256": "f" * 64 if drift else mark.source_roster_sha256,
    })
    assert row.rowcount == 1


def stage_r21_prior_close(
    admin: Engine, market: NativeBuyMarket, *, price_minor: int = 100, absent: bool = False,
    incomplete_coverage: bool = False, misproject_reference: bool = False,
) -> R21ReferenceFixture:
    """参数为隔离引擎、向前执行窗口和合成收盘价。生成前一收盘和较新干扰报价，持久化失败时传播异常。"""
    close_at = market.cutoff_at - timedelta(seconds=1)
    market_identity, wire_sha, roster_sha, raw = _stage_quote(
        admin, market, purpose="OFFICIAL_UNADJUSTED_CLOSE", event_time=close_at, price_minor=price_minor,
        record_schema="investment.staged-r21-reference-record", add_later_quote=not absent,
        reference_coverage_at=close_at if absent else None, incomplete_coverage=incomplete_coverage,
        misproject_reference=misproject_reference,
    )
    tenant = market.quote["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        artifact = _read_source(conn, tenant, market_identity)
        calendar = _read_source(conn, tenant, market.calendar)
        assert isinstance(calendar_bytes := calendar["inline_bytes"], bytes)
        first, second = loads(calendar_bytes)["days"]
        epoch = datetime(2000, 1, 1, tzinfo=timezone.utc)
        first_open = epoch + timedelta(microseconds=int(first["open_pg_us"]))
        second_open = epoch + timedelta(microseconds=int(second["open_pg_us"]))
        assert first_open < close_at < market.cutoff_at < second_open
        assert first_open.date() + timedelta(days=1) == second_open.date()
        schema = "investment.staged-r21-close-calendar"
        schedule = approvals._artifact(conn, tenant, schema, codec._canonical({
            "schema_name": schema, "schema_version": 1, "calendar": market.calendar, "timezone_name": "UTC",
            "days": [
                {"market_date": first["market_date"], "state": "OPEN",
                 "open_at": approvals._wire_timestamp(first_open), "close_at": approvals._wire_timestamp(close_at)},
                {"market_date": second["market_date"], "state": "OPEN",
                 "open_at": approvals._wire_timestamp(second_open),
                 "close_at": approvals._wire_timestamp(second_open + timedelta(seconds=3))},
            ],
        }), stamp=conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one())
    manifest = codec._canonical({
        "schema_name": "investment.staged-r21-reference-selection", "schema_version": 1,
        "market_artifact": market_identity, "close_calendar": schedule,
    })
    return R21ReferenceFixture(artifact, manifest, close_at, schedule, wire_sha, roster_sha, raw)


def approve_r21_prior_close(conn: Connection, scope: Row, reference: R21ReferenceFixture, *, drift: bool = False) -> None:
    """参数为管理事务、Q12 父键和待审核来源。绑定已封存 Q03，SQL 失败时传播异常。"""
    row = conn.execute(_APPROVE_REFERENCE, {
        **scope, "manifest_sha256": sha256(reference.manifest).hexdigest(),
        "market_bytes_sha256": "f" * 64 if drift else reference.market_bytes_sha256,
        "source_roster_sha256": reference.source_roster_sha256,
    })
    assert row.rowcount == 1
