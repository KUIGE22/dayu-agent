"""Exercise the staged Q84 owner using genuine native T1 posting evidence."""

from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_ledger_integrity_t1_source as integrity
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/ledger-integrity-t1-publication.sql"
_PIN = "2946b84aea9a5f7fdb2e77062ba71f63b84805992f9cf218f2671f92354153f7"
_ENTRY = "publish_staged_t1_ledger_integrity_v1"
_READER = "_read_published_t1_ledger_integrity_v1"
_CALL = text(f"""
    SELECT w.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:ledger_transaction_id,:transaction_version,CAST(:transaction_fingerprint AS char(64))) w
""")
_READ = text(f"""
    SELECT w.* FROM dayu_platform.{_READER}(
        :tenant_id,:ledger_receipt_id,:ledger_receipt_version,CAST(:ledger_receipt_sha256 AS char(64))) w
""")
_ADJUST = text("""
    UPDATE dayu_platform.shadow_ledger_postings SET debit=debit+:delta
    WHERE (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint,posting_ordinal)
        =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint,0)
""")
_TABLE = "dayu_platform.ledger_integrity_incident_verifier_receipts"
_ACK = "synthetic Q84 COMMIT acknowledgement lost"


def install_ledger_integrity_t1_publication_fixture(conn: Connection) -> None:
    """Install the original witness and the pinned staged publication lane."""
    integrity.install_ledger_integrity_t1_source_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def seed_native_t1_ledger_integrity_fixture(admin: Engine) -> Row:
    """Prepare an original O15 T1 release and install SYSTEM publication authority."""
    cuts.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    unit = settlement._seed_obligation(admin, full_history=True)
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        cuts.install_common_outcome_cut_fixture(conn)
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{cuts.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{cuts.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        assert settlement._settle(conn, unit)
        install_ledger_integrity_t1_publication_fixture(conn)
        retained = dict(conn.execute(text("""
            SELECT t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
                   t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint
            FROM dayu_platform.shadow_ledger_transactions t
            WHERE t.tenant_id=:tenant_id AND t.portfolio_id=:portfolio_id AND t.transaction_kind='T1_RELEASE'
        """), unit).mappings().one())
    return {**retained, "tenant": retained["tenant_id"]}


def _adjust_posting(admin: Engine, keys: Row, delta: int) -> None:
    """Change a real physical posting only inside the isolated synthetic database."""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(_ADJUST, {**keys, "delta": delta}).rowcount == 1


def publish_staged_t1_imbalance_fixture(admin: Engine, executor: Engine, keys: Row) -> Row:
    """Publish through the authentic SYSTEM owner, then restore the physical posting."""
    _adjust_posting(admin, keys, 1)
    try:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            return dict(conn.execute(_CALL, keys).mappings().one())
    finally:
        _adjust_posting(admin, keys, -1)


def _canonical_value(value: int | str | UUID) -> int | str:
    """Return the exact JSON literal type for a staged receipt identity field."""
    return str(value) if isinstance(value, UUID) else value


def _assert_receipt_bytes(receipt: Row) -> None:
    """Independently encode UUIDv8 and the staged full receipt content."""
    identity: list[JsonValue] = []
    for name in (
        "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "arm_id", "arm_code",
        "portfolio_id", "portfolio_version", "portfolio_sha256", "ledger_transaction_id", "transaction_version",
        "transaction_fingerprint", "ledger_receipt_version", "verification_algorithm_version", "verification_kind",
    ):
        value = receipt[name]
        assert isinstance(value, (int, str, UUID))
        identity.append(_canonical_value(value))
    seed = (
        b"DAYU_ECONOMIC_UUID8_V1\0DAYU_STAGED_T1_LEDGER_INTEGRITY_ID_V1\0"
        + codec._canonical(identity)
    )
    identifier = bytearray(sha256(seed).digest()[:16])
    identifier[6] = (identifier[6] & 0x0F) | 0x80
    identifier[8] = (identifier[8] & 0x3F) | 0x80
    expected_id = UUID(bytes=bytes(identifier))
    assert receipt["ledger_receipt_id"] == expected_id
    payload: list[JsonValue] = [identity, str(expected_id)]
    for name in ("expected_posting_count", "observed_posting_count", "expected_posting_root_sha256",
                 "observed_posting_root_sha256"):
        value = receipt[name]
        assert isinstance(value, (int, str))
        payload.append(value)
    for name in ("observed_at", "created_at"):
        stamp = receipt[name]
        assert isinstance(stamp, datetime)
        payload.append(codec._epoch_microseconds(stamp))
    expected = sha256(b"DAYU_STAGED_T1_LEDGER_INTEGRITY_RECEIPT_V1\0" + codec._canonical(payload)).hexdigest()
    assert receipt["ledger_receipt_sha256"] == expected


def test_staged_o47_publishes_only_proven_imbalance_and_reads_back_after_repair(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify authority, first-write serialization, real lost ACK and immutable replay."""
    admin, app = shadow_v6_candidate_pg
    keys = seed_native_t1_ledger_integrity_fixture(admin)
    v6._assert_rejected(app, _CALL, keys, "42501", f"permission denied for function {_ENTRY}")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_CALL, keys).all() == []
            with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                conn.exec_driver_sql(f"INSERT INTO {_TABLE} DEFAULT VALUES")
            o44._assert_rejection(denied.value, "42501", "permission denied for table ledger_integrity_incident_verifier_receipts")
            with pytest.raises(DBAPIError) as wrong_tenant, conn.begin_nested():
                conn.execute(_CALL, {**keys, "tenant_id": uuid4()}).all()
            o44._assert_rejection(wrong_tenant.value, "42501", "SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED")

        _adjust_posting(admin, keys, 1)
        try:
            real_commit = rr.dialect.do_commit
            receipt: Row = {}
            with rr.connect() as author, rr.begin() as stale:
                v6._tenant(stale, keys)
                stale.exec_driver_sql("SELECT pg_current_snapshot()").scalar_one()
                driver = author.connection.driver_connection

                def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                    """Commit the genuine Q84 row and simulate loss of delivery."""
                    real_commit(conn)
                    if conn.driver_connection is driver:
                        raise OSError(_ACK)

                with monkeypatch.context() as patch:
                    patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                    with pytest.raises(OSError, match=_ACK), author.begin():
                        v6._tenant(author, keys)
                        receipt.update(author.execute(_CALL, keys).mappings().one())
                author.invalidate()
                with pytest.raises(DBAPIError) as retry, stale.begin_nested():
                    stale.execute(_CALL, keys).one()
                o44._assert_rejection(retry.value, "40001", "STAGED_T1_LEDGER_INTEGRITY_RETRY")
        finally:
            _adjust_posting(admin, keys, -1)

        assert receipt["verification_kind"] == "POSTING_IMBALANCE"
        assert receipt["expected_posting_count"] == receipt["observed_posting_count"] == 2
        assert receipt["expected_posting_root_sha256"] != receipt["observed_posting_root_sha256"]
        _assert_receipt_bytes(receipt)
        v6._assert_rejected(app, _READ, {**keys, **receipt}, "42501", f"permission denied for function {_READER}")
        with rr.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            v6._tenant(conn, keys)
            assert dict(conn.execute(_CALL, keys).mappings().one()) == receipt

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        assert integrity._inspect_source(conn, keys)["verification_kind"] is None
        assert conn.exec_driver_sql(f"SELECT count(*) FROM {_TABLE}").scalar_one() == 1
        for action in (f"DELETE FROM {_TABLE}", f"TRUNCATE {_TABLE} CASCADE"):
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.exec_driver_sql(action)
            o44._assert_rejection(immutable.value, "23514", "STAGED_T1_LEDGER_INTEGRITY_RECEIPT_IMMUTABLE")
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_READ, receipt).mappings().one()) == receipt
        with pytest.raises(DBAPIError) as wrong_hash, conn.begin_nested():
            conn.execute(_READ, {**receipt, "ledger_receipt_sha256": "f" * 64}).one()
        o44._assert_rejection(wrong_hash.value, "23514", "STAGED_T1_LEDGER_INTEGRITY_RECEIPT_INVALID")
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.exec_driver_sql(f"INSERT INTO {_TABLE} DEFAULT VALUES")
        o44._assert_rejection(denied.value, "42501", "permission denied for table ledger_integrity_incident_verifier_receipts")
