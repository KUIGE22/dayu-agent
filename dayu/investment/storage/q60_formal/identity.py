"""Q60 目录身份、不可变双视图、精确 N/U/D/E 比较与独立参考候选封存。

期望只由两个不同参考集群生成；候选不等于批准。调用方须从独立发布渠道固定候选摘要。
本模块不连接数据库、不执行安装，也不证明动态 SQL 的运行语义。
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal

from dayu.investment.domain.evidence import JsonValue

COLLECTOR_VERSION = "q60-pg16-catalog-v1"
DEPENDENCY_CATALOGS = frozenset(("pg_depend", "pg_shdepend"))


class CatalogError(ValueError):
    """目录身份、参考来源或精确差量不满足契约。"""


def canonical(value: JsonValue) -> str:
    """参数为严格 JSON；返回保留数组顺序和 NULL 的规范文本；非法数值抛 ValueError。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def record(value: JsonValue) -> dict[str, JsonValue]:
    """参数为 JSON；返回对象；类型不符抛 CatalogError。"""
    if not isinstance(value, dict):
        raise CatalogError("Q60_CATALOG_RECORD")
    return value


def text(value: JsonValue) -> str:
    """参数为 JSON；返回字符串；类型不符抛 CatalogError。"""
    if not isinstance(value, str):
        raise CatalogError("Q60_CATALOG_TEXT")
    return value


def integer(value: JsonValue) -> int:
    """参数为 JSON；返回整数；布尔值及其它类型抛 CatalogError。"""
    if type(value) is not int:
        raise CatalogError("Q60_CATALOG_INTEGER")
    return value


def array(value: JsonValue) -> list[JsonValue]:
    """参数为 JSON；返回数组；类型不符抛 CatalogError。"""
    if not isinstance(value, list):
        raise CatalogError("Q60_CATALOG_ARRAY")
    return value


@dataclass(frozen=True, order=True)
class CatalogEntry:
    """一条以目录及逻辑身份寻址的完整描述；value 是不可变规范 JSON。"""

    catalog: str
    identity: str
    value: str

    def __post_init__(self) -> None:
        """参数为初始化字段；返回无；空身份或非规范 JSON 抛 CatalogError。"""
        if not self.catalog or not self.identity or canonical(json.loads(self.value)) != self.value:
            raise CatalogError("Q60_CATALOG_ENTRY_INVALID")

    def document(self) -> dict[str, JsonValue]:
        """参数无；返回可序列化的完整条目；无预期异常。"""
        return {"catalog": self.catalog, "identity": self.identity, "value": json.loads(self.value)}


@dataclass(frozen=True)
class CatalogSnapshot:
    """同一根采集的 Craw/Clogical、双向 OID 表和来源，不可变且保留完整文本。"""

    instance: str
    source: Literal["reference", "target"]
    environment: str
    raw: tuple[CatalogEntry, ...]
    logical: tuple[CatalogEntry, ...]
    addresses: str
    root: str
    version: str = COLLECTOR_VERSION

    def __post_init__(self) -> None:
        """参数为快照字段；返回无；重复身份、版本或来源不合法抛 CatalogError。"""
        if not self.root or self.version != COLLECTOR_VERSION or self.source not in ("reference", "target") or not self.instance:
            raise CatalogError("Q60_CATALOG_SNAPSHOT_INVALID")
        _index(self.raw)
        _index(self.logical)

    @property
    def raw_sha256(self) -> str:
        """参数无；返回完整 Craw 摘要；无预期异常。"""
        return sha256(canonical([row.document() for row in sorted(self.raw)]).encode()).hexdigest()

    @property
    def logical_sha256(self) -> str:
        """参数无；返回完整 Clogical 摘要；无预期异常。"""
        return sha256(canonical([row.document() for row in sorted(self.logical)]).encode()).hexdigest()

    def document(self) -> dict[str, JsonValue]:
        """参数无；返回包含完整双视图而非仅摘要的取证对象；无预期异常。"""
        return {"version": self.version, "instance": self.instance, "source": self.source,
                "environment": json.loads(self.environment), "addresses": json.loads(self.addresses), "root": json.loads(self.root),
                "Craw": [row.document() for row in sorted(self.raw)],
                "Clogical": [row.document() for row in sorted(self.logical)],
                "Craw_sha256": self.raw_sha256, "Clogical_sha256": self.logical_sha256}


def _index(entries: tuple[CatalogEntry, ...]) -> dict[tuple[str, str], CatalogEntry]:
    """参数为条目；返回唯一索引；重复逻辑身份抛 CatalogError。"""
    result = {(entry.catalog, entry.identity): entry for entry in entries}
    if len(result) != len(entries):
        raise CatalogError("Q60_CATALOG_DUPLICATE_IDENTITY")
    return result


@dataclass(frozen=True)
class CatalogDelta:
    """精确新增 N、逐对象转移 U、删除和全部持久依赖 D 的增删。"""

    added: tuple[CatalogEntry, ...]
    removed: tuple[CatalogEntry, ...]
    changed: tuple[tuple[CatalogEntry, CatalogEntry], ...]
    dependencies_added: tuple[CatalogEntry, ...]
    dependencies_removed: tuple[CatalogEntry, ...]

    def document(self) -> dict[str, JsonValue]:
        """参数无；返回包括 before/after 的完整差量；无预期异常。"""
        return {"N": [row.document() for row in self.added],
                "removed": [row.document() for row in self.removed],
                "U": [{"before": old.document(), "after": new.document()} for old, new in self.changed],
                "D_added": [row.document() for row in self.dependencies_added],
                "D_removed": [row.document() for row in self.dependencies_removed]}


def compare_entries(before: tuple[CatalogEntry, ...], after: tuple[CatalogEntry, ...]) -> CatalogDelta:
    """参数为前后完整条目；返回精确集合差，依赖独立分类；重复身份抛 CatalogError。"""
    old, new = _index(before), _index(after)
    added = tuple(sorted(new[key] for key in new.keys() - old.keys()))
    removed = tuple(sorted(old[key] for key in old.keys() - new.keys()))
    changed = tuple((old[key], new[key]) for key in sorted(old.keys() & new.keys()) if old[key] != new[key])
    # 边身份包括两端和 deptype，因此变化等价于一条删除和一条新增，不能放进任意 U。
    return CatalogDelta(tuple(row for row in added if row.catalog not in DEPENDENCY_CATALOGS),
                        tuple(row for row in removed if row.catalog not in DEPENDENCY_CATALOGS), changed,
                        tuple(row for row in added if row.catalog in DEPENDENCY_CATALOGS),
                        tuple(row for row in removed if row.catalog in DEPENDENCY_CATALOGS))


def _same_root(before: CatalogSnapshot, after: CatalogSnapshot) -> None:
    """参数为同实例根两端；返回无；实例/环境/来源漂移抛 CatalogError。"""
    if (before.instance, before.source, before.environment, before.version, before.root) != (
            after.instance, after.source, after.environment, after.version, after.root):
        raise CatalogError("Q60_CATALOG_ROOT_IDENTITY_DRIFT")


def compare_catalogs(before: CatalogSnapshot, after: CatalogSnapshot) -> CatalogDelta:
    """参数为同实例前后快照；返回逻辑差量；来源环境漂移抛 CatalogError。"""
    _same_root(before, after)
    return compare_entries(before.logical, after.logical)


@dataclass(frozen=True)
class ExpectedCatalog:
    """带外摘要固定的参考候选；不带 installable、批准或来源可信证明标志。"""

    payload: str
    sha256: str

    def __post_init__(self) -> None:
        """参数为候选及独立摘要；返回无；摘要/规范格式不符抛 CatalogError。"""
        if sha256(self.payload.encode()).hexdigest() != self.sha256 or canonical(json.loads(self.payload)) != self.payload:
            raise CatalogError("Q60_CATALOG_EXPECTED_DIGEST")

    def seal(self, path: Path) -> None:
        """参数为新封存路径；排他写入候选并返回无；已存在/IO 错误传播，不覆盖历史。"""
        with path.open("xb") as stream:
            stream.write(self.payload.encode())


def build_reference_candidate(before: CatalogSnapshot, after: CatalogSnapshot,
                              replay_before: CatalogSnapshot, replay_after: CatalogSnapshot,
                              *, source_sha256: str, external: tuple[tuple[str, str], ...] = (),
                              allowed_updates: tuple[tuple[str, str], ...] = (),
                              allowed_removals: tuple[tuple[str, str], ...] = ()) -> ExpectedCatalog:
    """参数为两个参考实例原安装前后、源摘要及逐对象裁定；返回独立候选；来源、交叉比较或未裁定变异抛 CatalogError。"""
    _same_root(before, after)
    _same_root(replay_before, replay_after)
    if any(snapshot.source != "reference" for snapshot in (before, after, replay_before, replay_after)):
        raise CatalogError("Q60_CATALOG_TARGET_CANNOT_SIGN_EXPECTED")
    if before.instance == replay_before.instance:
        raise CatalogError("Q60_CATALOG_REFERENCE_NOT_INDEPENDENT")
    if len(source_sha256) != 64 or any(char not in "0123456789abcdef" for char in source_sha256):
        raise CatalogError("Q60_CATALOG_SOURCE_DIGEST")
    if before.environment != replay_before.environment or before.logical_sha256 != replay_before.logical_sha256 or after.logical_sha256 != replay_after.logical_sha256:
        raise CatalogError("Q60_CATALOG_REFERENCE_REPLAY_MISMATCH")
    delta = compare_catalogs(before, after)
    changed = {(old.catalog, old.identity) for old, _new in delta.changed}
    removed = {(row.catalog, row.identity) for row in delta.removed}
    if len(set(allowed_updates)) != len(allowed_updates) or len(set(allowed_removals)) != len(allowed_removals) or changed != set(allowed_updates) or removed != set(allowed_removals):
        raise CatalogError("Q60_CATALOG_UNAPPROVED_TRANSITION")
    index = _index(before.logical)
    if len(set(external)) != len(external) or not set(external) <= index.keys():
        raise CatalogError("Q60_CATALOG_EXTERNAL_UNRESOLVED")
    final = _index(after.logical)
    if any(key not in final or index[key] != final[key] for key in external):
        raise CatalogError("Q60_CATALOG_EXTERNAL_CHANGED")
    _assert_raw_transitions(before, after)
    _assert_raw_transitions(replay_before, replay_after)
    payload = canonical({"version": COLLECTOR_VERSION, "status": "candidate",
                         "source_sha256": source_sha256, "environment": json.loads(before.environment),
                         "reference_instances": [before.instance, replay_before.instance],
                         "reference_raw": [before.raw_sha256, after.raw_sha256, replay_before.raw_sha256, replay_after.raw_sha256],
                         "baseline": before.logical_sha256, "final": after.logical_sha256,
                         "baseline_catalog": [row.document() for row in sorted(before.logical)],
                         "final_catalog": [row.document() for row in sorted(after.logical)],
                         "delta": delta.document(), "E": [index[key].document() for key in sorted(external)]})
    return ExpectedCatalog(payload, sha256(payload.encode()).hexdigest())


def load_expected(path: Path, pinned_sha256: str) -> ExpectedCatalog:
    """参数为独立封存路径和带外发布摘要；返回固定候选；文件、编码或摘要错误传播。"""
    return ExpectedCatalog(path.read_text(encoding="utf-8"), pinned_sha256)


def verify_catalogs(before: CatalogSnapshot, after: CatalogSnapshot, expected: ExpectedCatalog,
                    *, source_sha256: str) -> CatalogDelta:
    """参数为目标根两端、独立期望和源摘要；返回验收差量；任意 N/U/D/E 或旧对象原行漂移抛 CatalogError。"""
    _same_root(before, after)
    manifest = record(json.loads(expected.payload))
    if manifest["version"] != COLLECTOR_VERSION or manifest["status"] != "candidate" or manifest["source_sha256"] != source_sha256:
        raise CatalogError("Q60_CATALOG_EXPECTED_IDENTITY")
    if before.source != "target" or before.instance in array(manifest["reference_instances"]):
        raise CatalogError("Q60_CATALOG_EXPECTED_NOT_INDEPENDENT")
    if before.environment != canonical(manifest["environment"]) or before.logical_sha256 != manifest["baseline"]:
        raise CatalogError("Q60_CATALOG_BASELINE_OR_ENVIRONMENT_DRIFT")
    delta = compare_catalogs(before, after)
    if delta.document() != manifest["delta"] or after.logical_sha256 != manifest["final"]:
        raise CatalogError("Q60_CATALOG_EXACT_N_U_D_E_MISMATCH")
    final = _index(after.logical)
    for value in array(manifest["E"]):
        entry = record(value)
        key = (text(entry["catalog"]), text(entry["identity"]))
        if key not in final or final[key].document() != entry:
            raise CatalogError("Q60_CATALOG_EXTERNAL_DRIFT")
    _assert_raw_transitions(before, after)
    return delta


def _assert_raw_transitions(before: CatalogSnapshot, after: CatalogSnapshot) -> None:
    """参数为同实例双视图；返回无；旧 OID、未裁定物理字段或核心目录行漂移抛 CatalogError。"""
    logical_old, logical_new = _index(before.logical), _index(after.logical)
    raw_old, raw_new = _index(before.raw), _index(after.raw)
    for key, old in raw_old.items():
        if old.identity.startswith("["):
            identity = array(json.loads(old.identity))
            if len(identity) > 1 and identity[1] == "core" and raw_new.get(key) != old:
                raise CatalogError("Q60_CATALOG_CORE_BINDING_DRIFT")
    for key in logical_old.keys() & logical_new.keys():
        if key not in raw_old or key not in raw_new:
            raise CatalogError("Q60_CATALOG_RAW_ROW_MISSING")
        if raw_old[key] == raw_new[key]:
            continue
        old_fields, new_fields = record(json.loads(logical_old[key].value)), record(json.loads(logical_new[key].value))
        allowed = {field for field in old_fields.keys() | new_fields.keys() if old_fields.get(field) != new_fields.get(field)}
        old_raw, new_raw = record(json.loads(raw_old[key].value)), record(json.loads(raw_new[key].value))
        actual = {field for field in old_raw.keys() | new_raw.keys() if old_raw.get(field) != new_raw.get(field)}
        if not actual <= allowed:
            raise CatalogError("Q60_CATALOG_BASELINE_RAW_DRIFT")
