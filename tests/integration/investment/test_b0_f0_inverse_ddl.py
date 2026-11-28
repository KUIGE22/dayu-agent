"""在实际候选 F0 已提交目录验证 B5 的物理逆迁移。"""

from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from psycopg.errors import DependentObjectsStillExist, LockNotAvailable
from sqlalchemy import Connection, create_engine, event
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import NullPool

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_install_authority import bind_f0_install_authority
from dayu.investment.storage.migrations._f0_inverse_ddl import apply_f0_inverse_ddl
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import prepare_f0_first_upgrade_attempt
from dayu.investment.storage.migrations._f0_reconcile_install import reconcile_f0_first_upgrade
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import _Parents, v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_single_transaction import (
    _ENDPOINT_COUNTS,
    _exercise_native_outcome,
    _install_components,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_SOURCES = F0MigrationAttemptSources(*(
    sha256(label.encode()).hexdigest() for label in ("fixture env", "fixture up", "fixture 0010 oracle", "fixture sql")
))
_ROW_GUARD = """
SELECT oid, prosrc, proacl::text FROM pg_catalog.pg_proc
WHERE pronamespace = 'dayu_platform'::regnamespace
  AND proname IN ('guard_agent_run_correlations_immutable_columns', 'job_leases_single_release')
ORDER BY proname
"""


def _install(connection: Connection, anchor: Path, operation: UUID) -> _Parents:
    """在真实引导连接发布 P，并在独立根事务安装候选。"""
    provision_migration_authority(connection, anchor)
    with connection.begin():
        lock = acquire_migration_lock(connection)
        baseline = capture_f0_baseline_receipt(connection, lock)
        attempt = prepare_f0_first_upgrade_attempt(connection, lock, anchor, operation, _SOURCES)
        authority = bind_f0_install_authority(connection, lock, anchor, attempt, baseline)
        return _install_components(connection, lock, baseline, authority=authority)


@pytest.mark.parametrize("case", ("rollback", "column-dependent", "result-dependent", "native-data", "org-lock"))
def test_f0_inverse_restrict_ddl(v2_cluster: PlatformCluster, tmp_path: Path, case: str) -> None:
    """验证真实 DDL、根事务整体回滚及原生依赖与业务数据拒绝。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    operation = uuid4()
    bootstrap = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with bootstrap.connect() as migration, bootstrap.connect() as observer:
            with migration.begin():
                guards = migration.exec_driver_sql(_ROW_GUARD).all()
            parents = _install(migration, anchor, operation)
            if case == "native-data":
                _exercise_native_outcome(v2_cluster, parents)
            if case == "org-lock":
                observer.exec_driver_sql("LOCK TABLE dayu_platform.organizations IN ROW SHARE MODE")
            with migration.begin() as transaction:
                lock = acquire_migration_lock(migration)
                if case == "rollback":
                    retired = apply_f0_inverse_ddl(
                        migration, lock, anchor_path=anchor, installed_operation_id=operation, source_hashes=_SOURCES,
                    )
                    assert len(retired.attributes) == 26 and len(retired.live()) == 12
                    assert migration.exec_driver_sql(_ROW_GUARD).all() == guards
                    assert tuple(migration.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 0, False, 12)
                    assert migration.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                        "0010_agent_run_outcomes"
                    )
                    assert migration.exec_driver_sql("""
                        SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname IN (
                            'dayu_platform_function_owner', 'dayu_platform_system_executor'
                        )
                    """).scalar_one() == 0
                elif case == "org-lock":
                    event.listen(migration, "before_cursor_execute", _reject_ddl)
                    try:
                        with pytest.raises(OperationalError) as rejected:
                            apply_f0_inverse_ddl(
                                migration, lock, anchor_path=anchor, installed_operation_id=operation,
                                source_hashes=_SOURCES,
                            )
                        assert isinstance(rejected.value.orig, LockNotAvailable)
                    finally:
                        event.remove(migration, "before_cursor_execute", _reject_ddl)
                    observer.rollback()
                else:
                    if case != "native-data":
                        relation = "agent_run_correlations" if case == "column-dependent" else "agent_run_outcome_commits"
                        migration.exec_driver_sql(
                            "CREATE VIEW public.synthetic_inverse_dep AS "
                            f"SELECT sink_key_sha256 FROM dayu_platform.{relation}"
                        )
                    code = "DATA_PRESENT" if case == "native-data" else "UNEXPECTED_DEPENDENCY"
                    event.listen(migration, "before_cursor_execute", _reject_ddl)
                    try:
                        with pytest.raises(
                            PlatformMigrationAdmissionError, match=f"^MIGRATION_INVERSE_{code}$",
                        ):
                            apply_f0_inverse_ddl(
                                migration, lock, anchor_path=anchor, installed_operation_id=operation,
                                source_hashes=_SOURCES,
                            )
                    finally:
                        event.remove(migration, "before_cursor_execute", _reject_ddl)
                transaction.rollback()
            with observer.begin():
                lock = acquire_migration_lock(observer)
                assert reconcile_f0_first_upgrade(observer, lock, anchor, operation, _SOURCES) == "COMMITTED"
                assert tuple(observer.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (4, 2, True, 26)
    finally:
        bootstrap.dispose()


def test_f0_inverse_rolls_back_when_function_dependency_arrives_after_preflight(
    v2_cluster: PlatformCluster, tmp_path: Path,
) -> None:
    """在首条撤权前用独立连接提交对 B1 函数的依赖，验证后续 RESTRICT 整体回滚。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    operation = uuid4()
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    arrived = False
    try:
        with engine.connect() as migration, engine.connect() as concurrent:
            _install(migration, anchor, operation)
            with concurrent.begin():
                concurrent.exec_driver_sql("CREATE SCHEMA synthetic_late_dep")
                concurrent.exec_driver_sql("CREATE TABLE synthetic_late_dep.base (id integer)")

            def attach_dependency(
                connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                context: ExecutionContext, executemany: bool,
            ) -> None:
                """在通过目录检查后、执行首条撤权前提交一个原生函数依赖。"""
                del connection, cursor, parameters, context, executemany
                nonlocal arrived
                if arrived or not statement.lstrip().startswith("REVOKE EXECUTE"):
                    return
                with concurrent.begin():
                    concurrent.exec_driver_sql("SET LOCAL statement_timeout = '3s'")
                    concurrent.exec_driver_sql("""
                        CREATE TRIGGER synthetic_late_dependency BEFORE UPDATE ON synthetic_late_dep.base
                        FOR EACH ROW EXECUTE FUNCTION dayu_platform.guard_q001_storage_v1()
                    """)
                arrived = True

            event.listen(migration, "before_cursor_execute", attach_dependency)
            try:
                with pytest.raises(DBAPIError) as rejected, migration.begin():
                    apply_f0_inverse_ddl(
                        migration, acquire_migration_lock(migration), anchor_path=anchor,
                        installed_operation_id=operation, source_hashes=_SOURCES,
                    )
            finally:
                event.remove(migration, "before_cursor_execute", attach_dependency)
            assert arrived and isinstance(rejected.value.orig, DependentObjectsStillExist), rejected.value.orig
            with concurrent.begin():
                assert concurrent.exec_driver_sql(
                    "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_trigger WHERE tgname='synthetic_late_dependency')"
                ).scalar_one() is True
                assert reconcile_f0_first_upgrade(
                    concurrent, acquire_migration_lock(concurrent), anchor, operation, _SOURCES,
                ) == "COMMITTED"
    finally:
        engine.dispose()
