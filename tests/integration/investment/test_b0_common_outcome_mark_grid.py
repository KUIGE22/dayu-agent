"""在隔离 PostgreSQL 核对 O34/O35 共用的独立估值价格网格。"""

from base64 import b64encode
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-mark-grid.sql"
_PIN = "52144ac17db289a81e36aba36165076ceeaa5343ee7e31880c087197d2e375c8"
_READ = text(f"SELECT g.* FROM dayu_platform._read_approved_outcome_mark_grid_v1({cuts._CUT_ARGS}) g ORDER BY 1")
_TABLE = "dayu_platform.staged_outcome_mark_grid_approvals_v1"
_REGISTER = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
        market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256,
        policy_bytes_sha256,market_manifest_sha256,market_bytes_sha256,market_receipt_sha256,source_roster_sha256,
        scope_bytes,review_id,review_sha256,approved_at)
    VALUES ({cuts._CUT_ARGS},:market_event_snapshot_id,:market_event_snapshot_version,:market_event_snapshot_sha256,
            :policy_bytes_sha256,:market_manifest_sha256,:market_bytes_sha256,:market_receipt_sha256,:source_roster_sha256,
            :scope_bytes,:review_id,:review_sha256,'2000-01-01Z')
    RETURNING approved_at
""")
_BAD_SOURCE = "OUTCOME_MARK_GRID_SOURCE_INVALID"
Marks = tuple[tuple[UUID, datetime, int], ...]


def install_outcome_mark_grid_fixture(conn: Connection) -> None:
    """安装固定摘要的估值网格候选，摘要失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _source_quotes(
    template: dict[str, JsonValue], marks: Marks, instrument: dict[str, JsonValue], calendar: dict[str, JsonValue],
    *, mode: str,
) -> tuple[list[JsonValue], list[JsonValue]]:
    """生成精确合成报价及其原记录；可保留重叠或迟发报价作为拒绝用例。"""
    quotes: list[JsonValue] = []
    records: list[JsonValue] = []
    instrument_ref, calendar_ref, quantity = template["instrument"], template["calendar_session"], template["quantity_unit"]
    assert isinstance(instrument_ref, dict) and isinstance(calendar_ref, dict) and isinstance(quantity, dict)
    members = (*marks, marks[-1]) if mode == "duplicate" else marks
    for ordinal, (security_id, at, price) in enumerate(members):
        encoded = sources._wire_timestamp(at)
        raw = codec._canonical({"fixture": "reviewed close", "security_id": str(security_id), "at": encoded, "price": price})
        record: dict[str, JsonValue] = {
            "record_ordinal": ordinal, "source_record_key": f"synthetic-mark-{ordinal}",
            "source_record_schema": market._schema("fixture.quote"), "raw_record": {
                "kind": "INLINE", "bytes_base64": b64encode(raw).decode(), "byte_length": len(raw),
                "raw_sha256": sha256(raw).hexdigest(),
            },
        }
        published = sources._wire_timestamp(at + timedelta(seconds=1)) if mode == "late" and ordinal == len(marks) - 1 else encoded
        quotes.append({
            **template, "ordinal": ordinal, "security_id": str(security_id), "price_minor": price,
            "instrument": {**instrument_ref, "source": instrument},
            "calendar_session": {**calendar_ref, "source": calendar, "calendar_session_id": at.date().isoformat()},
            "quantity_unit": {**quantity, "security_id": str(security_id)}, "event_at": encoded,
            "published_at": published, "source_record": record,
        })
        records.append(record)
    return quotes, records


def _market(
    conn: Connection, context: Row, marks: Marks, *, mode: str,
) -> tuple[dict[str, JsonValue], dict[str, JsonValue], str, str, str]:
    """物化原格式市场工件及其已封存来源，返回审批所需摘要。"""
    tenant, as_of, cutoff, start = (
        context["tenant_id"], context["as_of_at"], context["cutoff_at"], context["return_observation_start_at"],
    )
    assert isinstance(tenant, UUID) and isinstance(as_of, datetime) and isinstance(cutoff, datetime)
    assert isinstance(start, datetime)
    parent_bytes = [codec._canonical({"fixture": f"immutable reviewed mark grid {kind}"})
                    for kind in ("instrument", "calendar", "timezone")]
    instrument, calendar, timezone = [
        sources._artifact(conn, tenant, f"fixture.o34-{kind}", raw)
        for kind, raw in zip(("instrument", "calendar", "timezone"), parent_bytes, strict=True)
    ]
    document, _, _ = market._market_document(
        {**context, "security_id": marks[0][0], "execution_window_id": uuid4()}, "none",
    )
    knowledge, coverage, template, header = (document[k] for k in ("knowledge", "coverage", "quotes", "header"))
    assert isinstance(knowledge, dict) and isinstance(coverage, dict) and isinstance(header, dict)
    assert isinstance(template, list) and isinstance(template[0], dict)
    window = knowledge["window"]
    assert isinstance(window, dict)
    first, last, last_known = (sources._wire_timestamp(t) for t in (start, as_of, cutoff))
    window.update(window_start=first, window_end=last_known)
    knowledge.update(as_of_at=last, cutoff_at=last_known, calendar=calendar, timezone_material=timezone)
    quote_marks = marks[1:] if mode == "missing" else marks
    quotes, records = _source_quotes(template[0], quote_marks, instrument, calendar, mode=mode)
    coverage.update(
        securities=[{"ordinal": i, "security_id": str(s)} for i, s in enumerate(sorted({item[0] for item in marks}))],
        time_ranges=[{"start": first, "end": last}],
        records=records, complete_record_count=len(records),
        complete_records_root_sha256=codec._domain_hash("DAYU_MARK_TEST_RECORDS_V1", codec._canonical(records)),
    )
    document["quotes"] = quotes
    roster: list[JsonValue] = [
        {**source, "ordinal": i, "role": role}
        for i, (source, role) in enumerate(
            ((instrument, "INSTRUMENT"), (calendar, "CALENDAR"), (timezone, "TIMEZONE_MATERIAL")),
        )
    ]
    roster_review = codec._domain_hash(
        "DAYU_OUTCOME_MARK_SOURCE_ROSTER_V1",
        codec._canonical([[row, sha256(raw).hexdigest()] for row, raw in zip(roster, parent_bytes, strict=True)]),
    )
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
        "producer": {"producer_id": str(uuid4()), **profile}, "issued_at": last_known,
        "authentication": {"kind": "EXTERNAL_ED25519", "trust_binding_sha256": "4" * 64,
                           "capability_binding_sha256": "5" * 64, "signing_key_id": "synthetic.approved",
                           "signature_base64": b64encode(bytes(64)).decode()},
        "source_refs": roster,
    })
    identity = sources._artifact(conn, tenant, market._SCHEMA, raw, content_sha=content_sha, receipt=receipt, artifact=artifact)
    # The generic source helper uses the older execution fixture clock. Valuation has an independent as-of.
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_artifacts SET created_at=:cutoff_at,sealed_at=:cutoff_at
        WHERE (tenant_id,artifact_id,artifact_version)=(:tenant_id,:artifact_id,1)
    """), {**context, "artifact_id": artifact}).rowcount == 1
    return identity, calendar, sha256(raw).hexdigest(), sha256(receipt).hexdigest(), roster_review


def _prepare_binding(conn: Connection, keys: Row, marks: Marks, *, mode: str) -> Row:
    """将合成 Q04/Q02 和独立审批预像绑定到已有 DRAFT，返回原输入键。"""
    common = dict(conn.execute(forward._COMMON, keys).mappings().one())
    assert common["snapshot_state"] == "DRAFT"
    context: Row = {**keys, **common}
    artifact, calendar, raw_sha, receipt_sha, roster_sha = _market(conn, context, marks, mode=mode)
    scope: dict[str, JsonValue] = {
        "schema_name": "investment.staged-outcome-mark-scope", "schema_version": 1,
        "corporate_actions": "REVIEWED_NONE", "fx": "IDENTITY", "currency": "USD",
        "securities": [str(item) for item in sorted({mark[0] for mark in marks})],
        "mark_times": [sources._wire_timestamp(item) for item in sorted({mark[1] for mark in marks})],
    }
    scope_bytes = codec._canonical(scope)
    identity_scope: list[JsonValue] = [
        str(common["tenant_id"]), str(common["experiment_id"]), common["experiment_version"],
        common["experiment_config_sha256"], str(common["outcome_snapshot_id"]), common["outcome_snapshot_version"],
        common["outcome_snapshot_sha256"], common["evaluation_policy_sha256"], scope,
    ]
    manifest = codec._canonical({"fixture": "native Q04 review", "artifact_id": artifact["artifact_id"]})
    q04 = {
        "market_event_snapshot_id": uuid4(), "market_event_snapshot_version": 1,
        "market_event_snapshot_sha256": codec._domain_hash("DAYU_MARK_TEST_Q04_V1", manifest),
    }
    axes = {
        "actions_sha": codec._domain_hash("DAYU_OUTCOME_MARK_REVIEWED_NO_ACTIONS_V1", codec._canonical(identity_scope)),
        "fx_sha": codec._domain_hash("DAYU_OUTCOME_MARK_IDENTITY_FX_V1", codec._canonical(identity_scope)),
    }
    params = {
        **context, **q04, **axes, "market_artifact_id": artifact["artifact_id"],
        "artifact_sha": artifact["artifact_content_sha256"], "calendar_sha": calendar["artifact_content_sha256"],
        "market_manifest": manifest,
    }
    conn.execute(text("""
        INSERT INTO dayu_platform.quant_market_event_snapshots (
            tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256,
            artifact_id,artifact_version,artifact_content_sha256,as_of_at,cutoff_at,calendar_snapshot_sha256,
            event_policy_sha256,manifest_bytes,state,row_version,created_at,sealed_at)
        VALUES (:tenant_id,:market_event_snapshot_id,:market_event_snapshot_version,:market_event_snapshot_sha256,
            CAST(:market_artifact_id AS uuid),1,:artifact_sha,:as_of_at,:cutoff_at,:calendar_sha,
            :policy_snapshot_sha256,:market_manifest,'SEALED',1,:cutoff_at,:cutoff_at)
    """), params)
    assert conn.execute(text("""
        UPDATE dayu_platform.common_outcome_snapshots
        SET calendar_snapshot_sha256=:calendar_sha,market_snapshot_sha256=:market_event_snapshot_sha256,
            corporate_action_snapshot_sha256=:actions_sha,fx_snapshot_sha256=:fx_sha,
            valuation_method='REVIEWED_OFFICIAL_CLOSE_V1'
        WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
            =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version) AND snapshot_state='DRAFT'
    """), params).rowcount == 1
    current_wire = conn.execute(text("""
        SELECT policy_bytes FROM dayu_platform.quant_policy_snapshots
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), params).scalar_one()
    policy: JsonValue = loads(current_wire)
    assert isinstance(policy, dict)
    policy.update({name: common[name] for name in forward._POLICY_NAMES})
    policy.setdefault("currency_unit", {"currency": "USD", "minor_unit_exponent": 2})
    wire = codec._canonical(policy)
    if wire != current_wire:
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:policy_bytes
            WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
                =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
        """), {**params, "policy_bytes": wire}).rowcount == 1
    return {
        **params, "policy_bytes_sha256": sha256(wire).hexdigest(), "scope_bytes": scope_bytes,
        "market_receipt_sha256": receipt_sha, "market_bytes_sha256": raw_sha,
        "market_manifest_sha256": sha256(manifest).hexdigest(), "source_roster_sha256": roster_sha,
        "review_id": uuid4(), "review_sha256": sha256(b"synthetic independent mark grid review").hexdigest(),
    }


def bind_daily_mark_grid_fixture(conn: Connection, keys: Row, *, marks: Marks) -> Row:
    """审批原 DRAFT 的合成日度网格，返回测试所需的精确市场和截点键。"""
    params = _prepare_binding(conn, keys, marks, mode="valid")
    assert isinstance(conn.execute(_REGISTER, params).scalar_one(), datetime)
    return params


def test_approved_mark_grid_uses_exact_daily_market_records_and_private_cut_scope(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """校验前置审批、日度原报价、截点后重放以及错误输入拒绝。"""
    admin, app = shadow_v6_candidate_pg
    unit, previous_draft = cuts._install_and_seed(admin)
    end = previous_draft["cost_cutoff_at"]
    security = unit["security_id"]
    assert isinstance(end, datetime) and isinstance(security, UUID)
    start = end - timedelta(days=1)
    with admin.begin() as conn:
        install_outcome_mark_grid_fixture(conn)
        v6._tenant(conn, previous_draft)
        # Replace the unused 60-second draft while retaining its native sealed CostSet.
        assert conn.execute(text("""
            DELETE FROM dayu_platform.common_outcome_snapshots
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), previous_draft).rowcount == 1
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=86400 WHERE tenant_id=:tenant_id
        """), previous_draft).rowcount == 1
        scope = {k: unit[k] for k in three._EXPERIMENT}
        policy = dict(conn.execute(cuts._POLICY, scope).mappings().one())
        cost = {k: previous_draft[k] for k in (
            "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
        )}
        draft = three._insert_draft(conn, scope, policy, cost, start, end, end)
    keys = {**draft, "tenant": unit["tenant_id"]}
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        marks = ((security, start, 137), (security, end, 154))
        for mode in ("duplicate", "missing", "late"):
            params: Row
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                params = _prepare_binding(conn, keys, marks, mode=mode)
                conn.execute(_REGISTER, params).one()
            o44._assert_rejection(invalid.value, "23514", _BAD_SOURCE)
        bound = _prepare_binding(conn, keys, marks, mode="valid")
        for change in ({"policy_bytes_sha256": "0" * 64}, {"source_roster_sha256": "0" * 64}):
            with pytest.raises(DBAPIError) as invalid, conn.begin_nested():
                conn.execute(_REGISTER, {**bound, **change}).one()
            o44._assert_rejection(invalid.value, "23514", _BAD_SOURCE)
        with conn.begin_nested() as invalid_axis:
            assert conn.execute(text("""
                UPDATE dayu_platform.common_outcome_snapshots SET fx_snapshot_sha256=repeat('f',64)
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys).rowcount == 1
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                conn.execute(_REGISTER, bound).one()
            o44._assert_rejection(rejected.value, "23514", "OUTCOME_MARK_GRID_AXIS_AUTHORITY_UNAVAILABLE")
            invalid_axis.rollback()
        assert isinstance(conn.execute(_REGISTER, bound).scalar_one(), datetime)
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.execute(text(f"UPDATE {_TABLE} SET review_sha256=repeat('f',64)")).all()
        o44._assert_rejection(denied.value, "55000", "SHADOW_REQUEST_IMMUTABLE")

    v6._assert_rejected(app, _READ, keys, "42501", "permission denied for function _read_approved_outcome_mark_grid_v1")
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as draft, conn.begin_nested():
            conn.execute(_READ, keys).all()
        o44._assert_rejection(draft.value, "23514", "OUTCOME_MARK_GRID_BOUNDARY_INVALID")
        conn.exec_driver_sql("RESET ROLE")
        assert len(cuts.owner_cut_rows(conn, keys)) == 3
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        original = conn.execute(_READ, keys).all()
        assert [tuple(row[:6]) for row in original] == [
            (i, security, at, Decimal(price), "USD", i) for i, (_, at, price) in enumerate(marks)
        ]
        assert len({row.mark_grid_sha256 for row in original}) == 1
        assert len({row.raw_sha256 for row in original}) == 2
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_READ, keys).all() == original
        with pytest.raises(DBAPIError) as wrong, conn.begin_nested():
            conn.execute(_READ, {**keys, "outcome_snapshot_sha256": "0" * 64}).all()
        o44._assert_rejection(wrong.value, "23514", "OUTCOME_MARK_GRID_BOUNDARY_INVALID")
