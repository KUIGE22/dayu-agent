"""为隔离 O16 夹具在首次 Q12 之前按原守卫封存 Q04、Q05 和 Q07/Q08。"""

from datetime import datetime
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_snapshot_storage_guards as snapshots
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _canonical, _domain_hash


def _members(row: Row, names: tuple[str, ...]) -> list[JsonValue]:
    """按列清单返回快照或工件键，非标量键抛异常。"""
    result: list[JsonValue] = []
    for name in names:
        value = row[name]
        assert isinstance(value, (UUID, str, int))
        result.append(str(value) if isinstance(value, UUID) else value)
    return result


def seal_o16_unit_snapshot(conn: Connection, table: str, prefix: str, row: Row, manifest: JsonValue) -> Row:
    """经固定 Q04/Q05 原触发器封存规范来源，返回持久物理行。形状或数据库校验失败时抛异常。"""
    assert (table, prefix) in (("quant_market_event_snapshots", "market_event_snapshot"), ("quant_input_snapshots", "input_snapshot"))
    raw = _canonical(manifest)
    digest = _domain_hash("DAYU_STAGED_O16_UNIT_SNAPSHOT_V1", raw)
    stamped = {**row, "manifest_bytes": raw}
    snapshots._insert(conn, table, {**stamped, "state": "DRAFT", "row_version": 0, "sealed_at": None})
    return dict(conn.execute(text(f"""
        UPDATE dayu_platform.{table}
        SET {prefix}_sha256=:digest,state='SEALED',row_version=1,sealed_at=:sealed_at
        WHERE (tenant_id,{prefix}_id,{prefix}_version,{prefix}_sha256)
            =(:tenant_id,:{prefix}_id,:{prefix}_version,:{prefix}_sha256)
          AND state='DRAFT' AND row_version=0
        RETURNING *
    """), {**stamped, "digest": digest}).mappings().one())


def seal_o16_prior_close_evidence(conn: Connection, tenant: UUID, security: UUID, source: Row, stamp: datetime) -> Row:
    """经 Q07/Q08 原阶段守卫封存实际 Q03 报价工件引用，返回证据包键。失配时抛异常。"""
    bundle = uuid4()
    asset_keys = ("artifact_id", "artifact_version", "artifact_content_sha256")
    asset = _members(source, asset_keys)
    extraction = _canonical({"schema_name": "investment.staged-o16-prior-close-evidence", "schema_version": 1,
                             "security_id": str(security), "market_artifact": asset,
                             "purpose": "OFFICIAL_UNADJUSTED_CLOSE"})
    extraction_sha = sha256(extraction).hexdigest()
    item_sha = _domain_hash("DAYU_STAGED_O16_UNIT_EVIDENCE_ITEM_V1",
                            _canonical([str(tenant), str(bundle), 1, 0, asset, extraction_sha]))
    manifest = _canonical({"schema_name": "investment.staged-o16-unit-evidence-bundle", "schema_version": 1,
                            "tenant_id": str(tenant), "evidence_bundle_id": str(bundle), "evidence_bundle_version": 1,
                            "items": [{"ordinal": 0, "item_sha256": item_sha}]})
    keys: Row = {"tenant_id": tenant, "evidence_bundle_id": bundle, "evidence_bundle_version": 1,
                 "evidence_bundle_sha256": _domain_hash("DAYU_STAGED_O16_UNIT_EVIDENCE_BUNDLE_V1", manifest)}
    phase._insert(conn, phase._EVIDENCE, {**keys, "expected_item_count": 1, "manifest_bytes": manifest,
                  "state": "DRAFT", "row_version": 0, "created_at": stamp})
    conn.execute(text("""
        INSERT INTO dayu_platform.quant_evidence_bundle_items
            (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,item_ordinal,
             artifact_id,artifact_version,artifact_content_sha256,extraction_identity_bytes,extraction_identity_sha256,
             evidence_at,item_sha256,created_at)
        VALUES (:tenant_id,:evidence_bundle_id,:evidence_bundle_version,:evidence_bundle_sha256,0,
                :artifact_id,:artifact_version,:artifact_content_sha256,:extraction,:extraction_sha,:stamp,:item_sha,:stamp)
    """), {**keys, **{key: source[key] for key in asset_keys}, "extraction": extraction,
            "extraction_sha": extraction_sha, "stamp": stamp, "item_sha": item_sha})
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_evidence_bundles SET state='SEALED',row_version=1,sealed_at=:stamp
        WHERE (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
            =(:tenant_id,:evidence_bundle_id,:evidence_bundle_version,:evidence_bundle_sha256)
          AND state='DRAFT' AND row_version=0
        RETURNING evidence_bundle_id
    """), {**keys, "stamp": stamp}).scalar_one() == bundle
    return keys
