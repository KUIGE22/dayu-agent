"""在原 Main 0008 独占 PostgreSQL 库验证 F0 authority 回填。"""

from hashlib import sha256
from json import dumps
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_backfill import backfill_f0_predecessor_authority
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    original_pg as original_pg,
)

pytestmark = pytest.mark.integration

_CONFLICT = "AGENT_CORRELATION_AUTHORITY_UPGRADE_CONFLICT"
_INVALID_LINEAGE = "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID"
_ADD_AUTHORITY = """
ALTER TABLE dayu_platform.agent_run_correlations
    ADD COLUMN original_invocation_attempt_id uuid,
    ADD COLUMN original_invocation_attempt_fence bigint,
    ADD COLUMN original_invocation_attempt_token_sha256 char(64),
    ADD COLUMN send_authority_id uuid,
    ADD COLUMN send_authority_fence bigint,
    ADD COLUMN send_authority_issued_at timestamptz,
    ADD COLUMN send_authority_expires_at timestamptz,
    ADD COLUMN send_authority_request_fingerprint char(64),
    ADD COLUMN send_authority_state text,
    ADD COLUMN send_authority_fingerprint char(64),
    ADD COLUMN sink_key_sha256 char(64),
    ADD COLUMN start_dispatch_version bigint,
    ADD COLUMN invocation_authority_slot_active boolean NOT NULL DEFAULT false,
    ADD COLUMN invocation_authority_slot_fingerprint char(64)
"""
_OLD_ROWS = """
SELECT id, tenant_id, job_run_id, attempt_id, idempotency_key, reserved_host_run_id,
       state, observed_at, last_observation_sha256, created_at, updated_at, version
FROM dayu_platform.agent_run_correlations
ORDER BY id
"""
_BACKFILL_ROWS = """
SELECT c.id, c.tenant_id, c.job_run_id, c.attempt_id, c.reserved_host_run_id, c.state,
       a.fence AS expected_fence, a.lease_token_sha256 AS expected_token,
       c.original_invocation_attempt_id, c.original_invocation_attempt_fence,
       c.original_invocation_attempt_token_sha256, c.send_authority_state,
       c.start_dispatch_version, c.invocation_authority_slot_active, c.invocation_authority_slot_fingerprint,
       ROW(c.send_authority_id, c.send_authority_fence, c.send_authority_issued_at,
           c.send_authority_expires_at, c.send_authority_request_fingerprint,
           c.send_authority_fingerprint, c.sink_key_sha256) IS NULL AS issued_all_null
FROM dayu_platform.agent_run_correlations AS c
JOIN dayu_platform.job_attempts AS a
  ON (a.tenant_id, a.job_run_id, a.id) = (c.tenant_id, c.job_run_id, c.attempt_id)
ORDER BY c.id
"""
_ALL_ROWS = "SELECT * FROM dayu_platform.agent_run_correlations ORDER BY id"
_OLD_GUARD = """
SELECT t.oid, t.tgenabled::text, pg_catalog.pg_get_triggerdef(t.oid),
       p.oid, pg_catalog.pg_get_functiondef(p.oid)
FROM pg_catalog.pg_trigger AS t
JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
WHERE t.tgrelid = 'dayu_platform.agent_run_correlations'::regclass
  AND t.tgname = 'guard_agent_run_correlations_immutable_columns_trigger'
"""
_AUTHORITY_LAYOUT = """
SELECT attname::text, attnotnull, atthasdef
FROM pg_catalog.pg_attribute
WHERE attrelid = 'dayu_platform.agent_run_correlations'::regclass
  AND attnum > 12 AND NOT attisdropped
ORDER BY attnum
"""


def _slot_fingerprint(
    tenant_id: UUID, job_run_id: UUID, correlation_id: UUID, reserved_run_id: str,
    attempt_id: UUID, fence: int, token_sha256: str,
) -> str:
    """参数为原七列。返回独立复算的 v1 摘要，文本编码失败时传播异常。"""
    canonical = dumps({
        "tenant_id": tenant_id.hex,
        "job_run_id": job_run_id.hex,
        "correlation_id": correlation_id.hex,
        "reserved_host_run_id_utf8_hex": reserved_run_id.encode("utf-8").hex(),
        "original_invocation_attempt_id": attempt_id.hex,
        "original_invocation_attempt_fence": fence,
        "original_invocation_attempt_token_sha256": token_sha256,
        "schema_version": 1,
    }, sort_keys=True, separators=(",", ":")).encode("ascii")
    return sha256(b"dayu.agent.invocation-authority-slot/v1\x00" + canonical).hexdigest()


def _seed_and_add_authority(connection: Connection, correlations: tuple[_Correlation, ...]) -> None:
    """参数为独占事务和合成谱系。准备原表与新增列，无返回值，失败时传播数据库异常。"""
    _seed(connection, correlations)
    connection.exec_driver_sql(_ADD_AUTHORITY)


@pytest.mark.parametrize("include_active", [False, True], ids=["history-only", "history-and-active"])
def test_f0_backfill_preserves_history_and_derives_exact_active_fingerprint(
    original_pg: Engine, include_active: bool,
) -> None:
    """参数为隔离引擎及活动行标记。核对旧列、原 guard 及新增列，失配时抛断言异常。"""
    history = (_Correlation("host_succeeded", released=True), _Correlation("host_unsettled", released=True))
    correlations = (*history, _Correlation("host_running")) if include_active else history
    with original_pg.connect() as connection, connection.begin() as transaction:
        _seed_and_add_authority(connection, correlations)
        old_rows = connection.exec_driver_sql(_OLD_ROWS).all()
        original_guard = connection.exec_driver_sql(_OLD_GUARD).one()
        original_layout = connection.exec_driver_sql(_AUTHORITY_LAYOUT).all()
        assert len(original_layout) == 14 and original_guard.tgenabled == "O"

        backfill_f0_predecessor_authority(connection)

        assert connection.exec_driver_sql(_OLD_ROWS).all() == old_rows
        assert connection.exec_driver_sql(_OLD_GUARD).one() == original_guard
        assert connection.exec_driver_sql(_AUTHORITY_LAYOUT).all() == original_layout
        rows = connection.exec_driver_sql(_BACKFILL_ROWS).all()
        assert len(rows) == len(old_rows) == len(correlations)
        assert sum(row.invocation_authority_slot_active for row in rows) == int(include_active)
        for row in rows:
            assert row.original_invocation_attempt_id == row.attempt_id
            assert row.original_invocation_attempt_fence == row.expected_fence
            assert row.original_invocation_attempt_token_sha256 == row.expected_token
            assert row.start_dispatch_version == 0
            assert row.issued_all_null is True
            if row.state == "host_running":
                assert row.send_authority_state == "UNISSUED"
                assert row.invocation_authority_slot_active is True
                assert row.invocation_authority_slot_fingerprint == _slot_fingerprint(
                    row.tenant_id, row.job_run_id, row.id, row.reserved_host_run_id,
                    row.attempt_id, row.expected_fence, row.expected_token,
                )
            else:
                assert row.send_authority_state == "LEGACY_READBACK_ONLY"
                assert row.invocation_authority_slot_active is False
                assert row.invocation_authority_slot_fingerprint is None
        transaction.rollback()


@pytest.mark.parametrize(
    ("dirty_assignment", "invalid_lineage", "diagnostic"),
    [
        pytest.param("original_invocation_attempt_id = attempt_id", False, _CONFLICT, id="partial-original"),
        pytest.param("invocation_authority_slot_active = true", False, _CONFLICT, id="premature-active"),
        pytest.param("send_authority_id = id", False, _CONFLICT, id="premature-issued"),
        pytest.param(None, True, _INVALID_LINEAGE, id="missing-legacy-lease"),
    ],
)
def test_f0_backfill_rejects_dirty_predecessor_without_partial_changes(
    original_pg: Engine, dirty_assignment: str | None, invalid_lineage: bool, diagnostic: str,
) -> None:
    """参数为隔离引擎与单点偏离。核对拒绝及全量行不变，失配时抛断言异常。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        _seed_and_add_authority(connection, (
            _Correlation("host_succeeded", released=True, missing_lease=invalid_lineage),
            _Correlation("reserved"),
        ))
        if dirty_assignment is not None:
            connection.exec_driver_sql(f"""
                UPDATE dayu_platform.agent_run_correlations SET {dirty_assignment}
                WHERE state = 'host_succeeded'
            """)
        before = connection.exec_driver_sql(_ALL_ROWS).all()
        with pytest.raises(PlatformMigrationAdmissionError, match=diagnostic):
            backfill_f0_predecessor_authority(connection)
        assert connection.exec_driver_sql(_ALL_ROWS).all() == before
        transaction.rollback()
