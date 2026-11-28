"""在原 0008 上验证 F0/B5 候选组件的单事务组合和整体回滚。"""

from dataclasses import replace
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException
from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.pool import PoolProxiedConnection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import F0BaselineReceipt, capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_correlation_guard import install_f0_correlation_guard
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_correlation_v2 import (
    finalize_f0_correlation_v2_acl,
    install_f0_correlation_v2_private,
)
from dayu.investment.storage.migrations._f0_installed_receipt import capture_f0_installed_receipt_evidence
from dayu.investment.storage.migrations._f0_install_authority import (
    F0InstallAuthorityWitness,
    bind_f0_install_authority,
    write_f0_install_authority,
)
from dayu.investment.storage.migrations._f0_inverse_preflight import assert_f0_inverse_data_empty
from dayu.investment.storage.migrations._f0_lease_release_guard import install_f0_lease_release_guard
from dayu.investment.storage.migrations._f0_outcome_catalog import (
    read_f0_outcome_catalog,
    read_f0_outcome_role_dependencies,
)
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._f0_parent_security import (
    install_f0_parent_security,
    read_f0_parent_lock_only_ddl,
)
from dayu.investment.storage.migrations._f0_migration_attempt import F0MigrationAttemptSources, read_f0_migration_attempt
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import prepare_f0_first_upgrade_attempt
from dayu.investment.storage.migrations._f0_reconcile_install import reconcile_f0_first_upgrade
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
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
from tests.integration.investment import test_b0_f0_migration_attempt as attempt_tests
from tests.integration.investment import test_b0_f0_outcome_owner as o01
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_b0_f0_authority_roles import _create_roles
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster

pytestmark = pytest.mark.integration

_PREDECESSOR = "0008_candidate_intake"
_LATE_FAILURE = "fixture F0 terminal native check"
_ACK_LOSS = "synthetic candidate install COMMIT acknowledgement loss"
_B1_READ_SIGNATURE = "dayu_platform.read_agent_run_correlation_v2(uuid,uuid,uuid,uuid)"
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


def _assert_b1_runtime_acl(connection: Connection, *, finalized: bool) -> None:
    """查询实际有效权限，核对 U6 和 U7 的执行、原写入及 owner 权限差异。"""
    grants = connection.exec_driver_sql("""
        SELECT
            (SELECT count(*) FROM pg_catalog.pg_proc p
             WHERE p.pronamespace='dayu_platform'::regnamespace
               AND p.proname IN ('reserve_agent_run_correlation_v2', 'read_agent_run_correlation_v2',
                                 'append_agent_run_observation_v2', 'reconcile_agent_run_correlation_v2')
               AND pg_catalog.has_function_privilege('dayu_platform_app', p.oid, 'EXECUTE')),
            pg_catalog.has_table_privilege(
                'dayu_platform_app', 'dayu_platform.agent_run_correlations', 'INSERT'),
            pg_catalog.has_column_privilege(
                'dayu_platform_function_owner', 'dayu_platform.agent_run_correlations', 'id', 'INSERT'),
            pg_catalog.has_column_privilege(
                'dayu_platform_function_owner', 'dayu_platform.organizations', 'id', 'UPDATE'),
            pg_catalog.has_column_privilege(
                'dayu_platform_function_owner', 'dayu_platform.job_runs', 'version', 'UPDATE'),
            pg_catalog.has_column_privilege(
                'dayu_platform_function_owner', 'dayu_platform.job_attempts', 'version', 'UPDATE'),
            pg_catalog.has_column_privilege(
                'dayu_platform_function_owner', 'dayu_platform.job_leases', 'version', 'UPDATE')
    """).one()
    assert tuple(grants) == (4 if finalized else 0, not finalized, finalized, finalized, finalized, finalized, finalized)


def _install_components(
    connection: Connection, lock: MigrationLockWitness, baseline: F0BaselineReceipt, *, drift: str | None = None,
    authority: F0InstallAuthorityWitness | None = None,
) -> b1._Parents:
    """按 U5、U6 安装私有对象，在 U7 切换运行授权。数据库异常整体传播。"""
    captured_baseline = capture_f0_baseline_receipt(connection, lock)
    assert captured_baseline == baseline
    install_f0_lease_release_guard(connection, lock)
    _create_roles(connection)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA dayu_platform TO {b1._OWNER}")
    owner, executor = read_migration_authority_roles(connection)
    install_f0_correlation_schema(connection)
    install_f0_correlation_guard(connection, lock)
    outcome_acl = _install_outcome(connection)
    assert tuple(connection.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (0, 2, True, 26)
    owner_oid = owner["role_oid"]
    outcome_private = read_f0_outcome_catalog(connection, owner_oid, runtime_grants_applied=False)
    private_dependencies = outcome_private.role_dependencies
    assert len(private_dependencies) == 4
    if drift == "private-routine-grant":
        connection.exec_driver_sql(outcome_acl[0])
    if drift == "private-outcome-check":
        connection.exec_driver_sql("""
            ALTER TABLE dayu_platform.agent_run_outcome_commits DROP CONSTRAINT ck_q1_inline_01 RESTRICT;
            ALTER TABLE dayu_platform.agent_run_outcome_commits
                ADD CONSTRAINT ck_q1_inline_01 CHECK (result_schema_version >= 0)
        """)
    if drift == "private-outcome-index":
        connection.exec_driver_sql("""
            DROP INDEX dayu_platform.ix_q1_outcome_readback RESTRICT;
            CREATE INDEX ix_q1_outcome_readback ON dayu_platform.agent_run_outcome_commits
                (tenant_id, job_run_id, correlation_id, reserved_host_run_id DESC)
        """)
    install_f0_parent_security(connection, defer_owner_grants=True)
    b1_witness = install_f0_correlation_v2_private(
        connection, lock, function_owner_oid=owner_oid, executor_oid=executor["role_oid"],
        outcome_installed=True, parent_grants_deferred=True,
    )
    _assert_b1_runtime_acl(connection, finalized=False)
    if drift == "private-b1-grant":
        connection.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {_B1_READ_SIGNATURE} TO {b1._APP}")
    if drift == "private-parent-grant":
        connection.exec_driver_sql(f"GRANT UPDATE (version) ON dayu_platform.job_runs TO {b1._OWNER}")
    if drift == "private-policy-recreate":
        connection.exec_driver_sql("""
            DROP POLICY tenant_isolation ON dayu_platform.organizations;
            CREATE POLICY tenant_isolation ON dayu_platform.organizations
            FOR ALL TO dayu_platform_app,dayu_platform_function_owner
            USING ((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = id)
            WITH CHECK ((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = id)
        """)
    if drift == "private-lock-policy-recreate":
        connection.exec_driver_sql("DROP POLICY f0_parent_owner_lock_only_v1 ON dayu_platform.organizations RESTRICT")
        connection.exec_driver_sql(read_f0_parent_lock_only_ddl()[0])
    finalize_lock = replace(lock) if drift == "private-lock-substitution" else lock
    finalize_f0_correlation_v2_acl(connection, finalize_lock, b1_witness)
    _assert_b1_runtime_acl(connection, finalized=True)
    if drift == "repeat-b1-finalize":
        finalize_f0_correlation_v2_acl(connection, lock, b1_witness)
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
    if drift == "post-unexpected-table":
        connection.exec_driver_sql("CREATE TABLE dayu_platform.synthetic_unexpected_endpoint (id integer)")
    if drift == "post-preserved-acl":
        connection.exec_driver_sql("GRANT UPDATE (ticker) ON dayu_platform.securities TO dayu_platform_audit")
    if drift == "post-owner-membership":
        connection.exec_driver_sql(
            "GRANT dayu_platform_app TO dayu_platform_function_owner WITH INHERIT TRUE, SET FALSE, ADMIN FALSE"
        )
    if drift == "post-replaced-outcome-check":
        connection.exec_driver_sql("""
            ALTER TABLE dayu_platform.agent_run_outcome_commits DROP CONSTRAINT ck_q1_inline_01 RESTRICT;
            ALTER TABLE dayu_platform.agent_run_outcome_commits
                ADD CONSTRAINT ck_q1_inline_01 CHECK (result_schema_version > 0)
        """)
    if drift == "post-arc-check":
        connection.exec_driver_sql("""
            ALTER TABLE dayu_platform.agent_run_correlations DROP CONSTRAINT ck_arc_start_permanent_zero RESTRICT;
            ALTER TABLE dayu_platform.agent_run_correlations
                ADD CONSTRAINT ck_arc_start_permanent_zero CHECK (start_dispatch_version >= 0)
        """)
    if drift == "post-arc-index":
        connection.exec_driver_sql("""
            DROP INDEX dayu_platform.uq_arc_one_active_invocation_authority_per_job RESTRICT;
            CREATE UNIQUE INDEX uq_arc_one_active_invocation_authority_per_job
                ON dayu_platform.agent_run_correlations (tenant_id,job_run_id)
                WHERE NOT invocation_authority_slot_active
        """)
    evidence = capture_f0_installed_receipt_evidence(
        connection, lock, captured_baseline, b1_witness, outcome_private,
    )
    assert evidence == capture_f0_installed_receipt_evidence(
        connection, lock, captured_baseline, b1_witness, outcome_private,
    )
    assert evidence.baseline_sha256 == baseline.catalog_sha256
    assert sha256(evidence.catalog_bytes).hexdigest() == evidence.catalog_sha256
    catalog = loads(evidence.catalog_bytes)
    assert catalog["observed_alembic_head"] == _PREDECESSOR
    assert len(catalog["preserved_relations"]) == 34
    assert catalog["arc_slots"]["max_attnum"] == 26
    assert len(catalog["outcome_catalog"]["constraints"]) == 16
    assert loads(evidence.function_owner_catalog_bytes) == final_owner == catalog["function_owner"]
    assert loads(evidence.executor_catalog_bytes) == final_executor == catalog["system_executor"]
    policies = catalog["b1"]["parent_lock_policies"]
    assert [item["name"] for item in policies] == ["organizations", "job_runs", "job_attempts", "job_leases"]
    assert {
        (dependency["object_oid"], identity["parent_relation_name"], identity["parent_relation_oid"])
        for dependency in final_owner["shared_dependencies"]
        if (identity := dependency["local_identity"]) is not None
        and identity["kind"] == "policy" and identity["object_name"] == "f0_parent_owner_lock_only_v1"
        and dependency["object_subid"] == 0 and dependency["dependency_type"] == "r"
    } == {(item["policy_oid"], item["name"], item["relation_oid"]) for item in policies}
    assert not final_executor["shared_dependencies"]
    assert tuple(connection.exec_driver_sql(_ENDPOINT_COUNTS).one()) == (4, 2, True, 26)
    assert_migration_lock(connection, lock)
    if authority is not None:
        # 专用隔离库模拟 Alembic 在 upgrade 回调完成后执行的原生版本行 CAS。
        assert connection.exec_driver_sql(
            "UPDATE ONLY public.alembic_version SET version_num=%s WHERE version_num=%s",
            (_F0_REVISION, _PREDECESSOR),
        ).rowcount == 1
        written = write_f0_install_authority(connection, lock, authority, b1_witness, outcome_private)
        assert tuple(row.node for row in written) == ("B", "F", "E", "I")
        assert {row.top_xid8 for row in written} == {lock.top_xid8}
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_INSTALL_CONFLICT$"):
            write_f0_install_authority(connection, lock, authority, b1_witness, outcome_private)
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


@pytest.mark.parametrize("branch", (
    "commit", "late-failure", "private-routine-grant", "private-outcome-check",
    "private-outcome-index", "private-b1-grant",
    "private-parent-grant", "private-policy-recreate", "private-lock-policy-recreate", "private-lock-substitution",
    "repeat-b1-finalize", "final-column-grant", "post-unexpected-table", "post-preserved-acl",
    "post-replaced-outcome-check", "post-arc-check", "post-arc-index", "post-owner-membership",
))
def test_f0_component_install_single_root(v2_cluster: PlatformCluster, branch: str) -> None:
    """在真实根事务验证冻结对象顺序、授权漂移拒绝及末步异常回滚。"""
    bootstrap: Engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with bootstrap.begin() as conn:
            before = capture_f0_baseline_receipt(conn, acquire_migration_lock(conn))
            _assert_original_empty(conn)

        if branch == "commit":
            with bootstrap.begin() as conn:
                lock = acquire_migration_lock(conn)
                parents = _install_components(conn, lock, before)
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
                _install_components(conn, lock, before)
                _assert_uncommitted_catalog_is_private(bootstrap, lock)
                assert_migration_lock(conn, lock)
                assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.job_runs").scalar_one() == 1
                conn.exec_driver_sql(f"DO $$ BEGIN RAISE EXCEPTION '{_LATE_FAILURE}'; END $$")
            assert isinstance(rejected.value.orig, RaiseException)
            assert rejected.value.orig.diag.message_primary == _LATE_FAILURE
        else:
            message = {
                "private-routine-grant": "F0_OUTCOME_CATALOG_CONFLICT",
                "private-outcome-check": "F0_OUTCOME_CATALOG_CONFLICT",
                "private-outcome-index": "F0_OUTCOME_CATALOG_CONFLICT",
                "private-b1-grant": "F0_CORRELATION_V2_CATALOG_CONFLICT",
                "private-parent-grant": "F0 parent security catalog drift",
                "private-policy-recreate": "F0_CORRELATION_V2_CATALOG_CONFLICT",
                "private-lock-policy-recreate": "F0_CORRELATION_V2_CATALOG_CONFLICT",
                "private-lock-substitution": "F0_CORRELATION_V2_CATALOG_CONFLICT",
                "repeat-b1-finalize": "F0 parent security catalog drift",
                "final-column-grant": "F0_OUTCOME_CATALOG_CONFLICT",
                "post-unexpected-table": "F0_INSTALLED_CATALOG_CONFLICT",
                "post-preserved-acl": "MIGRATION_DAG_ORACLE_MISMATCH",
                # 运行角色的成员关系闭集先于 owner 共享依赖核验。
                "post-owner-membership": "MIGRATION_DAG_ORACLE_MISMATCH",
                "post-replaced-outcome-check": "F0_INSTALLED_CATALOG_CONFLICT",
                "post-arc-check": "MIGRATION_DAG_ORACLE_MISMATCH",
                "post-arc-index": "MIGRATION_DAG_ORACLE_MISMATCH",
            }[branch]
            with pytest.raises(
                PlatformMigrationAdmissionError, match=f"^{message}$",
            ), bootstrap.begin() as conn:
                lock = acquire_migration_lock(conn)
                _install_components(conn, lock, before, drift=branch)

        with bootstrap.begin() as conn:
            after = capture_f0_baseline_receipt(conn, acquire_migration_lock(conn))
            assert after == before
            _assert_original_empty(conn)
    finally:
        bootstrap.dispose()


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "before-commit"))
def test_f0_candidate_install_ack_loss_reads_same_operation(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """在独占库真实提交候选目录和回执，注入 ACK 丢失，再跨连接重新核验。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    sources = F0MigrationAttemptSources(*(
        sha256(source.encode()).hexdigest()
        for source in ("fixture env", "fixture callback", "fixture candidate oracle", "fixture candidate body")
    ))
    operation, stale_id = uuid4(), uuid4()
    bootstrap = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with bootstrap.connect() as installer, bootstrap.connect() as observer:
            carrier = provision_migration_authority(installer, anchor)
            with installer.begin():
                lock = acquire_migration_lock(installer)
                prepare_f0_first_upgrade_attempt(installer, lock, anchor, stale_id, sources)
            with installer.begin():
                lock = acquire_migration_lock(installer)
                baseline = capture_f0_baseline_receipt(installer, lock)
                stale = read_f0_migration_attempt(
                    anchor, stale_id, resolved_target=_F0_REVISION, carrier=carrier, source_hashes=sources,
                )
                with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_INSTALL_CONFLICT$"):
                    bind_f0_install_authority(installer, lock, anchor, stale, baseline)
                attempt = prepare_f0_first_upgrade_attempt(installer, lock, anchor, operation, sources)
                authority = bind_f0_install_authority(installer, lock, anchor, attempt, baseline)
                parents = _install_components(installer, lock, baseline, authority=authority)
                # 仅在本轮写者的 COMMIT 边界注入故障。
                driver = installer.connection.driver_connection
                original_commit = bootstrap.dialect.do_commit

                def lose_ack(connection: PoolProxiedConnection) -> None:
                    """仅在指定写者的提交边界注入异常，可在 COMMIT 前或后。"""
                    if connection.driver_connection is not driver:
                        original_commit(connection)
                        return
                    if committed:
                        original_commit(connection)
                    raise OSError(_ACK_LOSS)

                with monkeypatch.context() as patch:
                    patch.setattr(bootstrap.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"):
                        installer.commit()
                installer.invalidate()

            with observer.begin():
                recovered = acquire_migration_lock(observer)
                assert recovered.backend_pid != lock.backend_pid and recovered.top_xid8 != lock.top_xid8
                event.listen(observer, "before_cursor_execute", attempt_tests._reject_ddl)
                try:
                    assert reconcile_f0_first_upgrade(observer, recovered, anchor, operation, sources) == (
                        "COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED"
                    )
                finally:
                    event.remove(observer, "before_cursor_execute", attempt_tests._reject_ddl)
                assert observer.exec_driver_sql(
                    "SELECT count(*) FROM public.dayu_migration_authority_receipts_v1"
                ).scalar_one() == (5 if committed else 1)
                if not committed:
                    _assert_original_empty(observer)
                    return
                assert_f0_inverse_data_empty(observer, recovered)
                with pytest.raises(
                    PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
                ):
                    reconcile_f0_first_upgrade(observer, recovered, anchor, stale_id, sources)

            _exercise_native_outcome(v2_cluster, parents)
            with observer.begin():
                recovered = acquire_migration_lock(observer)
                assert reconcile_f0_first_upgrade(observer, recovered, anchor, operation, sources) == "COMMITTED"
                with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_INVERSE_DATA_PRESENT$"):
                    assert_f0_inverse_data_empty(observer, recovered)
            with observer.begin():
                observer.exec_driver_sql("GRANT UPDATE (ticker) ON dayu_platform.securities TO dayu_platform_audit")
            with pytest.raises(
                PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
            ), observer.begin():
                reconcile_f0_first_upgrade(observer, acquire_migration_lock(observer), anchor, operation, sources)
    finally:
        bootstrap.dispose()
