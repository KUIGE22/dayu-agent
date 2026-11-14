"""核对冻结 0007 再升级中保留的 0006 目录及重建对象的物理身份。"""

from dataclasses import dataclass, field
from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _receipt_slots, read_f0_arc_slots, read_f0_retired_arc
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    F0BaselineReceipt, _assert_arc, _baseline_fields, capture_f0_baseline_receipt,
)
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR, _SEARCH_PATH, _SET_SEARCH_PATH
from dayu.investment.storage.migrations._f0_installed_receipt import _record, _records
from dayu.investment.storage.migrations._f0_retained_0006 import (
    _REMOVED_ROUTINES,
    _REMOVED_TABLES,
    _SECURITIES_KEY,
    _SHA256,
    _TARGET as _START,
    _project_relations,
    _project_routines,
    read_f0_retained_0006,
)
from dayu.investment.storage.migrations._f0_retained_0007 import _BOUNDARY_FIELDS, _REMOVED, _TARGET
from dayu.investment.storage.migrations._f0_reup_0007 import _candidate_projection
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import AuthorityReceipt
from dayu.investment.storage.migrations._migration_authority_roles import assert_migration_authority_roles_absent
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_MAX_OID = 2**32 - 1


def _oid(value: JsonValue, *, zero: bool = False) -> int:
    """读取 PostgreSQL OID，只有引用字段可使用零哨兵。"""
    if type(value) is not int or not int(not zero) <= value <= _MAX_OID:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


@dataclass(slots=True)
class _OidMap:
    """单个 PostgreSQL 目录中的旧、新对象标识。"""

    retained: set[int] = field(default_factory=set)
    recreated: dict[int, int] = field(default_factory=dict)
    new: set[int] = field(default_factory=set)

    def bind(self, old: JsonValue, current: JsonValue, *, recreated: bool) -> None:
        """只允许原迁移重建的对象取得本目录中未使用的新身份。"""
        before, after = _oid(old), _oid(current)
        if recreated:
            if (
                before == after
                or before in self.retained
                or before in self.recreated
                or before in self.new
                or after in self.retained
                or after in self.recreated
                or after in self.new
            ):
                raise PlatformMigrationAdmissionError(_CONFLICT)
            self.recreated[before] = after
            self.new.add(after)
        elif before != after or before in self.retained or before in self.recreated or before in self.new:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        else:
            self.retained.add(before)

    def resolve(self, value: JsonValue) -> int:
        """保留稳定引用与零哨兵，解析指向本次重建对象的引用。"""
        before = _oid(value, zero=True)
        if before != 0 and before not in self.retained and before not in self.recreated:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return self.recreated.get(before, before)


@dataclass(slots=True)
class _CatalogOids:
    """以物理系统目录区分 OID，保留目录之间合法的同号对象。"""

    relations: _OidMap = field(default_factory=_OidMap)
    types: _OidMap = field(default_factory=_OidMap)
    constraints: _OidMap = field(default_factory=_OidMap)
    policies: _OidMap = field(default_factory=_OidMap)
    triggers: _OidMap = field(default_factory=_OidMap)
    routines: _OidMap = field(default_factory=_OidMap)


def _boundary(raw: bytes) -> dict[str, JsonValue]:
    """解析从实际 0007 已核读出的规范目录。"""
    value = _record(loads(raw))
    digest = value.get("boundary_0008_sha256")
    if (
        value.keys() != _BOUNDARY_FIELDS | {"resolved_target", "boundary_0008_sha256"}
        or value["resolved_target"] != _TARGET
        or _record(value["version"])["head"] != _TARGET
        or type(digest) is not str
        or _SHA256.fullmatch(digest) is None
        or canonical_json_bytes(value) != raw
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _project_start(boundary: dict[str, JsonValue], raw: bytes) -> bytes:
    """通过冻结 0007 逆投影得到唯一的 0006 目录。"""
    relations: list[JsonValue] = [*_project_relations(_records(boundary["relations"])).values()]
    _, routines = _project_routines(_records(boundary["routines"]))
    retained_routines: list[JsonValue] = [*routines]
    return canonical_json_bytes(
        {
            **boundary,
            "relations": relations,
            "routines": retained_routines,
            "version": {**_record(boundary["version"]), "head": _START},
            "boundary_0007_sha256": sha256(raw).hexdigest(),
            "resolved_target": _START,
        }
    )


def _paired_rows(
    old: JsonValue,
    current: JsonValue,
    *,
    identity: tuple[str, ...] = ("name",),
) -> list[tuple[dict[str, JsonValue], dict[str, JsonValue]]]:
    """按已核目录的固定顺序对齐对象名或例程签名。"""
    old_rows, current_rows = _records(old), _records(current)
    if len(old_rows) != len(current_rows):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    pairs = list(zip(old_rows, current_rows, strict=True))
    if any(any(before[key] != after[key] for key in identity) for before, after in pairs):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return pairs


def _bind_relation_oids(
    oids: _CatalogOids,
    old: dict[str, JsonValue],
    current: dict[str, JsonValue],
) -> None:
    """绑定表、索引和触发器等原生物理身份，只开放原 0007 创建的对象。"""
    name = old["name"]
    recreated = name in _REMOVED_TABLES
    oids.relations.bind(old["relation_oid"], current["relation_oid"], recreated=recreated)
    oids.types.bind(old["rowtype_oid"], current["rowtype_oid"], recreated=recreated)
    for group, identities in (
        ("constraints", oids.constraints),
        ("indexes", oids.relations),
        ("policies", oids.policies),
        ("triggers", oids.triggers),
    ):
        for before, after in _paired_rows(old[group], current[group]):
            identities.bind(
                before["oid"],
                after["oid"],
                recreated=recreated or (name == "securities" and before["name"] == _SECURITIES_KEY),
            )
            if group == "constraints":
                prior, actual = before["ri_trigger_oids"], after["ri_trigger_oids"]
                if not isinstance(prior, list) or not isinstance(actual, list) or len(prior) != len(actual):
                    raise PlatformMigrationAdmissionError(_CONFLICT)
                for old_trigger, new_trigger in zip(prior, actual, strict=True):
                    oids.triggers.bind(old_trigger, new_trigger, recreated=recreated)


def _mapped_relation(table: dict[str, JsonValue], oids: _CatalogOids) -> dict[str, JsonValue]:
    """用新 OID 重新编码旧目录，同时保留其他字段的原字节。"""
    constraints: list[JsonValue] = []
    for constraint in _records(table["constraints"]):
        ri = constraint["ri_trigger_oids"]
        if not isinstance(ri, list):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        constraints.append(
            {
                **constraint,
                "oid": oids.constraints.resolve(constraint["oid"]),
                "referenced_relation_oid": oids.relations.resolve(constraint["referenced_relation_oid"]),
                "index_oid": oids.relations.resolve(constraint["index_oid"]),
                "ri_trigger_oids": [oids.triggers.resolve(item) for item in ri],
            }
        )
    indexes: list[JsonValue] = [
        {**item, "oid": oids.relations.resolve(item["oid"])} for item in _records(table["indexes"])
    ]
    policies: list[JsonValue] = [
        {**item, "oid": oids.policies.resolve(item["oid"])} for item in _records(table["policies"])
    ]
    triggers: list[JsonValue] = [
        {**item, "oid": oids.triggers.resolve(item["oid"]), "routine_oid": oids.routines.resolve(item["routine_oid"])}
        for item in _records(table["triggers"])
    ]
    return {
        **table,
        "relation_oid": oids.relations.resolve(table["relation_oid"]),
        "rowtype_oid": oids.types.resolve(table["rowtype_oid"]),
        "constraints": constraints,
        "indexes": indexes,
        "policies": policies,
        "triggers": triggers,
    }


def _evidence_oids(start_0006: bytes, prior_0007: bytes, recreated_0007: bytes) -> _CatalogOids:
    """核对可信 R 的 0006/0007 与已按冻结定义读取的实际 0007 目录。

    两份 0007 目录分别由调用方绑定至回退与再升级事务。本检查核对全部稳定
    对象身份及新建对象之间的真实引用，拒绝额外变化。
    """
    try:
        old, current = _boundary(prior_0007), _boundary(recreated_0007)
        if _project_start(old, prior_0007) != start_0006 or any(
            old[key] != current[key] for key in _BOUNDARY_FIELDS if key not in {"relations", "routines"}
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        tables = _paired_rows(old["relations"], current["relations"])
        routines = _paired_rows(old["routines"], current["routines"], identity=("name", "arguments"))
        oids = _CatalogOids()
        for before, after in routines:
            oids.routines.bind(before["oid"], after["oid"], recreated=before["name"] in _REMOVED_ROUTINES)
        for before, after in tables:
            _bind_relation_oids(oids, before, after)
        if any({**before, "oid": oids.routines.resolve(before["oid"])} != after for before, after in routines) or any(
            _mapped_relation(before, oids) != after for before, after in tables
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return oids
    except (KeyError, TypeError, ValueError) as exc:
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc


def assert_f0_reup_0006_bridge(start_0006: bytes, prior_0007: bytes, recreated_0007: bytes) -> None:
    """核对可信退休边界与实际 0007 目录中的对象身份。"""
    _evidence_oids(start_0006, prior_0007, recreated_0007)


def _evidence_catalog(catalog: dict[str, JsonValue], boundary_sha256: str) -> bytes:
    """从原 0008 目录投影出其保留 0007，保留原对象身份。"""
    tables: list[JsonValue] = [row for row in _records(catalog["relations"]) if row["name"] != _REMOVED]
    return canonical_json_bytes({
        **catalog,
        "relations": tables,
        "version": {**_record(catalog["version"]), "head": _TARGET},
        "boundary_0008_sha256": boundary_sha256,
        "resolved_target": _TARGET,
    })


def _retired_boundaries(retired: AuthorityReceipt) -> tuple[bytes, bytes, bytes]:
    """验证退休 R 中 0006、0007、0008 的规范字节与父摘要。"""
    bindings = {"attempt_sha256", "sources_at_retirement", "boundary_0008", "boundary_0007"}
    fields = _record(loads(retired.after_catalog))
    evidence = canonical_json_bytes(_record(fields.get("boundary_0007")))
    candidate = canonical_json_bytes(_record(fields.get("boundary_0008")))
    start = canonical_json_bytes({key: value for key, value in fields.items() if key not in bindings})
    if (
        retired.node != "R" or fields.get("resolved_target") != _START or not bindings <= fields.keys()
        or _evidence_catalog(_record(loads(candidate)), sha256(candidate).hexdigest()) != evidence
        or _project_start(_boundary(evidence), evidence) != start
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return start, evidence, candidate


def read_f0_reup_0006_start(
    connection: Connection, lock: MigrationLockWitness, carrier: CarrierIdentity, retired: AuthorityReceipt,
) -> bytes:
    """在原 0007 DDL 前核对已退休的 0006、ARC 谱系和真实目录。"""
    start, evidence, _ = _retired_boundaries(retired)
    arc = read_f0_retired_arc(connection, lock, carrier, expected_head=_START)
    if arc.receipt_id != retired.receipt_id or read_f0_retained_0006(connection, lock, evidence) != start:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return start


def capture_f0_reup_evidence(
    connection: Connection, lock: MigrationLockWitness, start: bytes, retired: AuthorityReceipt,
) -> bytes:
    """在实际 0007 CAS 后直接读取 33 表、所有受检目录和保留的物理槽。"""
    admitted, prior, candidate = _retired_boundaries(retired)
    if admitted != start:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_authority_roles_absent(connection)
    baseline = read_f0_baseline(connection, lock, retired_arc=True, expected_head=_TARGET)
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    try:
        arc = read_f0_arc_slots(connection, lock)
        _assert_arc(connection, next(row for row in baseline.relations if row.name == "agent_run_correlations"), arc)
    finally:
        connection.execute(_SET_SEARCH_PATH, {"path": path})
    actual = canonical_json_bytes({
        **_baseline_fields(baseline, lock.database_oid), **arc.receipt_fields(),
        "boundary_0008_sha256": sha256(candidate).hexdigest(), "resolved_target": _TARGET,
    })
    assert_f0_reup_0006_bridge(start, prior, actual)
    assert_migration_lock(connection, lock)
    return actual


def _candidate_definition(candidate: dict[str, JsonValue], oids: _CatalogOids) -> dict[str, JsonValue]:
    """重绑定原 0008 候选表引用的重建父表、父索引和原 guard。"""
    constraints: list[JsonValue] = [
        {**row, "referenced_relation_oid": oids.relations.resolve(row["referenced_relation_oid"]),
         "index_oid": oids.relations.resolve(row["index_oid"]) if row["kind"] == "f" else row["index_oid"]}
        for row in _records(candidate["constraints"])
    ]
    triggers: list[JsonValue] = [
        {**row, "routine_oid": oids.routines.resolve(row["routine_oid"])} for row in _records(candidate["triggers"])
    ]
    return {**candidate, "constraints": constraints, "triggers": triggers}


def assert_f0_reup_0006_install(start: bytes, baseline: bytes, retired: AuthorityReceipt) -> bytes:
    """核对实际 B，经重建映射证明唯一的 0007 中间目录并返回其规范字节。"""
    admitted, prior, prior_candidate = _retired_boundaries(retired)
    current = _record(loads(baseline))
    if admitted != start or _record(current["version"]).get("head") != _PREDECESSOR:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    evidence = _evidence_catalog(current, sha256(prior_candidate).hexdigest())
    oids = _evidence_oids(start, prior, evidence)
    old, = (row for row in _records(_record(loads(prior_candidate))["relations"]) if row["name"] == _REMOVED)
    new, = (row for row in _records(current["relations"]) if row["name"] == _REMOVED)
    before, old_oids = _candidate_projection(_candidate_definition(old, oids))
    after, new_oids = _candidate_projection(new)
    if before != after or len(old_oids) != len(new_oids) or not old_oids.isdisjoint(new_oids):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return evidence


def capture_f0_reup_0006_bridge(
    connection: Connection, lock: MigrationLockWitness, start: bytes, retired: AuthorityReceipt, evidence: bytes,
) -> F0BaselineReceipt:
    """在 0008 CAS 后核对实际新 B 与同一事务的 0007 读回字节。"""
    baseline = capture_f0_baseline_receipt(connection, lock, retired_arc=_receipt_slots(start))
    if assert_f0_reup_0006_install(start, baseline.catalog_bytes, retired) != evidence:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return baseline
