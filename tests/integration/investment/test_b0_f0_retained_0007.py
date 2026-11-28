"""验证原 Alembic 0008 回退只删除自身，完整保留 0007 的目录身份。"""

from json import loads
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET, read_f0_retained_0007
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI
from tests.integration.investment.test_b0_f0_predecessor_lineage import committed_case_pg as committed_case_pg

pytestmark = pytest.mark.integration

_ORIGINAL = "0008_candidate_intake"
_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"


def _config(connection: Connection) -> Config:
    """选择冻结历史图，使用独占库中的调用方空闲连接。"""
    config = Config(str(_ALEMBIC_INI), attributes={"connection": connection})
    config.set_main_option("script_location", str(Path(_ALEMBIC_INI).parent / "dayu/investment/storage/migrations"))
    return config


def _oid_snapshot(conn: Connection) -> tuple[tuple[str, int, int, list[int], list[int], list[int]], ...]:
    """独立查询保留的表、类型、约束、索引和显式与原生触发器身份。"""
    return tuple((name, relation, rowtype, keys, indexes, triggers)
                 for name, relation, rowtype, keys, indexes, triggers in conn.exec_driver_sql("""
        SELECT c.relname::text, c.oid, c.reltype,
           ARRAY(SELECT k.oid FROM pg_catalog.pg_constraint k WHERE k.conrelid=c.oid ORDER BY k.oid),
           ARRAY(SELECT i.indexrelid FROM pg_catalog.pg_index i WHERE i.indrelid=c.oid ORDER BY i.indexrelid),
           ARRAY(SELECT t.oid FROM pg_catalog.pg_trigger t
                 LEFT JOIN pg_catalog.pg_constraint k ON k.oid=t.tgconstraint
                 WHERE t.tgrelid=c.oid AND
                   (k.oid IS NULL OR k.conrelid IS DISTINCT FROM
                     pg_catalog.to_regclass('dayu_platform.candidate_intake_receipts')) ORDER BY t.oid)
        FROM pg_catalog.pg_class c WHERE c.relnamespace='dayu_platform'::regnamespace
          AND c.relkind='r' AND c.relname <> 'candidate_intake_receipts'
        ORDER BY c.relname
    """))


def test_0007_retained_catalog_roundtrip_preserves_original_identities(committed_case_pg: Engine) -> None:
    """实际历史逆迁移后核对 33 表和版本 OID，并拒绝目录漂移。"""
    with committed_case_pg.connect() as writer, committed_case_pg.connect() as observer:
        config = _config(writer)
        with observer.begin():
            lock = acquire_migration_lock(observer)
            first_0008 = capture_f0_baseline_receipt(observer, lock).catalog_bytes
            oids = _oid_snapshot(observer)
            with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
                read_f0_retained_0007(observer, lock, first_0008)
        command.downgrade(config, _TARGET)
        with observer.begin():
            lock = acquire_migration_lock(observer)
            first_0007 = loads(read_f0_retained_0007(observer, lock, first_0008))
            assert first_0007["version"]["head"] == first_0007["resolved_target"] == _TARGET
            assert len(first_0007["relations"]) == len(oids) == 33
            assert _oid_snapshot(observer) == oids
            with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
                read_f0_baseline(observer, lock)

        command.upgrade(config, _ORIGINAL)
        with observer.begin():
            second_0008 = capture_f0_baseline_receipt(observer, acquire_migration_lock(observer)).catalog_bytes
            assert second_0008 != first_0008
            assert _oid_snapshot(observer) == oids
        command.downgrade(config, _TARGET)
        with observer.begin():
            lock = acquire_migration_lock(observer)
            second_0007 = loads(read_f0_retained_0007(observer, lock, second_0008))
            assert second_0007["boundary_0008_sha256"] != first_0007["boundary_0008_sha256"]
            del second_0007["boundary_0008_sha256"], first_0007["boundary_0008_sha256"]
            assert second_0007 == first_0007
            assert _oid_snapshot(observer) == oids

        with observer.begin() as transaction:
            lock = acquire_migration_lock(observer)
            observer.exec_driver_sql("ALTER TABLE dayu_platform.securities ALTER COLUMN ticker SET DEFAULT 'drift'")
            with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
                read_f0_retained_0007(observer, lock, second_0008)
            transaction.rollback()
        with observer.begin():
            read_f0_retained_0007(observer, acquire_migration_lock(observer), second_0008)
