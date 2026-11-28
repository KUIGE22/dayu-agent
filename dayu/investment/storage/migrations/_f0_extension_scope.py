"""将已独立核验的声明目录绑定到同一 F0 根事务；默认不启用任何扩展。"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from typing import Never

from sqlalchemy import Connection, text

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_extension_catalog import read_f0_extension_catalog
from dayu.investment.storage.migrations._f0_extension_manifest import (
    F0ExtensionManifest, F0ExtensionObjectKind, F0ExtensionPhase, read_f0_extension_manifest,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_B_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_I_DRIFT = "F0_INSTALLED_CATALOG_CONFLICT"
_PLATFORM_SCHEMA = "dayu_platform"
_PROTECTED_SCHEMAS = frozenset(("public", "pg_catalog", "information_schema", _PLATFORM_SCHEMA))
_RELATION_OID = 6
_RELATION_SCHEMA = 0
_ROUTINES = 18
_ROUTINE_OID = 0
_RELATION_WIDTH = 22
_OBJECT_IDS = {
    F0ExtensionObjectKind.TABLE: text("""SELECT 'pg_class'::regclass::bigint,c.oid::bigint
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=:schema AND c.relname=:name AND c.relkind IN('r','p')"""),
    F0ExtensionObjectKind.FUNCTION: text("""SELECT 'pg_proc'::regclass::bigint,p.oid::bigint
        FROM pg_proc p WHERE p.oid=to_regprocedure(:signature)"""),
    F0ExtensionObjectKind.SCHEMA: text("""SELECT 'pg_namespace'::regclass::bigint,n.oid::bigint
        FROM pg_namespace n WHERE n.nspname=:schema"""),
}
_TABLE_MEMBERS = text("""
 SELECT 'pg_class'::regclass::bigint,c.oid::bigint,0 FROM pg_class c
 WHERE c.oid=:oid OR c.oid IN(SELECT indexrelid FROM pg_index WHERE indrelid=:oid)
 UNION ALL SELECT 'pg_class'::regclass::bigint,a.attrelid::bigint,a.attnum::int
 FROM pg_attribute a WHERE a.attrelid=:oid AND a.attnum>0 AND NOT a.attisdropped
 UNION ALL SELECT 'pg_policy'::regclass::bigint,p.oid::bigint,0 FROM pg_policy p WHERE p.polrelid=:oid
""")
_NAMESPACE_CLOSED = text("""SELECT
 NOT EXISTS(SELECT FROM pg_class c WHERE c.relnamespace=:namespace AND c.oid<>ALL(CAST(:relations AS oid[])))
 AND NOT EXISTS(SELECT FROM pg_proc p WHERE p.pronamespace=:namespace AND p.oid<>ALL(CAST(:routines AS oid[])))
 AND NOT EXISTS(SELECT FROM pg_type t WHERE t.typnamespace=:namespace AND t.oid NOT IN(
   SELECT c.reltype FROM pg_class c WHERE c.oid=ANY(CAST(:relations AS oid[]))
   UNION ALL SELECT t.typarray FROM pg_type t JOIN pg_class c ON c.reltype=t.oid
   WHERE c.oid=ANY(CAST(:relations AS oid[]))))
 AND NOT EXISTS(SELECT FROM pg_default_acl d WHERE d.defaclnamespace=:namespace)
""")


@dataclass(frozen=True, slots=True)
class _ExtensionBinding:
    """仅由本模块创建的已核对象身份及原根锁；不能用于其它连接或后续事务。"""

    connection: Connection
    lock: MigrationLockWitness
    manifest: F0ExtensionManifest
    phase: F0ExtensionPhase
    relations: frozenset[int]
    routines: frozenset[int]
    members: frozenset[tuple[int, int, int]]


_ACTIVE: ContextVar[_ExtensionBinding | None] = ContextVar("dayu_f0_declared_extension_binding", default=None)


def _fail(phase: F0ExtensionPhase) -> Never:
    """沿用原目录阶段错误码拒绝无效绑定。

    Args:
        phase: 当前 B 或 I 阶段。
    Returns:
        不返回。
    Raises:
        PlatformMigrationAdmissionError: 声明、实库或根事务绑定冲突。
    """
    raise PlatformMigrationAdmissionError(_B_DRIFT if phase is F0ExtensionPhase.BASELINE else _I_DRIFT)


def _identity(value: JsonValue, phase: F0ExtensionPhase, *, allow_zero: bool = False) -> int:
    """读取目录原生身份，禁止布尔值和负数隐式转型。

    Args:
        value: 实际目录标量。
        phase: 拒绝时使用的原阶段。
        allow_zero: 子槽是否接受零。
    Returns:
        已核正整数或显式允许的零子槽。
    Raises:
        PlatformMigrationAdmissionError: 类型或范围不符。
    """
    if type(value) is not int or value < (0 if allow_zero else 1):
        _fail(phase)
    assert isinstance(value, int)
    return value


def _resolve(
    connection: Connection, lock: MigrationLockWitness, manifest: F0ExtensionManifest, phase: F0ExtensionPhase,
) -> _ExtensionBinding:
    """在完整声明已经核验后取得精确 OID 和其受声明覆盖的附属目录。

    Args:
        connection: 同一物理根连接。
        lock: 已持有的原锁见证。
        manifest: 独立发行且已逐字段核验的声明。
        phase: B 或 I 阶段。
    Returns:
        不含任意 namespace 通配权的精确对象绑定。
    Raises:
        PlatformMigrationAdmissionError: 身份缺失、命名空间不闭合或声明覆盖不足。
        DBAPIError: 目录读取失败。
    """
    relations: set[int] = set()
    routines: set[int] = set()
    members: set[tuple[int, int, int]] = set()
    schemas: dict[str, int] = {}
    for declaration in manifest.objects:
        rows = connection.execute(_OBJECT_IDS[declaration.kind], {
            "schema": declaration.schema_name, "name": declaration.name, "signature": declaration.signature,
        }).fetchmany(2)
        if len(rows) != 1:
            _fail(phase)
        class_oid, oid = (_identity(value, phase) for value in rows[0])
        members.add((class_oid, oid, 0))
        if declaration.kind is F0ExtensionObjectKind.TABLE:
            for raw_class, raw_oid, raw_slot in connection.execute(_TABLE_MEMBERS, {"oid": oid}):
                child_class, child_oid, slot = (
                    _identity(raw_class, phase), _identity(raw_oid, phase), _identity(raw_slot, phase, allow_zero=True),
                )
                members.add((child_class, child_oid, slot))
                if child_class == class_oid and slot == 0:
                    relations.add(child_oid)
        elif declaration.kind is F0ExtensionObjectKind.FUNCTION:
            routines.add(oid)
        else:
            if declaration.schema_name in _PROTECTED_SCHEMAS or declaration.schema_name.startswith("pg_"):
                _fail(phase)
            schemas[declaration.schema_name] = oid
    for declaration in manifest.objects:
        if declaration.schema_name != _PLATFORM_SCHEMA and declaration.schema_name not in schemas:
            _fail(phase)
    for namespace in schemas.values():
        if connection.execute(_NAMESPACE_CLOSED, {
            "namespace": namespace, "relations": sorted(relations), "routines": sorted(routines),
        }).scalar_one() is not True:
            _fail(phase)
    return _ExtensionBinding(connection, lock, manifest, phase, frozenset(relations), frozenset(routines), frozenset(members))


def _binding(connection: Connection) -> _ExtensionBinding | None:
    """读取当前明确授权范围，默认不执行额外 SQL 或授权任何对象。

    Args:
        connection: 原 F0 检查实际使用的连接。
    Returns:
        同根绑定；没有显式扩展范围时返回 None。
    Raises:
        PlatformMigrationAdmissionError: 连接、后端或事务被替换。
    """
    binding = _ACTIVE.get()
    if binding is not None:
        if connection is not binding.connection:
            _fail(binding.phase)
        assert_migration_lock(connection, binding.lock)
    return binding


@contextmanager
def declared_f0_extension_scope(
    connection: Connection, lock: MigrationLockWitness, manifest: F0ExtensionManifest, *,
    owner_issued_sha256: str, phase: F0ExtensionPhase,
) -> Iterator[None]:
    """在原根锁内显式启用独立声明；退出前再次核验，绝不更新或伪造旧 I。

    Args:
        connection: 已准入的真实 bootstrap 根事务。
        lock: 原获取路径返回的见证，不重新 acquire。
        manifest: 必须由调用方从 owner 独立固定摘要取得，禁止从实库反向签发。
        owner_issued_sha256: 可信发行入口独立预置的清单钉，不得从实库或清单内部推导。
        phase: 此次 B 或 I 目录验证阶段。
    Yields:
        无；原校验只分离经完整核验的精确新增对象，仍检查所有原对象。
    Raises:
        PlatformMigrationAdmissionError: 嵌套范围、目录、物理身份或原锁漂移。
        DBAPIError: 查询失败；调用方须让整个根事务回滚。
        BaseException: 原校验或调用方失败原样传播，不提交或回滚调用方事务。
    """
    if _ACTIVE.get() is not None:
        _fail(phase)
    objects: list[JsonValue] = [{
        "kind": member.kind.value, "schema_name": member.schema_name, "name": member.name,
        "signature": member.signature, "owner": member.owner, "ddl_sha256": member.ddl_sha256,
        "acl_sha256": member.acl_sha256, "prosrc_sha256": member.prosrc_sha256,
    } for member in manifest.objects]
    raw = canonical_json_bytes({
        "format": "DAYU_F0_EXPLICIT_EXTENSION_V1", "extension_id": manifest.extension_id,
        "issuer": "owner", "objects": objects,
    })
    if manifest.source_sha256 != owner_issued_sha256 or sha256(raw).hexdigest() != owner_issued_sha256:
        _fail(phase)
    if read_f0_extension_manifest(raw, owner_issued_sha256=owner_issued_sha256) != manifest:
        _fail(phase)
    read_f0_extension_catalog(connection, lock, manifest, phase=phase)
    binding = _resolve(connection, lock, manifest, phase)
    token = _ACTIVE.set(binding)
    try:
        yield
        read_f0_extension_catalog(connection, lock, manifest, phase=phase)
        if _resolve(connection, lock, manifest, phase) != binding:
            _fail(phase)
    finally:
        _ACTIVE.reset(token)


def original_f0_platform_rows(
    connection: Connection, rows: Sequence[Sequence[JsonValue]],
) -> Sequence[Sequence[JsonValue]]:
    """将原集合与完整核验后的声明目录分开交由原解码器验证，不按名字猜测扩展。

    Args:
        connection: 正在执行原目录核验的连接。
        rows: 原 `_RELATIONS` 查询的完整结果。
    Returns:
        原目录投影；默认返回同一 rows，不改变旧值、顺序或字段。
    Raises:
        PlatformMigrationAdmissionError: 根绑定、行形状或例程目录不符。
    """
    binding = _binding(connection)
    if binding is None:
        return rows
    projected: list[tuple[JsonValue, ...]] = []
    for row in rows:
        if len(row) != _RELATION_WIDTH:
            _fail(binding.phase)
        if row[_RELATION_SCHEMA] == _PLATFORM_SCHEMA:
            identity = _identity(row[_RELATION_OID], binding.phase)
            if identity in binding.relations:
                continue
            routines = row[_ROUTINES]
            if routines is not None:
                if not isinstance(routines, list):
                    _fail(binding.phase)
                remaining: list[JsonValue] = []
                for routine in routines:
                    if not isinstance(routine, list) or not routine:
                        _fail(binding.phase)
                    if _identity(routine[_ROUTINE_OID], binding.phase) not in binding.routines:
                        remaining.append(routine)
                row = (*row[:_ROUTINES], remaining, *row[_ROUTINES + 1:])
        projected.append(tuple(row))
    return tuple(projected)


def is_declared_f0_role_dependency(
    connection: Connection, database_oid: int, class_oid: int, object_oid: int, object_subid: int,
) -> bool:
    """仅分离已核对象的精确角色依赖，外库和原对象依赖仍交由原检查拒绝。

    Args:
        connection: 原角色读取器的同根连接。
        database_oid: 共享依赖所属库。
        class_oid: 实际目录类别。
        object_oid: 实际对象身份。
        object_subid: 实际表列子槽或零。
    Returns:
        当前绑定明确覆盖该完整依赖身份时为 True；默认恒为 False。
    Raises:
        PlatformMigrationAdmissionError: 活跃范围与当前根连接不一致。
    """
    binding = _binding(connection)
    return (binding is not None and database_oid == binding.lock.database_oid
            and (class_oid, object_oid, object_subid) in binding.members)
