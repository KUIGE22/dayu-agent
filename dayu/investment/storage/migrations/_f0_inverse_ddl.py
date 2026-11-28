"""B5 在已提交的候选 F0 端点执行受限的物理逆迁移。"""

import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import F0ArcSlots, _dropped, _receipt_slots, read_f0_arc_slots
from dayu.investment.storage.migrations._f0_correlation_schema import (
    _LEGACY_GUARD_BODY,
    _read_correlation_guard_identity,
)
from dayu.investment.storage.migrations._f0_correlation_v2 import _FUNCTIONS
from dayu.investment.storage.migrations._f0_installed_arc import F0InstalledArc, read_f0_installed_arc
from dayu.investment.storage.migrations._f0_installed_receipt import _integer, _record, _records
from dayu.investment.storage.migrations._f0_inverse_preflight import assert_f0_inverse_data_empty
from dayu.investment.storage.migrations._f0_lease_release_guard import (
    _ORIGINAL_BODY_SHA256,
    _SUCCESSOR_BODY_SHA256,
    _guard_identity,
)
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._f0_outcome_catalog import _COLUMNS, F0OutcomeCatalog, read_f0_outcome_catalog
from dayu.investment.storage.migrations._f0_parent_security import (
    _APP,
    _APP_UPDATE_COLUMNS,
    _ARC_COLUMNS,
    _AUDIT,
    _LOCK_ONLY_POLICY,
    _LOCK_ONLY_TABLES,
    _OWNER,
    _OWNER_GRANTS,
    _TABLES,
    _assert_security_catalog,
)
from dayu.investment.storage.migrations._f0_reconcile_install import reconcile_f0_first_upgrade
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import _read_anchor_identity
from dayu.investment.storage.migrations._migration_authority_roles import read_migration_authority_roles
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "MIGRATION_INVERSE_CATALOG_CONFLICT"
_DEPENDENCY = "MIGRATION_INVERSE_UNEXPECTED_DEPENDENCY"
_ARC = "dayu_platform.agent_run_correlations"
_OUTCOME = "dayu_platform.agent_run_outcome_commits"
_OUTCOME_CALLS = (
    "dayu_platform.read_agent_run_outcome_v1(pg_catalog.uuid,pg_catalog.text)",
    "dayu_platform.commit_agent_run_outcome_v1("
    "pg_catalog.uuid,pg_catalog.text,pg_catalog.uuid,pg_catalog.uuid,pg_catalog.text,"
    "pg_catalog.uuid,pg_catalog.int8,pg_catalog.text,pg_catalog.uuid,pg_catalog.int8,"
    "pg_catalog.text,pg_catalog.text,pg_catalog.bytea,pg_catalog.text,pg_catalog.text,"
    "pg_catalog.int4,pg_catalog.bytea,pg_catalog.text,pg_catalog.uuid,pg_catalog.int8,pg_catalog.text)",
)
_B1_CALLS = tuple(f"dayu_platform.{name}({arguments[0]})" for name, arguments in _FUNCTIONS.items())
_PARTIAL_INDEX = "uq_arc_one_active_invocation_authority_per_job"
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
_EXCLUSIVE_TABLES = (
    "LOCK TABLE dayu_platform.organizations, dayu_platform.job_runs, dayu_platform.job_attempts,"
    f" dayu_platform.job_leases, {_ARC}, {_OUTCOME} IN ACCESS EXCLUSIVE MODE NOWAIT"
)

# 0003 原守卫正文的字节（由 _ORIGINAL_BODY_SHA256 独立核对）。
_ORIGINAL_LEASE_BODY = """
        BEGIN
            IF NEW.released_at IS NOT NULL THEN
                IF OLD.released_at IS NOT NULL THEN
                    RAISE EXCEPTION 'job lease already released';
                END IF;
                IF NEW.release_reason IS NULL OR NEW.released_at < OLD.acquired_at THEN
                    RAISE EXCEPTION 'job lease release fields invalid';
                END IF;
            ELSIF NEW.release_reason IS NOT NULL THEN
                RAISE EXCEPTION 'job lease release fields must be paired';
            END IF;
            RETURN NEW;
        END;
        """

# PostgreSQL 会随列/表自动删 auto/internal 对象，即便指定 RESTRICT。
# 外部依赖预查使用已核对象 OID，独立于将执行的名字和 DDL。
_UNKNOWN_DEPENDENCIES = text("""
WITH owned AS (
    SELECT kind::pg_catalog.regclass::pg_catalog.oid AS classid, oid, slot
    FROM pg_catalog.jsonb_to_recordset(CAST(:owned AS pg_catalog.jsonb))
        AS item(kind pg_catalog.text, oid pg_catalog.oid, slot pg_catalog.int4)
    UNION ALL
    SELECT 'pg_catalog.pg_type'::pg_catalog.regclass::pg_catalog.oid, t.typarray, 0
    FROM pg_catalog.pg_type AS t WHERE t.oid = :outcome_rowtype
    UNION ALL
    SELECT 'pg_catalog.pg_class'::pg_catalog.regclass::pg_catalog.oid, t.reltoastrelid, 0
    FROM pg_catalog.pg_class AS t WHERE t.oid = :outcome_table AND t.reltoastrelid <> 0
    UNION ALL
    SELECT 'pg_catalog.pg_class'::pg_catalog.regclass::pg_catalog.oid, x.indexrelid, 0
    FROM pg_catalog.pg_class AS t JOIN pg_catalog.pg_index AS x ON x.indrelid = t.reltoastrelid
    WHERE t.oid = :outcome_table
    UNION ALL
    SELECT 'pg_catalog.pg_attrdef'::pg_catalog.regclass::pg_catalog.oid, a.oid, 0
    FROM pg_catalog.pg_attrdef AS a WHERE a.adrelid = :arc AND a.adnum = ANY(:arc_slots)
)
SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_depend AS d
    JOIN owned AS target ON target.classid = d.refclassid AND target.oid = d.refobjid
        AND (target.slot = 0 OR target.slot = d.refobjsubid)
    WHERE NOT EXISTS (
        SELECT 1 FROM owned AS child WHERE child.classid = d.classid AND child.oid = d.objid
        AND (child.slot = 0 OR child.slot = d.objsubid)
    )
)
""")


def _assert_no_foreign_dependencies(
    connection: Connection, arc: F0InstalledArc, outcome: F0OutcomeCatalog,
    added_slots: tuple[int, ...], b1_routine_oids: tuple[int, ...],
) -> None:
    """按目录对象类型和 OID，拒绝会阻塞或被自动删除的外来对象。"""
    objects = {
        "pg_class": (
            outcome.relation_oid, *(index.oid for index in outcome.indexes), *(index.oid for index in arc.indexes),
        ),
        "pg_type": (outcome.rowtype_oid,),
        "pg_constraint": (*(key.oid for key in outcome.constraints), *(key.oid for key in arc.constraints)),
        "pg_proc": (*(routine.oid for routine in outcome.routines), *b1_routine_oids),
        "pg_policy": (outcome.policy_oid,),
        "pg_trigger": (
            outcome.guard_trigger_oid,
            *(oid for key in outcome.constraints if key.parent for oid in key.parent.ri_trigger_oids),
            *(oid for key in arc.constraints for oid in key.ri_trigger_oids),
        ),
    }
    owned = [
        {"kind": f"pg_catalog.{kind}", "oid": oid, "slot": 0}
        for kind, oids in objects.items() for oid in oids
    ]
    owned.extend({"kind": "pg_catalog.pg_class", "oid": arc.catalog.relation_oid, "slot": slot} for slot in added_slots)
    if connection.execute(_UNKNOWN_DEPENDENCIES, {
        "owned": json.dumps(owned),
        "outcome_table": outcome.relation_oid,
        "outcome_rowtype": outcome.rowtype_oid,
        "arc": arc.catalog.relation_oid,
        "arc_slots": list(added_slots),
    }).scalar_one() is not False:
        raise PlatformMigrationAdmissionError(_DEPENDENCY)


def _restore_guards(connection: Connection) -> None:
    """用冻结原正文就地恢复函数，并检查保留的函数及触发器身份。"""
    before = _guard_identity(connection, _SUCCESSOR_BODY_SHA256)
    for name, body in (
        ("guard_agent_run_correlations_immutable_columns", _LEGACY_GUARD_BODY),
        ("job_leases_single_release", _ORIGINAL_LEASE_BODY),
    ):
        connection.exec_driver_sql(
            f"CREATE OR REPLACE FUNCTION dayu_platform.{name}() "
            f"RETURNS pg_catalog.trigger AS $guard${body}$guard$ LANGUAGE plpgsql"
        )
    if _guard_identity(connection, _ORIGINAL_BODY_SHA256) != before:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _restore_parent_security(connection: Connection) -> None:
    """撤销仅本版新增的授权，恢复原 ARC app 写权限和五项策略。"""
    for table in _LOCK_ONLY_TABLES:
        connection.exec_driver_sql(f"DROP POLICY {_LOCK_ONLY_POLICY} ON dayu_platform.{table} RESTRICT")
    for grant in _OWNER_GRANTS:
        connection.exec_driver_sql(grant.replace("GRANT ", "REVOKE ", 1).replace(" TO ", " FROM ", 1).rstrip(";") + " RESTRICT")
    columns = ", ".join(_APP_UPDATE_COLUMNS["agent_run_correlations"])
    connection.exec_driver_sql(f"GRANT INSERT ON TABLE {_ARC} TO {_APP}")
    connection.exec_driver_sql(f"GRANT UPDATE ({columns}) ON TABLE {_ARC} TO {_APP}")
    for table in _TABLES:
        relation = f"dayu_platform.{table}"
        key = "id" if table == "organizations" else "tenant_id"
        predicate = f"(NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::pg_catalog.uuid = {key})"
        connection.exec_driver_sql(f"DROP POLICY tenant_isolation ON {relation} RESTRICT")
        connection.exec_driver_sql(
            f"CREATE POLICY tenant_isolation ON {relation} FOR ALL TO {_APP} "
            f"USING ({predicate}) WITH CHECK ({predicate})"
        )
    connection.exec_driver_sql(f"REVOKE USAGE ON SCHEMA dayu_platform FROM {_OWNER} RESTRICT")
    _assert_security_catalog(connection, installed=False)


def apply_f0_inverse_ddl(
    connection: Connection, lock: MigrationLockWitness, *, anchor_path: Path,
    installed_operation_id: UUID, source_hashes: F0MigrationAttemptSources,
) -> F0ArcSlots:
    """在同一根事务验证已提交 I 并删除 F0 对象，返回原生退休 ARC 槽。

    调用方须已持久化自己的回退尝试，负责之后的版本 CAS、端点检查和 R 写入。
    任何拒绝或 PostgreSQL 异常须传播给根事务并整体回滚。
    """
    assert_migration_lock(connection, lock)
    if reconcile_f0_first_upgrade(connection, lock, anchor_path, installed_operation_id, source_hashes) != "COMMITTED":
        raise PlatformMigrationAdmissionError(_CONFLICT)
    # 应用先锁组织再锁 Job。此事务已持有四张父表锁，升锁用 NOWAIT 避免反向等待。
    # 获得全部排他锁后再次核对安装目录和空表，随后才允许第一条 REVOKE。
    connection.exec_driver_sql(_EXCLUSIVE_TABLES)
    if reconcile_f0_first_upgrade(connection, lock, anchor_path, installed_operation_id, source_hashes) != "COMMITTED":
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_f0_inverse_data_empty(connection, lock)
    carrier = _read_anchor_identity(anchor_path)
    baseline, owner, executor, installed = read_locked_migration_authority_history(connection, lock, carrier)[-4:]
    prior = _receipt_slots(baseline.after_catalog)
    arc = read_f0_installed_arc(connection, lock, prior)
    outcome = read_f0_outcome_catalog(connection, owner.object_oid, runtime_grants_applied=True)
    b1 = _record(_record(json.loads(installed.after_catalog))["b1"])
    b1_routines = tuple(_integer(routine["oid"]) for routine in _records(b1["routines"]))
    added = arc.catalog.attributes[len(prior.attributes):]
    _assert_no_foreign_dependencies(connection, arc, outcome, tuple(column.number for column in added), b1_routines)

    path = connection.exec_driver_sql("SHOW search_path").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    for signature in (*_OUTCOME_CALLS, *_B1_CALLS):
        connection.exec_driver_sql(f"REVOKE EXECUTE ON FUNCTION {signature} FROM {_APP} RESTRICT")
        connection.exec_driver_sql(f"DROP FUNCTION {signature} RESTRICT")
    outcome_columns = ", ".join(column[0] for column in _COLUMNS)
    connection.exec_driver_sql(
        f"REVOKE SELECT ({outcome_columns}), INSERT ({outcome_columns}) ON TABLE {_OUTCOME} FROM {_OWNER} RESTRICT"
    )
    connection.exec_driver_sql(f"REVOKE SELECT ON TABLE {_OUTCOME} FROM {_AUDIT} RESTRICT")
    connection.exec_driver_sql(f"DROP TRIGGER tr_q001_storage_v1 ON {_OUTCOME} RESTRICT")
    connection.exec_driver_sql("DROP FUNCTION dayu_platform.guard_q001_storage_v1() RESTRICT")
    connection.exec_driver_sql(f"DROP TABLE {_OUTCOME} RESTRICT")

    arc_columns = ", ".join(_ARC_COLUMNS)
    app_columns = ", ".join(_APP_UPDATE_COLUMNS["agent_run_correlations"])
    connection.exec_driver_sql(
        f"REVOKE SELECT ({arc_columns}), INSERT ({arc_columns}), UPDATE ({app_columns}) "
        f"ON TABLE {_ARC} FROM {_OWNER} RESTRICT"
    )
    _restore_guards(connection)
    connection.exec_driver_sql(f"DROP INDEX dayu_platform.{_PARTIAL_INDEX} RESTRICT")
    # ARC 的两个外键先退，之后才能删除 attempt/lease 的支撑唯一键。
    for key in sorted(arc.constraints, key=lambda item: item.relation != "agent_run_correlations"):
        connection.exec_driver_sql(f"ALTER TABLE dayu_platform.{key.relation} DROP CONSTRAINT {key.name} RESTRICT")
    for column in reversed(added):
        connection.exec_driver_sql(f"ALTER TABLE {_ARC} DROP COLUMN {column.name} RESTRICT")
    _restore_parent_security(connection)
    arc_guard = _read_correlation_guard_identity(connection, _LEGACY_GUARD_BODY)
    guard = _record(b1["guard"])
    if arc_guard != tuple(_integer(guard[field]) for field in ("relation_oid", "routine_oid", "trigger_oid")):
        raise PlatformMigrationAdmissionError(_CONFLICT)

    actual_owner, actual_executor = read_migration_authority_roles(connection)
    if (
        (actual_owner["role_oid"], actual_executor["role_oid"]) != (owner.object_oid, executor.object_oid)
        or actual_owner["shared_dependencies"] or actual_executor["shared_dependencies"]
    ):
        raise PlatformMigrationAdmissionError(_DEPENDENCY)
    # DROP ROLE 原生拒绝任何剩余依赖。
    connection.exec_driver_sql(f"DROP ROLE {actual_executor['role_name']}")
    connection.exec_driver_sql(f"DROP ROLE {actual_owner['role_name']}")
    retired = read_f0_arc_slots(connection, lock)
    expected = F0ArcSlots(prior.relation_oid, prior.rowtype_oid, (*prior.attributes, *(_dropped(col) for col in added)))
    if retired != expected:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.execute(_SET_SEARCH_PATH, {"path": path})
    assert_migration_lock(connection, lock)
    return retired
