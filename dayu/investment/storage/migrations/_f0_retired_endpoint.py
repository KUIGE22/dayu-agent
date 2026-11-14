"""核对候选 F0 回退后原 0008 目录及新增 ARC 列留下的物理墓碑。"""

from hashlib import sha256
from json import loads

from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import (
    F0RetiredArc,
    _dropped,
    _installed,
    _original,
    _receipt_slots,
    read_f0_arc_slots,
)
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_baseline_receipt import (
    F0BaselineReceipt,
    _assert_arc,
    _baseline_fields,
    capture_f0_baseline_receipt,
)
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR, _SEARCH_PATH, _SET_SEARCH_PATH
from dayu.investment.storage.migrations._f0_parent_security import _TABLES as _CHANGED_PARENTS
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_authority_roles import assert_migration_authority_roles_absent
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "F0_RETIRED_CATALOG_CONFLICT"
_ARC = "agent_run_correlations"
_RETIREMENT_FIELDS = frozenset(("resolved_target", "attempt_sha256", "sources_at_retirement"))


def _record(value: JsonValue) -> dict[str, JsonValue]:
    """返回目录记录对象；字段类型不符时拒绝。"""
    if not isinstance(value, dict):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return value


def _acl_grants(value: JsonValue) -> dict[str, JsonValue]:
    """保留表和列的有效权限，不把撤销后数组顺序作为权限差异。"""
    acl = _record(value)
    return {"grants": acl["grants"], "columns": acl["columns"]}


def _preserved_relation(relation: JsonValue) -> JsonValue:
    """按冻结逆投影比较原表，只容许五个已改策略 OID 与 ACL 表示变化。"""
    table = _record(relation)
    if table["name"] not in _CHANGED_PARENTS:
        return table
    policies = table["policies"]
    if not isinstance(policies, list) or len(policies) != 1:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    policy = {key: field for key, field in _record(policies[0]).items() if key != "oid"}
    return {**table, "policies": [policy], "acl": _acl_grants(table["acl"])}


def _inverse_projection(catalog: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """返回比较所需的原 0008 目录；原始 ACL 与墓碑另由调用方保留。"""
    tables = catalog["relations"]
    if not isinstance(tables, list):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    schema = _record(catalog["schema_acl"])
    return {
        **{key: field for key, field in catalog.items() if key != "arc_slots"},
        "relations": [_preserved_relation(table) for table in tables],
        "schema_acl": {key: field for key, field in schema.items() if key != "raw_acl"},
    }


def retired_baseline_bytes(catalog: bytes) -> bytes:
    """从经可信 R 证明的后像提取下一次 B 所需的原目录字节。"""
    fields = _record(loads(catalog))
    if fields.get("resolved_target") != _PREDECESSOR or not _RETIREMENT_FIELDS <= fields.keys():
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return canonical_json_bytes({key: value for key, value in fields.items() if key not in _RETIREMENT_FIELDS})


def capture_f0_reup_baseline(
    connection: Connection, lock: MigrationLockWitness, retired: F0RetiredArc, retired_catalog: bytes,
) -> F0BaselineReceipt:
    """将同根已核 R、实库目录及物理墓碑逐字绑定至本轮 B。"""
    if retired._lock is not lock:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    baseline = capture_f0_baseline_receipt(connection, lock, retired_arc=retired.catalog)
    if baseline.catalog_bytes != retired_baseline_bytes(retired_catalog):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return baseline


def read_f0_retired_endpoint(
    connection: Connection, lock: MigrationLockWitness, baseline_bytes: bytes, installed_bytes: bytes,
) -> bytes:
    """读取回退到原 0008 的完整目录，核对原 B 及 I 的物理谱系。

    Args:
        connection: 已准入且持有全局迁移锁的 PostgreSQL 根事务。
        lock: 同一连接和顶层事务的锁见证。
        baseline_bytes: 调用方已通过外部锚及完整回执图验证的 B 原像。
        installed_bytes: 同一历史中要退休的 I 后像。

    Returns:
        供 R 及独立读回比对的规范字节，保留实际策略 OID 和原始 ACL。

    Raises:
        PlatformMigrationAdmissionError: 原定义、实库身份或墓碑不符。
        DBAPIError: 数据库核对失败，调用方须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    original = _record(loads(baseline_bytes))
    installed = _record(loads(installed_bytes))
    if (
        original["database_oid"] != lock.database_oid
        or installed.get("database_oid") != lock.database_oid
        or installed.get("baseline_sha256") != sha256(baseline_bytes).hexdigest()
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    prior_arc = _receipt_slots(baseline_bytes)
    installed_arc = _receipt_slots(installed_bytes)
    _original(prior_arc)
    _installed(prior_arc, installed_arc)
    assert_migration_authority_roles_absent(connection)
    assert_f0_predecessor_lineage(connection)
    connection.exec_driver_sql("LOCK TABLE ONLY public.alembic_version IN SHARE MODE")
    baseline = read_f0_baseline(connection, lock, retired_arc=True)
    search_path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    try:
        arc = read_f0_arc_slots(connection, lock)
        _assert_arc(connection, next(table for table in baseline.relations if table.name == _ARC), arc)
    finally:
        connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    if (
        (arc.relation_oid, arc.rowtype_oid) != (prior_arc.relation_oid, prior_arc.rowtype_oid)
        or tuple(column.without_acl() for column in arc.attributes) != (
            *(column.without_acl() for column in prior_arc.attributes),
            *(_dropped(column) for column in installed_arc.attributes[len(prior_arc.attributes):]),
        )
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    actual = _baseline_fields(baseline, lock.database_oid)
    if _inverse_projection(actual) != _inverse_projection(original):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_authority_roles_absent(connection)
    assert_migration_lock(connection, lock)
    return canonical_json_bytes({**actual, **arc.receipt_fields(), "resolved_target": _PREDECESSOR})
