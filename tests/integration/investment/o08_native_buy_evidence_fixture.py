"""在首次 Q12 之前用原 Q07/Q08 守卫封存单项合成评估证据。"""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.o28_research_parent import Row

_GUARDS = Path(__file__).with_name("fixtures") / "q02_q08_chain"
_PINS = (
    ("q07.sql", "00ffc305794840d4d7a61ee14b7c94d2ca7f973f6e2804465400765b445b3e40"),
    ("q08.sql", "cf0d3c63d0a0974b229b5c487b9590cf639a5ab10e4c5e1a24bcc2756365431d"),
)
_BUNDLE_KEYS = ("tenant_id", "evidence_bundle_id", "evidence_bundle_version", "evidence_bundle_sha256")
_SOURCE_KEYS = ("artifact_id", "artifact_version", "artifact_content_sha256")
_EXTRACTION = b'{"synthetic_assessment_funding":true}'
_FUNDING = b"fixture-only funding"
_RECEIPT = b"fixture-only genesis parent"
_PK = "tenant_id=:tenant_id AND evidence_bundle_id=:evidence_bundle_id AND evidence_bundle_version=:evidence_bundle_version"
_FUNDING_SOURCE = text("""
    SELECT a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.inline_bytes,a.producer_receipt_bytes,
           a.producer_receipt_sha256
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        =(:tenant_id,:artifact_id,:artifact_version,:artifact_content_sha256)
      AND (a.schema_name,a.schema_version,a.content_mode,a.state,a.row_version)=
        ('investment.shadow-funding-snapshot',1,'INLINE','SEALED',2)
      AND (a.producer_receipt_schema_name,a.producer_receipt_schema_version)=('fixture.genesis',1)
      AND a.resource_reference_bytes IS NULL AND a.created_at=a.sealed_at
""")
_INSERT_BUNDLE = text("""
    INSERT INTO dayu_platform.quant_evidence_bundles
        (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
         expected_item_count,manifest_bytes,state,row_version,created_at,sealed_at)
    VALUES (:tenant_id,:evidence_bundle_id,:evidence_bundle_version,:evidence_bundle_sha256,
            1,:manifest_bytes,'DRAFT',0,:created_at,NULL)
""")
_INSERT_ITEM = text("""
    INSERT INTO dayu_platform.quant_evidence_bundle_items
        (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,item_ordinal,
         artifact_id,artifact_version,artifact_content_sha256,extraction_identity_bytes,extraction_identity_sha256,
         evidence_at,item_sha256,created_at)
    VALUES (:tenant_id,:evidence_bundle_id,:evidence_bundle_version,:evidence_bundle_sha256,:item_ordinal,
            :artifact_id,:artifact_version,:artifact_content_sha256,:extraction_identity_bytes,:extraction_identity_sha256,
            :evidence_at,:item_sha256,:created_at)
""")
_DRAFT_LOCK = text(f"SELECT b.* FROM dayu_platform.quant_evidence_bundles b WHERE {_PK} FOR UPDATE")
_BUNDLE_READ = text(f"""
    SELECT b.*,b.xmin::text AS physical_xmin,b.ctid::text AS physical_ctid
    FROM dayu_platform.quant_evidence_bundles b WHERE {_PK}
""")
_ITEMS_READ = text(f"""
    SELECT i.*,i.xmin::text AS physical_xmin,i.ctid::text AS physical_ctid
    FROM dayu_platform.quant_evidence_bundle_items i WHERE {_PK} ORDER BY item_ordinal
""")
_UNIT_BUNDLE = text(f"""
    SELECT {', '.join(_BUNDLE_KEYS)}
    FROM dayu_platform.quant_experiment_units
    WHERE {" AND ".join(f"{key}=:{key}" for key in phase._UNIT_KEY)}
""")
_SEAL = text(f"""
    UPDATE dayu_platform.quant_evidence_bundles
    SET state='SEALED',row_version=1,sealed_at=:created_at
    WHERE {_PK}
      AND evidence_bundle_sha256=:evidence_bundle_sha256 AND state='DRAFT' AND row_version=0 AND sealed_at IS NULL
      AND expected_item_count=1 AND manifest_bytes=:manifest_bytes
    RETURNING *
""")
_CHANGE_BUNDLE = text(f"""
    UPDATE dayu_platform.quant_evidence_bundles SET expected_item_count=2 WHERE {_PK}
""")
_CHANGE_ITEM = text(f"""
    UPDATE dayu_platform.quant_evidence_bundle_items SET item_sha256=item_sha256 WHERE {_PK} AND item_ordinal=0
""")


@dataclass(frozen=True, slots=True)
class NativeBuyEvidenceState:
    """包含两条原生行和各自物理版本，可从独立事务核对未被重写。"""

    bundle: Row
    item: Row
    bundle_physical: tuple[str, str]
    item_physical: tuple[str, str]


def install_native_buy_evidence_guards(conn: Connection) -> None:
    """从固定原语句安装 Q07 存储及 Q08 父阶段和不可变守卫。"""
    for name, digest in _PINS:
        conn.exec_driver_sql(codec._pinned(_GUARDS / name, digest).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql("""
        ALTER TABLE dayu_platform.quant_evidence_bundles ENABLE ALWAYS TRIGGER tr_q007_storage_v1;
        ALTER TABLE dayu_platform.quant_evidence_bundle_items ENABLE ALWAYS TRIGGER tr_q008_parent_phase_v1;
        ALTER TABLE dayu_platform.quant_evidence_bundle_items ENABLE ALWAYS TRIGGER tr_q008_storage_v1;
    """, execution_options=archive._NO_PARAMETERS)


def _funding_identity(funding: Row) -> Row:
    """从真实 Q0 前置资金行提取原生 Q02 三元键。"""
    return {key: funding[f"funding_{key}"] for key in _SOURCE_KEYS}


def _read_funding(conn: Connection, tenant: UUID, identity: Row) -> Row:
    """核对单个明确的合成资金内容和回执，杜绝把它当作 M1 捕获来源。"""
    actual = dict(conn.execute(_FUNDING_SOURCE, {"tenant_id": tenant, **identity}).mappings().one())
    assert actual["inline_bytes"] == _FUNDING and actual["producer_receipt_bytes"] == _RECEIPT
    assert actual["artifact_content_sha256"] == sha256(_FUNDING).hexdigest()
    assert actual["producer_receipt_sha256"] == sha256(_RECEIPT).hexdigest()
    return {key: actual[key] for key in _SOURCE_KEYS}


def _plan(tenant: UUID, bundle_id: UUID, artifact: Row, stamp: datetime) -> tuple[Row, Row]:
    """从有序单项清单推导合成封套和实际 Q08，不使用 M1 域或身份。"""
    assert stamp.tzinfo is not None and stamp.utcoffset() is not None
    stamp = stamp.astimezone(timezone.utc)
    base: Row = {"tenant_id": tenant, "evidence_bundle_id": bundle_id, "evidence_bundle_version": 1}
    artifact_version, artifact_sha = artifact["artifact_version"], artifact["artifact_content_sha256"]
    assert type(artifact_version) is int and isinstance(artifact_sha, str)
    extraction_sha = sha256(_EXTRACTION).hexdigest()
    item_frame = {
        "artifact_id": str(artifact["artifact_id"]), "artifact_version": artifact_version,
        "artifact_content_sha256": artifact_sha, "item_ordinal": 0,
        "extraction_identity_sha256": extraction_sha, "evidence_at": stamp.isoformat(timespec="microseconds"),
    }
    item_sha = sha256(codec._canonical([
        "synthetic native BUY assessment item v1", str(tenant), str(bundle_id), 1, item_frame,
    ])).hexdigest()
    manifest = codec._canonical({
        "schema": "fixture.native-buy-assessment-evidence", "version": 1,
        "tenant_id": str(tenant), "evidence_bundle_id": str(bundle_id), "evidence_bundle_version": 1,
        "items": [{**item_frame, "item_sha256": item_sha}],
    })
    keys: Row = {**base, "evidence_bundle_sha256": sha256(manifest).hexdigest()}
    return (
        {**keys, "expected_item_count": 1, "manifest_bytes": manifest, "state": "DRAFT",
         "row_version": 0, "created_at": stamp, "sealed_at": None},
        {**keys, **artifact, "item_ordinal": 0, "extraction_identity_bytes": _EXTRACTION,
         "extraction_identity_sha256": extraction_sha, "evidence_at": stamp, "item_sha256": item_sha,
         "created_at": stamp},
    )


def _physical(row: Row) -> tuple[str, str]:
    """从实际行移除两个观察字段，并返回其物理版本。"""
    xmin, ctid = row.pop("physical_xmin"), row.pop("physical_ctid")
    assert isinstance(xmin, str) and isinstance(ctid, str)
    return xmin, ctid


def _read_items(conn: Connection, scope: Row) -> list[Row]:
    """以父主键枚举完整成员，不过滤预期摘要或截断多余项。"""
    return [dict(row) for row in conn.execute(_ITEMS_READ, scope).mappings()]


def read_native_buy_evidence_physical(conn: Connection, scope: Row) -> NativeBuyEvidenceState:
    """回读指定 Q07/Q08 的精确来源、清单字节和物理版本，任何失配均拒绝。"""
    bundle = dict(conn.execute(_BUNDLE_READ, scope).mappings().one())
    items = _read_items(conn, scope)
    assert len(items) == 1
    item = items[0]
    assert all(bundle[key] == item[key] == scope[key] for key in _BUNDLE_KEYS)
    bundle_physical, item_physical = _physical(bundle), _physical(item)
    tenant, bundle_id, stamp = bundle["tenant_id"], bundle["evidence_bundle_id"], bundle["created_at"]
    assert isinstance(tenant, UUID) and isinstance(bundle_id, UUID) and isinstance(stamp, datetime)
    artifact = _read_funding(conn, tenant, {key: item[key] for key in _SOURCE_KEYS})
    draft, expected_item = _plan(tenant, bundle_id, artifact, stamp)
    assert bundle == {**draft, "state": "SEALED", "row_version": 1, "sealed_at": stamp}
    assert item == expected_item
    return NativeBuyEvidenceState(bundle, item, bundle_physical, item_physical)


def seal_native_buy_evidence_fixture(conn: Connection, tenant: UUID, funding: Row, stamp: datetime) -> Row:
    """写 Q07 草稿，锁精确父键，写并回读 Q08 后执行原守卫保护的封存 CAS。"""
    artifact = _read_funding(conn, tenant, _funding_identity(funding))
    draft, item = _plan(tenant, uuid4(), artifact, stamp)
    keys = {key: draft[key] for key in _BUNDLE_KEYS}
    assert conn.execute(_INSERT_BUNDLE, draft).rowcount == 1
    assert dict(conn.execute(_DRAFT_LOCK, keys).mappings().one()) == draft
    assert _read_items(conn, keys) == []
    assert conn.execute(_INSERT_ITEM, item).rowcount == 1
    members = _read_items(conn, keys)
    assert len(members) == 1
    _physical(members[0])
    assert members == [item]
    sealed = dict(conn.execute(_SEAL, draft).mappings().one())
    actual = read_native_buy_evidence_physical(conn, keys)
    assert actual.bundle == sealed and actual.item == item
    return keys


def read_native_buy_evidence_fixture(conn: Connection, portfolio: Row, scope: Row) -> None:
    """替代后写合成来源回调，只验证同单元 Q07/Q08 和 Q0 资金父键。"""
    snapshot = read_native_buy_unit_evidence(conn, scope)
    assert portfolio["tenant_id"] == scope["tenant_id"]
    assert {key: snapshot.item[key] for key in _SOURCE_KEYS} == _funding_identity(portfolio)


def read_native_buy_unit_evidence(conn: Connection, scope: Row) -> NativeBuyEvidenceState:
    """按事务与完整单元键从实际 Q12 取得封存证据。定位或来源失配时抛异常。"""
    keys = dict(conn.execute(_UNIT_BUNDLE, scope).mappings().one())
    return read_native_buy_evidence_physical(conn, keys)


def assert_native_buy_evidence_immutable(conn: Connection, scope: Row) -> None:
    """用受原守卫限制的保存点验证封存后改父、追加子或重写子均被拒绝。"""
    before = read_native_buy_evidence_physical(conn, scope)
    extra_extraction = b'{"synthetic_assessment_funding":false}'
    extra = {
        **before.item, "item_ordinal": 1, "extraction_identity_bytes": extra_extraction,
        "extraction_identity_sha256": sha256(extra_extraction).hexdigest(),
        "item_sha256": sha256(b"synthetic appended evidence item").hexdigest(),
    }
    for statement, params, reason in (
        (_CHANGE_BUNDLE, scope, "QUANT_STORAGE_PROFILE_VIOLATION"),
        (_INSERT_ITEM, extra, "QUANT_PARENT_PHASE_INVALID"),
        (_CHANGE_ITEM, scope, "QUANT_STORAGE_PROFILE_VIOLATION"),
    ):
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(statement, params)
        error = rejected.value.orig
        assert isinstance(error, CheckViolation) and error.diag.message_primary == reason
    assert read_native_buy_evidence_physical(conn, scope) == before
