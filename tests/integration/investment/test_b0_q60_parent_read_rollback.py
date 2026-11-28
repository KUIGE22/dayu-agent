"""父表读取后继失败的独占双集群回滚测试；与模块级 parent-read 集群生命周期隔离。"""

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.q60_formal import parent_read
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.integration.investment.test_b0_q60_parent_read import _ROOT, _SOURCE, _compile_real_o15_predecessor

pytestmark = pytest.mark.integration


def _migration_catalog_bytes(connection: Connection) -> tuple[str, ...]:
    """参数为测试根连接；返回头及完整关键目录规范 JSON 文本；查询失败传播 DBAPIError。"""
    catalogs = (
        "pg_namespace", "pg_class", "pg_attribute", "pg_proc", "pg_constraint", "pg_index",
        "pg_trigger", "pg_policy", "pg_depend", "pg_shdepend", "pg_auth_members",
    )
    result = [str(connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one())]
    result.append(str(connection.exec_driver_sql("""SELECT jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r)::text)::text
        FROM public.dayu_migration_authority_receipts_v1 r""").scalar_one()))
    for catalog in catalogs:
        raw = connection.exec_driver_sql(
            f"SELECT COALESCE(jsonb_agg(to_jsonb(c) ORDER BY to_jsonb(c)::text),'[]'::jsonb)::text FROM pg_catalog.{catalog} c"
        ).scalar_one()
        assert isinstance(raw, str)
        result.append(raw)
    return tuple(result)


def test_failed_successor_rolls_back_reader_types_and_original_catalog(tmp_path: Path) -> None:
    """参数为独占 anchor 目录；返回无；单字节正文漂移未拒绝或整根目录未恢复时抛断言。"""
    tmp_path.chmod(0o700)
    anchor = tmp_path / "anchor.json"
    with contextmanager(_original_cluster)() as admin, pytest.MonkeyPatch.context() as patch:
        patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
        with admin.connect() as connection:
            provision_migration_authority(connection, anchor)
            config = Config(
                str(_ROOT / "alembic.ini"),
                ini_section="shadow_f0",
                attributes={"connection": connection, _OPERATION: uuid4()},
            )
            command.upgrade(config, "head")
        with admin.connect() as connection:
            before = _migration_catalog_bytes(connection)
            connection.rollback()
            with connection.begin():
                lock = acquire_migration_lock(connection)
                admission = parent_read.admit_parent_read_migration(connection, lock, authority_anchor=anchor)
                with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_ADMISSION_MISMATCH$"):
                    parent_read.install_parent_read_v1(connection, replace(lock), admission=admission)
                assert not connection.in_transaction()
            assert _migration_catalog_bytes(connection) == before
            connection.rollback()
            with pytest.raises(DBAPIError) as denied, connection.begin():
                lock = acquire_migration_lock(connection)
                connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
                with pytest.raises(PlatformMigrationAdmissionError, match="^Q60_PARENT_READ_BOOTSTRAP_REQUIRED$"):
                    parent_read.admit_parent_read_migration(connection, lock, authority_anchor=anchor)
                connection.exec_driver_sql("RESET ROLE")
                admission = parent_read.admit_parent_read_migration(connection, lock, authority_anchor=anchor)
                assert parent_read.install_parent_read_v1(connection, lock, admission=admission)
                assert not parent_read.install_parent_read_v1(connection, lock, admission=admission)
                _compile_real_o15_predecessor(connection)
                original = _SOURCE.read_text()
                start = original.index("CREATE FUNCTION dayu_shadow_execution._create_o15_buy_t1_obligation_v1(")
                end = original.index("$body$;", start) + len("$body$;")
                changed = original[start:end].replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION ", 1)
                changed = changed.replace(
                    "INSERT INTO dayu_platform.settlement_knowledge_commits",
                    "INSERT  INTO dayu_platform.settlement_knowledge_commits",
                    1,
                )
                connection.exec_driver_sql(changed, execution_options={"no_parameters": True})
                parent_read.install_o15_read_successor_v1(connection, lock, admission=admission)
            assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "55000"
            assert "Q60_O15_PREDECESSOR_DRIFT" in str(denied.value.orig)
            assert _migration_catalog_bytes(connection) == before
            assert connection.exec_driver_sql(
                "SELECT to_regnamespace('dayu_q60_parent_read_v1') IS NULL"
            ).scalar_one()
