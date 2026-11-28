"""在隔离 PostgreSQL 回读 O42 的原生零事故创世父链。"""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-incident-genesis.sql"
_PIN = "7c157ef51440dc18b4d0e57847d1d4c51ea71b68a257bdbc17bc1d1425573f0b"
_ARCHIVE = "full88-knowledge-SQL-performance-and-install-fix-20261024/knowledge-functions.sql"
_ARCHIVE_PIN = "a787ddfeee8f6b331eb6af94f4f343fbd2f376c5ffca10982ceda2e7343cc171"
_ENTRY = "_read_brief_incident_genesis_v1"
_SCOPE = """
    :tenant_id,:experiment_id,CAST(:experiment_version AS bigint),CAST(:experiment_config_sha256 AS char(64))
"""
_CALL = text(f"SELECT g.* FROM dayu_platform.{_ENTRY}({_SCOPE}) g")
_INVALID = "OUTCOME_BRIEF_INCIDENT_GENESIS_INVALID"
_GENESIS = "dayu_platform.human_decision_safety_incident_commits"
_HEAD = "dayu_platform.human_decision_safety_incident_heads"
_HEAD_COLUMNS = """
    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    head_incident_commit_ordinal,head_incident_manifest_root_sha256,head_incident_commit_sha256,row_version,updated_at
"""


def install_brief_incident_genesis_fixture(conn: Connection) -> None:
    """安装并比较原编解码器完整归档字节。"""
    archived = archive._archived_sql(_ARCHIVE, _ARCHIVE_PIN)
    start = archived.index(b"CREATE FUNCTION dayu_platform.knowledge_incident_genesis_root_preimage_v1(")
    stop = archived.index(b"CREATE FUNCTION dayu_platform.knowledge_incident_manifest_preimage_v1(")
    source = codec._pinned(_SQL, _PIN)
    assert source[source.index(archived[start:stop]):].startswith(archived[start:stop])
    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)


def seed_brief_incident_genesis_fixture(conn: Connection, keys: Row, *, malformed: bool = False) -> Row:
    """只在合成夹具物化原编解码器派生的创世，返回持久 Q81。"""
    genesis = dict(conn.execute(text(f"""
        WITH seed(value) AS (
            SELECT ROW({_SCOPE},0,repeat('0',64),repeat('0',64),0,statement_timestamp())::{_HEAD}
        )
        INSERT INTO {_GENESIS} (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            incident_commit_ordinal,incident_manifest_root_sha256,incident_commit_sha256,created_at)
        SELECT {_SCOPE},0,
            CASE WHEN :malformed THEN repeat('a',64) ELSE encode(
                sha256(dayu_platform.knowledge_incident_genesis_root_preimage_v1(seed.value)),'hex') END,
            encode(sha256(dayu_platform.knowledge_incident_genesis_commit_preimage_v1(seed.value)),'hex'),
            statement_timestamp()
        FROM seed RETURNING *
    """), {**keys, "malformed": malformed}).mappings().one())
    conn.execute(text(f"""
        INSERT INTO {_HEAD} ({_HEAD_COLUMNS})
        VALUES ({_SCOPE},0,:incident_manifest_root_sha256,:incident_commit_sha256,0,:created_at)
    """), genesis)
    return genesis


def test_o42_incident_genesis_reader_proves_durable_empty_source(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证缺失或损坏的创世拒绝、原生证明只读重放和租户隔离。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        install_brief_incident_genesis_fixture(conn)
        tenant = uuid4()
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id,slug,display_name,status)
            VALUES (:tenant,:slug,'Synthetic incident genesis','active')
        """), {"tenant": tenant, "slug": f"synthetic-incident-{tenant.hex}"})
        v6._tenant(conn, {"tenant": tenant})
        policy = phase._insert_policy(conn, tenant)
        experiment = phase._insert_experiment(conn, tenant, policy)
        keys = {**experiment, "tenant": tenant}

    v6._assert_rejected(app, _CALL, keys, "42501", f"permission denied for function {_ENTRY}")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as absent, conn.begin_nested():
            conn.execute(_CALL, keys).one()
        o44._assert_rejection(absent.value, "23514", _INVALID)
        conn.exec_driver_sql("RESET ROLE")
        with conn.begin_nested() as bad_source:
            seed_brief_incident_genesis_fixture(conn, keys, malformed=True)
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            with pytest.raises(DBAPIError) as bad_digest, conn.begin_nested():
                conn.execute(_CALL, keys).one()
            o44._assert_rejection(bad_digest.value, "23514", _INVALID)
            bad_source.rollback()
        genesis = seed_brief_incident_genesis_fixture(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_CALL, keys).mappings().one()) == genesis
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_CALL, keys).mappings().one()) == genesis
        with pytest.raises(DBAPIError) as foreign, conn.begin_nested():
            conn.execute(_CALL, {**keys, "tenant_id": uuid4()}).one()
        o44._assert_rejection(foreign.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
