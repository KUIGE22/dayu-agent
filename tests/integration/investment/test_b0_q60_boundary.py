"""独占 PG16.14 的 S4 原通配 DCL 与全集拒绝测试；合成目录，不冒充真实 F0/M3 前沿签发。"""

from collections.abc import Iterator
from dataclasses import replace

import pytest
from sqlalchemy import Engine, create_engine

from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.q60_formal.boundary import (
    GUARD_CHAIN, capture_routines, verify_guard_trace, verify_population, verify_wildcard_closure,
)
from tests.integration.investment.conftest import _cleanup_cluster, _start_cluster
from utils.q60_boundary_audit import Category, audit

pytestmark = pytest.mark.integration
_ROLES = ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor")
_WILDCARDS = (("a023:s0031", "dayu_shadow_execution"), ("a122:s0044", "dayu_fill_control"))


@pytest.fixture(scope="module")
def boundary_engine() -> Iterator[Engine]:
    """参数无；返回自有独占实例；启动/版本失败传播，finally按所有权清理，不借用其它会话PG。"""
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        with engine.begin() as connection:
            assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            for role in _ROLES:
                # 标识符完全来自本文件固定常量，禁止使用外部参数拼接标识符。
                connection.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN NOINHERIT")
        yield engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


@pytest.mark.parametrize("identity,schema", _WILDCARDS)
def test_original_wildcard_exact_population_and_root_rollback(boundary_engine: Engine, identity: str, schema: str) -> None:
    """参数为自有PG、原DCL ID/schema；返回无；额外重载/漏revoke/owner漂移或根恢复不符抛断言。"""
    original = next(row.details for row in audit() if row.obligation.category == Category.DCL
                    and row.obligation.identity == identity)
    with boundary_engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        # 合成前像仅为检查器行为取证；不使用诊断bootstrap，不执行任何原writer。
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        connection.exec_driver_sql(f"CREATE FUNCTION {schema}.probe(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1'")
        connection.exec_driver_sql(f"CREATE FUNCTION {schema}.probe(text) RETURNS text LANGUAGE sql AS 'SELECT $1'")
        connection.exec_driver_sql(f"CREATE AGGREGATE {schema}.total(integer) (SFUNC=int4pl, STYPE=integer, INITCOND='0')")
    with boundary_engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = capture_routines(connection, witness, schema)
        assert len(before) == 3 and any(row.kind == "a" for row in before)
        with pytest.raises(ValueError, match="POPULATION_DRIFT"):
            verify_population(before, before[:1])
        connection.exec_driver_sql(original)
        after = capture_routines(connection, witness, schema)
        assert [row.oid for row in after] == [row.oid for row in before]
        for row in after:
            assert connection.exec_driver_sql(
                "SELECT pg_catalog.has_function_privilege('dayu_platform_app', %s::oid, 'EXECUTE')", (row.oid,)
            ).scalar_one() is False
        with pytest.raises(ValueError, match="POPULATION_DRIFT"):
            verify_population(after, before)
        verify_population(after, after)
        connection.exec_driver_sql(f"CREATE FUNCTION {schema}.later() RETURNS integer LANGUAGE sql AS 'SELECT 1'")
        final = capture_routines(connection, witness, schema)
        with pytest.raises(ValueError, match="LATER_REVOKE"):
            verify_wildcard_closure(before, after, final, frozenset())
        # 后建函数原通配并不涵盖；必须额外显式逐签名撤权。
        connection.exec_driver_sql(
            f"REVOKE ALL ON FUNCTION {schema}.later() FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor"
        )
        final = capture_routines(connection, witness, schema)
        later = next(row for row in final if row.signature not in {item.signature for item in before})
        assert connection.exec_driver_sql(
            "SELECT pg_catalog.has_function_privilege('dayu_platform_app', %s::oid, 'EXECUTE')", (later.oid,)
        ).scalar_one() is False
        verify_wildcard_closure(before, after, final, frozenset((later.signature,)))
        with pytest.raises(ValueError, match="POPULATION_DRIFT"):
            verify_population(final, final[:-1] + (replace(final[-1], owner="wrong"),))
        connection.rollback()
    with boundary_engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        # 原OID/定义/owner/config/raw ACL全部恢复，后建函数零保留。
        assert capture_routines(connection, witness, schema) == before
        connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")


def test_guard_rejection_ends_root_and_catalog_restores(boundary_engine: Engine) -> None:
    """参数为独占PG；返回无；Python后验失败后DDL未整根回滚或过期锁被接受抛断言。"""
    with boundary_engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        assert capture_routines(connection, witness, "boundary_missing") == ()
        with pytest.raises(ValueError, match="SCHEMA"):
            capture_routines(connection, witness, "")
        with pytest.raises(ValueError, match="GUARD_ADJACENCY"):
            try:
                connection.exec_driver_sql("CREATE SCHEMA boundary_failed")
                connection.exec_driver_sql("CREATE FUNCTION boundary_failed.probe() RETURNS integer LANGUAGE sql AS 'SELECT 1'")
                verify_guard_trace(GUARD_CHAIN[:2] + ("interposed",) + GUARD_CHAIN[2:],
                                   ("a" * 64,) * 3, ("a" * 64,) * 4)
            except ValueError:
                connection.rollback()
                raise
    with boundary_engine.begin() as connection:
        assert connection.exec_driver_sql("SELECT to_regnamespace('boundary_failed') IS NULL").scalar_one() is True
        # witness来自已回滚根；不允许同一连接的新根重用。
        with pytest.raises(RuntimeError):
            capture_routines(connection, witness, "public")
