"""在原 0008 的独占 PostgreSQL 16.14 验证 B5 的 B 目录捕获。"""

from hashlib import sha256
import json

import pytest
from sqlalchemy import Engine

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import original_pg as original_pg

pytestmark = pytest.mark.integration

_ARC = "dayu_platform.agent_run_correlations"
_CATALOG_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"


def test_b_capture_has_stable_native_catalog_bytes(original_pg: Engine) -> None:
    """参数为原 0008 引擎。跨两个真实后端核对目录字节，无返回值，漂移时抛断言。"""
    with original_pg.connect() as first, original_pg.connect() as second:
        with first.begin():
            first_lock = acquire_migration_lock(first)
            captured = capture_f0_baseline_receipt(first, first_lock)
            assert capture_f0_baseline_receipt(first, first_lock) == captured
            table_oid, rowtype_oid = first.exec_driver_sql(f"""
                SELECT oid::pg_catalog.int8, reltype::pg_catalog.int8 FROM pg_catalog.pg_class
                WHERE oid='{_ARC}'::pg_catalog.regclass
            """).one()
        with second.begin():
            second_lock = acquire_migration_lock(second)
            assert second_lock.backend_pid != first_lock.backend_pid
            assert second_lock.top_xid8 != first_lock.top_xid8
            second.exec_driver_sql("SET LOCAL search_path = public, pg_catalog")
            assert capture_f0_baseline_receipt(second, second_lock) == captured
            assert second.exec_driver_sql("SHOW search_path").scalar_one() == "public, pg_catalog"
            assert second.exec_driver_sql("""
                SELECT pg_catalog.to_regclass('public.dayu_migration_authority_receipts_v1')
            """).scalar_one() is None

    parsed: JsonValue = json.loads(captured.catalog_bytes)
    assert isinstance(parsed, dict)
    assert canonical_json_bytes(parsed) == captured.catalog_bytes
    assert sha256(captured.catalog_bytes).hexdigest() == captured.catalog_sha256
    assert parsed.keys() == {"database_oid", "sources", "relations", "routines", "schema_acl", "version", "arc_slots"}
    assert parsed["database_oid"] == captured.database_oid == first_lock.database_oid
    version = parsed["version"]
    assert isinstance(version, dict) and version["head"] == "0008_candidate_intake"
    sources, tables, routines = (parsed[key] for key in ("sources", "relations", "routines"))
    assert isinstance(sources, list) and len(sources) == 8
    assert isinstance(tables, list) and len(tables) == 34
    assert isinstance(routines, list) and len(routines) == 24
    slots = parsed["arc_slots"]
    assert isinstance(slots, dict)
    assert (slots["relation_oid"], slots["rowtype_oid"], slots["max_attnum"]) == (table_oid, rowtype_oid, 12)
    attributes = slots["attributes"]
    assert isinstance(attributes, list) and len(attributes) == 12
    assert [row[0] for row in attributes if isinstance(row, list)] == list(range(1, 13))


@pytest.mark.parametrize("statements", (
    pytest.param((f"ALTER TABLE {_ARC} ALTER COLUMN version SET DEFAULT 42",), id="column-default"),
    pytest.param((f"GRANT UPDATE (observed_at) ON {_ARC} TO dayu_platform_audit",), id="column-acl"),
    pytest.param((
        f"ALTER TABLE {_ARC} ADD COLUMN synthetic_tombstone integer",
        f"ALTER TABLE {_ARC} DROP COLUMN synthetic_tombstone RESTRICT",
    ), id="extra-tombstone"),
))
def test_b_capture_rejects_native_catalog_drift(original_pg: Engine, statements: tuple[str, ...]) -> None:
    """参数为原引擎和目录偏离 SQL。验证拒绝及回滚后原字节，无返回值，漂移时抛断言。"""
    with original_pg.connect() as conn:
        with conn.begin():
            before = capture_f0_baseline_receipt(conn, acquire_migration_lock(conn))
        with pytest.raises(PlatformMigrationAdmissionError, match=_CATALOG_DRIFT), conn.begin():
            lock = acquire_migration_lock(conn)
            for statement in statements:
                conn.exec_driver_sql(statement)
            capture_f0_baseline_receipt(conn, lock)
        with conn.begin():
            assert capture_f0_baseline_receipt(conn, acquire_migration_lock(conn)) == before
