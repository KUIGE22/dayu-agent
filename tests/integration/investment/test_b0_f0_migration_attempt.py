"""用独占 PostgreSQL 验证 F0 尝试先于 DDL 持久化和故障后的原像。"""

from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_lease_release_guard import install_f0_lease_release_guard
from dayu.investment.storage.migrations._f0_migration_attempt import (
    F0MigrationAttempt,
    F0MigrationAttemptSources,
    read_f0_migration_attempt,
)
from dayu.investment.storage.migrations._f0_migration_preimage import (
    read_f0_migration_preimage,
    validate_f0_migration_preimage,
)
from dayu.investment.storage.migrations._f0_prepare_migration_attempt import (
    prepare_f0_first_upgrade_attempt,
    require_f0_first_upgrade_retry_preimage,
)
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    committed_case_pg as committed_case_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_ABORT = "synthetic abort after first F0 DDL"
_TARGET = "0010_agent_run_outcomes"
_SOURCES = F0MigrationAttemptSources(*(
    sha256(source.encode()).hexdigest() for source in ("fixture env", "fixture callback", "fixture oracle", "fixture body")
))


@pytest.mark.parametrize("mutation", ("extra-table", "boolean-fence", "noncanonical-time", "duplicate-id"))
def test_preimage_rejects_invalid_closed_rows(mutation: str) -> None:
    """验证原像解码拒绝附加字段、非法类型、时间和重复主键。"""
    identity = str(uuid4())
    instant = "2026-11-14T00:00:00.000000Z"
    row: list[JsonValue] = [
        identity, identity, identity, 1, "leased", 1, "a" * 64, instant, 1,
    ]
    attempts: list[JsonValue] = [row]
    record: dict[str, JsonValue] = {
        "job_runs": [], "job_attempts": attempts, "job_leases": [], "agent_run_correlations": [],
    }
    if mutation == "extra-table":
        record["jobs"] = []
    elif mutation == "boolean-fence":
        row[5] = True
    elif mutation == "noncanonical-time":
        row[7] = "2026-11-14T00:00:00Z"
    else:
        attempts.append(row.copy())
    with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_PREIMAGE_CONFLICT$"):
        validate_f0_migration_preimage(record)


def test_attempt_survives_candidate_ddl_rollback(committed_case_pg: Engine, tmp_path: Path) -> None:
    """使用同一根事务先同步真实原像，再执行租约守卫 DDL；回滚后独立读回。"""
    authority = tmp_path.resolve() / "authority"
    authority.mkdir(mode=0o700)
    anchor = authority / "anchor.json"
    operation = uuid4()
    target = authority / "attempts" / f"{operation}.json"
    with committed_case_pg.connect() as installer, committed_case_pg.connect() as observer:
        carrier = provision_migration_authority(installer, anchor)
        with installer.begin():
            _seed(installer, (_Correlation("reserved"), _Correlation("host_succeeded", released=True)))

        lock: MigrationLockWitness | None = None
        attempt: F0MigrationAttempt | None = None
        original: bytes | None = None
        with pytest.raises(RuntimeError, match=f"^{_ABORT}$"), installer.begin():
            lock = acquire_migration_lock(installer)
            attempt = prepare_f0_first_upgrade_attempt(installer, lock, anchor, operation, _SOURCES)
            original = target.read_bytes()
            assert original
            assert attempt.trusted_prior_receipt_id == carrier.receipt_id
            preimage = attempt.authority_preimage.catalog_bytes
            assert b"synthetic-worker" not in preimage and b"payload_bytes" not in preimage
            assert b"2020-01-01T01:00:00.000000Z" in preimage
            install_f0_lease_release_guard(installer, lock)
            raise RuntimeError(_ABORT)

        assert lock is not None and attempt is not None and original is not None
        with observer.begin():
            fresh = acquire_migration_lock(observer)
            assert fresh.backend_pid != lock.backend_pid and fresh.top_xid8 != lock.top_xid8
            stored = read_f0_migration_attempt(
                anchor, operation, resolved_target=_TARGET, carrier=carrier, source_hashes=_SOURCES,
            )
            assert stored == attempt and stored.authority_preimage == read_f0_migration_preimage(observer, fresh)
            assert require_f0_first_upgrade_retry_preimage(observer, fresh, anchor, operation, _SOURCES) == (
                "NOT_COMMITTED_RETRY_ALLOWED"
            )
            assert observer.exec_driver_sql(
                "SELECT receipt_kind FROM public.dayu_migration_authority_receipts_v1"
            ).scalars().all() == ["BOOTSTRAP_PROVISION"]
            assert observer.exec_driver_sql(
                "SELECT version_num FROM ONLY public.alembic_version"
            ).scalar_one() == "0008_candidate_intake"
            assert target.read_bytes() == original
        with installer.begin():
            assert installer.exec_driver_sql("UPDATE dayu_platform.job_runs SET version=version+1").rowcount == 2
        with pytest.raises(
            PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$",
        ), observer.begin():
            require_f0_first_upgrade_retry_preimage(
                observer, acquire_migration_lock(observer), anchor, operation, _SOURCES,
            )
        assert target.read_bytes() == original


def _reject_ddl(
    connection: Connection, cursor: DBAPICursor, statement: str,
    parameters: SqlParameters, context: ExecutionContext, executemany: bool,
) -> None:
    """验证文件写入冲突路径未发出第一条业务 DDL。"""
    del connection, cursor, parameters, context, executemany
    assert not statement.lstrip().upper().startswith(("CREATE ", "ALTER ", "DROP ", "GRANT ", "REVOKE "))


def test_existing_attempt_rejected_before_candidate_ddl(committed_case_pg: Engine, tmp_path: Path) -> None:
    """保留同 UUID 的原文件字节，写入冲突不应触发候选 DDL。"""
    authority = tmp_path.resolve() / "authority"
    authority.mkdir(mode=0o700)
    anchor = authority / "anchor.json"
    operation = uuid4()
    with committed_case_pg.connect() as conn:
        provision_migration_authority(conn, anchor)
        with conn.begin():
            attempt = prepare_f0_first_upgrade_attempt(conn, acquire_migration_lock(conn), anchor, operation, _SOURCES)
        path = authority / "attempts" / f"{operation}.json"
        original = path.read_bytes()
        event.listen(conn, "before_cursor_execute", _reject_ddl)
        try:
            with pytest.raises(PlatformMigrationAdmissionError), conn.begin():
                prepare_f0_first_upgrade_attempt(conn, acquire_migration_lock(conn), anchor, operation, _SOURCES)
        finally:
            event.remove(conn, "before_cursor_execute", _reject_ddl)
        assert path.read_bytes() == original
        assert validate_f0_migration_preimage(attempt.authority_preimage.receipt_fields()) == attempt.authority_preimage
