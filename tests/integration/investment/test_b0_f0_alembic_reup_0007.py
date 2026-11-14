"""隔离 PostgreSQL 验证 0007 退休态原子恢复 0008 和候选 0010。"""

from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_retained_0007 import _REMOVED, _TARGET
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_alembic_retire_0007 import _STATES
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_FAULT = "synthetic retained re-up fault"
_BOUNDARY = """
SELECT version_num,
       pg_catalog.to_regclass('dayu_platform.candidate_intake_receipts')::pg_catalog.oid::pg_catalog.int8,
       pg_catalog.pg_current_xact_id()::text
FROM ONLY public.alembic_version
"""


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "after-0008"))
def test_candidate_reup_from_durable_0007(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """在旧 DDL 前验证 attempt，新 0008 边界与候选 I 同根提交或回滚。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    install, retire, reup = uuid4(), uuid4(), uuid4()
    attempt_path = directory / "attempts" / f"{reup}.json"
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer, _OPERATION: install})
            command.upgrade(config, _F0_REVISION)
            config.attributes[_OPERATION] = retire
            command.downgrade(config, _TARGET)
            with observer.begin():
                retired = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
            retirement = loads(retired[-1].after_catalog)
            old, = (row for row in retirement["boundary_0008"]["relations"] if row["name"] == _REMOVED)
            config.attributes[_OPERATION] = reup
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection
            attempt_bytes: list[bytes] = []
            reached: list[tuple[str, int, str]] = []

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """先真实提交，再模拟驱动端确认丢失。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_FAULT)

            def check_boundary(
                connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """在两阶段第一条 DDL 前核对 attempt 和未公开边界。"""
                del cursor, parameters, context, executemany
                if statement.startswith("CREATE TABLE dayu_platform.candidate_intake_receipts ("):
                    attempt_bytes.append(attempt_path.read_bytes())
                    attempt = loads(attempt_bytes[0])
                    assert attempt["admitted_start_state"] == {"head": _TARGET, "version_table_present": True}
                    assert attempt["resolved_target"] == _F0_REVISION
                    assert attempt["trusted_prior_receipt_id"] == str(retired[-1].receipt_id)
                    assert attempt["start_catalog"]["version"]["head"] == _TARGET
                elif statement.lstrip().startswith("CREATE OR REPLACE FUNCTION dayu_platform.job_leases_single_release()"):
                    head, oid, xid = connection.exec_driver_sql(_BOUNDARY).one()
                    reached.append((head, oid, xid))
                    with observer.begin():
                        assert tuple(observer.exec_driver_sql(_STATES).one()) == (_TARGET, False, False, 0)
                    if not committed:
                        raise OSError(_FAULT)

            event.listen(writer, "before_cursor_execute", check_boundary)
            try:
                with monkeypatch.context() as patch:
                    if committed:
                        patch.setattr(engine.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=f"^{_FAULT}$"):
                        command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(writer, "before_cursor_execute", check_boundary)
            assert len(attempt_bytes) == len(reached) == 1 and attempt_path.read_bytes() == attempt_bytes[0]
            assert reached[0][0] == _PREDECESSOR and reached[0][1] != old["relation_oid"]
            if committed:
                writer.invalidate()
            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: reup,
            })
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.upgrade(readback, _F0_REVISION)
                assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
                del readback.attributes[_RECONCILE]
                command.current(readback)
                if not committed:
                    readback.attributes[_OPERATION] = reup
                    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_ANCHOR_REQUIRED$"):
                        command.upgrade(readback, _F0_REVISION)
                    assert attempt_path.read_bytes() == attempt_bytes[0]
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            with observer.begin():
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                if not committed:
                    assert history == retired
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_TARGET, False, False, 0)
                else:
                    assert history[:-4] == retired
                    baseline, owner, executor, installed = history[-4:]
                    assert tuple(row.node for row in history[-4:]) == tuple("BFEI")
                    assert {row.top_xid8 for row in history[-4:]} == {reached[0][2]}
                    assert {row.operation_id for row in history[-4:]} == {reup}
                    assert baseline.prior_receipt_id == retired[-1].receipt_id
                    assert {owner.object_oid, executor.object_oid}.isdisjoint(
                        row.object_oid for row in retired if row.node in {"F", "E"}
                    )
                    new, = (row for row in loads(baseline.after_catalog)["relations"] if row["name"] == _REMOVED)
                    assert new["relation_oid"] == reached[0][1] and new["rowtype_oid"] != old["rowtype_oid"]
                    assert loads(installed.after_catalog)["attempt_sha256"] == sha256(attempt_bytes[0]).hexdigest()
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)
            followup = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _OPERATION: uuid4(),
            })
            if committed:
                command.downgrade(followup, _PREDECESSOR)
                followup.attributes[_OPERATION] = uuid4()
            command.upgrade(followup, _F0_REVISION)
            with observer.begin():
                final = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert final[:len(history)] == history
                assert tuple(row.node for row in final[len(history):]) == tuple("RBFEI" if committed else "BFEI")
                assert final[-1].operation_id == followup.attributes[_OPERATION]
    finally:
        engine.dispose()
