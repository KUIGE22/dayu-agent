"""持久化 B5 原 0008 与候选 0010 之间的迁移尝试。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import UUID

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _ADDED, _original, _receipt_slots
from dayu.investment.storage.migrations._f0_baseline import _SOURCES
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt
from dayu.investment.storage.migrations._f0_baseline_relations import _EXPECTED, _PREDECESSOR
from dayu.investment.storage.migrations._f0_empty_start import _EMPTY, _EMPTY_PREIMAGE
from dayu.investment.storage.migrations._f0_retained_0006 import _REMOVED_TABLES
from dayu.investment.storage.migrations._f0_migration_preimage import (
    F0MigrationPreimage,
    validate_f0_migration_preimage,
)
from dayu.investment.storage.migrations._migration_authority_anchor import (
    _DIRECTORY_FLAGS,
    _FILE_MODE,
    _PARENT_MODE,
    _REQUIRED,
    _check_file,
    _check_parent,
    _inode,
    _open_parent,
    _write_all,
)
from dayu.investment.storage.migrations._migration_authority_carrier import (
    _DDL_SHA256,
    _F0_REVISION,
    CarrierIdentity,
)
from dayu.investment.storage.migrations._migration_authority_provision import _decode_anchor, _encode_anchor
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness

_CONFLICT = "MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT"
_DIRECTORY = "attempts"
_ARC = "agent_run_correlations"
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_RETAINED = "0007_strict_evidence"
_LOWER_RETAINED = "0006_job_request_identity"
_DOWN_TARGETS = frozenset((_PREDECESSOR, _RETAINED, _LOWER_RETAINED))
_CANDIDATE_INTAKE = "candidate_intake_receipts"
_RECORD_FIELDS = {
    "format_version", "operation_id", "direction", "resolved_target", "admitted_start_state",
    "trusted_prior_receipt_id", "anchor", "sources", "start_catalog", "authority_preimage",
}
_BASELINE_FIELDS = {"database_oid", "sources", "relations", "routines", "schema_acl", "version", "arc_slots"}
_INSTALLED_FIELDS = {
    "database_oid", "baseline_sha256", "observed_alembic_head", "preserved_relations", "parent_acls",
    "lease_release_guard", "function_owner", "system_executor", "arc_slots", "arc_added_catalog", "b1",
    "outcome_catalog", "attempt_sha256", "sources",
}
_RELATION_FIELDS = {
    "name", "relation_oid", "rowtype_oid", "owner_oid", "rls_enabled", "rls_forced",
    "columns", "constraints", "indexes", "policies", "triggers", "acl",
}
_COLUMN_FIELDS = {
    "number", "name", "type_oid", "type_modifier", "collation_oid", "formatted_type", "not_null", "default_sql",
}
_CONSTRAINT_FIELDS = {
    "name", "kind", "definition", "oid", "referenced_relation_oid", "index_oid", "ri_trigger_oids",
}
_INDEX_FIELDS = {"name", "definition", "oid"}
_POLICY_FIELDS = {"name", "oid", "role_oid", "command", "permissive", "using_sql", "check_sql"}
_TRIGGER_FIELDS = {"oid", "name", "routine_oid", "routine_name", "event_mask"}
_ROUTINE_FIELDS = {
    "oid", "name", "arguments", "body_sha256", "default_acl", "execute_grantees", "owner_oid",
    "raw_acl", "effective_grants",
}
_GRANT_FIELDS = {"grantor_oid", "grantee_oid", "privilege", "grantable"}
_HISTORICAL_SOURCES: tuple[tuple[str, str | None, int, str], ...] = tuple(
    (source.revision, source.down_revision, source.size, source.sha256) for source in _SOURCES
)


@dataclass(frozen=True, slots=True)
class F0MigrationAttemptSources:
    """需与当前可信候选源码核对的四个非历史摘要。"""

    env_sha256: str
    callback_sha256: str
    target_oracle_sha256: str
    target_body_sha256: str

    def receipt_fields(self) -> dict[str, JsonValue]:
        """返回冻结历史及当前候选摘要的固定字段。"""
        return {
            "historical": _historical_source_fields(),
            "env_sha256": self.env_sha256,
            "callback_sha256": self.callback_sha256,
            "target_oracle_sha256": self.target_oracle_sha256,
            "target_body_sha256": self.target_body_sha256,
        }


# f9658b9 发布的候选 Alembic 源包四摘要。仅用于识别已持久化的旧操作。
_PREVIOUS_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "c8856343414ed9b3e3d1955838909f957804a86099e1020aae99f7c4f59e3f62",
    "91e2b67e56284b99d2627e9a1c38dcc7d5a5b1115ad8ab5631087fe5280f97f2",
    "7722baddf41b4678dc7d9a724a57b71507aecc48f1e81415c9e837755ebf654f",
    "8f4f99d949ecfce58e642bd10786a404839148980e12303da3d3e190d8ad9a10",
)
# 1208be3–051d4f3 的首次安装、回退和再升级源包。
_REUP_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "9f36dfe07c4b0429c49aa4081931001e8c8377e3ccbfd04782c70c711d4bfbc9",
    "e558befb45ba728e3363183af0a94a85ac68d6c19f7d7256af7424e49396a157",
    "640735380d0154914e8af8baa26271249e700ba09b77c4ef07ad2513fee3caeb",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_RETIRE_0007_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "c44be886dd3bb7a3d02e3bc573743612e9741105e534a7bb32fb216a7c69376b",
    "830764b13d13ea9a164d93061be59850c15e53838f3440e5623734c4b12d42e7",
    "6c96ac9371432836733b93fb342353e88ad809f3ef1eb4ba82bacdd617f097c3",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_REUP_0007_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "d2807a03f51e7db6bacd156662538ee1a9753a2e1cacbbf21c1930b6b8b3ea0b",
    "0d87b71bc0c9a69e2e4989d2ec4a6964322fa93009bf401f4623f57fcfa04545",
    "84c8c4a4c162d5cd6ff9ab11fdf9e604adb9c8a638082ab523bdba4f0154e0eb",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_PRE_EMPTY_ALEMBIC_SOURCES = (
    _PREVIOUS_ALEMBIC_SOURCES, _REUP_ALEMBIC_SOURCES, _RETIRE_0007_ALEMBIC_SOURCES, _REUP_0007_ALEMBIC_SOURCES,
)
# 72623b6 已允许 EMPTY 安装，尚未启用 0006 回退。
_EMPTY_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "3af97a90e2b68602c06a290aca793eede3a99806cb98520fc76a86e81e64aefc",
    "ba290acfc5b981dc5c4a455218bb49465d384ad350b4e581901d124c5b6ec407",
    "0facc401ede32c02a8d495d056c3963d4836834062d6d6f4358a33ecb00c91fd",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_PRE_0006_ALEMBIC_SOURCES = (*_PRE_EMPTY_ALEMBIC_SOURCES, _EMPTY_ALEMBIC_SOURCES)
# 26bfaca 已启用 0006 逆迁移，尚未启用 0006 再升级。
_DOWN_0006_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "ad17b6731108d4ec9b350320014b28dc4a5a42e0cdf496d08cf2ed789afca8c0",
    "1cc282bd0d5bfe1185a783c4b84e689a698b9d644cf0615393dba73517319265",
    "1fe6615560278ae09075e08adf62d4b61b543d1c530d2047cf87ba3407269dbf",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_PRE_REUP_0006_ALEMBIC_SOURCES = (*_PRE_0006_ALEMBIC_SOURCES, _DOWN_0006_ALEMBIC_SOURCES)
# ad901dc7 源包已支持 0006 再升级，仅保留其持久化历史操作来源。
_PRE_LOCK_ONLY_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "ed96eaf9e6b625e25d9f766c3e9183d25b1537eb51c5bc4afbba8fc8cf044f3d",
    "cf42a021e514acfcfb14df8d4664efeb63426bdd0f34a42ca87a83d60e44d455",
    "d68b4f3fc03d24457e9aeadf35e1e804486b0234c2da33567123178ecd2064af",
    "e91be7135a611d1b7b2e9d8ea3baeb155cab2c34f8880c742d4958dbc89ebb44",
)
_PRE_EXTENSION_ALEMBIC_SOURCES = F0MigrationAttemptSources(
    "1b35ea24388902ecf100cc3542a44d131fa80269ff635154731990c544f13e77",
    "7164e06de8ac02aa828dcee5691fcd2b5c26c914b09972d648069d6df1dfbef5",
    "6e94b88df5979249e902e5819b69df8e343c2b7ce56bde03b03b1e5424998910",
    "c8b408ff95ca0b631cf90ae63c0eac083b9ca1800378b3c953f5d01011406933",
)


def known_f0_alembic_sources(value: JsonValue, current: F0MigrationAttemptSources) -> F0MigrationAttemptSources:
    """只承认当前核验源包及固定的前代源包。"""
    for candidate in (current, _PRE_EXTENSION_ALEMBIC_SOURCES, _PRE_LOCK_ONLY_ALEMBIC_SOURCES, *_PRE_REUP_0006_ALEMBIC_SOURCES):
        if value == candidate.receipt_fields():
            return candidate
    raise PlatformMigrationAdmissionError(_CONFLICT)


@dataclass(frozen=True, slots=True)
class F0MigrationAttempt:
    """同一根事务前像的本地记录，后续通过原 operation UUID 读回。"""

    operation_id: UUID
    carrier: CarrierIdentity
    trusted_prior_receipt_id: UUID
    source_hashes: F0MigrationAttemptSources
    start_catalog_bytes: bytes
    authority_preimage: F0MigrationPreimage
    operator_euid: int
    resolved_target: str = _F0_REVISION
    upgrade_start_head: str = _PREDECESSOR
    _lock: MigrationLockWitness | None = field(default=None, repr=False, compare=False)


def _historical_source_fields() -> list[JsonValue]:
    """返回八份冻结迁移的原顺序与身份。"""
    return [
        {"revision": revision, "down_revision": down, "size": size, "sha256": digest}
        for revision, down, size, digest in _HISTORICAL_SOURCES
    ]


def _canonical(value: JsonValue) -> bytes:
    """按 B5 attempt 约定编码 UTF-8 规范 JSON。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _object(value: JsonValue, fields: set[str]) -> dict[str, JsonValue]:
    """读取闭合 JSON 对象；缺失或额外字段时拒绝。"""
    if not isinstance(value, dict) or value.keys() != fields:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _uuid(value: JsonValue) -> UUID:
    """读取小写带连字符的 operation 或 receipt UUID。"""
    if type(value) is not str:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    parsed = UUID(value)
    if str(parsed) != value:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return parsed


def _oid(value: JsonValue) -> bool:
    """判断值是否为 PostgreSQL 非零 OID。"""
    return type(value) is int and 0 < value < 2**32


def _digest(value: JsonValue) -> bool:
    """判断值是否为字面小写 SHA-256。"""
    return type(value) is str and _HEX_SHA256.fullmatch(value) is not None


def _objects(value: JsonValue, fields: set[str]) -> list[dict[str, JsonValue]]:
    """读取同一目录类型的有序记录数组。"""
    if not isinstance(value, list):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return [_object(item, fields) for item in value]


def _table_acl(value: JsonValue) -> None:
    """核对原 B 中表和逐列 ACL 的闭合字段。"""
    acl = _object(value, {"raw_acl", "grants", "columns", "attribute_acls"})
    _objects(acl["grants"], _GRANT_FIELDS)
    _objects(acl["attribute_acls"], {"number", "name", "raw_acl"})
    for column in _objects(acl["columns"], {"number", "name", "grants"}):
        _objects(column["grants"], _GRANT_FIELDS)


def _start_catalog(value: JsonValue, carrier: CarrierIdentity, *, head: str = _PREDECESSOR, retired: bool = False) -> bytes:
    """校验原历史前像及固定槽形状，墓碑由已提交 R 核验。"""
    retained = head in {_RETAINED, _LOWER_RETAINED}
    fields = _BASELINE_FIELDS | ({"resolved_target", "boundary_0008_sha256"} if retained else set())
    if head == _LOWER_RETAINED:
        fields = fields | {"boundary_0007_sha256"}
    value = _object(value, fields)
    version = _object(value["version"], {
        "head", "schema_oid", "schema_owner_oid", "schema_raw_acl", "relation_oid", "rowtype_oid",
        "owner_oid", "column", "primary_key", "primary_index", "acl",
    })
    schema = _object(value["schema_acl"], {
        "oid", "owner_oid", "app_oid", "audit_oid", "grants", "raw_acl", "default_acls_absent",
    })
    if (
        value["database_oid"] != carrier.database_oid or not _oid(value["database_oid"])
        or value["sources"] != _historical_source_fields() or version["head"] != head
        or (retained and (value["resolved_target"] != head or not _digest(value["boundary_0008_sha256"])))
        or (head == _LOWER_RETAINED and not _digest(value["boundary_0007_sha256"]))
        or not all(_oid(version[k]) for k in ("schema_oid", "schema_owner_oid", "relation_oid", "rowtype_oid"))
        or not all(_oid(schema[k]) for k in ("oid", "app_oid", "audit_oid"))
        or version["owner_oid"] != carrier.creator_role_oid or not _oid(version["owner_oid"])
        or schema["owner_oid"] != carrier.creator_role_oid or not _oid(schema["owner_oid"])
        or schema["default_acls_absent"] is not True
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    _objects(schema["grants"], _GRANT_FIELDS)
    _object(version["column"], _COLUMN_FIELDS)
    _object(version["primary_key"], _CONSTRAINT_FIELDS)
    _object(version["primary_index"], _INDEX_FIELDS)
    _table_acl(version["acl"])
    for routine in _objects(value["routines"], _ROUTINE_FIELDS):
        _objects(routine["effective_grants"], _GRANT_FIELDS)
    relations = _objects(value["relations"], _RELATION_FIELDS)
    expected = tuple(
        item for item in _EXPECTED if (not retained or item[0] != _CANDIDATE_INTAKE)
        and (head != _LOWER_RETAINED or item[0] not in _REMOVED_TABLES)
    )
    if len(relations) != len(expected):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    arc_relation: dict[str, JsonValue] | None = None
    for relation, (name, private) in zip(relations, expected, strict=True):
        if (
            relation["name"] != name or relation["rls_enabled"] is not private or relation["rls_forced"] is not private
            or not all(_oid(relation[k]) for k in ("relation_oid", "rowtype_oid", "owner_oid"))
            or relation["owner_oid"] != carrier.creator_role_oid
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        for key, fields in (
            ("columns", _COLUMN_FIELDS), ("constraints", _CONSTRAINT_FIELDS), ("indexes", _INDEX_FIELDS),
            ("policies", _POLICY_FIELDS), ("triggers", _TRIGGER_FIELDS),
        ):
            _objects(relation[key], fields)
        _table_acl(relation["acl"])
        if name == _ARC:
            arc_relation = relation
    raw = canonical_json_bytes(value)
    arc = _receipt_slots(raw)
    _original(arc)
    dropped = len(arc.attributes) - len(arc.live())
    if arc_relation is None or bool(dropped) != retired or dropped % len(_ADDED) or (arc.relation_oid, arc.rowtype_oid) != (
        arc_relation["relation_oid"], arc_relation["rowtype_oid"],
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return raw


def _wire(attempt: F0MigrationAttempt) -> dict[str, JsonValue]:
    """编码 attempt 的闭合字段，不包括任何终态或 ACK。"""
    down = attempt.resolved_target in _DOWN_TARGETS
    return {
        "format_version": 1,
        "operation_id": str(attempt.operation_id),
        "direction": "DOWN" if down else "UP",
        "resolved_target": attempt.resolved_target,
        "admitted_start_state": {
            "head": _F0_REVISION if down else attempt.upgrade_start_head,
            "version_table_present": down or attempt.upgrade_start_head != _EMPTY,
        },
        "trusted_prior_receipt_id": str(attempt.trusted_prior_receipt_id),
        "anchor": json.loads(_encode_anchor(attempt.carrier, attempt.operator_euid)),
        "sources": attempt.source_hashes.receipt_fields(),
        "start_catalog": json.loads(attempt.start_catalog_bytes),
        "authority_preimage": attempt.authority_preimage.receipt_fields(),
    }


def _installed_start_catalog(value: JsonValue, carrier: CarrierIdentity) -> bytes:
    """核对 DOWN 原像的闭合形状。提交判定另与已锚定的 I 原字节比较。"""
    installed = _object(value, _INSTALLED_FIELDS)
    if (
        installed["database_oid"] != carrier.database_oid or not _oid(installed["database_oid"])
        or installed["observed_alembic_head"] != _F0_REVISION
        or not _digest(installed["baseline_sha256"]) or not _digest(installed["attempt_sha256"])
        or not isinstance(installed["sources"], dict)
        or installed["sources"].get("historical") != _historical_source_fields()
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    raw = canonical_json_bytes(installed)
    _receipt_slots(raw)
    return raw


def _empty_start_catalog(value: JsonValue, carrier: CarrierIdentity) -> bytes:
    """校验 P 前沿空库 attempt 的闭合目录和 public schema 身份。"""
    start = _object(value, {
        "database_oid", "head", "version_table_present", "platform_schema_present", "platform_roles", "public_schema",
    })
    schema = _object(start["public_schema"], {"oid", "owner_oid", "raw_acl"})
    if (
        start["database_oid"] != carrier.database_oid or not _oid(start["database_oid"])
        or start["head"] != _EMPTY or start["version_table_present"] is not False
        or start["platform_schema_present"] is not False or start["platform_roles"] != []
        or not _oid(schema["oid"]) or not _oid(schema["owner_oid"])
        or (schema["raw_acl"] is not None and type(schema["raw_acl"]) is not str)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return canonical_json_bytes(start)


def _decode(
    raw: bytes, operation_id: UUID, resolved_target: str, carrier: CarrierIdentity,
    source_hashes: F0MigrationAttemptSources, owner: int,
) -> F0MigrationAttempt:
    """严格解码并匹配原 UUID、目标、当前外部锚及已验证源码。"""
    try:
        data = _object(json.loads(raw.decode("utf-8")), _RECORD_FIELDS)
        source_fields = source_hashes.receipt_fields()
        prior = _uuid(data["trusted_prior_receipt_id"])
        down = resolved_target in _DOWN_TARGETS
        prior_is_provision = prior == carrier.receipt_id
        state = _object(data["admitted_start_state"], {"head", "version_table_present"})
        head = state["head"]
        if (
            type(data["format_version"]) is not int or data["format_version"] != 1
            or _uuid(data["operation_id"]) != operation_id or operation_id == carrier.operation_id
            or (not down and resolved_target != _F0_REVISION)
            or (down and prior_is_provision)
            or data["direction"] != ("DOWN" if down else "UP")
            or data["resolved_target"] != resolved_target
            or type(head) is not str or state["version_table_present"] is not (head != _EMPTY)
            or head not in ((_F0_REVISION,) if down else ((_PREDECESSOR, _EMPTY) if prior_is_provision else _DOWN_TARGETS))
            or (head == _EMPTY and source_hashes in _PRE_EMPTY_ALEMBIC_SOURCES)
            or (resolved_target == _LOWER_RETAINED and source_hashes in _PRE_0006_ALEMBIC_SOURCES)
            or (head == _LOWER_RETAINED and source_hashes in _PRE_REUP_0006_ALEMBIC_SOURCES)
            or data["sources"] != source_fields
            or any(not _digest(source_fields[k])
                   for k in ("env_sha256", "callback_sha256", "target_oracle_sha256", "target_body_sha256"))
            or carrier.technical_ddl_sha256 != _DDL_SHA256
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        anchor = canonical_json_bytes(data["anchor"]) + b"\n"
        if _decode_anchor(anchor, owner) != carrier:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if down:
            catalog = _installed_start_catalog(data["start_catalog"], carrier)
        elif head == _EMPTY:
            catalog = _empty_start_catalog(data["start_catalog"], carrier)
        else:
            catalog = _start_catalog(data["start_catalog"], carrier, head=head, retired=not prior_is_provision)
        preimage = validate_f0_migration_preimage(data["authority_preimage"])
        if (down and preimage.receipt_fields()[_ARC] != []) or (head == _EMPTY and preimage != _EMPTY_PREIMAGE):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        attempt = F0MigrationAttempt(
            operation_id, carrier, prior, source_hashes,
            catalog, preimage, owner, resolved_target, _PREDECESSOR if down else head,
        )
        if _canonical(_wire(attempt)) != raw:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    except (PlatformMigrationAdmissionError, ValueError, TypeError, RecursionError):
        raise PlatformMigrationAdmissionError(_CONFLICT) from None
    return attempt


def new_f0_migration_attempt(
    operation_id: UUID, carrier: CarrierIdentity, trusted_prior_receipt_id: UUID,
    source_hashes: F0MigrationAttemptSources, baseline: F0BaselineReceipt, preimage: F0MigrationPreimage,
) -> F0MigrationAttempt:
    """从当前根事务的已核 B 和行前像构造首次尝试；不落盘。"""
    if (
        type(operation_id) is not UUID or type(trusted_prior_receipt_id) is not UUID
        or baseline.database_oid != carrier.database_oid
        or sha256(baseline.catalog_bytes).hexdigest() != baseline.catalog_sha256
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    owner = os.geteuid()
    attempt = F0MigrationAttempt(
        operation_id, carrier, trusted_prior_receipt_id, source_hashes, baseline.catalog_bytes, preimage, owner,
    )
    return _decode(_canonical(_wire(attempt)), operation_id, _F0_REVISION, carrier, source_hashes, owner)


def _same_attempts_directory(anchor_path: Path, parent: int, attempts: int, owner: int) -> None:
    """确认固定目录路径、UID 和已打开描述符仍指向同一 inode。"""
    if os.geteuid() != owner:
        raise PlatformMigrationAdmissionError(_REQUIRED)
    current = _open_parent(anchor_path)
    try:
        original_parent = os.fstat(parent)
        current_parent = os.fstat(current)
        original_attempts = os.fstat(attempts)
        current_attempts = os.stat(_DIRECTORY, dir_fd=current, follow_symlinks=False)
        for info in (original_parent, current_parent, original_attempts, current_attempts):
            _check_parent(info, owner)
        if _inode(original_parent) != _inode(current_parent) or _inode(original_attempts) != _inode(current_attempts):
            raise PlatformMigrationAdmissionError(_REQUIRED)
    finally:
        os.close(current)


@contextmanager
def _attempt_directory(anchor_path: Path, owner: int, *, create: bool) -> Iterator[tuple[int, int]]:
    """在受控 anchor 同级打开固定 attempts 目录；路径或文件系统错误时拒绝。"""
    if (
        not anchor_path.is_absolute() or anchor_path.anchor != "/" or not anchor_path.name
        or ".." in anchor_path.parts or "\x00" in str(anchor_path)
    ):
        raise PlatformMigrationAdmissionError(_REQUIRED)
    try:
        parent = _open_parent(anchor_path)
        try:
            _check_parent(os.fstat(parent), owner)
            if create:
                try:
                    os.mkdir(_DIRECTORY, _PARENT_MODE, dir_fd=parent)
                except FileExistsError:
                    pass
            attempts = os.open(_DIRECTORY, _DIRECTORY_FLAGS, dir_fd=parent)
            try:
                _same_attempts_directory(anchor_path, parent, attempts, owner)
                yield parent, attempts
            finally:
                os.close(attempts)
        finally:
            os.close(parent)
    except OSError:
        raise PlatformMigrationAdmissionError(_REQUIRED) from None


def _file_name(operation_id: UUID) -> str:
    """只从 nominal UUID 派生固定文件名。"""
    if type(operation_id) is not UUID:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return f"{operation_id}.json"


def _checked_file(descriptor: int, attempts: int, name: str, owner: int) -> os.stat_result:
    """确认固定文件名仍指向此安全的打开文件。"""
    opened = os.fstat(descriptor)
    named = os.stat(name, dir_fd=attempts, follow_symlinks=False)
    _check_file(opened, owner)
    _check_file(named, owner)
    if _inode(opened) != _inode(named):
        raise PlatformMigrationAdmissionError(_REQUIRED)
    return opened


def write_f0_migration_attempt(anchor_path: Path, attempt: F0MigrationAttempt) -> None:
    """独占写入原 UUID 文件并同步文件和目录；失败时保留已写证据。"""
    name = _file_name(attempt.operation_id)
    owner = os.geteuid()
    raw = _canonical(_wire(attempt))
    _decode(raw, attempt.operation_id, attempt.resolved_target, attempt.carrier, attempt.source_hashes, owner)
    with _attempt_directory(anchor_path, owner, create=True) as (parent, attempts):
        descriptor = os.open(
            name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, _FILE_MODE, dir_fd=attempts,
        )
        try:
            _check_file(os.fstat(descriptor), owner)
            _write_all(descriptor, raw)
            os.fsync(descriptor)
            os.fsync(attempts)
            os.fsync(parent)
            _same_attempts_directory(anchor_path, parent, attempts, owner)
            if _checked_file(descriptor, attempts, name, owner).st_size != len(raw):
                raise PlatformMigrationAdmissionError(_REQUIRED)
        finally:
            os.close(descriptor)


def read_f0_migration_attempt(
    anchor_path: Path, operation_id: UUID, *, resolved_target: str, carrier: CarrierIdentity,
    source_hashes: F0MigrationAttemptSources, allow_previous_alembic: bool = False,
) -> F0MigrationAttempt:
    """按指定 UUID 读取原尝试，可选接受冻结前代源包；提交状态另查实库。"""
    name = _file_name(operation_id)
    owner = os.geteuid()
    with _attempt_directory(anchor_path, owner, create=False) as (parent, attempts):
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=attempts)
        try:
            start = _checked_file(descriptor, attempts, name, owner)
            contents = bytearray()
            while len(contents) < start.st_size:
                chunk = os.read(descriptor, min(65_536, start.st_size - len(contents)))
                if not chunk:
                    break
                contents.extend(chunk)
            _same_attempts_directory(anchor_path, parent, attempts, owner)
            end = _checked_file(descriptor, attempts, name, owner)
            if (
                _inode(start) != _inode(end) or len(contents) != start.st_size
                or (start.st_size, start.st_mtime_ns, start.st_ctime_ns)
                != (end.st_size, end.st_mtime_ns, end.st_ctime_ns)
            ):
                raise PlatformMigrationAdmissionError(_REQUIRED)
        finally:
            os.close(descriptor)
    raw = bytes(contents)
    if allow_previous_alembic:
        try:
            record = _object(json.loads(raw.decode("utf-8")), _RECORD_FIELDS)
            source_hashes = known_f0_alembic_sources(record["sources"], source_hashes)
        except (TypeError, ValueError, RecursionError):
            raise PlatformMigrationAdmissionError(_CONFLICT) from None
    return _decode(raw, operation_id, resolved_target, carrier, source_hashes, owner)
