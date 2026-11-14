"""验收同一 Alembic 根事务从 0010 回退至 0007 并恢复提交确认。"""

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
from dayu.investment.domain.evidence import canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_retained_0007 import _oid_snapshot
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_FAULT = "synthetic target-aware DOWN fault"
_FAULT_MESSAGE = f"^{_FAULT}$"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_IDENTITY = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_STATES = """
SELECT version_num,
       pg_catalog.to_regclass('dayu_platform.candidate_intake_receipts') IS NOT NULL,
       pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits') IS NOT NULL,
       (SELECT count(*) FROM pg_catalog.pg_roles
        WHERE rolname IN ('dayu_platform_function_owner', 'dayu_platform_system_executor'))
FROM ONLY public.alembic_version
"""


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "before-0007"))
def test_candidate_down_to_0007_keeps_exact_boundary_and_target(
    v2_cluster: PlatformCluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    """验证两个真实版本 CAS、原历史 DDL、原 R 目标和独立 ACK 恢复。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    up, down = uuid4(), uuid4()
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": writer, _OPERATION: up,
            })
            with observer.begin():
                original_oids = _oid_snapshot(observer)
            command.upgrade(config, _F0_REVISION)
            with observer.begin():
                installed = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in installed) == tuple("PBFEI")
            config.attributes[_OPERATION] = down
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection
            reached_boundary: list[tuple[str, int, str]] = []

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """在 PostgreSQL 完成真实 COMMIT 后丢失客户端确认。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_FAULT)

            def inject_before_0007(
                connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """在原 0008 inverse 的首条强锁前验证中间版本尚未发布。"""
                del cursor, parameters, context, executemany
                if statement != "LOCK TABLE dayu_platform.candidate_intake_receipts IN ACCESS EXCLUSIVE MODE NOWAIT":
                    return
                head, count, xid = connection.exec_driver_sql("""
                    SELECT version_num, (SELECT count(*) FROM public.dayu_migration_authority_receipts_v1),
                           pg_catalog.pg_current_xact_id()::text
                    FROM ONLY public.alembic_version
                """).one()
                reached_boundary.append((head, count, xid))
                with observer.begin():
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)
                if not committed:
                    raise OSError(_FAULT)

            event.listen(writer, "before_cursor_execute", inject_before_0007)
            try:
                with monkeypatch.context() as patch:
                    if committed:
                        patch.setattr(engine.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=_FAULT_MESSAGE):
                        command.downgrade(config, _TARGET)
            finally:
                event.remove(writer, "before_cursor_execute", inject_before_0007)
            assert len(reached_boundary) == 1 and reached_boundary[0][:2] == (_PREDECESSOR, 5)
            if committed:
                writer.invalidate()

            readback = Config(str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={
                "connection": observer, _RECONCILE: down,
            })
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.downgrade(readback, _TARGET)
                assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    command.downgrade(readback, _PREDECESSOR)
                if committed:
                    historical = Config(str(_ALEMBIC_INI), attributes={"connection": observer})
                    command.current(historical)
                    with pytest.raises(PlatformMigrationAdmissionError, match=_IDENTITY):
                        command.upgrade(historical, _PREDECESSOR)
                    with pytest.raises(PlatformMigrationAdmissionError, match=_IDENTITY):
                        command.downgrade(historical, "0006_job_request_identity")
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            with observer.begin():
                lock = acquire_migration_lock(observer)
                history = read_locked_migration_authority_history(observer, lock, carrier)
                if committed:
                    assert history[:-1] == installed
                    retirement = history[-1]
                    assert (retirement.node, retirement.operation_id, retirement.prior_receipt_id) == (
                        "R", down, installed[-1].receipt_id,
                    )
                    assert str(retirement.top_xid8) == reached_boundary[0][2]
                    endpoint = loads(retirement.after_catalog)
                    boundary = endpoint["boundary_0008"]
                    assert boundary["version"]["head"] == _PREDECESSOR and len(boundary["relations"]) == 34
                    assert endpoint["version"]["head"] == _TARGET and len(endpoint["relations"]) == 33
                    assert endpoint["boundary_0008_sha256"] == sha256(canonical_json_bytes(boundary)).hexdigest()
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_TARGET, False, False, 0)
                    assert _oid_snapshot(observer) == original_oids
                else:
                    assert history == installed
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)
            del readback.attributes[_RECONCILE]
            command.current(readback)
    finally:
        engine.dispose()
