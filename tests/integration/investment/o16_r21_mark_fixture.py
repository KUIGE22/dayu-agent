"""为隔离 PostgreSQL 准备与执行参考价独立的合成 Q02 估值记录。"""

from base64 import b64encode
from dataclasses import dataclass
from datetime import datetime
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


@dataclass(frozen=True, slots=True)
class R21MarkFixture:
    """Q06 选择字节、独立 Q02 及其审查摘要。"""

    values: bytes
    identity: dict[str, JsonValue]
    market_bytes_sha256: str
    source_roster_sha256: str
    raw: bytes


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
    assert isinstance(tenant := market.quote["tenant_id"], UUID)
    assert isinstance(template := market.quote["inline_bytes"], bytes)
    assert isinstance(template_receipt := market.quote["producer_receipt_bytes"], bytes)
    document = loads(template)
    receipt = loads(template_receipt)
    [quote] = document["quotes"]
    quote.update(purpose="MARK", price_minor=200)
    raw = codec._canonical({
        "security_id": str(market.security_id), "currency": "USD", "price_minor": 200,
        "event_at": quote["event_at"], "published_at": quote["published_at"],
    })
    raw_record = {"kind": "INLINE", "bytes_base64": b64encode(raw).decode(),
                  "byte_length": len(raw), "raw_sha256": sha256(raw).hexdigest()}
    record = {**quote["source_record"], "source_record_key": "fixture-r21-mark",
              "source_record_schema": {"schema_name": "investment.staged-r21-mark-record", "schema_version": 1},
              "raw_record": raw_record}
    quote["source_record"] = record
    document["coverage"].update(
        records=[record], coverage_assertion=raw_record,
        complete_records_root_sha256=codec._domain_hash(
            "DAYU_STAGED_Q06_R21_COVERAGE_RECORDS_V1", codec._canonical([record]),
        ),
    )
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
    values = codec._canonical({
        "schema_name": "investment.staged-r21-mark-selection", "schema_version": 1,
        "market_artifact": identity,
        "marks": [{"security_id": str(market.security_id), "quote_ordinal": 0, "raw_sha256": sha256(raw).hexdigest()}],
    })
    return R21MarkFixture(
        values, identity, sha256(market_bytes).hexdigest(),
        codec._domain_hash("DAYU_STAGED_Q06_R21_SOURCE_ROSTER_V1", codec._canonical(roster)),
        raw,
    )


def approve_r21_mark(conn: Connection, scope: Row, mark: R21MarkFixture, *, drift: bool = False) -> None:
    """参数为管理事务、已封存 Q06 及估值来源，写入一次审核，数据库拒绝时传播异常。"""
    row = conn.execute(_APPROVE, {
        **scope, "values_sha256": sha256(mark.values).hexdigest(), "market_bytes_sha256": mark.market_bytes_sha256,
        "source_roster_sha256": "f" * 64 if drift else mark.source_roster_sha256,
    })
    assert row.rowcount == 1
