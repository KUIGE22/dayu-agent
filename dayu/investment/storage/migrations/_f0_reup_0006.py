"""核对冻结 0007 再升级中保留的 0006 目录及重建对象的物理身份。"""

from dataclasses import dataclass, field
from hashlib import sha256
from json import loads

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_installed_receipt import _record, _records
from dayu.investment.storage.migrations._f0_retained_0006 import (
    _REMOVED_ROUTINES,
    _REMOVED_TABLES,
    _SECURITIES_KEY,
    _SHA256,
    _TARGET as _START,
    _project_relations,
    _project_routines,
)
from dayu.investment.storage.migrations._f0_retained_0007 import _BOUNDARY_FIELDS, _TARGET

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


def assert_f0_reup_0006_bridge(start_0006: bytes, prior_0007: bytes, recreated_0007: bytes) -> None:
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
    except (KeyError, TypeError, ValueError) as exc:
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc
