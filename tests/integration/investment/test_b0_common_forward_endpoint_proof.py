"""在原生 O33 截面核验四个 O41 原始端点，并保留前瞻方法拒绝。"""

from base64 import b64decode
from hashlib import sha256
from json import loads
from uuid import uuid4

import pytest
from psycopg import Error
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_forward_missing as missing
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = missing._SQL.with_name("common-forward-endpoint-proof.sql")
_PIN = "e4832fced361624378f4eb1bac6e9201f9f9984a617fce7c80710a507767c573"
_CALL = text(f"SELECT dayu_platform._prove_common_forward_exact_endpoints_v1({missing._CALL_ARGS})")
_ORIGINAL = text("""
    SELECT p.oid,pg_catalog.pg_get_functiondef(p.oid),p.proacl FROM pg_catalog.pg_proc p
    WHERE p.pronamespace='dayu_platform'::regnamespace AND p.proname IN (
        '_common_forward_missing_source_v1','_seal_common_forward_return_snapshot_v1','seal_common_forward_return_snapshot_v1'
    ) ORDER BY p.proname
""")
_BOUND = text("""
    SELECT b.benchmark_security_id,b.policy_bytes_sha256,s.market_snapshot_sha256,s.evaluation_policy_sha256,
           s.return_observation_start_at,s.return_observation_end_at
    FROM dayu_platform.staged_forward_market_bindings_v1 b JOIN dayu_platform.common_outcome_snapshots s
    USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    WHERE b.tenant_id=:tenant_id AND b.outcome_snapshot_id=:outcome_snapshot_id
""")


@pytest.mark.parametrize("mode", ("endpoint", "duplicate-endpoint"))
def test_o41_proves_exact_retained_endpoints_without_fabricating_present(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
    mode: str,
) -> None:
    """用原市场语法与实际 O33 边界验收四点来源，重复或未经授权的来源必须拒绝。"""
    admin, app = shadow_v6_candidate_pg
    keys, artifact = missing._native_draft(admin, mode=mode)
    with admin.begin() as conn:
        original = conn.execute(_ORIGINAL).all()
        assert len(original) == 3
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(_ORIGINAL).all() == original
    v6._assert_rejected(
        app, _CALL, keys, "42501", "permission denied for function _prove_common_forward_exact_endpoints_v1"
    )
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert len(cuts.owner_cut_rows(conn, keys)) == 3
    with pytest.raises(DBAPIError) as wrong_isolation, admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        conn.execute(_CALL, keys).one()
    error = wrong_isolation.value.orig
    assert isinstance(error, Error) and error.sqlstate == "25001"
    with pytest.raises(DBAPIError) as wrong_tenant, rr.begin() as conn:
        v6._tenant(conn, {**keys, "tenant": uuid4()})
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        conn.execute(_CALL, keys).one()
    assert isinstance(wrong_tenant.value.orig, Error) and wrong_tenant.value.orig.sqlstate == "42501"

    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        benchmark, policy_hash, market_hash, evaluation, start, end = conn.execute(_BOUND, keys).one()
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        if mode == "duplicate-endpoint":
            with pytest.raises(DBAPIError) as duplicated, conn.begin_nested():
                conn.execute(_CALL, keys).one()
            original = duplicated.value.orig
            assert isinstance(original, Error)
            assert (original.sqlstate, original.diag.message_primary) == (
                "23514",
                "COMMON_FORWARD_ENDPOINT_SOURCE_INVALID",
            )
        else:
            proof = conn.execute(_CALL, keys).scalar_one()
            assert proof["market_artifact"] == artifact and proof["market_event_snapshot_sha256"] == market_hash
            assert proof["policy_wire_sha256"] == policy_hash and proof["evaluation_policy_sha256"] == evaluation
            assert proof["return_method_version"] == 1
            roles = ("TARGET_START", "TARGET_END", "BENCHMARK_START", "BENCHMARK_END")
            for member, role, security, timestamp, price in zip(
                proof["members"],
                roles,
                (keys["security_id"], keys["security_id"], benchmark, benchmark),
                (start, end, start, end),
                (137, 154, 100, 103),
                strict=True,
            ):
                assert member["role"] == role
                raw = b64decode(member["quote"]["source_record"]["raw_record"]["bytes_base64"], validate=True)
                assert sha256(raw).hexdigest() == member["raw_sha256"]
                assert loads(raw) == {
                    "fixture": "o41-raw-close",
                    "security_id": str(security),
                    "event_at": missing.sources._wire_timestamp(timestamp),
                    "price_minor": price,
                }
            assert conn.execute(_CALL, keys).scalar_one() == proof
        assert conn.execute(missing._COUNT, keys).scalar_one() == 0
    with system.staged_system_engine(admin) as executor:
        missing._reject(executor, keys, "55000", "COMMON_FORWARD_PRESENT_UNAVAILABLE")
