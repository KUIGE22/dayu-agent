"""在隔离 PostgreSQL 验证冻结 v6 请求在原生基线的权限边界。"""

from collections.abc import Iterator
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.jobs import (
    JobEnqueueRequest,
    JobHandlerDescriptor,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.conftest import (
    _cleanup_cluster,
    _create_database,
    _start_cluster,
    create_temporary_login,
)
from tests.integration.investment.test_b0_o15_replay_runtime import _NATIVE, _NATIVE_SHA
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar, _add_grant

pytestmark = pytest.mark.integration

_V6 = (
    "full88-next-business-owner-existing22-corrective-runtime-v6-20261026/"
    "dayu/investment/storage/sql/shadow_execution"
)
_V6_PINS = {
    "001_schema.sql": "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8",
    "002_codecs.sql": "5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b",
    "003_auth.sql": "85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa",
    "004_requests.sql": "dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671",
    "005_execution.sql": "bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b",
    "006_finalizer.sql": "38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36",
    "007_grants.sql": "5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963",
}
_PURPOSE = "investment.shadow.simulation.execute"
_DESCRIPTOR = JobHandlerDescriptor(
    job_type=f"{_PURPOSE}.v1",
    payload_schema_name="shadow_execution_request.v1",
    payload_schema_version=1,
    max_attempts=3,
    retry_base_seconds=1,
    retry_max_seconds=5,
    lease_duration_seconds=30,
)
_LOOKUP = text("""
    SELECT request_id FROM dayu_shadow_execution.lookup_request_v1(
        :tenant, :request, :proposal, :proposal_version, CAST(:proposal_sha AS char(64)), :bearer
    )
""")
_ISSUE = text("""
    SELECT request_id FROM dayu_shadow_execution.issue_request_v1(
        :tenant, :request, :job, :proposal, :proposal_version, CAST(:proposal_sha AS char(64)), :bearer
    )
""")
_UNCHANGED_RELATIONS = (
    "dayu_shadow_execution.shadow_execution_requests",
    "dayu_platform.job_definitions",
    "dayu_platform.job_runs",
    "dayu_platform.job_attempts",
    "dayu_platform.job_leases",
    "dayu_platform.job_events",
    "dayu_platform.shadow_portfolios",
    "dayu_platform.shadow_position_lots",
    "dayu_platform.shadow_projection_receipts",
    "dayu_platform.shadow_cash_accounts",
    "dayu_platform.shadow_reservations",
    "dayu_platform.shadow_orders",
    "dayu_platform.shadow_fills",
    "dayu_platform.execution_effect_bundles",
    "dayu_platform.shadow_fee_accruals",
    "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_ledger_postings",
)


@pytest.fixture
def shadow_v6_pg() -> Iterator[tuple[Engine, Engine]]:
    """无参数。按固定摘要安装原字节，产出管理和应用引擎，缺件或安装失败时抛异常。"""
    bootstrap = archive._archived_sql(archive._BOOTSTRAP, archive._BOOTSTRAP_SHA)
    native = archive._archived_sql(_NATIVE, _NATIVE_SHA)
    sources = [archive._archived_sql(f"{_V6}/{name}", pin) for name, pin in _V6_PINS.items()]
    cluster = _start_cluster()
    try:
        database = f"dayu_shadow_v6_{cluster.suffix}".replace("-", "")
        _create_database(cluster.bootstrap_dsn, database)
        admin = create_engine(cluster.dsn_for_database(database, "postgres"), hide_parameters=True)
        try:
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                conn.exec_driver_sql("SET dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
                conn.exec_driver_sql(bootstrap.decode(), execution_options=archive._NO_PARAMETERS)
                conn.exec_driver_sql("RESET dayu.bootstrap_profile")
                conn.exec_driver_sql(native.decode(), execution_options=archive._NO_PARAMETERS)
            with admin.begin() as conn:
                for source in sources:
                    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
            login = create_temporary_login(cluster, database, member_of="")
            with admin.begin() as conn:
                conn.exec_driver_sql(f'ALTER ROLE "{login.role}" NOINHERIT')
                conn.exec_driver_sql(
                    f'GRANT dayu_platform_app TO "{login.role}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE'
                )
            app = create_engine(login.dsn, hide_parameters=True)
            try:
                yield admin, app
            finally:
                app.dispose()
        finally:
            admin.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _seed_request(admin: Engine) -> tuple[dict[str, SqlScalar], UUID]:
    """参数为管理引擎。写入合成授权、提案和 READY Job，返回调用参数与 grant ID，写入失败时抛异常。"""
    portfolio, receipt = genesis._parents_and_genesis(admin)
    tenant = portfolio["tenant_id"]
    assert isinstance(tenant, UUID)
    actor, token, request_id, definition, job = (uuid4() for _ in range(5))
    raw_bearer = token_urlsafe(32).encode()
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        genesis._insert(conn, genesis._PORTFOLIO, portfolio)
        genesis._insert(conn, genesis._RECEIPT, receipt)
        proposal = physical.seed_risk_chain(conn, portfolio, runtime._lot(conn, portfolio), side="BUY")
        params: dict[str, SqlScalar] = {
            "tenant": tenant, "actor": actor, "token": token, "bearer": raw_bearer,
            "request": request_id, "definition": definition, "job": job,
            "proposal": proposal["proposal_id"], "proposal_version": proposal["proposal_version"],
            "proposal_sha": proposal["proposal_sha256"],
        }
        conn.execute(text("""
            INSERT INTO dayu_platform.users (id, tenant_id, subject, display_name, status)
            VALUES (:actor, :tenant, 'synthetic-shadow-v6', 'Synthetic actor', 'active')
        """), params)
        conn.execute(text("""
            INSERT INTO dayu_platform.api_tokens (id, tenant_id, user_id, name, token_hash, status, expires_at)
            VALUES (:token, :tenant, :actor, 'Synthetic bearer', :bearer_sha, 'active', clock_timestamp() + interval '1 hour')
        """), {**params, "bearer_sha": sha256(raw_bearer).hexdigest()})
        grant = _add_grant(conn, tenant, actor, _PURPOSE, 5200)
        conn.execute(text("""
            INSERT INTO dayu_platform.job_definitions (
                id, tenant_id, job_type, payload_schema_name, payload_schema_version,
                max_attempts, retry_base_seconds, retry_max_seconds, lease_duration_seconds, status
            )
            VALUES (:definition, :tenant, :job_type, :schema, 1, 3, 1, 5, 30, 'active')
        """), {**params, "job_type": _DESCRIPTOR.job_type, "schema": _DESCRIPTOR.payload_schema_name})
        version = params["proposal_version"]
        assert isinstance(version, int)
        payload = build_canonical_document(
            {
                "proposal_id": str(params["proposal"]), "proposal_sha256": str(params["proposal_sha"]),
                "proposal_version": version, "request_id": str(request_id), "schema_version": 1,
            },
            schema_name=_DESCRIPTOR.payload_schema_name,
            schema_version=_DESCRIPTOR.payload_schema_version,
        )
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        enqueue = JobEnqueueRequest(
            _DESCRIPTOR, f"shadow-execution/v1/{request_id}", payload, stamp, stamp + timedelta(seconds=119),
        )
        conn.execute(text("""
            INSERT INTO dayu_platform.job_runs (
                id, tenant_id, definition_id, idempotency_key, request_fingerprint, payload_bytes,
                payload_sha256, state, available_at, deadline_at, created_at, updated_at,
                original_available_at, request_payload_schema_name, request_payload_schema_version
            ) VALUES (
                :job, :tenant, :definition, :key, :fingerprint, :payload, :payload_sha, 'ready',
                :stamp, :deadline, :stamp, :stamp, :stamp, :schema, 1
            )
        """), {
            **params, "key": enqueue.idempotency_key, "fingerprint": job_enqueue_request_fingerprint(enqueue),
            "payload": payload.canonical_bytes, "payload_sha": payload.sha256,
            "stamp": stamp, "deadline": enqueue.deadline_at, "schema": payload.schema_name,
        })
    return params, grant.role_permission


def _tenant_role(conn: Connection, params: dict[str, SqlScalar]) -> None:
    """参数为应用连接和请求参数。在当前事务设置角色及租户，失败时传播数据库异常。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    conn.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(params["tenant"])})


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """参数为管理引擎。返回请求、Job 和经济相关表的稳定整行快照，读取失败时抛异常。"""
    with admin.connect() as conn:
        return {
            relation: tuple(conn.exec_driver_sql(
                f"SELECT to_jsonb(source)::text FROM {relation} AS source ORDER BY 1"
            ).scalars())
            for relation in _UNCHANGED_RELATIONS
        }


def test_v6_request_issuance_is_blocked_by_native_job_acl(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """用独占引擎核验授权查询、原生发行拒绝、撤权与整行不变，漂移时抛断言。"""
    admin, app = shadow_v6_pg
    params, role_permission = _seed_request(admin)
    with app.begin() as conn:
        _tenant_role(conn, params)
        assert conn.execute(_LOOKUP, params).one_or_none() is None
        assert conn.execute(text("""
            SELECT state, current_attempt_number,
                   available_at=created_at AND original_available_at=available_at,
                   created_at<=clock_timestamp() AND clock_timestamp()<deadline_at,
                   deadline_at-created_at=interval '119 seconds'
            FROM dayu_platform.job_runs WHERE tenant_id=:tenant AND id=:job
        """), params).one() == ("ready", 0, True, True, True)
    before = _snapshot(admin)
    assert before["dayu_shadow_execution.shadow_execution_requests"] == ()
    assert before["dayu_platform.job_attempts"] == ()
    assert before["dayu_platform.job_leases"] == ()
    assert before["dayu_platform.execution_effect_bundles"] == ()
    assert before["dayu_platform.shadow_ledger_transactions"] == ()
    with pytest.raises(DBAPIError) as denied:
        with app.begin() as conn:
            _tenant_role(conn, params)
            conn.execute(_ISSUE, params).one()
    runtime._assert_rejection(denied.value, "42501", "permission denied for table job_runs")
    assert _snapshot(admin) == before

    with admin.begin() as conn:
        conn.execute(text("DELETE FROM dayu_platform.role_permissions WHERE id=:id"), {"id": role_permission})
    for entry in (_LOOKUP, _ISSUE):
        with pytest.raises(DBAPIError) as revoked:
            with app.begin() as conn:
                _tenant_role(conn, params)
                conn.execute(entry, params).one_or_none()
        runtime._assert_rejection(revoked.value, "42501", "SHADOW_AUTHORIZATION_DENIED")
    assert _snapshot(admin) == before
