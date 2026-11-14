"""验证退休 0007 原像和冻结 0008 新建候选表之间的同根事务边界。"""

from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _receipt_slots, read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt, capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_installed_receipt import _integer, _record, _records
from dayu.investment.storage.migrations._f0_retained_0007 import _REMOVED, _TARGET, read_f0_retained_0007
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import AuthorityReceipt
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_R_BINDINGS = frozenset(("attempt_sha256", "sources_at_retirement", "boundary_0008"))


def _retired_0007(retired: AuthorityReceipt) -> tuple[bytes, bytes]:
    """读取已锚定的 R 的 0007 原像和 0008 边界。"""
    fields = _record(loads(retired.after_catalog))
    boundary = canonical_json_bytes(_record(fields.get("boundary_0008")))
    if (
        retired.node != "R" or fields.get("resolved_target") != _TARGET
        or fields.get("boundary_0008_sha256") != sha256(boundary).hexdigest()
        or not _R_BINDINGS <= fields.keys()
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return canonical_json_bytes({key: value for key, value in fields.items() if key not in _R_BINDINGS}), boundary


def read_f0_reup_start(
    connection: Connection, lock: MigrationLockWitness, carrier: CarrierIdentity, retired: AuthorityReceipt,
) -> bytes:
    """在任何 0008 DDL 前核对实际退休目录、原回执及全部 ARC 槽。"""
    start, boundary = _retired_0007(retired)
    arc = read_f0_retired_arc(connection, lock, carrier, expected_head=_TARGET)
    if arc.receipt_id != retired.receipt_id or read_f0_retained_0007(connection, lock, boundary) != start:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return start


def _candidate_projection(table: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], set[int]]:
    """提取候选表定义和由该表新建的 OID，保留父表、父索引与原 guard 的 OID。"""
    fresh = {_integer(table["relation_oid"]), _integer(table["rowtype_oid"])}
    definition = {key: value for key, value in table.items() if key not in {"relation_oid", "rowtype_oid"}}
    for key in ("constraints", "indexes", "policies", "triggers"):
        normalized: list[JsonValue] = []
        for item in _records(table[key]):
            fresh.add(_integer(item["oid"]))
            row = {name: value for name, value in item.items() if name != "oid"}
            if key == "constraints":
                if row["kind"] in ("u", "p"):
                    row.pop("index_oid")
                triggers = row.pop("ri_trigger_oids")
                if not isinstance(triggers, list):
                    raise PlatformMigrationAdmissionError(_CONFLICT)
                fresh.update(_integer(oid) for oid in triggers)
                row["ri_trigger_count"] = len(triggers)
            normalized.append(row)
        definition[key] = normalized
    return definition, fresh


def assert_f0_reup_bridge(
    start_catalog: bytes, baseline_catalog: bytes, retired: AuthorityReceipt,
) -> None:
    """证明 0008 仅由已核 0007 恢复一张新物理表，保留原定义和其余身份。"""
    start, boundary = _retired_0007(retired)
    if start != start_catalog:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    actual = _record(loads(baseline_catalog))
    original = _record(loads(boundary))
    rows = _records(actual["relations"])
    old, = (row for row in _records(original["relations"]) if row["name"] == _REMOVED)
    new, = (row for row in rows if row["name"] == _REMOVED)
    old_definition, old_oids = _candidate_projection(old)
    new_definition, new_oids = _candidate_projection(new)
    projected = {
        **actual,
        "relations": [row for row in rows if row["name"] != _REMOVED],
        "version": {**_record(actual["version"]), "head": _TARGET},
        "resolved_target": _TARGET,
        "boundary_0008_sha256": sha256(boundary).hexdigest(),
    }
    if (
        _record(actual["version"]).get("head") != _PREDECESSOR
        or canonical_json_bytes(projected) != start
        or old_definition != new_definition or len(old_oids) != len(new_oids) or not old_oids.isdisjoint(new_oids)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)


def capture_f0_reup_bridge(
    connection: Connection, lock: MigrationLockWitness, start_catalog: bytes, retired: AuthorityReceipt,
) -> F0BaselineReceipt:
    """在冻结 0008 版本 CAS 后读取新 B，并以原 0007 和 R 核验。"""
    baseline = capture_f0_baseline_receipt(connection, lock, retired_arc=_receipt_slots(start_catalog))
    assert_f0_reup_bridge(start_catalog, baseline.catalog_bytes, retired)
    return baseline
