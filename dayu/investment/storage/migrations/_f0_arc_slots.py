"""从受保护的 B5 回执核对 ARC 原始列槽、墓碑与再次安装的物理键。"""

from dataclasses import dataclass, field, replace
import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_columns import _EXPECTED_COLUMNS
from dayu.investment.storage.migrations._f0_parent_security import _ARC_COLUMNS
from dayu.investment.storage.migrations._f0_predecessor import _LOCK_PARENTS
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_PREDECESSOR = "0008_candidate_intake"
_RETAINED = "0007_strict_evidence"
_LOWER_RETAINED = "0006_job_request_identity"
_ARC = "agent_run_correlations"
_PREDECESSOR_HEAD = """
SELECT version_num::pg_catalog.text FROM ONLY public.alembic_version LIMIT 2
"""
_ORIGINAL = _EXPECTED_COLUMNS[_ARC]
_MAX_PG_COLUMNS = 1600
# PostgreSQL 16 内建类型 OID 和冻结 U3/U4 的列定义，顺序由 ARC 后缀名称固定。
_ADDED = (
    (2950, "uuid", True, None),
    (20, "bigint", True, None),
    (1042, "character(64)", True, None),
    (2950, "uuid", False, None),
    (20, "bigint", False, None),
    (1184, "timestamp with time zone", False, None),
    (1184, "timestamp with time zone", False, None),
    (1042, "character(64)", False, None),
    (25, "text", True, None),
    (1042, "character(64)", False, None),
    (1042, "character(64)", False, None),
    (20, "bigint", True, None),
    (16, "boolean", True, "false"),
    (1042, "character(64)", False, None),
)
_ADMISSION = """
SELECT r.rolsuper AND current_user = session_user
   AND pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
FROM pg_catalog.pg_roles AS r
WHERE r.rolname = current_user
"""
_CATALOG = """
SELECT c.oid::pg_catalog.int8, c.reltype::pg_catalog.int8, c.relnatts,
       pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
           a.attnum, a.attname::pg_catalog.text, a.attisdropped, a.atttypid::pg_catalog.int8,
           pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
           pg_catalog.pg_get_expr(d.adbin, d.adrelid), pg_catalog.to_jsonb(a)
       ) ORDER BY a.attnum)
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid AND a.attnum > 0
LEFT JOIN pg_catalog.pg_attrdef AS d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE n.nspname = 'dayu_platform' AND c.relname = 'agent_run_correlations'
  AND c.relkind = 'r' AND c.relpersistence = 'p' AND NOT c.relispartition
GROUP BY c.oid
"""
_FULL_AUTHORITY = (
    "tenant_id", "job_run_id", "id", "reserved_host_run_id",
    "original_invocation_attempt_id", "original_invocation_attempt_fence",
    "original_invocation_attempt_token_sha256",
)
_EXACT_INVOCATION = (*_FULL_AUTHORITY, "send_authority_id", "send_authority_fence",
    "send_authority_issued_at", "send_authority_expires_at", "send_authority_request_fingerprint",
    "send_authority_fingerprint", "sink_key_sha256", "start_dispatch_version",
)
_ORIGINAL_ATTEMPT = ("tenant_id", "job_run_id", *_FULL_AUTHORITY[4:])
_UNIQUE = {
    "uq_arc_full_authority": _FULL_AUTHORITY,
    "uq_arc_tenant_send_authority": ("tenant_id", "send_authority_id"),
    "uq_arc_exact_invocation_authority": _EXACT_INVOCATION,
}
_FOREIGN = {
    "fk_arc_original_exact_attempt": (
        "job_attempts", ("tenant_id", "job_run_id", "id", "fence", "lease_token_sha256"),
    ),
    "fk_arc_original_exact_lease": (
        "job_leases", ("tenant_id", "job_run_id", "attempt_id", "fence", "token_sha256"),
    ),
}
_INDEXES = {**_UNIQUE, "uq_arc_one_active_invocation_authority_per_job": ("tenant_id", "job_run_id")}
_KEYS = text("""
SELECT k.conname::pg_catalog.text, k.contype::pg_catalog.text, k.conkey, k.confkey,
       parent.relname::pg_catalog.text, parent_ns.nspname::pg_catalog.text,
       ARRAY(
           SELECT a.attname::pg_catalog.text
           FROM pg_catalog.unnest(k.confkey) WITH ORDINALITY AS slot(number, ordinal)
           JOIN pg_catalog.pg_attribute AS a ON a.attrelid = k.confrelid
             AND a.attnum = slot.number AND NOT a.attisdropped
           ORDER BY slot.ordinal
       ) AS referenced_names
FROM pg_catalog.pg_constraint AS k
LEFT JOIN pg_catalog.pg_class AS parent ON parent.oid = k.confrelid
LEFT JOIN pg_catalog.pg_namespace AS parent_ns ON parent_ns.oid = parent.relnamespace
WHERE k.conrelid = :oid AND k.conname::pg_catalog.text = ANY(:names)
ORDER BY k.conname COLLATE pg_catalog."C"
""")
_INDEX_CATALOG = text("""
SELECT c.relname::pg_catalog.text, i.indkey::pg_catalog.int2[],
       i.indisunique AND i.indisvalid AND i.indisready AND i.indislive
       AND i.indexprs IS NULL AND i.indnkeyatts = i.indnatts
FROM pg_catalog.pg_index AS i
JOIN pg_catalog.pg_class AS c ON c.oid = i.indexrelid
WHERE i.indrelid = :oid AND c.relname::pg_catalog.text = ANY(:names)
ORDER BY c.relname COLLATE pg_catalog."C"
""")


@dataclass(frozen=True, slots=True)
class ArcAttribute:
    """带目录原像的 ARC 列槽，number 是 PostgreSQL 物理 attnum。"""

    number: int
    name: str
    dropped: bool
    type_oid: int
    formatted: str
    not_null: bool
    default: str | None
    raw: bytes

    def without_acl(self) -> "ArcAttribute":
        """返回忽略本轮原列授权重写的物理槽。墓碑本来没有授权。"""
        raw: dict[str, JsonValue] = json.loads(self.raw)
        raw["attacl"] = None
        return replace(self, raw=canonical_json_bytes(raw))

    def receipt_values(self) -> list[JsonValue]:
        """编码本槽的物理列号及目录值。返回 JSON 数组，无额外异常。"""
        raw: JsonValue = json.loads(self.raw)
        return [self.number, self.name, self.dropped, self.type_oid, self.formatted, self.not_null, self.default, raw]


@dataclass(frozen=True, slots=True)
class F0ArcSlots:
    """同库 ARC 关系、行类型及完整物理列槽顺序。"""

    relation_oid: int
    rowtype_oid: int
    attributes: tuple[ArcAttribute, ...]

    def receipt_fields(self) -> dict[str, JsonValue]:
        """返回该快照在 B、I 或 R 回执的 ARC 字段，无额外异常。"""
        return {"arc_slots": {
            "relation_oid": self.relation_oid,
            "rowtype_oid": self.rowtype_oid,
            "max_attnum": len(self.attributes),
            "attributes": [column.receipt_values() for column in self.attributes],
        }}

    def live(self) -> tuple[ArcAttribute, ...]:
        """返回保留原 attnum 的稠密可见列顺序，无额外异常。"""
        return tuple(column for column in self.attributes if not column.dropped)


@dataclass(frozen=True, slots=True)
class F0RetiredArc:
    """从同一受保护回执链读出并已与实库比对的退休 ARC 投影。"""

    receipt_id: UUID
    catalog: F0ArcSlots
    _lock: MigrationLockWitness = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class ArcPhysicalKey:
    """约束或索引的有序物理键及解析后的列名，外键保留父键两种表示。"""

    name: str
    numbers: tuple[int, ...]
    columns: tuple[str, ...]
    referenced_relation: str | None = None
    referenced_numbers: tuple[int, ...] = ()
    referenced_columns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class F0ArcReup:
    """此次再安装的实际列槽和新增物理键。"""

    catalog: F0ArcSlots
    constraints: tuple[ArcPhysicalKey, ...]
    indexes: tuple[ArcPhysicalKey, ...]


def _slots(oid: JsonValue, rowtype: JsonValue, maximum: JsonValue, rows: JsonValue) -> F0ArcSlots:
    """将原目录或回执字段解码为物理槽；缺槽或目录形状非法时拒绝。"""
    if (
        type(oid) is not int or not 0 < oid < 2**32
        or type(rowtype) is not int or not 0 < rowtype < 2**32
        or type(maximum) is not int or not len(_ORIGINAL) <= maximum <= _MAX_PG_COLUMNS
        or not isinstance(rows, list) or len(rows) != maximum
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    columns: list[ArcAttribute] = []
    for slot, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != 8:
            raise PlatformMigrationAdmissionError(_DRIFT)
        number, name, dropped, type_oid, formatted, not_null, default, raw = row
        if (
            type(number) is not int or number != slot or type(name) is not str or type(dropped) is not bool
            or type(type_oid) is not int or not 0 <= type_oid < 2**32
            or type(formatted) is not str or type(not_null) is not bool
            or (default is not None and type(default) is not str) or not isinstance(raw, dict)
            or raw.get("attnum") != number or raw.get("attname") != name or raw.get("attisdropped") is not dropped
            or str(raw.get("attrelid")) != str(oid) or str(raw.get("atttypid")) != str(type_oid)
            or (type_oid == 0) != dropped
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if dropped and (
            name != f"........pg.dropped.{slot}........" or not_null or default is not None
            or raw.get("atthasdef") is not False or raw.get("atthasmissing") is not False
            or raw.get("attacl") is not None or raw.get("attmissingval") is not None
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        columns.append(ArcAttribute(slot, name, dropped, type_oid, formatted, not_null, default, canonical_json_bytes(raw)))
    return F0ArcSlots(oid, rowtype, tuple(columns))


def _receipt_slots(catalog: bytes, *, retired: bool = False) -> F0ArcSlots:
    """解码单条已验证回执的 ARC 投影和历史退休目标。"""
    value: JsonValue = json.loads(catalog)
    if not isinstance(value, dict) or (
        retired and value.get("resolved_target") not in (_PREDECESSOR, _RETAINED, _LOWER_RETAINED)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    slots = value.get("arc_slots")
    if not isinstance(slots, dict) or slots.keys() != {"relation_oid", "rowtype_oid", "max_attnum", "attributes"}:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return _slots(slots["relation_oid"], slots["rowtype_oid"], slots["max_attnum"], slots["attributes"])


def read_f0_arc_slots(connection: Connection, lock: MigrationLockWitness) -> F0ArcSlots:
    """从同一根迁移事务读取 ARC 原始目录。持原四表锁至事务结束，形状不符时拒绝。"""
    assert_migration_lock(connection, lock)
    if connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_DRIFT)
    connection.exec_driver_sql(_LOCK_PARENTS)
    row = connection.exec_driver_sql(_CATALOG).one_or_none()
    if row is None:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return _slots(*row)


def _original(catalog: F0ArcSlots) -> None:
    """核对原 12 个可见列及其原物理槽位；漂移时拒绝。"""
    if tuple(
        (column.name, column.formatted, column.not_null, column.default)
        for column in catalog.live()
    ) != _ORIGINAL or any(column.dropped for column in catalog.attributes[:len(_ORIGINAL)]):
        raise PlatformMigrationAdmissionError(_DRIFT)


def _installed(prior: F0ArcSlots, current: F0ArcSlots) -> None:
    """核对相同 ARC 和本次增加的 14 个稠密槽位；漂移时拒绝。"""
    old_width = len(prior.attributes)
    if (
        (current.relation_oid, current.rowtype_oid) != (prior.relation_oid, prior.rowtype_oid)
        or len(current.attributes) != old_width + len(_ADDED)
        or any(
            (old != new if old.dropped else old.without_acl() != new.without_acl())
            for old, new in zip(prior.attributes, current.attributes[:old_width], strict=True)
        )
        or tuple(
            (column.type_oid, column.formatted, column.not_null, column.default)
            for column in current.attributes[old_width:]
        ) != _ADDED
        or tuple(column.name for column in current.live()) != _ARC_COLUMNS
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)


def _dropped(column: ArcAttribute) -> ArcAttribute:
    """按 PostgreSQL 16 的 DROP COLUMN 目录转换推导单一新增槽的墓碑。"""
    name = f"........pg.dropped.{column.number}........"
    raw: dict[str, JsonValue] = json.loads(column.raw)
    raw.update({
        "attname": name, "attisdropped": True, "atttypid": "0", "attnotnull": False,
        "atthasdef": False, "atthasmissing": False, "attacl": None, "attmissingval": None,
        "attstattarget": 0,
    })
    return ArcAttribute(column.number, name, True, 0, "-", False, None, canonical_json_bytes(raw))


def read_f0_retired_arc(
    connection: Connection, lock: MigrationLockWitness, anchor: CarrierIdentity, *, expected_head: str = _PREDECESSOR,
) -> F0RetiredArc:
    """在同一根事务中验证 anchor 对应的 B、I、R 回执链与当前 ARC 目录。

    返回绑定当前 lock 的退休投影；来源缺失、额外墓碑或活列变化时拒绝。
    """
    actual = read_f0_arc_slots(connection, lock)
    history = read_locked_migration_authority_history(connection, lock, anchor)
    if (
        history[-1].node != "R"
        or expected_head not in (_PREDECESSOR, _RETAINED, _LOWER_RETAINED)
        or tuple(connection.exec_driver_sql(_PREDECESSOR_HEAD).scalars()) != (expected_head,)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    terminal: JsonValue = json.loads(history[-1].after_catalog)
    if not isinstance(terminal, dict) or terminal.get("resolved_target") != expected_head:
        raise PlatformMigrationAdmissionError(_DRIFT)
    baseline: F0ArcSlots | None = None
    installed: F0ArcSlots | None = None
    retired: F0ArcSlots | None = None
    for receipt in history:
        if receipt.node == "B":
            baseline = _receipt_slots(receipt.after_catalog)
            _original(baseline)
            if retired is None and len(baseline.attributes) != len(_ORIGINAL):
                raise PlatformMigrationAdmissionError(_DRIFT)
            if retired is not None and baseline != retired:
                raise PlatformMigrationAdmissionError(_DRIFT)
        elif receipt.node == "I" and baseline is not None:
            installed = _receipt_slots(receipt.after_catalog)
            _installed(baseline, installed)
        elif receipt.node == "R" and baseline is not None and installed is not None:
            retired = _receipt_slots(receipt.after_catalog, retired=True)
            _original(retired)
            # 比较物理槽时允许恢复授权后原 ACL 表示变化，当前 R 的全目录另作逐字核验。
            if (
                (retired.relation_oid, retired.rowtype_oid) != (installed.relation_oid, installed.rowtype_oid)
                or tuple(column.without_acl() for column in retired.attributes) != (
                    *(column.without_acl() for column in baseline.attributes),
                    *(_dropped(column) for column in installed.attributes[len(baseline.attributes):]),
                )
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
    if retired != actual:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return F0RetiredArc(history[-1].receipt_id, actual, lock)


def _key_columns(numbers: list[int], names: dict[int, str]) -> tuple[str, ...]:
    """按物理 attnum 数组解析 live 列名；不允许零、墓碑或未知列。"""
    try:
        return tuple(names[number] for number in numbers)
    except KeyError as error:
        raise PlatformMigrationAdmissionError(_DRIFT) from error


def read_f0_arc_reup(
    connection: Connection, lock: MigrationLockWitness, retired: F0RetiredArc,
) -> F0ArcReup:
    """使用同一事务先前的退休投影验证再次安装；列槽或新增物理键漂移时拒绝。"""
    if retired._lock is not lock:
        raise PlatformMigrationAdmissionError(_DRIFT)
    catalog = read_f0_arc_slots(connection, lock)
    _installed(retired.catalog, catalog)
    names = {column.number: column.name for column in catalog.live()}
    constraints: list[ArcPhysicalKey] = []
    for name, kind, numbers, parent_numbers, parent, schema, parent_names in connection.execute(
        _KEYS, {"oid": catalog.relation_oid, "names": list(_UNIQUE | _FOREIGN)},
    ):
        columns = _key_columns(numbers, names)
        if name in _UNIQUE and kind == "u" and columns == _UNIQUE[name] and parent_numbers is None:
            constraints.append(ArcPhysicalKey(name, tuple(numbers), columns))
        elif (
            name in _FOREIGN and kind == "f" and columns == _ORIGINAL_ATTEMPT and schema == "dayu_platform"
            and (parent, tuple(parent_names)) == _FOREIGN[name] and len(parent_numbers) == len(parent_names)
        ):
            constraints.append(ArcPhysicalKey(name, tuple(numbers), columns, parent, tuple(parent_numbers), tuple(parent_names)))
        else:
            raise PlatformMigrationAdmissionError(_DRIFT)
    indexes: list[ArcPhysicalKey] = []
    for name, numbers, valid in connection.execute(
        _INDEX_CATALOG, {"oid": catalog.relation_oid, "names": list(_INDEXES)},
    ):
        columns = _key_columns(numbers, names)
        if valid is not True or columns != _INDEXES[name]:
            raise PlatformMigrationAdmissionError(_DRIFT)
        indexes.append(ArcPhysicalKey(name, tuple(numbers), columns))
    if len(constraints) != len(_UNIQUE) + len(_FOREIGN) or len(indexes) != len(_INDEXES):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return F0ArcReup(catalog, tuple(constraints), tuple(indexes))
