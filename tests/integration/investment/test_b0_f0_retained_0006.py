"""在隔离 PostgreSQL 对照原 0006 的实际目录核验原 0007 逆迁移。"""

from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID, PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR, _RELATIONS
from dayu.investment.storage.migrations._f0_retained_0006 import _TARGET, read_f0_retained_0006
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET as _EVIDENCE
from dayu.investment.storage.migrations._f0_retained_0007 import read_f0_retained_0007
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_f0_alembic_empty import empty_cluster as empty_cluster
from tests.integration.investment.test_b0_f0_retained_0007 import _config
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_HEAD = "SELECT version_num FROM ONLY public.alembic_version"
_FIRST_EVIDENCE_LOCK = "LOCK TABLE dayu_platform.claim_conflicts IN ACCESS EXCLUSIVE MODE NOWAIT"
_CLAIM = text("SELECT to_jsonb(c)::text FROM dayu_platform.claims c WHERE c.id=:claim")
_COMPANY = text("SELECT to_jsonb(c)::text FROM dayu_platform.companies c WHERE c.id=:company")
_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"


def _catalog(connection: Connection, lock: MigrationLockWitness | None = None) -> tuple[tuple[JsonValue, ...], ...]:
    """在迁移锁下读取完整目录投影，保留全部物理 OID 和 ACL。"""
    if lock is None:
        acquire_migration_lock(connection)
    connection.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
    return tuple(tuple(row) for row in connection.execute(_RELATIONS))


def test_frozen_0007_downgrade_restores_exact_original_0006_catalog(empty_cluster: PlatformCluster) -> None:
    """同库记录原 0006，验证有证据时原子拒绝及清空后的精确回退。"""
    company, claim = uuid4(), uuid4()
    engine = create_engine(empty_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            config = _config(writer)
            command.upgrade(config, _TARGET)
            with observer.begin():
                assert observer.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                assert observer.exec_driver_sql(_HEAD).scalar_one() == _TARGET
                assert (
                    observer.exec_driver_sql("""
                    SELECT count(*) FROM pg_catalog.pg_class
                    WHERE relnamespace='dayu_platform'::pg_catalog.regnamespace AND relkind='r'
                """).scalar_one()
                    == 27
                )
                observer.execute(
                    text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:company,'Synthetic B5')"),
                    {"company": company},
                )
                retained_company = observer.execute(_COMPANY, {"company": company}).scalar_one()
                original = _catalog(observer)
            command.upgrade(config, _PREDECESSOR)
            with observer.begin():
                observer.execute(
                    text("INSERT INTO dayu_platform.claims (id,tenant_id,company_id) VALUES (:claim,:tenant,:company)"),
                    {"claim": claim, "tenant": DEFAULT_ORGANIZATION_ID, "company": company},
                )
                retained_claim = observer.execute(_CLAIM, {"claim": claim}).scalar_one()
                lock = acquire_migration_lock(observer)
                boundary_0008 = capture_f0_baseline_receipt(observer, lock).catalog_bytes
                installed = _catalog(observer, lock)

            boundaries: list[tuple[str, bool]] = []

            def observe_original_0007(
                connection: Connection,
                cursor: DBAPICursor,
                statement: str,
                parameters: SqlParameters,
                context: ExecutionContext,
                executemany: bool,
            ) -> None:
                """在原 0007 的首条锁前读回实际 0008 逆迁移及 CAS。"""
                del cursor, parameters, context, executemany
                if statement == _FIRST_EVIDENCE_LOCK:
                    row = connection.exec_driver_sql("""
                        SELECT version_num,
                               pg_catalog.to_regclass('dayu_platform.candidate_intake_receipts') IS NULL
                        FROM ONLY public.alembic_version
                    """).one()
                    boundaries.append((row[0], row[1]))

            event.listen(writer, "before_cursor_execute", observe_original_0007)
            try:
                with pytest.raises(
                    PlatformMigrationAdmissionError, match="^0007 strict evidence admission: business_rows_present$"
                ):
                    command.downgrade(config, _TARGET)
                assert boundaries == [(_EVIDENCE, True)]
                with observer.begin():
                    assert observer.exec_driver_sql(_HEAD).scalar_one() == _PREDECESSOR
                    assert _catalog(observer) == installed
                    assert observer.execute(_CLAIM, {"claim": claim}).scalar_one() == retained_claim
                    observer.execute(text("DELETE FROM dayu_platform.claims WHERE id=:claim"), {"claim": claim})

                command.downgrade(config, _EVIDENCE)
                with observer.begin():
                    lock = acquire_migration_lock(observer)
                    boundary_0007 = read_f0_retained_0007(observer, lock, boundary_0008)
                    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
                        read_f0_retained_0006(observer, lock, boundary_0007)
                command.downgrade(config, _TARGET)
                assert boundaries == [(_EVIDENCE, True), (_EVIDENCE, True)]
            finally:
                event.remove(writer, "before_cursor_execute", observe_original_0007)
            with observer.begin():
                assert observer.exec_driver_sql(_HEAD).scalar_one() == _TARGET
                lock = acquire_migration_lock(observer)
                endpoint = read_f0_retained_0006(observer, lock, boundary_0007)
                receipt = loads(endpoint)
                assert receipt["version"]["head"] == receipt["resolved_target"] == _TARGET
                assert receipt["boundary_0007_sha256"] == sha256(boundary_0007).hexdigest()
                assert len(receipt["relations"]) == 27
                assert _catalog(observer, lock) == original
                assert observer.execute(_COMPANY, {"company": company}).scalar_one() == retained_company
            for change in (
                "ALTER TABLE dayu_platform.securities ALTER COLUMN ticker SET DEFAULT 'drift'",
                "ALTER FUNCTION dayu_platform.job_leases_single_release() STABLE",
                "ALTER TABLE dayu_platform.job_leases NO FORCE ROW LEVEL SECURITY",
                "CREATE INDEX fixture_extra_security_index ON dayu_platform.securities (ticker)",
            ):
                with observer.begin() as transaction:
                    lock = acquire_migration_lock(observer)
                    observer.exec_driver_sql(change)
                    with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
                        read_f0_retained_0006(observer, lock, boundary_0007)
                    transaction.rollback()
            with observer.begin():
                assert read_f0_retained_0006(observer, acquire_migration_lock(observer), boundary_0007) == endpoint
    finally:
        engine.dispose()
