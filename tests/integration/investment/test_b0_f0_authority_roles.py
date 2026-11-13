"""在独占 PG16.14 上核对角色属性、注释和全库共享依赖。"""

import pytest
from sqlalchemy import Connection, Engine, create_engine

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_roles import (
    RoleCatalog,
    read_migration_authority_roles,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import query_all
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)

pytestmark = pytest.mark.integration

_OWNER = "dayu_platform_function_owner"
_EXECUTOR = "dayu_platform_system_executor"
_MARKER = "dayu.schema-authority/0010-created/v1"
_CONFLICT = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_FLAGS = "NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
_FOREIGN_DATABASE = "authority_role_foreign_fixture"


def _create_roles(connection: Connection) -> None:
    """创建本测试独占事务的两个合成角色。

    Args:
        connection: 原 0008 专属测试连接。

    Returns:
        无。

    Raises:
        DBAPIError: 合成角色 DDL 失败时传播。
    """
    for name in (_OWNER, _EXECUTOR):
        connection.exec_driver_sql(f"CREATE ROLE {name} {_FLAGS}")
        connection.exec_driver_sql(f"COMMENT ON ROLE {name} IS '{_MARKER}'")


def _assert_role(role: RoleCatalog, expected_oid: int, expected_name: str) -> None:
    """核对读取的角色属性闭集及确切 OID。

    Args:
        role: 从受测入口返回的目录结构。
        expected_oid: PostgreSQL 独立查询得到的实际 OID。
        expected_name: 对应角色名。

    Returns:
        无。

    Raises:
        AssertionError: 属性或来源标记有任何偏差。
    """
    assert role == {
        "role_oid": expected_oid,
        "role_name": expected_name,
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
        "marker": _MARKER,
        "memberships": [],
        "shared_dependencies": role["shared_dependencies"],
    }


def test_reads_exact_roles_and_local_dependencies(original_pg: Engine) -> None:
    """读取实际角色、列权限、策略和例程身份，并核对所有原始依赖 OID。

    Args:
        original_pg: 专属原 0008 集群。

    Returns:
        无。

    Raises:
        AssertionError: 目录值、角色顺序或任何依赖身份不一致。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        acquire_migration_lock(connection)
        _create_roles(connection)
        connection.exec_driver_sql("CREATE SCHEMA authority_role_fixture")
        connection.exec_driver_sql("CREATE TABLE authority_role_fixture.entries (entry_id integer)")
        connection.exec_driver_sql(
            f"GRANT SELECT(entry_id) ON authority_role_fixture.entries TO {_OWNER}"
        )
        connection.exec_driver_sql(
            f"CREATE POLICY role_fixture_policy ON authority_role_fixture.entries TO {_OWNER} USING (true)"
        )
        connection.exec_driver_sql(
            "CREATE FUNCTION authority_role_fixture.probe(integer, text) RETURNS integer "
            "LANGUAGE sql IMMUTABLE AS 'SELECT 1'"
        )
        connection.exec_driver_sql(
            f"ALTER FUNCTION authority_role_fixture.probe(integer, text) OWNER TO {_OWNER}"
        )
        connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA authority_role_fixture TO {_EXECUTOR}")

        function_owner, executor = read_migration_authority_roles(connection)
        role_rows = query_all(connection, f"""
            SELECT oid::bigint, rolname::text FROM pg_catalog.pg_roles
            WHERE rolname IN ('{_OWNER}', '{_EXECUTOR}') ORDER BY rolname
        """)
        assert len(role_rows) == 2
        for role, row, name in zip((function_owner, executor), role_rows, (_OWNER, _EXECUTOR), strict=True):
            oid, actual_name = row
            assert type(oid) is int and actual_name == name
            _assert_role(role, oid, name)

            raw_dependencies = query_all(connection, f"""
                SELECT d.dbid::bigint, d.classid::bigint, d.objid::bigint, d.objsubid,
                       d.refclassid::bigint, d.refobjid::bigint, d.deptype::text
                FROM pg_catalog.pg_shdepend AS d
                WHERE d.refclassid='pg_catalog.pg_authid'::regclass AND d.refobjid={oid}
                ORDER BY d.dbid, d.classid, d.objid, d.objsubid, d.refclassid, d.refobjid, d.deptype
            """)
            assert [
                (d["database_oid"], d["class_oid"], d["object_oid"], d["object_subid"],
                 d["referenced_class_oid"], d["referenced_object_oid"], d["dependency_type"])
                for d in role["shared_dependencies"]
            ] == raw_dependencies

        identities = {}
        for dependency in function_owner["shared_dependencies"]:
            local = dependency["local_identity"]
            assert local is not None and local["schema_name"] == "authority_role_fixture"
            identities[local["kind"]] = (dependency, local)
        assert set(identities) == {"column", "policy", "routine"}
        column, column_identity = identities["column"]
        policy, policy_identity = identities["policy"]
        routine, routine_identity = identities["routine"]
        assert column["dependency_type"] == "a" and column["object_subid"] == 1
        assert column_identity["object_name"] == "entry_id"
        assert column_identity["parent_relation_oid"] == column["object_oid"]
        assert column_identity["parent_relation_name"] == "entries"
        assert policy["dependency_type"] == "r" and policy_identity["object_name"] == "role_fixture_policy"
        assert policy_identity["parent_relation_oid"] == column["object_oid"]
        assert policy_identity["parent_relation_name"] == "entries"
        assert routine["dependency_type"] == "o" and routine_identity["object_name"] == "probe"
        assert routine_identity["argument_type_oids"] == [23, 25]
        assert len(executor["shared_dependencies"]) == 1
        assert executor["shared_dependencies"][0]["dependency_type"] == "a"
        assert executor["shared_dependencies"][0]["local_identity"] == {
            "kind": "schema",
            "schema_name": "authority_role_fixture",
            "object_name": "authority_role_fixture",
            "parent_relation_oid": None,
            "parent_relation_name": None,
            "argument_type_oids": None,
        }
        transaction.rollback()


@pytest.mark.parametrize("drift", (
    pytest.param(f"DROP ROLE {_EXECUTOR}", id="missing-role"),
    pytest.param(f"ALTER ROLE {_OWNER} LOGIN", id="login"),
    pytest.param(f"ALTER ROLE {_OWNER} INHERIT", id="inherit"),
    pytest.param(f"ALTER ROLE {_OWNER} SUPERUSER", id="superuser"),
    pytest.param(f"ALTER ROLE {_OWNER} CREATEDB", id="createdb"),
    pytest.param(f"ALTER ROLE {_OWNER} CREATEROLE", id="createrole"),
    pytest.param(f"ALTER ROLE {_OWNER} REPLICATION", id="replication"),
    pytest.param(f"ALTER ROLE {_OWNER} BYPASSRLS", id="bypassrls"),
    pytest.param(f"ALTER ROLE {_OWNER} CONNECTION LIMIT 1", id="connection-limit"),
    pytest.param(f"ALTER ROLE {_OWNER} VALID UNTIL 'infinity'", id="non-null-expiry"),
    pytest.param(f"COMMENT ON ROLE {_OWNER} IS NULL", id="missing-marker"),
    pytest.param(f"COMMENT ON ROLE {_OWNER} IS 'dayu.schema-authority/0009-created/v1'", id="old-marker"),
    pytest.param(f"GRANT {_OWNER} TO dayu_platform_app", id="has-member"),
    pytest.param(f"GRANT dayu_platform_app TO {_OWNER}", id="is-member"),
    pytest.param(f"ALTER ROLE {_OWNER} SET search_path TO pg_catalog", id="global-role-setting"),
    pytest.param(f"ALTER ROLE {_EXECUTOR} IN DATABASE postgres SET search_path TO pg_catalog", id="db-role-setting"),
))
def test_rejects_missing_or_altered_roles(original_pg: Engine, drift: str) -> None:
    """以真实角色 DDL 验证任一准入条件偏离都会拒绝。

    Args:
        original_pg: 专属原 0008 集群。
        drift: 单一合成偏离的固定 SQL。

    Returns:
        无。

    Raises:
        AssertionError: 偏离未被固定诊断拒绝，或目录读取修改了事务状态。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        acquire_migration_lock(connection)
        _create_roles(connection)
        connection.exec_driver_sql(drift)
        with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
            read_migration_authority_roles(connection)
        assert connection.in_transaction()
        transaction.rollback()


def test_keeps_foreign_database_dependencies_unresolved(committed_case_pg: Engine) -> None:
    """从同一集群的另一数据库产生真实授权，核对其只以原始 OID 返回。

    Args:
        committed_case_pg: 用例专属、结束后整体销毁的原 0008 集群。

    Returns:
        无。

    Raises:
        AssertionError: 跨库依赖缺失、归库错误，或错误解析为本库对象。
    """
    with committed_case_pg.begin() as bootstrap:
        _create_roles(bootstrap)
    with committed_case_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        admin.exec_driver_sql(f"CREATE DATABASE {_FOREIGN_DATABASE}")
    foreign = create_engine(committed_case_pg.url.set(database=_FOREIGN_DATABASE), hide_parameters=True)
    try:
        with foreign.begin() as connection:
            connection.exec_driver_sql("CREATE SCHEMA authority_role_foreign_fixture")
            connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA authority_role_foreign_fixture TO {_EXECUTOR}")
            actual_foreign = query_all(connection, """
                SELECT d.oid::bigint, n.oid::bigint FROM pg_catalog.pg_database AS d
                CROSS JOIN pg_catalog.pg_namespace AS n
                WHERE d.datname=pg_catalog.current_database() AND n.nspname='authority_role_foreign_fixture'
            """)
            assert len(actual_foreign) == 1
        with committed_case_pg.begin() as connection:
            lock = acquire_migration_lock(connection)
            function_owner, executor = read_migration_authority_roles(connection)
            assert function_owner["shared_dependencies"] == []
            assert len(executor["shared_dependencies"]) == 1
            dependency = executor["shared_dependencies"][0]
            assert (dependency["database_oid"], dependency["object_oid"]) == actual_foreign[0]
            assert dependency["database_oid"] != lock.database_oid
            assert dependency["dependency_type"] == "a" and dependency["local_identity"] is None
    finally:
        foreign.dispose()
