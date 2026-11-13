"""在独占 PG16 验证 Q02 至 Q08 的组合存储边界。"""

from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_snapshot_storage_guards import (
    _ARTIFACT_BYTES,
    _RECEIPT_BYTES,
    _TABLES,
    _TIMESTAMP,
    _insert,
    _rows,
    _seal,
    _set_tenant,
    snapshot_guard_pg as snapshot_guard_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_SCHEMA = "dayu_platform"
_ARTIFACT = "quant_artifacts"
_BUNDLE = "quant_evidence_bundles"
_ITEM = "quant_evidence_bundle_items"
_RELATIONS = (_ARTIFACT, *(table.name for table in _TABLES), _BUNDLE, _ITEM)
_FIXTURE = Path(__file__).with_name("fixtures") / "q02_q08_chain"
_SQL_FILES = (
    ("p1-q07-q08.sql", "1f0ba1126bac05004c18e6ef804c69f04f22fcc70b0f2157a7a175ce7def3f50"),
    ("q02.sql", "88542995393b01315581fa4c4456cd9576c2ac507825c46913c6635718a49734"),
    ("q07.sql", "00ffc305794840d4d7a61ee14b7c94d2ca7f973f6e2804465400765b445b3e40"),
    ("q08.sql", "cf0d3c63d0a0974b229b5c487b9590cf639a5ab10e4c5e1a24bcc2756365431d"),
)
_ARTIFACT_KEY = "tenant_id = :tenant AND artifact_id = :artifact AND artifact_version = 1"
_BUNDLE_KEY = "tenant_id = :tenant AND evidence_bundle_id = :bundle AND evidence_bundle_version = 1"
_MANIFEST = b"synthetic combined source guard chain"
_BUNDLE_SHA = sha256(_MANIFEST).hexdigest()


def _organization(connection: Connection, tenant: UUID) -> None:
    """参数为连接及测试租户。创建隔离组织，失败时传播数据库错误。"""
    connection.execute(
        text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:tenant, :slug, 'Combined source guard fixture', 'active')
        """),
        {"tenant": tenant, "slug": f"source-guard-{tenant.hex}"},
    )


def _create_sealed_artifact(connection: Connection, tenant: UUID, artifact: UUID, content: bytes) -> str:
    """参数为连接、租户、工件和合成内容。返回经守卫封存的摘要，数据库失败时传播。"""
    digest = sha256(content).hexdigest()
    _insert(
        connection,
        _ARTIFACT,
        {
            "tenant_id": tenant,
            "artifact_id": artifact,
            "artifact_version": 1,
            "artifact_content_sha256": digest,
            "schema_name": "fixture.artifact",
            "schema_version": 1,
            "media_type": "application/octet-stream",
            "content_mode": "INLINE",
            "inline_bytes": content,
            "resource_reference_bytes": None,
            "producer_receipt_schema_name": "fixture.receipt",
            "producer_receipt_schema_version": 1,
            "producer_receipt_bytes": _RECEIPT_BYTES,
            "producer_receipt_sha256": sha256(_RECEIPT_BYTES).hexdigest(),
            "state": "CREATED",
            "row_version": 0,
            "created_at": _TIMESTAMP,
            "sealed_at": None,
        },
    )
    key = {"tenant": tenant, "artifact": artifact, "stamp": _TIMESTAMP}
    verified = connection.execute(text(f"""
        UPDATE dayu_platform.quant_artifacts SET state = 'VERIFIED', row_version = 1
        WHERE {_ARTIFACT_KEY}
        RETURNING state, row_version, sealed_at
    """), key).one()
    assert tuple(verified) == ("VERIFIED", 1, None)
    sealed = connection.execute(text(f"""
        UPDATE dayu_platform.quant_artifacts
        SET state = 'SEALED', row_version = 2, sealed_at = :stamp
        WHERE {_ARTIFACT_KEY}
        RETURNING state, row_version, artifact_content_sha256, sealed_at
    """), key).one()
    assert tuple(sealed) == ("SEALED", 2, digest, _TIMESTAMP)
    return digest


def _insert_item(
    connection: Connection,
    tenant: UUID,
    artifact: UUID,
    artifact_sha: str,
    bundle: UUID,
    ordinal: int,
) -> None:
    """参数为连接和完整合成父键。写入一项，数据库拒绝时传播异常。"""
    extraction = f"synthetic-field-{ordinal}".encode("ascii")
    connection.execute(text("""
        INSERT INTO dayu_platform.quant_evidence_bundle_items (
            tenant_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256, item_ordinal,
            artifact_id, artifact_version, artifact_content_sha256, extraction_identity_bytes,
            extraction_identity_sha256, evidence_at, item_sha256, created_at
        ) VALUES (
            :tenant, :bundle, 1, :bundle_sha, :ordinal, :artifact, 1, :artifact_sha, :extraction,
            :extraction_sha, :stamp, :item_sha, :stamp
        )
    """), {
        "tenant": tenant,
        "bundle": bundle,
        "bundle_sha": _BUNDLE_SHA,
        "ordinal": ordinal,
        "artifact": artifact,
        "artifact_sha": artifact_sha,
        "extraction": extraction,
        "extraction_sha": sha256(extraction).hexdigest(),
        "stamp": _TIMESTAMP,
        "item_sha": sha256(b"item:" + extraction).hexdigest(),
    })


def _materialize_chain(
    connection: Connection,
    tenant: UUID,
    artifact: UUID,
    bundle: UUID,
    *,
    foreign_artifact_sha: str | None = None,
) -> tuple[dict[str, SqlScalar], ...]:
    """参数为连接、合成根键和可选混接摘要。封存组合链路并返回快照键，数据库失败时传播。"""
    _set_tenant(connection, tenant)
    digest = _create_sealed_artifact(connection, tenant, artifact, _ARTIFACT_BYTES)
    rows = _rows(tenant, artifact)
    for table, row in zip(_TABLES, rows, strict=True):
        _insert(connection, table.name, row)
        _seal(connection, table, row)
    connection.execute(text("""
        INSERT INTO dayu_platform.quant_evidence_bundles (
            tenant_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256,
            expected_item_count, manifest_bytes, state, row_version, created_at, sealed_at
        ) VALUES (:tenant, :bundle, 1, :bundle_sha, :count, :manifest, 'DRAFT', 0, :stamp, NULL)
    """), {
        "tenant": tenant,
        "bundle": bundle,
        "bundle_sha": _BUNDLE_SHA,
        "count": 1 if foreign_artifact_sha is None else 2,
        "manifest": _MANIFEST,
        "stamp": _TIMESTAMP,
    })
    _insert_item(connection, tenant, artifact, digest, bundle, 0)
    if foreign_artifact_sha is not None:
        _insert_item(connection, tenant, artifact, foreign_artifact_sha, bundle, 1)
    sealed = connection.execute(text(f"""
        UPDATE dayu_platform.quant_evidence_bundles
        SET state = 'SEALED', row_version = 1, sealed_at = :stamp
        WHERE {_BUNDLE_KEY}
        RETURNING state, row_version, evidence_bundle_sha256
    """), {"tenant": tenant, "bundle": bundle, "stamp": _TIMESTAMP}).one()
    assert tuple(sealed) == ("SEALED", 1, _BUNDLE_SHA)
    return rows


def _assert_committed_lineage(
    engine: Engine, tenant: UUID, artifact: UUID, bundle: UUID, rows: tuple[dict[str, SqlScalar], ...],
) -> None:
    """参数为隔离引擎与成功链路键。独立连接核验每条完整边及封存版本，失配时抛断言。"""
    with engine.connect() as connection:
        actual = connection.execute(text("""
            SELECT q2.row_version, q3.row_version, q4.row_version, q5.row_version,
                   q6.row_version, q7.row_version, q8.item_ordinal
            FROM dayu_platform.quant_artifacts AS q2
            JOIN dayu_platform.quant_data_snapshots AS q3 USING (
                tenant_id, artifact_id, artifact_version, artifact_content_sha256
            )
            JOIN dayu_platform.quant_market_event_snapshots AS q4 USING (
                tenant_id, artifact_id, artifact_version, artifact_content_sha256
            )
            JOIN dayu_platform.quant_input_snapshots AS q5 USING (
                tenant_id, data_snapshot_id, data_snapshot_version, data_snapshot_sha256,
                market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256
            )
            JOIN dayu_platform.quant_valuation_snapshots AS q6 USING (
                tenant_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256,
                market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256
            )
            JOIN dayu_platform.quant_evidence_bundle_items AS q8 USING (
                tenant_id, artifact_id, artifact_version, artifact_content_sha256
            )
            JOIN dayu_platform.quant_evidence_bundles AS q7 USING (
                tenant_id, evidence_bundle_id, evidence_bundle_version, evidence_bundle_sha256
            )
            WHERE q2.tenant_id = :tenant AND q2.artifact_id = :artifact
              AND q2.artifact_version = 1 AND q2.artifact_content_sha256 = :artifact_sha
              AND q7.evidence_bundle_id = :bundle AND q7.evidence_bundle_version = 1
              AND q7.evidence_bundle_sha256 = :bundle_sha AND q7.expected_item_count = 1
              AND q3.data_snapshot_id = :data AND q4.market_event_snapshot_id = :market
              AND q5.input_snapshot_id = :input AND q6.valuation_snapshot_id = :valuation
              AND q2.state = 'SEALED' AND q3.state = 'SEALED' AND q4.state = 'SEALED'
              AND q5.state = 'SEALED' AND q6.state = 'SEALED' AND q7.state = 'SEALED'
        """), {
            "tenant": tenant,
            "artifact": artifact,
            "artifact_sha": sha256(_ARTIFACT_BYTES).hexdigest(),
            "bundle": bundle,
            "bundle_sha": _BUNDLE_SHA,
            "data": rows[0]["data_snapshot_id"],
            "market": rows[1]["market_event_snapshot_id"],
            "input": rows[2]["input_snapshot_id"],
            "valuation": rows[3]["valuation_snapshot_id"],
        }).one()
        assert tuple(actual) == (2, 1, 1, 1, 1, 1, 0)


def test_original_source_guards_compose_and_rollback_cross_tenant_artifact(
    snapshot_guard_pg: tuple[PlatformCluster, Engine],
) -> None:
    """参数为独占 PG16 夹具。验证组合提交和末端混接后的全回滚，失配时抛断言。"""
    _, engine = snapshot_guard_pg
    tenant, rejected_tenant, other = uuid4(), uuid4(), uuid4()
    artifact, bundle, rejected_bundle = uuid4(), uuid4(), uuid4()
    with engine.begin() as connection:
        for name, expected in _SQL_FILES:
            content = (_FIXTURE / name).read_bytes()
            assert sha256(content).hexdigest() == expected
            connection.exec_driver_sql(content.decode("utf-8"), execution_options={"no_parameters": True})
        for owner in (tenant, rejected_tenant, other):
            _organization(connection, owner)
        _set_tenant(connection, other)
        foreign_sha = _create_sealed_artifact(connection, other, artifact, b"other tenant bytes")
    with engine.begin() as connection:
        rows = _materialize_chain(connection, tenant, artifact, bundle)
    _assert_committed_lineage(engine, tenant, artifact, bundle, rows)

    with pytest.raises(DBAPIError) as failure, engine.begin() as connection:
        _materialize_chain(connection, rejected_tenant, artifact, rejected_bundle, foreign_artifact_sha=foreign_sha)
    error = failure.value.orig
    assert isinstance(error, ForeignKeyViolation)
    assert (error.sqlstate, error.diag.constraint_name) == ("23503", "fk_evidence_item_artifact")

    with engine.connect() as connection:
        for relation in _RELATIONS:
            query = text(f"SELECT count(*) FROM {_SCHEMA}.{relation} WHERE tenant_id = :tenant")
            assert connection.execute(query, {"tenant": rejected_tenant}).scalar_one() == 0
        assert connection.execute(text(f"""
            SELECT artifact_content_sha256, state, row_version
            FROM dayu_platform.quant_artifacts WHERE {_ARTIFACT_KEY}
        """), {"tenant": other, "artifact": artifact}).one() == (foreign_sha, "SEALED", 2)
    _assert_committed_lineage(engine, tenant, artifact, bundle, rows)
