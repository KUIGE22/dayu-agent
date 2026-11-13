"""沿已绑定的技术回执读取 F0 迁移历史及当前角色身份。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import TypeAlias
from uuid import UUID

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_carrier import (
    _BRANCHES,
    _CONFLICT,
    _DDL_SHA256,
    _MAX_UINT64,
    _RELATION,
    _UINT64,
    CarrierIdentity,
    _read_locked_authority_catalog,
)
from dayu.investment.storage.migrations._migration_authority_roles import (
    RoleCatalog,
    assert_migration_authority_roles_absent,
    read_migration_authority_roles,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_ReceiptCell: TypeAlias = JsonValue | UUID
_BRANCH_NODES = dict(zip(_BRANCHES, "PBFEIR", strict=True))
_NEXT = {"P": "B", "B": "F", "F": "E", "E": "I", "I": "R", "R": "B"}
_SAME_OPERATION = {"F", "E", "I"}
_COMMITTED_FRONTIERS = {"P", "I", "R"}
_ROLE_NODES = {"F", "E"}
_COLUMNS = (
    "receipt_id", "operation_id", "prior_receipt_id", "receipt_kind", "cluster_system_identifier",
    "database_oid", "creator_role_oid", "database_name", "creator_role_name", "creator_backend_pid",
    "creator_top_xid8", "creator_revision", "marker", "object_kind", "object_oid", "object_name",
    "before_catalog", "after_catalog",
)
_COLUMN_NAMES = frozenset(_COLUMNS)
_SELECT = f"SELECT {', '.join(_COLUMNS)} FROM {_RELATION}"
_UINT32_MAX = 2**32 - 1
_INT32_MAX = 2**31 - 1
_ROLE_PROFILE: dict[str, JsonValue] = {
    "can_login": False,
    "inherits": False,
    "superuser": False,
    "can_create_database": False,
    "can_create_role": False,
    "replication": False,
    "bypass_rls": False,
    "connection_limit": -1,
    "valid_until_is_null": True,
    "role_config_is_null": True,
    "memberships": [],
}
_DEPENDENCY_FIELDS = {
    "database_oid", "class_oid", "object_oid", "object_subid", "referenced_class_oid",
    "referenced_object_oid", "dependency_type", "local_identity",
}
_LOCAL_DEPENDENCY_FIELDS = {
    "kind", "schema_name", "object_name", "parent_relation_oid", "parent_relation_name", "argument_type_oids",
}
_PG_AUTHID_OID = 1260
_LOCAL_CLASS_OIDS = {
    "relation": 1259, "column": 1259, "schema": 2615, "routine": 1255,
    "policy": 3256, "default_acl": 826,
}
_DEPENDENCY_TYPES = {"o", "a", "r"}
_HISTORICAL_TARGETS = frozenset((
    "base", "0001_platform_foundation", "0002_workspace_import", "0003_durable_jobs",
    "0004_durable_schedules", "0005_source_connectors_health", "0006_job_request_identity",
    "0007_strict_evidence", "0008_candidate_intake",
))


@dataclass(frozen=True, slots=True)
class AuthorityReceipt:
    """按已绑定数据库解码的回执，目录保留不可变规范字节。"""

    node: str
    receipt_id: UUID
    operation_id: UUID
    prior_receipt_id: UUID | None
    receipt_kind: str
    object_kind: str
    object_oid: int
    backend_pid: int
    top_xid8: str
    before_catalog: bytes | None
    after_catalog: bytes


def _is_oid(value: _ReceiptCell) -> bool:
    """判断 value 是否为原生非零 OID。返回布尔值，无异常。"""
    return type(value) is int and 0 < value <= _UINT32_MAX


def _is_name(value: _ReceiptCell) -> bool:
    """判断目录标识 value 是否非空且不含 NUL。返回布尔值，无异常。"""
    return type(value) is str and bool(value) and "\x00" not in value


def _catalog_bytes(value: _ReceiptCell) -> bytes:
    """编码非空目录 value。返回规范 JSON 字节，非目录或不可编码时拒绝。"""
    if not isinstance(value, dict) or not value:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    try:
        return canonical_json_bytes(value)
    except (TypeError, ValueError, RecursionError) as exc:
        raise PlatformMigrationAdmissionError(_CONFLICT) from exc


def _role_bytes(catalog: RoleCatalog) -> bytes:
    """将实际角色 catalog 编为和 JSONB 回执相同的规范字节。固定 DTO 无可选编码。"""
    return json.dumps(catalog, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _validate_local_dependency(value: JsonValue, class_oid: int, oid: int, subid: int) -> None:
    """核对 value 与本库目录类 class_oid、对象 oid 及子对象槽位 subid。不符时拒绝。"""
    if not isinstance(value, dict) or set(value) != _LOCAL_DEPENDENCY_FIELDS:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    kind = value["kind"]
    schema = value["schema_name"]
    parent_oid, parent_name = value["parent_relation_oid"], value["parent_relation_name"]
    arguments = value["argument_type_oids"]
    if (
        type(kind) is not str or _LOCAL_CLASS_OIDS.get(kind) != class_oid or not _is_name(value["object_name"])
        or not (_is_name(schema) or (kind == "default_acl" and schema is None))
        or (subid != 0) != (kind == "column")
        or (kind == "column" and parent_oid != oid)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if kind in {"column", "policy"}:
        if not _is_oid(parent_oid) or not _is_name(parent_name):
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif parent_oid is not None or parent_name is not None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if kind == "routine":
        if not isinstance(arguments, list) or not all(_is_oid(oid) for oid in arguments):
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif arguments is not None:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _validate_role_catalog(
    catalog: _ReceiptCell, oid: int, name: str, marker: str, database_oid: int,
) -> None:
    """校验角色目录的固定属性及依赖行结构，身份以 oid/name/marker/database_oid 绑定。

    Returns:
        无。具体 owner/grant 清单由端点检查核定。

    Raises:
        PlatformMigrationAdmissionError: 字段、依赖顺序或类型不符。
    """
    profile = {**_ROLE_PROFILE, "role_oid": oid, "role_name": name, "marker": marker}
    if (
        not isinstance(catalog, dict) or set(catalog) != profile.keys() | {"shared_dependencies"}
        or any(type(catalog[key]) is not type(value) or catalog[key] != value for key, value in profile.items())
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    dependencies = catalog["shared_dependencies"]
    if not isinstance(dependencies, list):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    previous: tuple[int, int, int, int, int, int, str] | None = None
    for row in dependencies:
        if not isinstance(row, dict) or set(row) != _DEPENDENCY_FIELDS:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        db, cls, obj = row["database_oid"], row["class_oid"], row["object_oid"]
        sub, refcls, refobj = row["object_subid"], row["referenced_class_oid"], row["referenced_object_oid"]
        dependency_type = row["dependency_type"]
        if (
            type(db) is not int or db != database_oid
            or type(cls) is not int or not _is_oid(cls)
            or type(obj) is not int or not _is_oid(obj)
            or type(sub) is not int or not -_INT32_MAX - 1 <= sub <= _INT32_MAX
            or type(refcls) is not int or refcls != _PG_AUTHID_OID
            or type(refobj) is not int or refobj != oid
            or type(dependency_type) is not str or dependency_type not in _DEPENDENCY_TYPES
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        order_key = db, cls, obj, sub, refcls, refobj, dependency_type
        if previous is not None and order_key <= previous:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        previous = order_key
        _validate_local_dependency(row["local_identity"], cls, obj, sub)


def _decode_receipt(row: Mapping[str, _ReceiptCell], anchor: CarrierIdentity) -> AuthorityReceipt:
    """按联合闭集解码单行 row 并绑定 anchor。返回回执，类型或绑定错误时拒绝。"""
    if row.keys() != _COLUMN_NAMES:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    receipt_id, operation_id, prior = row["receipt_id"], row["operation_id"], row["prior_receipt_id"]
    if (
        type(receipt_id) is not UUID or type(operation_id) is not UUID
        or (prior is not None and type(prior) is not UUID) or receipt_id == prior
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    receipt_kind, object_kind = row["receipt_kind"], row["object_kind"]
    revision, name, marker = row["creator_revision"], row["object_name"], row["marker"]
    if (
        type(receipt_kind) is not str or type(object_kind) is not str or type(revision) is not str
        or type(name) is not str or type(marker) is not str
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    node = _BRANCH_NODES.get((receipt_kind, object_kind, revision, name, marker))
    if node is None or (node == "P") != (prior is None):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    database_oid, creator_oid, oid = row["database_oid"], row["creator_role_oid"], row["object_oid"]
    pid, xid = row["creator_backend_pid"], row["creator_top_xid8"]
    if (
        not _is_oid(database_oid) or database_oid != anchor.database_oid
        or not _is_oid(creator_oid) or creator_oid != anchor.creator_role_oid
        or row["cluster_system_identifier"] != anchor.cluster_system_identifier
        or row["database_name"] != anchor.database_name or row["creator_role_name"] != anchor.creator_role_name
        or type(oid) is not int or not _is_oid(oid)
        or type(pid) is not int or not 0 < pid <= _INT32_MAX
        or type(xid) is not str or _UINT64.fullmatch(xid) is None or int(xid) > _MAX_UINT64
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    after_value = row["after_catalog"]
    before_value = row["before_catalog"]
    before = _catalog_bytes(before_value) if before_value is not None else None
    after = _catalog_bytes(after_value)
    if (before is None) != (node in {"P", "F", "E"}):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if node == "P":
        if (
            (receipt_id, operation_id, oid, pid, xid) != (
                anchor.receipt_id, anchor.operation_id, anchor.relation_oid, anchor.creator_backend_pid,
                anchor.creator_top_xid8,
            )
            or anchor.technical_ddl_sha256 != _DDL_SHA256
            or sha256(after).hexdigest() != anchor.provision_catalog_sha256
            or not isinstance(after_value, dict)
            or not all(_is_oid(after_value.get(field)) and after_value[field] == expected for field, expected in (
                ("relation_oid", anchor.relation_oid), ("rowtype_oid", anchor.rowtype_oid),
                ("owner_oid", anchor.creator_role_oid),
            ))
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
    elif node in _ROLE_NODES:
        if oid == anchor.creator_role_oid:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        _validate_role_catalog(after_value, oid, name, marker, anchor.database_oid)
    elif oid != anchor.database_oid or (node == "B" and before != after):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if node == "R":
        target = after_value.get("resolved_target") if isinstance(after_value, dict) else None
        if type(target) is not str or target not in _HISTORICAL_TARGETS:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    return AuthorityReceipt(node, receipt_id, operation_id, prior, receipt_kind, object_kind, oid, pid, xid, before, after)


def _read_receipt_graph(
    rows: Sequence[Mapping[str, _ReceiptCell]], anchor: CarrierIdentity,
) -> tuple[AuthorityReceipt, ...]:
    """将已解码 rows 按 anchor 唯一排序并核对事务和历史身份。

    Returns:
        从 bootstrap 到提交前沿的完整链。端点目录须另与冻结基线及实库比对。

    Raises:
        PlatformMigrationAdmissionError: 非闭合、事务拆分、身份重放或目录前像不符。
    """
    successors: dict[UUID | None, AuthorityReceipt] = {}
    receipt_ids: set[UUID] = set()
    for row in rows:
        receipt = _decode_receipt(row, anchor)
        if receipt.prior_receipt_id in successors or receipt.receipt_id in receipt_ids:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        successors[receipt.prior_receipt_id] = receipt
        receipt_ids.add(receipt.receipt_id)
    current = successors.pop(None, None)
    if current is None:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    ordered = [current]
    operations = {current.operation_id}
    xids = {current.top_xid8}
    role_oids: set[int] = set()
    baseline: AuthorityReceipt | None = None
    while successor := successors.pop(current.receipt_id, None):
        if successor.node != _NEXT[current.node]:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        if successor.node in _SAME_OPERATION:
            if (successor.operation_id, successor.backend_pid, successor.top_xid8) != (
                current.operation_id, current.backend_pid, current.top_xid8,
            ):
                raise PlatformMigrationAdmissionError(_CONFLICT)
        else:
            if successor.operation_id in operations or successor.top_xid8 in xids:
                raise PlatformMigrationAdmissionError(_CONFLICT)
            operations.add(successor.operation_id)
            xids.add(successor.top_xid8)
        if successor.node == "B":
            baseline = successor
        elif successor.node in _ROLE_NODES:
            if successor.object_oid in role_oids:
                raise PlatformMigrationAdmissionError(_CONFLICT)
            role_oids.add(successor.object_oid)
        elif successor.node == "I" and (baseline is None or successor.before_catalog != baseline.after_catalog):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        elif successor.node == "R" and successor.before_catalog != current.after_catalog:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        ordered.append(successor)
        current = successor
    if successors or current.node not in _COMMITTED_FRONTIERS:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return tuple(ordered)


def read_locked_migration_authority_history(
    connection: Connection, lock: MigrationLockWitness, anchor: CarrierIdentity,
) -> tuple[AuthorityReceipt, ...]:
    """用同一 connection 和 lock 读取 anchor 绑定的历史及当前角色。

    Returns:
        回执历史。升级或回退准入还需要独立的完整端点目录及实际 DAG。

    Raises:
        PlatformMigrationAdmissionError: 技术目录、链、当前角色或事务身份不符。
        DBAPIError: PostgreSQL 读取失败。
    """
    catalog = _read_locked_authority_catalog(connection, lock, anchor)
    rows: list[dict[str, _ReceiptCell]] = [
        dict(row) for row in connection.exec_driver_sql(_SELECT).mappings()
    ]
    history = _read_receipt_graph(rows, anchor)
    if history[0].after_catalog != catalog or any(receipt.top_xid8 == lock.top_xid8 for receipt in history):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if history[-1].node == "I":
        owner, executor = read_migration_authority_roles(connection)
        if (
            history[-3].after_catalog != _role_bytes(owner)
            or history[-2].after_catalog != _role_bytes(executor)
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
    else:
        assert_migration_authority_roles_absent(connection)
    assert_migration_lock(connection, lock)
    return history
