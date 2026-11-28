"""在同一根事务核对 F0 安装对象与原 0008 目录身份。"""

from dataclasses import dataclass, field, replace
from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import _receipt_slots
from dayu.investment.storage.migrations._f0_baseline_acl import (
    F0BaselineSchemaACL,
    read_f0_baseline_table_acl,
    read_f0_baseline_version_acl,
)
from dayu.investment.storage.migrations._f0_baseline_keys import read_f0_baseline_keys
from dayu.investment.storage.migrations._f0_baseline_policies import read_f0_baseline_policies
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    F0BaselineReceipt,
    _column,
    _constraint,
    _index,
    _routine,
    _table_acl,
)
from dayu.investment.storage.migrations._f0_baseline_relations import (
    _ADMISSION,
    _PREDECESSOR,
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
    F0CorrelationV2InstalledWitness,
    F0CorrelationV2PrivateWitness,
    read_f0_correlation_v2_installed,
    reread_f0_correlation_v2_installed,
)
from dayu.investment.storage.migrations._f0_installed_arc import read_f0_installed_arc
from dayu.investment.storage.migrations._f0_lease_release_guard import (
    _SUCCESSOR_BODY_SHA256,
    _guard_identity,
)
from dayu.investment.storage.migrations._f0_outcome_catalog import F0OutcomeCatalog, read_f0_outcome_catalog
from dayu.investment.storage.migrations._f0_predecessor import _LOCK_PARENTS
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from dayu.investment.storage.migrations._f0_extension_scope import original_f0_platform_rows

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
    observed_head: str
    _lock: MigrationLockWitness = field(repr=False, compare=False)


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
    raw: JsonValue, created_oids: set[int], baseline: list[dict[str, JsonValue]],
) -> list[JsonValue]:
    """对照两条原地替换的冻结正文，再交由原 0008 例程解码器比较其余字段。"""
    rows = _original_rows(raw, created_oids, 0)
    original = {_integer(routine["oid"]): routine for routine in baseline}
    adjusted: list[JsonValue] = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 13 or type(row[0]) is not int:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected = original.get(row[0])
        if expected is None:
            raise PlatformMigrationAdmissionError(_DRIFT)
        name = expected["name"]
        if type(name) is not str:
            raise PlatformMigrationAdmissionError(_DRIFT)
        replacement = _BODY_DIGESTS.get(name)
        if replacement is not None:
            if row[4] != replacement:
                raise PlatformMigrationAdmissionError(_DRIFT)
            row = list(row)
            row[4] = expected["body_sha256"]
        adjusted.append(row)
    return adjusted


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """读取已锚定的 B 目录对象；记录形状不符时拒绝。"""
    if not isinstance(value, dict):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return value


def _records(value: JsonValue) -> list[dict[str, JsonValue]]:
    """读取已锚定的 B 目录记录序列；形状不符时拒绝。"""
    if not isinstance(value, list):
        raise PlatformMigrationAdmissionError(_DRIFT)
    return [_record(item) for item in value]


def _integer(value: JsonValue) -> int:
    """读取原生正整数身份；布尔值和无效身份时拒绝。"""
    if type(value) is not int or value <= 0:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return value


def _check_preserved_catalog(
    connection: Connection,
    baseline: dict[str, JsonValue],
    expected_head: str,
    outcome: F0OutcomeCatalog,
    parent_oids: dict[str, int],
    added_constraints: dict[str, set[int]],
    added_indexes: dict[str, set[int]],
    added_routines: set[int],
) -> dict[str, JsonValue]:
    """比较原表、原例程及版本表，返回五张父表当前 ACL；未声明的漂移时拒绝。"""
    tables = _records(baseline["relations"])
    expected: dict[str, dict[str, JsonValue]] = {}
    for table in tables:
        name = table["name"]
        if type(name) is not str or name in expected:
            raise PlatformMigrationAdmissionError(_DRIFT)
        expected[name] = table
    version = _record(baseline["version"])
    prior_routines = _records(baseline["routines"])
    schema = _record(baseline["schema_acl"])
    # 原 ACL 解码器只使用这三个身份及 grantor；原 ACL 字节逐条与 B 对照。
    schema_acl = F0BaselineSchemaACL(
        _integer(schema["oid"]), _integer(schema["owner_oid"]), _integer(schema["app_oid"]),
        _integer(schema["audit_oid"]), (), None, True,
    )
    seen: set[str] = set()
    parent_acls: dict[str, JsonValue] = {}
    index_oids: set[int] = set()
    expected_index_oids = {
        *(_integer(index["oid"]) for table in tables for index in _records(table["indexes"])),
        *(oid for oids in added_indexes.values() for oid in oids),
        *(index.oid for index in outcome.indexes),
    }
    version_seen = False
    outcome_seen = False
    for row in original_f0_platform_rows(connection, connection.execute(_RELATIONS, {"retired_arc": True}).all()):
        (
            namespace, namespace_oid, namespace_owner, namespace_acl,
            name, kind, relation_oid, rowtype_oid, owner_oid, enabled, forced,
            heads, admissible, columns, constraints, indexes, policies, triggers, routines,
            table_acl, _, internal_triggers_bound,
        ) = row
        if admissible is not True or internal_triggers_bound is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if (type(name) is not str or type(enabled) is not bool or type(forced) is not bool
                or type(relation_oid) is not int or type(rowtype_oid) is not int or type(owner_oid) is not int):
            raise PlatformMigrationAdmissionError(_DRIFT)
        if namespace == "public":
            if version_seen or (
                name, namespace_oid, namespace_owner, namespace_acl, relation_oid, rowtype_oid, owner_oid,
                heads, enabled, forced, policies, triggers,
            ) != (
                _VERSION_TABLE, version["schema_oid"], version["schema_owner_oid"], version["schema_raw_acl"],
                version["relation_oid"], version["rowtype_oid"], version["owner_oid"], [expected_head],
                False, False, [], [],
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
            (column,) = _read_columns(name, columns)
            (key,), (index,) = read_f0_baseline_keys(name, constraints, indexes)
            if (_column(column), _constraint(key), _index(index), _table_acl(
                read_f0_baseline_version_acl(table_acl, owner_oid, column.name),
            )) != (version["column"], version["primary_key"], version["primary_index"], version["acl"]):
                raise PlatformMigrationAdmissionError(_DRIFT)
            version_seen = True
            continue
        if namespace != "dayu_platform" or namespace_oid != schema_acl.oid:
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
        ) != tuple(table[key] for key in ("relation_oid", "rowtype_oid", "owner_oid", "rls_enabled", "rls_forced")):
            raise PlatformMigrationAdmissionError(_DRIFT)
        seen.add(name)
        if name in parent_oids and parent_oids[name] != relation_oid:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if name == _ARC:
            if not isinstance(columns, list):
                raise PlatformMigrationAdmissionError(_DRIFT)
            columns = columns[:len(_records(table["columns"]))]
        live_columns = _read_columns(name, columns)
        if [_column(column) for column in live_columns] != table["columns"]:
            raise PlatformMigrationAdmissionError(_DRIFT)
        keys = _original_rows(constraints, added_constraints.get(name, set()), 3)
        physical_indexes = _original_rows(indexes, added_indexes.get(name, set()), 2)
        live_keys, live_indexes = read_f0_baseline_keys(name, keys, physical_indexes)
        live_triggers = read_f0_baseline_triggers(name, triggers)
        trigger_fields = [
            {"oid": trigger.oid, "name": trigger.name, "routine_oid": trigger.routine_oid,
             "routine_name": trigger.routine_name, "event_mask": trigger.event_mask}
            for trigger in live_triggers
        ]
        if (
            [_constraint(key) for key in live_keys] != table["constraints"]
            or [_index(index) for index in live_indexes] != table["indexes"]
            or trigger_fields != table["triggers"]
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        # 五张父表的新策略与列权限由 B1 最终目录验证；其余关系逐项比较原 ACL。
        if name not in parent_oids:
            live_policies = [
                {"name": policy.name, "oid": policy.oid, "role_oid": policy.role_oid,
                 "command": policy.command, "permissive": policy.permissive,
                 "using_sql": policy.using_sql, "check_sql": policy.check_sql}
                for policy in read_f0_baseline_policies(name, enabled, policies)
            ]
            live_acl = _table_acl(read_f0_baseline_table_acl(
                name, table_acl, schema_acl, tuple(column.name for column in live_columns),
            ))
            if live_policies != table["policies"] or live_acl != table["acl"]:
                raise PlatformMigrationAdmissionError(_DRIFT)
        if name in parent_oids:
            parent_acls[name] = table_acl
        if name == "organizations":
            live_routines = read_f0_baseline_routines(
                _original_routine_rows(routines, added_routines, prior_routines), schema_acl,
            )
            if [_routine(routine) for routine in live_routines] != prior_routines:
                raise PlatformMigrationAdmissionError(_DRIFT)
    if not version_seen or not outcome_seen or seen != expected.keys() or index_oids != expected_index_oids:
        raise PlatformMigrationAdmissionError(_DRIFT)
    return parent_acls


def capture_f0_installed_receipt_evidence(
    connection: Connection, lock: MigrationLockWitness, baseline: F0BaselineReceipt,
    b1_private: F0CorrelationV2PrivateWitness, outcome_private: F0OutcomeCatalog,
    *, expected_head: str = _PREDECESSOR,
) -> F0InstalledReceiptEvidence:
    """在原 0008 根事务中捕获 U7 完成后的目录和角色证据。

    Args:
        connection: 安装和授权所用的 bootstrap 根事务连接。
        lock: 该连接的原迁移锁见证。
        baseline: 同一事务 U1 读到的原始 B 基线。
        b1_private: U6 返回的私有 B1 见证。
        outcome_private: U5 读到的 Q01/O01 目录。
        expected_head: 当前根事务实际可读的 0008 或候选 0010。

    Returns:
        绑定 B 摘要、已安装目录和最终 F/E 角色的规范字节。

    Raises:
        PlatformMigrationAdmissionError: 身份、目录或授权不闭合。
        DBAPIError: PostgreSQL 目录读取失败，调用方须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    if (
        baseline._lock is not lock or baseline.database_oid != lock.database_oid
        or expected_head not in (_PREDECESSOR, _F0_REVISION)
        or outcome_private.runtime_grants_applied
        or connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    b1 = read_f0_correlation_v2_installed(connection, lock, b1_private, expected_head=expected_head)
    outcome = read_f0_outcome_catalog(connection, b1.function_owner_oid, runtime_grants_applied=True)
    if replace(
        outcome_private, role_dependencies=outcome.role_dependencies, runtime_grants_applied=True,
    ) != outcome or outcome.role_dependencies != frozenset(b1.outcome_dependencies):
        raise PlatformMigrationAdmissionError(_DRIFT)
    evidence = _capture_endpoint(connection, lock, baseline.catalog_bytes, expected_head, b1, outcome)
    connection.execute(_SET_SEARCH_PATH, {"path": path})
    assert_migration_lock(connection, lock)
    return evidence


def reread_f0_installed_receipt_evidence(
    connection: Connection, lock: MigrationLockWitness, baseline_bytes: bytes,
    function_owner_oid: int, executor_oid: int,
) -> F0InstalledReceiptEvidence:
    """从已提交的 B 原像和实库重新生成候选 0010 后像。

    调用方须已将 baseline_bytes 绑定到当前外部锚、原尝试和 B/F/E/I。
    全局锁、组织表锁及原四表锁在返回时仍由同一事务持有。实库漂移或锁冲突时拒绝。
    """
    assert_migration_lock(connection, lock)
    if connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_DRIFT)
    # 在首次读取策略前阻止同 OID ALTER POLICY。若调用方已持 Job 锁，NOWAIT 避免反向等待。
    connection.exec_driver_sql("LOCK TABLE ONLY dayu_platform.organizations IN ACCESS SHARE MODE NOWAIT")
    connection.exec_driver_sql(_LOCK_PARENTS)
    connection.exec_driver_sql("LOCK TABLE ONLY public.alembic_version IN SHARE MODE")
    path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    b1 = reread_f0_correlation_v2_installed(connection, lock, function_owner_oid, executor_oid)
    outcome = read_f0_outcome_catalog(connection, function_owner_oid, runtime_grants_applied=True)
    if outcome.role_dependencies != frozenset(b1.outcome_dependencies):
        raise PlatformMigrationAdmissionError(_DRIFT)
    evidence = _capture_endpoint(connection, lock, baseline_bytes, _F0_REVISION, b1, outcome)
    connection.execute(_SET_SEARCH_PATH, {"path": path})
    assert_migration_lock(connection, lock)
    return evidence


def _capture_endpoint(
    connection: Connection, lock: MigrationLockWitness, baseline_bytes: bytes, expected_head: str,
    b1: F0CorrelationV2InstalledWitness, outcome: F0OutcomeCatalog,
) -> F0InstalledReceiptEvidence:
    """组合已核的 B1 与 Q01 对象及实库目录；目录或身份漂移时拒绝。"""
    if type(b1) is not F0CorrelationV2InstalledWitness:
        raise PlatformMigrationAdmissionError(_DRIFT)
    baseline = _record(loads(baseline_bytes))
    schema = _record(baseline["schema_acl"])
    if (
        baseline["database_oid"] != lock.database_oid
        or (schema["app_oid"], schema["audit_oid"]) != b1.runtime_roles
        or (schema["oid"], schema["owner_oid"]) != (outcome.namespace_oid, outcome.bootstrap_oid)
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    arc = read_f0_installed_arc(connection, lock, _receipt_slots(baseline_bytes))
    lease_guard = _guard_identity(connection, _SUCCESSOR_BODY_SHA256)
    constraints: dict[str, set[int]] = {}
    indexes: dict[str, set[int]] = {}
    for key in arc.constraints:
        constraints.setdefault(key.relation, set()).add(key.oid)
    for index in arc.indexes:
        indexes.setdefault(index.relation, set()).add(index.oid)
    parent_acls = _check_preserved_catalog(
        connection, baseline, expected_head, outcome, {name: oid for name, oid, _ in b1.parent_identities},
        constraints, indexes, {*(oid for _, oid in b1.routines), *(routine.oid for routine in outcome.routines)},
    )
    function_owner: JsonValue = loads(b1.function_owner_catalog_bytes)
    executor: JsonValue = loads(b1.executor_catalog_bytes)
    baseline_sha256 = sha256(baseline_bytes).hexdigest()
    catalog: dict[str, JsonValue] = {
        "database_oid": lock.database_oid,
        "baseline_sha256": baseline_sha256,
        "observed_alembic_head": expected_head,
        "preserved_relations": [_integer(table["relation_oid"]) for table in _records(baseline["relations"])],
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
        lock.database_oid, baseline_sha256, raw, sha256(raw).hexdigest(),
        b1.function_owner_catalog_bytes, b1.executor_catalog_bytes, expected_head, lock,
    )
