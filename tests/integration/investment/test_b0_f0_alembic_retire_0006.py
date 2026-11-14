"""用原 PostgreSQL 迁移核对候选 0010 到 0006 的原子回退和确认恢复。"""

from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.evidence import canonical_json_bytes
from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID, PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _EMPTY_ALEMBIC_SOURCES,
    _LOWER_RETAINED,
    _RETAINED,
    _canonical,
    read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_alembic_retire_0007 import _STATES
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_b0_f0_retained_0006 import _FIRST_EVIDENCE_LOCK, _catalog
from tests.integration.investment.test_b0_f0_retained_0007 import _config
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_FAULT = "synthetic 0006 DOWN commit acknowledgement loss"
_DAG = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_IDENTITY = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_BUSINESS = "^0007 strict evidence admission: business_rows_present$"
_LOCKS = {
    "LOCK TABLE dayu_platform.candidate_intake_receipts IN ACCESS EXCLUSIVE MODE NOWAIT": _PREDECESSOR,
    _FIRST_EVIDENCE_LOCK: _RETAINED,
}


@pytest.mark.parametrize("committed", (True, False), ids=("after-commit", "populated-evidence"))
def test_candidate_down_to_0006_preserves_boundaries_and_recovers_ack(
    v2_cluster: PlatformCluster,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    committed: bool,
) -> None:
    """从独立连接核对三次 CAS 的原子性、保留目录及原操作 UUID 的终态。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    up, down, company, claim = uuid4(), uuid4(), uuid4(), uuid4()
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            carrier = provision_migration_authority(writer, anchor)
            config = Config(
                str(_ALEMBIC_INI),
                ini_section="shadow_f0",
                attributes={"connection": writer, _OPERATION: up},
            )
            if not committed:
                with writer.begin():
                    writer.execute(
                        text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:company,'Synthetic B5')"),
                        {"company": company},
                    )
                    writer.execute(
                        text(
                            "INSERT INTO dayu_platform.claims (id,tenant_id,company_id) VALUES (:claim,:tenant,:company)"
                        ),
                        {"claim": claim, "tenant": DEFAULT_ORGANIZATION_ID, "company": company},
                    )
            command.upgrade(config, _F0_REVISION)
            with observer.begin():
                installed = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in installed) == tuple("PBFEI")
            config.attributes[_OPERATION] = down
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection
            reached: list[tuple[str, int, str]] = []

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """仅在真实写者 COMMIT 后抛出合成确认丢失。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_FAULT)

            def read_boundary(
                connection: Connection,
                cursor: DBAPICursor,
                statement: str,
                parameters: SqlParameters,
                context: ExecutionContext,
                executemany: bool,
            ) -> None:
                """在两份原历史脚本开始 DDL 前核对 CAS 和外部可见性。"""
                del cursor, parameters, context, executemany
                if statement not in _LOCKS:
                    return
                head, count, xid = connection.exec_driver_sql("""
                    SELECT version_num, (SELECT count(*) FROM public.dayu_migration_authority_receipts_v1),
                           pg_catalog.pg_current_xact_id()::text
                    FROM ONLY public.alembic_version
                """).one()
                assert head == _LOCKS[statement]
                reached.append((head, count, xid))
                with observer.begin():
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)

            event.listen(writer, "before_cursor_execute", read_boundary)
            try:
                if committed:
                    with monkeypatch.context() as patch:
                        patch.setattr(engine.dialect, "do_commit", lose_ack)
                        with pytest.raises(OSError, match=f"^{_FAULT}$"):
                            command.downgrade(config, _LOWER_RETAINED)
                    writer.invalidate()
                else:
                    with pytest.raises(PlatformMigrationAdmissionError, match=_BUSINESS):
                        command.downgrade(config, _LOWER_RETAINED)
            finally:
                event.remove(writer, "before_cursor_execute", read_boundary)
            assert [(head, count) for head, count, _ in reached] == [(_PREDECESSOR, 5), (_RETAINED, 5)]
            assert reached[0][2] == reached[1][2]
            attempt_path = directory / "attempts" / f"{down}.json"
            attempt = attempt_path.read_bytes()
            request = loads(attempt)
            assert request["resolved_target"] == _LOWER_RETAINED
            assert request["trusted_prior_receipt_id"] == str(installed[-1].receipt_id)
            readback = Config(
                str(_ALEMBIC_INI),
                ini_section="shadow_f0",
                attributes={"connection": observer, _RECONCILE: down},
            )
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.downgrade(readback, _LOWER_RETAINED)
                assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    command.downgrade(readback, _RETAINED)
                historical = _config(observer)
                del readback.attributes[_RECONCILE]
                command.current(readback)
                if committed:
                    command.current(historical)
                    with pytest.raises(PlatformMigrationAdmissionError, match=_IDENTITY):
                        command.upgrade(historical, _PREDECESSOR)
                    readback.attributes[_OPERATION] = uuid4()
                    with pytest.raises(PlatformMigrationAdmissionError, match=_DAG):
                        command.upgrade(readback, _F0_REVISION)
                    assert not (directory / "attempts" / f"{readback.attributes[_OPERATION]}.json").exists()
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            assert attempt_path.read_bytes() == attempt
            with observer.begin():
                lock = acquire_migration_lock(observer)
                history = read_locked_migration_authority_history(observer, lock, carrier)
                if committed:
                    assert history[:-1] == installed
                    retirement = history[-1]
                    assert (retirement.node, retirement.operation_id, retirement.prior_receipt_id) == (
                        "R",
                        down,
                        installed[-1].receipt_id,
                    )
                    assert str(retirement.top_xid8) == reached[0][2]
                    endpoint = loads(retirement.after_catalog)
                    candidate, evidence = endpoint["boundary_0008"], endpoint["boundary_0007"]
                    assert (candidate["version"]["head"], len(candidate["relations"])) == (_PREDECESSOR, 34)
                    assert (evidence["version"]["head"], len(evidence["relations"])) == (_RETAINED, 33)
                    assert (endpoint["version"]["head"], len(endpoint["relations"])) == (_LOWER_RETAINED, 27)
                    assert (
                        endpoint["boundary_0008_sha256"]
                        == evidence["boundary_0008_sha256"]
                        == sha256(
                            canonical_json_bytes(candidate),
                        ).hexdigest()
                    )
                    assert endpoint["boundary_0007_sha256"] == sha256(canonical_json_bytes(evidence)).hexdigest()
                    assert endpoint["attempt_sha256"] == sha256(attempt).hexdigest()
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_LOWER_RETAINED, False, False, 0)
                    assert (
                        len([row for row in _catalog(observer, lock) if row[0] == "dayu_platform" and row[5] == "r"])
                        == 27
                    )
                else:
                    assert history == installed
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_F0_REVISION, True, True, 2)
                    assert (
                        observer.execute(
                            text("SELECT company_id FROM dayu_platform.claims WHERE id=:claim"),
                            {"claim": claim},
                        ).scalar_one()
                        == company
                    )

            if committed:
                request["sources"] = _EMPTY_ALEMBIC_SOURCES.receipt_fields()
                attempt_path.write_bytes(_canonical(request))
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    read_f0_migration_attempt(
                        anchor,
                        down,
                        resolved_target=_LOWER_RETAINED,
                        carrier=carrier,
                        source_hashes=_EMPTY_ALEMBIC_SOURCES,
                    )
                readback.attributes.pop(_OPERATION)
                readback.attributes[_RECONCILE] = down
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    command.downgrade(readback, _LOWER_RETAINED)
                attempt_path.write_bytes(attempt)
                command.downgrade(readback, _LOWER_RETAINED)
                assert readback.attributes[_RESULT] == "COMMITTED"
    finally:
        engine.dispose()
