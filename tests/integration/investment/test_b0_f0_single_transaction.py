"""在原 0008 上验证 F0/B5 候选组件的单事务组合和整体回滚。"""

from hashlib import sha256

import pytest
from psycopg.errors import RaiseException
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_correlation_guard import install_f0_correlation_guard
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_correlation_v2 import install_f0_correlation_v2
from dayu.investment.storage.migrations._f0_lease_release_guard import install_f0_lease_release_guard
from dayu.investment.storage.migrations._f0_outcome_catalog import read_f0_outcome_role_dependencies
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._f0_parent_security import install_f0_parent_security
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_authority_roles import (
    RoleCatalog,
    assert_migration_authority_roles_absent,
    read_migration_authority_roles,
)
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness,
    acquire_migration_lock,
    assert_migration_lock,
)
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_b0_f0_authority_roles import _create_roles
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster

pytestmark = pytest.mark.integration

_PREDECESSOR = "0008_candidate_intake"
_LATE_FAILURE = "fixture F0 terminal native check"
_ENDPOINT_COUNTS = """
SELECT
    (SELECT count(*) FROM pg_catalog.pg_proc AS p
     WHERE p.pronamespace='dayu_platform'::pg_catalog.regnamespace
       AND p.proname IN ('reserve_agent_run_correlation_v2', 'read_agent_run_correlation_v2',
                         'append_agent_run_observation_v2', 'reconcile_agent_run_correlation_v2')),
    (SELECT count(*) FROM pg_catalog.pg_proc AS p
     WHERE p.pronamespace='dayu_platform'::pg_catalog.regnamespace
       AND p.proname IN ('commit_agent_run_outcome_v1', 'read_agent_run_outcome_v1')),
    pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits') IS NOT NULL,
    (SELECT count(*) FROM pg_catalog.pg_attribute AS a
     WHERE a.attrelid='dayu_platform.agent_run_correlations'::pg_catalog.regclass
       AND a.attnum>0 AND NOT a.attisdropped)
"""


def _install_outcome(connection: Connection) -> list[str]:
    """安装 Q01 和 O01 私有对象，返回留待最后执行的冻结运行授权。"""
    install_f0_outcome_schema(connection)
    candidate = o01._SUCCESSOR.read_bytes()
    assert sha256(candidate).hexdigest() == o01._SUCCESSOR_SHA
    search_path = connection.exec_driver_sql("SHOW search_path").scalar_one()
    connection.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
    acl = o01._literal("acl", o01._ACL_SHA).splitlines()
    assert len(acl) == 24 and acl[7].startswith("GRANT EXECUTE") and acl[14].startswith("GRANT SELECT(")
    for sql in (candidate.decode(), "\n".join(acl[3:7])):
        connection.exec_driver_sql(sql, execution_options={"no_parameters": True})
    connection.exec_driver_sql("SELECT pg_catalog.set_config('search_path', %s, true)", (search_path,))
    return acl[7:15]


def _dependency_keys(role: RoleCatalog) -> set[tuple[int, int, int, str]]:
    """提取已校验角色共享依赖的原生对象键。"""
    return {
        (item["class_oid"], item["object_oid"], item["object_subid"], item["dependency_type"])
        for item in role["shared_dependencies"]
    }


def _install_components(
    connection: Connection, lock: MigrationLockWitness, *, drift: str | None = None,
) -> b1._Parents:
    """按 U5、U6 安装对象，再应用 Q01/O01 运行授权。数据库异常整体传播。"""
    assert_migration_authority_roles_absent(connection)
    assert_f0_predecessor_lineage(connection)
    install_f0_lease_release_guard(connection, lock)
    _create_roles(connection)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA dayu_platform TO {b1._OWNER}")
    owner, executor = read_migration_authority_roles(connection)
    install_f0_correlation_schema(connection)
    install_f0_correlation_guard(connection, lock)
    outcome_acl = _install_outcome(connection)
    assert tuple(connection.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 2, True, 26)
    owner_oid = owner["role_oid"]
    private_dependencies = read_f0_outcome_role_dependencies(connection, owner_oid, runtime_grants_applied=False)
    assert len(private_dependencies) == 4
    if drift == "private-routine-grant":
        connection.exec_driver_sql(outcome_acl[0])
    install_f0_parent_security(connection)
    install_f0_correlation_v2(
        connection, lock, function_owner_oid=owner_oid, executor_oid=executor["role_oid"], outcome_installed=True,
    )
    private_owner, private_executor = read_migration_authority_roles(connection)
    connection.exec_driver_sql("\n".join(outcome_acl), execution_options={"no_parameters": True})
    if drift == "final-column-grant":
        # 此权限复用既有列的 pg_shdepend 键，只有精确 ACL 校验能发现。
        connection.exec_driver_sql(
            f"GRANT UPDATE (tenant_id) ON dayu_platform.agent_run_outcome_commits TO {b1._OWNER}"
        )
    final_dependencies = read_f0_outcome_role_dependencies(connection, owner_oid, runtime_grants_applied=True)
    assert len(final_dependencies) == 23 and private_dependencies < final_dependencies
    final_owner, final_executor = read_migration_authority_roles(connection)
    assert final_executor == private_executor == executor
    assert _dependency_keys(final_owner) == _dependency_keys(private_owner) | final_dependencies
    assert tuple(connection.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (4, 2, True, 26)
    assert_migration_lock(connection, lock)
    return b1._seed_pristine_parents(connection)


def _assert_original_empty(connection: Connection) -> None:
    """独立核对原头、两角色、未安装端点及合成行。漂移时抛断言。"""
    assert connection.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version").scalar_one() == _PREDECESSOR
    assert_migration_authority_roles_absent(connection)
    assert tuple(connection.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 0, False, 12)
    assert tuple(connection.exec_driver_sql("""
        SELECT (SELECT count(*) FROM dayu_platform.organizations WHERE slug IN ('b1-fixture-main','b1-fixture-other')),
               (SELECT count(*) FROM dayu_platform.job_runs),
               (SELECT count(*) FROM dayu_platform.job_attempts),
               (SELECT count(*) FROM dayu_platform.job_leases),
               (SELECT count(*) FROM dayu_platform.agent_run_correlations)
    """).one()) == (0, 0, 0, 0, 0)


def _assert_uncommitted_catalog_is_private(bootstrap: Engine, lock: MigrationLockWitness) -> None:
    """从独立后端只读目录，确认未提交的 DDL 和角色不可见。"""
    with bootstrap.begin() as observer:
        assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != lock.backend_pid
        assert_migration_authority_roles_absent(observer)
        assert tuple(observer.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 0, False, 12)


def _exercise_native_outcome(v2_cluster: PlatformCluster, parents: b1._Parents) -> None:
    """用真实 app 登录调用 B1 及 O01，并在独立连接核对已提交结果。"""
    login = create_temporary_login(v2_cluster, "postgres", member_of=b1._APP)
    app = create_engine(login.dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with app.begin() as conn:
            assert conn.exec_driver_sql("SELECT session_user").scalar_one() == login.role
            b1._set_tenant(conn, parents.tenant)
            request = o01._native_request(conn, parents)
            assert conn.execute(o01._READ, request).all() == []
            committed = dict(conn.execute(o01._COMMIT, request).mappings().one())
        with app.begin() as conn:
            b1._set_tenant(conn, parents.tenant)
            assert dict(conn.execute(o01._READ, request).mappings().one()) == committed
            assert dict(conn.execute(o01._COMMIT, {**request, "authorizing_fence": None}).mappings().one()) == committed
    finally:
        app.dispose()
        drop_temporary_login(v2_cluster, login)


@pytest.mark.parametrize("branch", ("commit", "late-failure", "private-routine-grant", "final-column-grant"))
def test_f0_component_install_single_root(v2_cluster: PlatformCluster, branch: str) -> None:
    """在真实根事务验证冻结对象顺序、授权漂移拒绝及末步异常回滚。"""
    bootstrap: Engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with bootstrap.begin() as conn:
            before = read_f0_baseline(conn, acquire_migration_lock(conn))
            _assert_original_empty(conn)

        if branch == "commit":
            with bootstrap.begin() as conn:
                lock = acquire_migration_lock(conn)
                assert read_f0_baseline(conn, lock) == before
                parents = _install_components(conn, lock)
                _assert_uncommitted_catalog_is_private(bootstrap, lock)
                assert_migration_lock(conn, lock)
            with bootstrap.begin() as conn:
                assert tuple(conn.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (4, 2, True, 26)
                assert conn.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version").scalar_one() == _PREDECESSOR
            _exercise_native_outcome(v2_cluster, parents)
            return

        if branch == "late-failure":
            with pytest.raises(DBAPIError) as rejected, bootstrap.begin() as conn:
                lock = acquire_migration_lock(conn)
                assert read_f0_baseline(conn, lock) == before
                _install_components(conn, lock)
                _assert_uncommitted_catalog_is_private(bootstrap, lock)
                assert_migration_lock(conn, lock)
                assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.job_runs").scalar_one() == 1
                conn.exec_driver_sql(f"DO $$ BEGIN RAISE EXCEPTION '{_LATE_FAILURE}'; END $$")
            assert isinstance(rejected.value.orig, RaiseException)
            assert rejected.value.orig.diag.message_primary == _LATE_FAILURE
        else:
            with pytest.raises(
                PlatformMigrationAdmissionError, match="^F0_OUTCOME_CATALOG_CONFLICT$",
            ), bootstrap.begin() as conn:
                lock = acquire_migration_lock(conn)
                assert read_f0_baseline(conn, lock) == before
                _install_components(conn, lock, drift=branch)

        with bootstrap.begin() as conn:
            after = read_f0_baseline(conn, acquire_migration_lock(conn))
            assert after == before
            _assert_original_empty(conn)
    finally:
        bootstrap.dispose()
