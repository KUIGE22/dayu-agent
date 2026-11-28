"""以原 0008 边界见证核对冻结 0008 回退后的 0007 目录。"""

from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _original, _receipt_slots, read_f0_arc_slots
from dayu.investment.storage.migrations._f0_baseline import _SOURCES, _VERSIONS, _check_historical_sources
from dayu.investment.storage.migrations._f0_baseline_acl import (
    F0BaselineSchemaACL,
    read_f0_baseline_schema_acl,
    read_f0_baseline_table_acl,
    read_f0_baseline_version_acl,
)
from dayu.investment.storage.migrations._f0_baseline_keys import read_f0_baseline_keys
from dayu.investment.storage.migrations._f0_baseline_policies import read_f0_baseline_policies
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    _column,
    _constraint,
    _index,
    _relation,
    _routine,
    _table_acl,
)
from dayu.investment.storage.migrations._f0_baseline_relations import (
    _ADMISSION,
    _EXPECTED,
    _PREDECESSOR,
    _RELATIONS,
    _SEARCH_PATH,
    _SET_SEARCH_PATH,
    _VERSION_TABLE,
    F0BaselineRelation,
    _read_columns,
)
from dayu.investment.storage.migrations._f0_baseline_routines import read_f0_baseline_routines, read_f0_baseline_triggers
from dayu.investment.storage.migrations._f0_installed_receipt import _integer, _record, _records
from dayu.investment.storage.migrations._migration_authority_roles import assert_migration_authority_roles_absent
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_TARGET = "0007_strict_evidence"
_REMOVED = "candidate_intake_receipts"
_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_ARC = "agent_run_correlations"
_BOUNDARY_FIELDS = frozenset(("database_oid", "sources", "relations", "routines", "schema_acl", "version", "arc_slots"))


def _assert_original_sources(boundary: dict[str, JsonValue]) -> None:
    """将边界来源绑定至磁盘上原八份字节和固定次序。"""
    sources = [
        {"revision": source.revision, "down_revision": source.down_revision, "size": source.size, "sha256": source.sha256}
        for source in _SOURCES
    ]
    if boundary.get("sources") != sources:
        raise PlatformMigrationAdmissionError(_DRIFT)
    _check_historical_sources(_VERSIONS)


def read_f0_retained_0007(
    connection: Connection, lock: MigrationLockWitness, boundary_0008: bytes,
) -> bytes:
    """用可信原 0008 边界证明实际 0007 版本与保留目录，返回其规范字节。

    调用方须先核验边界回执的锚、操作和数据库身份。支持原始 ARC 和已被边界证明的墓碑。
    原 0008 唯一被移除的关系由其冻结迁移负责；本入口校验实库余下身份及完整目录。
    """
    assert_migration_lock(connection, lock)
    assert_migration_authority_roles_absent(connection)
    try:
        boundary = _record(loads(boundary_0008))
        expected = _records(boundary["relations"])
        version = _record(boundary["version"])
        expected_arc = _receipt_slots(boundary_0008)
        schema_before = _record(boundary["schema_acl"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PlatformMigrationAdmissionError(_DRIFT) from exc
    _original(expected_arc)
    if (
        boundary.keys() not in (_BOUNDARY_FIELDS, _BOUNDARY_FIELDS | {"resolved_target"})
        or boundary.get("resolved_target", _PREDECESSOR) != _PREDECESSOR
        or boundary.get("database_oid") != lock.database_oid or version.get("head") != _PREDECESSOR
        or tuple((row["name"], row["rls_enabled"], row["rls_forced"]) for row in expected)
        != tuple((name, private, private) for name, private in _EXPECTED)
        or connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_original_sources(boundary)
    connection.exec_driver_sql(f"LOCK TABLE dayu_platform.{_ARC} IN ACCESS SHARE MODE")
    connection.exec_driver_sql("LOCK TABLE ONLY public.alembic_version IN SHARE MODE")
    preserved = {str(row["name"]): row for row in expected if row["name"] != _REMOVED}
    next_version = {**version, "head": _TARGET}
    expected_indexes = {_integer(index["oid"]) for row in preserved.values() for index in _records(row["indexes"])}
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    try:
        rows = connection.execute(_RELATIONS, {"retired_arc": True}).all()
        actual_arc = read_f0_arc_slots(connection, lock)
    finally:
        connection.execute(_SET_SEARCH_PATH, {"path": path})
    if actual_arc != expected_arc:
        raise PlatformMigrationAdmissionError(_DRIFT)

    schema: F0BaselineSchemaACL | None = None
    seen: set[str] = set()
    indexes_seen: set[int] = set()
    version_seen = False
    for row in rows:
        (
            namespace, namespace_oid, namespace_owner, namespace_acl, name, kind, relation_oid, rowtype_oid, owner_oid,
            enabled, forced, heads, admissible, columns, constraints, indexes, policies, triggers, routines, acl,
            schema_acl, internal_triggers_bound,
        ) = row
        if admissible is not True or internal_triggers_bound is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if namespace == "public":
            column, = _read_columns(_VERSION_TABLE, columns)
            (key,), (index,) = read_f0_baseline_keys(_VERSION_TABLE, constraints, indexes)
            if (
                version_seen or heads != [_TARGET] or policies or triggers
                or (
                    name, kind, namespace_oid, namespace_owner, namespace_acl, relation_oid, rowtype_oid, owner_oid,
                    _column(column), _constraint(key), _index(index),
                    _table_acl(read_f0_baseline_version_acl(acl, owner_oid, column.name)),
                ) != (
                    _VERSION_TABLE, "r", version["schema_oid"], version["schema_owner_oid"], version["schema_raw_acl"],
                    version["relation_oid"], version["rowtype_oid"], version["owner_oid"],
                    version["column"], version["primary_key"], version["primary_index"], version["acl"],
                )
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            version_seen = True
            continue
        if (namespace, namespace_oid) != ("dayu_platform", schema_before["oid"]):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if kind == "i":
            if type(relation_oid) is not int or relation_oid not in expected_indexes or relation_oid in indexes_seen:
                raise PlatformMigrationAdmissionError(_DRIFT)
            indexes_seen.add(relation_oid)
            continue
        if kind != "r" or type(name) is not str or name in seen or name not in preserved:
            raise PlatformMigrationAdmissionError(_DRIFT)
        seen.add(name)
        if name == "organizations":
            schema = read_f0_baseline_schema_acl(schema_acl, owner_oid)
            if (schema.oid, schema.owner_oid, schema.app_oid, schema.audit_oid, schema.raw_acl) != (
                schema_before["oid"], schema_before["owner_oid"], schema_before["app_oid"],
                schema_before["audit_oid"], schema_before["raw_acl"],
            ) or [_routine(item) for item in read_f0_baseline_routines(routines, schema)] != boundary["routines"]:
                raise PlatformMigrationAdmissionError(_DRIFT)
        if schema is None:
            raise PlatformMigrationAdmissionError(_DRIFT)
        native_columns = _read_columns(name, columns)
        keys, physical_indexes = read_f0_baseline_keys(name, constraints, indexes)
        native = F0BaselineRelation(
            name, relation_oid, rowtype_oid, owner_oid, enabled, forced,
            native_columns, keys, physical_indexes, read_f0_baseline_policies(name, enabled, policies),
            read_f0_baseline_triggers(name, triggers),
            read_f0_baseline_table_acl(name, acl, schema, tuple(column.name for column in native_columns)),
        )
        if _relation(native) != preserved[name]:
            raise PlatformMigrationAdmissionError(_DRIFT)
    if not version_seen or seen != preserved.keys() or indexes_seen != expected_indexes:
        raise PlatformMigrationAdmissionError(_DRIFT)
    _assert_original_sources(boundary)
    assert_migration_authority_roles_absent(connection)
    assert_migration_lock(connection, lock)
    return canonical_json_bytes({
        **{key: field for key, field in boundary.items() if key != "resolved_target"},
        "relations": list(preserved.values()),
        "version": next_version,
        "boundary_0008_sha256": sha256(boundary_0008).hexdigest(),
        "resolved_target": _TARGET,
    })
