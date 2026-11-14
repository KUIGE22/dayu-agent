"""在同一根事务核对 F0 安装对象与原 0008 目录身份。"""

from dataclasses import dataclass, replace
from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import (
    read_f0_baseline_table_acl,
    read_f0_baseline_version_acl,
)
from dayu.investment.storage.migrations._f0_baseline_keys import read_f0_baseline_keys
from dayu.investment.storage.migrations._f0_baseline_policies import read_f0_baseline_policies
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt
from dayu.investment.storage.migrations._f0_baseline_relations import (
    _ADMISSION,
    _RELATIONS,
    _SEARCH_PATH,
    _SET_SEARCH_PATH,
    _read_columns,
)
from dayu.investment.storage.migrations._f0_baseline_routines import (
    read_f0_baseline_routines,
    read_f0_baseline_triggers,
)
from dayu.investment.storage.migrations._f0_correlation_guard import _BODY
from dayu.investment.storage.migrations._f0_correlation_v2 import (
    F0CorrelationV2PrivateWitness,
    read_f0_correlation_v2_installed,
)
from dayu.investment.storage.migrations._f0_installed_arc import read_f0_installed_arc
from dayu.investment.storage.migrations._f0_lease_release_guard import (
    _SUCCESSOR_BODY_SHA256,
    _guard_identity,
)
from dayu.investment.storage.migrations._f0_outcome_catalog import F0OutcomeCatalog, read_f0_outcome_catalog
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "F0_INSTALLED_CATALOG_CONFLICT"
_ARC = "agent_run_correlations"
_OUTCOMES = "agent_run_outcome_commits"
_VERSION_TABLE = "alembic_version"
_BODY_DIGESTS = {
    "guard_agent_run_correlations_immutable_columns": sha256(_BODY.encode()).hexdigest(),
    "job_leases_single_release": _SUCCESSOR_BODY_SHA256,
}


@dataclass(frozen=True, slots=True)
class F0InstalledReceiptEvidence:
    """U7 后实库目录及 F/E 角色字节，供后续 I 回执构造。"""

    database_oid: int
    baseline_sha256: str
    catalog_bytes: bytes
    catalog_sha256: str
    function_owner_catalog_bytes: bytes
    executor_catalog_bytes: bytes


def _original_rows(raw: JsonValue, created_oids: set[int], oid_position: int) -> list[JsonValue]:
    """去除已单独核验的新增 OID，保留原始对象与有序列形状；缺失或重复时拒绝。"""
    if not isinstance(raw, list):
        raise PlatformMigrationAdmissionError(_DRIFT)
    remaining = created_oids.copy()
    original: list[JsonValue] = []
    for row in raw:
        if not isinstance(row, list) or len(row) <= oid_position:
            raise PlatformMigrationAdmissionError(_DRIFT)
        oid = row[oid_position]
        if type(oid) is not int:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if oid in remaining:
            remaining.remove(oid)
        else:
            original.append(row)
    if remaining:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return original


def _original_routine_rows(
    raw: JsonValue, created_oids: set[int], baseline: F0BaselineReceipt,
) -> list[JsonValue]:
    """对照两条原地替换的冻结正文，再交由原 0008 例程解码器比较其余字段。"""
    rows = _original_rows(raw, created_oids, 0)
    original = {routine.oid: routine for routine in baseline._baseline.routines}
    adjusted: list[JsonValue] = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 13 or type(row[0]) is not int:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected = original.get(row[0])
        if expected is None:
            raise PlatformMigrationAdmissionError(_DRIFT)
        replacement = _BODY_DIGESTS.get(expected.name)
        if replacement is not None:
            if row[4] != replacement:
                raise PlatformMigrationAdmissionError(_DRIFT)
            row = list(row)
            row[4] = expected.body_sha256
        adjusted.append(row)
    return adjusted


def _check_preserved_catalog(
    connection: Connection,
    baseline: F0BaselineReceipt,
    outcome: F0OutcomeCatalog,
    parent_oids: dict[str, int],
    added_constraints: dict[str, set[int]],
    added_indexes: dict[str, set[int]],
    added_routines: set[int],
) -> dict[str, JsonValue]:
    """比较原表、原例程及版本表，返回五张父表当前 ACL；未声明的漂移时拒绝。"""
    before = baseline._baseline
    expected = {table.name: table for table in before.relations}
    seen: set[str] = set()
    parent_acls: dict[str, JsonValue] = {}
    index_oids: set[int] = set()
    expected_index_oids = {
        *(index.oid for table in before.relations for index in table.indexes),
        *(oid for oids in added_indexes.values() for oid in oids),
        *(index.oid for index in outcome.indexes),
    }
    version_seen = False
    outcome_seen = False
    for row in connection.execute(_RELATIONS):
        (
            namespace, namespace_oid, namespace_owner, namespace_acl,
            name, kind, relation_oid, rowtype_oid, owner_oid, enabled, forced,
            heads, admissible, columns, constraints, indexes, policies, triggers, routines,
            table_acl, _, internal_triggers_bound,
        ) = row
        if admissible is not True or internal_triggers_bound is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if namespace == "public":
            version = before.version
            if version_seen or (
                name, namespace_oid, namespace_owner, namespace_acl, relation_oid, rowtype_oid, owner_oid,
                heads, enabled, forced, policies, triggers,
            ) != (
                _VERSION_TABLE, version.schema_oid, version.schema_owner_oid, version.schema_raw_acl,
                version.relation_oid, version.rowtype_oid, version.owner_oid, [version.head],
                False, False, [], [],
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            if (
                _read_columns(name, columns) != (version.column,)
                or read_f0_baseline_keys(name, constraints, indexes) != ((version.primary_key,), (version.primary_index,))
                or read_f0_baseline_version_acl(table_acl, owner_oid, version.column.name) != version.acl
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            version_seen = True
            continue
        if namespace != "dayu_platform" or namespace_oid != before.schema_acl.oid:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if kind == "i":
            if relation_oid not in expected_index_oids or relation_oid in index_oids:
                raise PlatformMigrationAdmissionError(_DRIFT)
            index_oids.add(relation_oid)
            continue
        if name == _OUTCOMES:
            if outcome_seen or (relation_oid, rowtype_oid, owner_oid) != (
                outcome.relation_oid, outcome.rowtype_oid, outcome.bootstrap_oid,
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            outcome_seen = True
            continue
        table = expected.get(name)
        if table is None or name in seen or (
            relation_oid, rowtype_oid, owner_oid, enabled, forced,
        ) != (table.relation_oid, table.rowtype_oid, table.owner_oid, table.rls_enabled, table.rls_forced):
            raise PlatformMigrationAdmissionError(_DRIFT)
        seen.add(name)
        if name in parent_oids and parent_oids[name] != relation_oid:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if name != _ARC and _read_columns(name, columns) != table.columns:
            raise PlatformMigrationAdmissionError(_DRIFT)
        keys = _original_rows(constraints, added_constraints.get(name, set()), 3)
        physical_indexes = _original_rows(indexes, added_indexes.get(name, set()), 2)
        if (
            read_f0_baseline_keys(name, keys, physical_indexes) != (table.constraints, table.indexes)
            or read_f0_baseline_triggers(name, triggers) != table.triggers
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        # 五张父表的新策略与列权限由 B1 最终目录验证；其余关系逐项比较原 ACL。
        if name not in parent_oids and (
            read_f0_baseline_policies(name, enabled, policies) != table.policies
            or read_f0_baseline_table_acl(
                name, table_acl, before.schema_acl, tuple(column.name for column in table.columns),
            ) != table.acl
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if name in parent_oids:
            parent_acls[name] = table_acl
        if name == "organizations" and read_f0_baseline_routines(
            _original_routine_rows(routines, added_routines, baseline), before.schema_acl,
        ) != before.routines:
            raise PlatformMigrationAdmissionError(_DRIFT)
    if not version_seen or not outcome_seen or seen != expected.keys() or index_oids != expected_index_oids:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return parent_acls


def capture_f0_installed_receipt_evidence(
    connection: Connection, lock: MigrationLockWitness, baseline: F0BaselineReceipt,
    b1_private: F0CorrelationV2PrivateWitness, outcome_private: F0OutcomeCatalog,
) -> F0InstalledReceiptEvidence:
    """在原 0008 根事务中捕获 U7 完成后的目录和角色证据。

    Args:
        connection: 安装和授权所用的 bootstrap 根事务连接。
        lock: 该连接的原迁移锁见证。
        baseline: 同一事务 U1 读到的原始 B 基线。
        b1_private: U6 返回的私有 B1 见证。
        outcome_private: U5 读到的 Q01/O01 目录。

    Returns:
        绑定 B 摘要、已安装目录和最终 F/E 角色的规范字节。

    Raises:
        PlatformMigrationAdmissionError: 身份、目录或授权不闭合。
        DBAPIError: PostgreSQL 目录读取失败，调用方须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    if (
        baseline._lock is not lock or baseline.database_oid != lock.database_oid
        or outcome_private.runtime_grants_applied
        or connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    b1 = read_f0_correlation_v2_installed(connection, lock, b1_private)
    outcome = read_f0_outcome_catalog(connection, b1.function_owner_oid, runtime_grants_applied=True)
    if replace(
        outcome_private, role_dependencies=outcome.role_dependencies, runtime_grants_applied=True,
    ) != outcome or outcome.role_dependencies != frozenset(b1.outcome_dependencies):
        raise PlatformMigrationAdmissionError(_DRIFT)
    arc = read_f0_installed_arc(connection, lock, baseline._arc)
    lease_guard = _guard_identity(connection, _SUCCESSOR_BODY_SHA256)
    constraints: dict[str, set[int]] = {}
    indexes: dict[str, set[int]] = {}
    for key in arc.constraints:
        constraints.setdefault(key.relation, set()).add(key.oid)
    for index in arc.indexes:
        indexes.setdefault(index.relation, set()).add(index.oid)
    parent_acls = _check_preserved_catalog(
        connection, baseline, outcome, {name: oid for name, oid, _ in b1.parent_identities},
        constraints, indexes, {*(oid for _, oid in b1.routines), *(routine.oid for routine in outcome.routines)},
    )
    connection.execute(_SET_SEARCH_PATH, {"path": path})
    assert_migration_lock(connection, lock)
    function_owner: JsonValue = loads(b1.function_owner_catalog_bytes)
    executor: JsonValue = loads(b1.executor_catalog_bytes)
    catalog: dict[str, JsonValue] = {
        "database_oid": lock.database_oid,
        "baseline_sha256": baseline.catalog_sha256,
        "observed_alembic_head": baseline._baseline.version.head,
        "preserved_relations": [table.relation_oid for table in baseline._baseline.relations],
        "parent_acls": parent_acls,
        "lease_release_guard": {
            "routine_oid": lease_guard[0], "trigger_oid": lease_guard[1], "relation_oid": lease_guard[2],
            "body_sha256": _SUCCESSOR_BODY_SHA256,
        },
        "function_owner": function_owner,
        "system_executor": executor,
        **arc.receipt_fields(),
        **b1.receipt_fields(),
        **outcome.receipt_fields(),
    }
    raw = canonical_json_bytes(catalog)
    return F0InstalledReceiptEvidence(
        lock.database_oid, baseline.catalog_sha256, raw, sha256(raw).hexdigest(),
        b1.function_owner_catalog_bytes, b1.executor_catalog_bytes,
    )
