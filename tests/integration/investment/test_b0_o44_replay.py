"""用原 P1 物理约束搭建 O44 隔离回放数据库。

默认从工作树旁的归档目录读取两份固定 SHA-256 的 SQL。独立 checkout
可用 DAYU_O44_ARCHIVE_ROOT 指向保存这两个目录的父目录。缺件或摘要
失配会在分配资源前终止。数据库系全新的本地测试容器，owner 的增量
权限仅用于执行本夹具的 O44 路径。
"""

from collections.abc import Iterator
from os import environ
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import Connection

from tests.integration.investment import test_b0_o44_planner_bytes as planner
from tests.integration.investment.conftest import _cleanup_cluster, _create_database, _start_cluster

pytestmark = pytest.mark.integration

_ARCHIVE_ROOT_ENV = "DAYU_O44_ARCHIVE_ROOT"
_BOOTSTRAP = "full88-native-original-schema-bootstrap-v2-parent-source-20261025/bootstrap.sql"
_BOOTSTRAP_SHA = "9cd8d7321487a9b1e9c6697b9be7d25c3edb2bfefa5f2fe566688baea3e2a3a6"
_ROW_CODECS = "full88-original-settlement-writer-corrective-v2-20261025/02-new-fixed-row-codecs.sql"
_ROW_CODECS_SHA = "2bad4182f5e165662a344c80530f8fd2d78518682e47ce49b467ec78e36b0c46"
_Q74_FULL = "_economic_q074_full_json_v1_internal"
_OWNER = planner._OWNER
_PLANNER = planner._PLANNER
_APPEND = "_append_shadow_projection_receipt_v1_internal"
_APPEND_SIGNATURE = (
    f"dayu_platform.{_APPEND}(uuid,uuid,bigint,text,uuid,character,text,bytea,timestamptz)"
)
_SCHEMA = "dayu_platform"
_LOCK_COLUMNS = (
    ("shadow_portfolios", "row_version"),
    ("shadow_position_lots", "row_version"),
    ("shadow_reservations", "row_version"),
    ("shadow_projection_receipts", "projection_receipt_sha256"),
)
_NO_PARAMETERS = {"no_parameters": True}


def _archived_sql(filename: str, digest: str) -> bytes:
    """参数为归档相对路径和摘要，返回核验过的原字节，缺件或失配时抛异常。"""
    configured = environ.get(_ARCHIVE_ROOT_ENV)
    root = Path(configured).expanduser() if configured else planner._ROOT.parent
    path = root / filename
    if not path.is_file():
        raise FileNotFoundError(f"缺少 O44 固定归档 {path}，可用 {_ARCHIVE_ROOT_ENV} 指向归档父目录")
    return planner._pinned(path, digest)


def _install_o44(
    conn: Connection, dependencies: bytes, full_codec: str, candidate: bytes
) -> None:
    """参数为测试连接与已核验 SQL，在事务内安装 O44 和隔离权限，失败时传播数据库异常。"""
    conn.exec_driver_sql("CREATE ROLE dayu_platform_system_executor NOLOGIN NOINHERIT NOBYPASSRLS")
    conn.exec_driver_sql(dependencies.decode("utf-8"), execution_options=_NO_PARAMETERS)
    for name, arguments in planner._CALLEE_NAMES:
        signature = f"{_SCHEMA}.{name}({arguments})"
        conn.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO {_OWNER}")
        conn.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    conn.exec_driver_sql(full_codec, execution_options=_NO_PARAMETERS)
    conn.exec_driver_sql(candidate.decode("utf-8"), execution_options=_NO_PARAMETERS)

    # P1 保留 Q17/Q18/Q66/Q74 的逐列读权限。合成 owner 只补 O44 所需的权限。
    conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
    conn.exec_driver_sql(f"GRANT SELECT ON TABLE {_SCHEMA}.shadow_portfolios TO {_OWNER}")
    conn.exec_driver_sql(f"GRANT INSERT ON TABLE {_SCHEMA}.shadow_projection_receipts TO {_OWNER}")
    for relation, column in _LOCK_COLUMNS:
        conn.exec_driver_sql(f"GRANT UPDATE ({column}) ON TABLE {_SCHEMA}.{relation} TO {_OWNER}")


@pytest.fixture(scope="module")
def economic_replay_pg() -> Iterator[Engine]:
    """在 PG16 独占库安装完整 P1 物理结构与 O44，产出测试引擎，错误时仍清理容器。"""
    bootstrap = _archived_sql(_BOOTSTRAP, _BOOTSTRAP_SHA)
    codecs = _archived_sql(_ROW_CODECS, _ROW_CODECS_SHA)
    full_codec = planner._statement(codecs, _Q74_FULL)
    dependencies = planner._pinned(planner._DEPENDENCIES, planner._DEPENDENCIES_SHA)
    candidate = planner._pinned(planner._SUCCESSOR, planner._SUCCESSOR_SHA)

    cluster = _start_cluster()
    try:
        database = f"dayu_o44_replay_{cluster.suffix}".replace("-", "")
        _create_database(cluster.bootstrap_dsn, database)
        engine = create_engine(cluster.dsn_for_database(database, "postgres"), hide_parameters=True)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                conn.exec_driver_sql("SET dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
                conn.exec_driver_sql(bootstrap.decode("utf-8"), execution_options=_NO_PARAMETERS)
                conn.exec_driver_sql("RESET dayu.bootstrap_profile")
            with engine.begin() as conn:
                _install_o44(conn, dependencies, full_codec, candidate)
            yield engine
        finally:
            engine.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def test_o44_runtime_catalog_keeps_private_owner_and_physical_foreign_keys(
    economic_replay_pg: Engine,
) -> None:
    """在独占数据库验证真实 owner、有效执行权限、强制 RLS 和原 Q74 外键。"""
    with economic_replay_pg.connect() as conn:
        assert tuple(
            conn.exec_driver_sql(f"""
                SELECT r.rolname::text, p.prosecdef, p.provolatile::text, r.rolbypassrls,
                       pg_catalog.has_function_privilege('dayu_platform_app', p.oid, 'EXECUTE'),
                       pg_catalog.has_function_privilege('dayu_platform_audit', p.oid, 'EXECUTE'),
                       pg_catalog.has_function_privilege('dayu_platform_system_executor', p.oid, 'EXECUTE'),
                       EXISTS (SELECT 1 FROM pg_catalog.aclexplode(p.proacl) WHERE grantee = 0)
                FROM pg_catalog.pg_proc p
                JOIN pg_catalog.pg_roles r ON r.oid = p.proowner
                WHERE p.oid = '{_APPEND_SIGNATURE}'::pg_catalog.regprocedure
            """).one()
        ) == (_OWNER, True, "v", False, False, False, False, False)

        assert conn.exec_driver_sql("""
            SELECT pg_catalog.count(*)
            FROM pg_catalog.pg_class
            WHERE oid IN ('dayu_platform.shadow_portfolios'::regclass,
                          'dayu_platform.shadow_position_lots'::regclass,
                          'dayu_platform.shadow_reservations'::regclass,
                          'dayu_platform.shadow_projection_receipts'::regclass,
                          'dayu_platform.execution_effect_bundles'::regclass)
              AND relrowsecurity AND relforcerowsecurity
        """).scalar_one() == 5

        foreign_keys = set(conn.exec_driver_sql("""
            SELECT conname::text
            FROM pg_catalog.pg_constraint
            WHERE conrelid = 'dayu_platform.shadow_projection_receipts'::regclass
              AND contype = 'f' AND convalidated
        """).scalars())
        assert foreign_keys == {
            "fk_shadow_projection_receipts_tenant_organizations",
            "fk_projection_portfolio",
            "fk_projection_economic_commit",
            "fk_economic_commit_prior",
            "fk_projection_lot_creation",
            "fk_projection_reservation_cash",
            "fk_projection_reservation_lot",
            "fk_projection_reservation_creation_lineage",
        }
