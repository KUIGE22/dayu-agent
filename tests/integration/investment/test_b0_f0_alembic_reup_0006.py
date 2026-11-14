"""在同一隔离 PostgreSQL 验收受保护的 0006 再升级及确认恢复。"""

from hashlib import sha256
from json import loads
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryFile
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.pool import NullPool, PoolProxiedConnection

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION, _RECONCILE, _RESULT
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_migration_attempt import (
    _DOWN_0006_ALEMBIC_SOURCES,
    _LOWER_RETAINED,
    _RETAINED,
    _canonical,
    read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import (
    _read_anchor_identity,
    provision_migration_authority,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import _ALEMBIC_INI, PlatformCluster
from tests.integration.investment.test_b0_f0_alembic_retire_0007 import _STATES
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_f0_migration_attempt import _reject_ddl
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration
_FAULT = "synthetic retained 0006 re-up acknowledgement loss"
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_LOCAL_HEAD = "SELECT version_num FROM ONLY public.alembic_version"
_EVIDENCE_DDL = "LOCK TABLE dayu_platform.securities IN ACCESS EXCLUSIVE MODE"
_INSTALL_DDL = "CREATE OR REPLACE FUNCTION dayu_platform.job_leases_single_release()"


def _retire_with_down_only_profile(tmp_path: Path, cluster: PlatformCluster, anchor: Path) -> None:
    """用冻结的 26bfaca 程序在同一隔离库提交旧版 0006 R。"""
    previous = tmp_path / "26bfaca"
    previous.mkdir()
    with TemporaryFile() as archive:
        run(["git", "archive", "26bfaca", "dayu", "alembic.ini"], cwd=_ALEMBIC_INI.parent, stdout=archive, check=True)
        archive.seek(0)
        run(["tar", "-xf", "-"], cwd=previous, stdin=archive, check=True)
    script = """
import sys
from pathlib import Path
from uuid import uuid4
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority

anchor, dsn = sys.stdin.read().splitlines()
engine = create_engine(dsn, hide_parameters=True)
with engine.connect() as connection:
    provision_migration_authority(connection, Path(anchor))
    config = Config('alembic.ini', ini_section='shadow_f0', attributes={'connection': connection})
    config.attributes['dayu_migration_operation'] = uuid4()
    command.upgrade(config, '0010_agent_run_outcomes')
    config.attributes['dayu_migration_operation'] = uuid4()
    command.downgrade(config, '0006_job_request_identity')
engine.dispose()
"""
    result = run(
        [sys.executable, "-B", "-c", script],
        input=f"{anchor}\n{cluster.bootstrap_dsn}\n",
        cwd=previous,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, "frozen 0006 retirement failed"


@pytest.mark.parametrize("committed", (True, False), ids=("ack-lost", "before-install"))
def test_protected_reup_from_0006_recovers_same_operation(
    v2_cluster: PlatformCluster,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    committed: bool,
) -> None:
    """核对真正的 0007 目录、0008 B、不可见中间状态与独立确认。"""
    directory = tmp_path.resolve() / "authority"
    directory.mkdir(mode=0o700)
    anchor = directory / "anchor.json"
    monkeypatch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
    first, down, reup, company = uuid4(), uuid4(), uuid4(), uuid4()
    attempt_path = directory / "attempts" / f"{reup}.json"
    engine = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            config = Config(
                str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": writer, _OPERATION: first}
            )
            with writer.begin():
                writer.execute(
                    text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:id,'Synthetic B5')"),
                    {"id": company},
                )
            if committed:
                _retire_with_down_only_profile(tmp_path, v2_cluster, anchor)
                carrier = _read_anchor_identity(anchor)
            else:
                carrier = provision_migration_authority(writer, anchor)
                command.upgrade(config, _F0_REVISION)
                config.attributes[_OPERATION] = down
                command.downgrade(config, _LOWER_RETAINED)
            with observer.begin():
                retired = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert tuple(row.node for row in retired) == tuple("PBFEIR")
                endpoint = loads(retired[-1].after_catalog)
                if committed:
                    assert endpoint["sources_at_retirement"] == _DOWN_0006_ALEMBIC_SOURCES.receipt_fields()
            config.attributes[_OPERATION] = reup
            original_commit = engine.dialect.do_commit
            driver = writer.connection.driver_connection
            reached: list[tuple[str, str]] = []
            raw_attempts: list[bytes] = []

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """在原提交成功之后，仅令写连接失去返回确认。"""
                original_commit(connection)
                if connection.driver_connection is driver:
                    raise OSError(_FAULT)

            def observe_ddl(
                connection: Connection,
                cursor: DBAPICursor,
                statement: str,
                parameters: SqlParameters,
                context: ExecutionContext,
                executemany: bool,
            ) -> None:
                """记录原历史入口与 F0 首条 DDL 时的实际版本和根事务。"""
                del cursor, parameters, context, executemany
                sql = statement.lstrip()
                if sql != _EVIDENCE_DDL and not sql.startswith(_INSTALL_DDL):
                    return
                if sql == _EVIDENCE_DDL:
                    raw_attempts.append(attempt_path.read_bytes())
                    assert loads(raw_attempts[0])["admitted_start_state"]["head"] == _LOWER_RETAINED
                with observer.begin():
                    assert tuple(observer.exec_driver_sql(_STATES).one()) == (_LOWER_RETAINED, False, False, 0)
                head, xid = connection.exec_driver_sql("""
                    SELECT version_num,pg_catalog.pg_current_xact_id()::text FROM ONLY public.alembic_version
                """).one()
                reached.append((head, xid))
                if sql.startswith(_INSTALL_DDL) and not committed:
                    raise OSError(_FAULT)

            event.listen(writer, "before_cursor_execute", observe_ddl)
            try:
                with monkeypatch.context() as patch:
                    if committed:
                        patch.setattr(engine.dialect, "do_commit", lose_ack)
                    with pytest.raises(OSError, match=f"^{_FAULT}$"):
                        command.upgrade(config, _F0_REVISION)
            finally:
                event.remove(writer, "before_cursor_execute", observe_ddl)
            assert [head for head, _ in reached] == [_LOWER_RETAINED, _PREDECESSOR]
            assert len({xid for _, xid in reached}) == 1
            assert len(raw_attempts) == 1 and attempt_path.read_bytes() == raw_attempts[0]
            if committed:
                writer.invalidate()
            readback = Config(
                str(_ALEMBIC_INI), ini_section="shadow_f0", attributes={"connection": observer, _RECONCILE: reup}
            )
            event.listen(observer, "before_cursor_execute", _reject_ddl)
            try:
                command.upgrade(readback, _F0_REVISION)
                assert readback.attributes[_RESULT] == ("COMMITTED" if committed else "NOT_COMMITTED_RETRY_ALLOWED")
                del readback.attributes[_RECONCILE]
                command.current(readback)
            finally:
                event.remove(observer, "before_cursor_execute", _reject_ddl)
            with observer.begin():
                history = read_locked_migration_authority_history(observer, acquire_migration_lock(observer), carrier)
                assert history[: len(retired)] == retired
                assert (
                    observer.execute(
                        text("SELECT legal_name FROM dayu_platform.companies WHERE id=:id"),
                        {"id": company},
                    ).scalar_one()
                    == "Synthetic B5"
                )
                if committed:
                    added = history[len(retired) :]
                    assert tuple(row.node for row in added) == tuple("BFEI")
                    assert {str(row.top_xid8) for row in added} == {reached[0][1]}
                    assert added[0].prior_receipt_id == retired[-1].receipt_id
                    assert loads(added[-1].after_catalog)["attempt_sha256"] == sha256(raw_attempts[0]).hexdigest()
                    baseline = loads(added[0].after_catalog)
                    assert baseline["arc_slots"] == endpoint["arc_slots"]
                    assert baseline["version"]["head"] == _PREDECESSOR
                    assert len(baseline["relations"]) == 34
                    assert observer.exec_driver_sql(_LOCAL_HEAD).scalar_one() == _F0_REVISION
                else:
                    assert history == retired and observer.exec_driver_sql(_LOCAL_HEAD).scalar_one() == _LOWER_RETAINED
                    assert (
                        observer.exec_driver_sql("SELECT pg_catalog.to_regclass('dayu_platform.facts')").scalar_one()
                        is None
                    )
            payload = loads(raw_attempts[0])
            assert payload["admitted_start_state"] == {"head": _LOWER_RETAINED, "version_table_present": True}
            assert payload["start_catalog"]["boundary_0007_sha256"] == endpoint["boundary_0007_sha256"]
            assert payload["trusted_prior_receipt_id"] == str(retired[-1].receipt_id)
            assert payload["start_catalog"]["version"]["head"] != _RETAINED
            payload["sources"] = _DOWN_0006_ALEMBIC_SOURCES.receipt_fields()
            attempt_path.write_bytes(_canonical(payload))
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                read_f0_migration_attempt(
                    anchor,
                    reup,
                    resolved_target=_F0_REVISION,
                    carrier=carrier,
                    source_hashes=_DOWN_0006_ALEMBIC_SOURCES,
                )
            attempt_path.write_bytes(raw_attempts[0])
    finally:
        engine.dispose()
