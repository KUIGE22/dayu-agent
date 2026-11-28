"""在独占 PG16 的原 0008 与 B1/Q01 上执行 O01 冻结候选。"""

from collections.abc import Iterator
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from subprocess import run
from uuid import UUID

import pytest
from psycopg.errors import InsufficientPrivilege, RaiseException
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from dayu.investment.storage import postgres_agent_outcomes
from dayu.investment.storage.migrations._f0_outcome_schema import install_f0_outcome_schema
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment.conftest import PlatformCluster, create_temporary_login, drop_temporary_login
from tests.integration.investment.test_b0_f0_correlation_v2 import v2_cluster as v2_cluster
from tests.integration.investment.test_b0_o44_planner_bytes import _canonical, _domain_hash
from tests.investment import test_agent_run_outcome_storage_contract as golden

pytestmark = pytest.mark.integration

_ARCHIVE = "f8e93c30ad8716e1ac281d76a3e7086b0f814558:docs/plans/f0-pg-owner-contract-20261024"
_FUNCTIONS_SHA = "7f25a29fe753278131044057093c2c2ed2a0f359aea24b6147dfe5f3ee566fb9"
_ACL_SHA = "8d3be7804c22a2d7a5ab746d5e68119eacf5e398855bad5fc20d4f490d3868da"
_ROOT = Path(__file__).resolve().parents[3]
_SUCCESSOR = _ROOT / "docs/plans/f0-o01-owner-successor-20261114/literal-o01-functions.sql"
_SUCCESSOR_SHA = "1bad0aa53ccfa39ceb6444ec87ceecdb7cc08b520d0be6dee596c12f6c72788f"
_READ = text(postgres_agent_outcomes._READ_SQL)
_COMMIT = text(postgres_agent_outcomes._COMMIT_SQL)
_SINK = "a" * 64
_ENVELOPE_DOMAIN = "dayu.agent.outcome-envelope/v1"
_SINK_DOMAIN = "dayu.agent.sink-key/v1"


def _literal(name: str, expected_sha256: str) -> str:
    """从已固定的 Git 版本读取候选 name。缺件、解码或摘要不符时拒绝。"""
    source = run(
        ["git", "show", f"{_ARCHIVE}/literal-f0-{name}-DRAFT.sql"],
        cwd=_ROOT, check=True, capture_output=True,
    ).stdout
    assert sha256(source).hexdigest() == expected_sha256
    return source.decode()


@pytest.fixture(params=("original", "qualified"), ids=("frozen", "qualified"))
def outcome_owner(
    v2_cluster: PlatformCluster, request: pytest.FixtureRequest,
) -> Iterator[tuple[Engine, Engine, Engine, b1._Parents, bool]]:
    """安装冻结例程和 ACL，产出 bootstrap、app、audit 及合成父身份。失败时清理登录。"""
    bootstrap = create_engine(v2_cluster.bootstrap_dsn, hide_parameters=True)
    try:
        parents = b1._install_test_candidate(bootstrap)
        with bootstrap.begin() as conn:
            acquire_migration_lock(conn)
            assert_f0_predecessor_lineage(conn)
            install_f0_outcome_schema(conn)
            conn.exec_driver_sql("SET LOCAL search_path = pg_catalog, pg_temp")
            frozen = _literal("functions", _FUNCTIONS_SHA)
            qualified = request.param == "qualified"
            if qualified:
                candidate = _SUCCESSOR.read_bytes()
                assert sha256(candidate).hexdigest() == _SUCCESSOR_SHA
                functions = candidate.decode()
            else:
                functions = frozen
            for sql in (functions, _literal("acl", _ACL_SHA)):
                conn.exec_driver_sql(sql, execution_options={"no_parameters": True})
        app_login = create_temporary_login(v2_cluster, "postgres", member_of=b1._APP)
        try:
            audit_login = create_temporary_login(v2_cluster, "postgres", member_of=b1._AUDIT)
            try:
                app = create_engine(app_login.dsn, hide_parameters=True, poolclass=NullPool)
                audit = create_engine(audit_login.dsn, hide_parameters=True)
                try:
                    yield bootstrap, app, audit, parents, qualified
                finally:
                    app.dispose()
                    audit.dispose()
            finally:
                drop_temporary_login(v2_cluster, audit_login)
        finally:
            drop_temporary_login(v2_cluster, app_login)
    finally:
        bootstrap.dispose()


def _read_denied(
    conn: Connection, tenant: b1.SqlScalar, error: type[RaiseException] | type[InsufficientPrivilege],
    message: str | None = None,
) -> None:
    """确认 conn 的精确 read 调用按预期拒绝。错误类型或主消息失配时抛断言。"""
    with pytest.raises(DBAPIError) as raised, conn.begin_nested():
        conn.execute(_READ, {"tenant_id": tenant, "sink_key_sha256": _SINK})
    assert isinstance(raised.value.orig, error)
    if message is not None:
        assert raised.value.orig.diag.message_primary == message


def test_frozen_o01_compiles_with_private_owner_and_real_login_checks(
    outcome_owner: tuple[Engine, Engine, Engine, b1._Parents, bool],
) -> None:
    """用真实 app/audit 登录核对原编译结果、返回行类型、基表权限和空结果。"""
    bootstrap, app, audit, parents, _ = outcome_owner
    with bootstrap.begin() as conn:
        assert conn.exec_driver_sql("""
            SELECT p.proname::text, p.pronargs, p.proretset, p.prosecdef,
                   p.prorettype = 'dayu_platform.agent_run_outcome_commits'::regtype,
                   r.rolname::text, r.rolbypassrls, p.proconfig
            FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
            WHERE p.pronamespace='dayu_platform'::regnamespace
              AND p.proname IN ('commit_agent_run_outcome_v1', 'read_agent_run_outcome_v1')
            ORDER BY p.pronargs
        """).all() == [
            (name, argc, True, True, True, b1._OWNER, False,
             ["search_path=pg_catalog, dayu_platform", "row_security=on"])
            for name, argc in (("read_agent_run_outcome_v1", 2), ("commit_agent_run_outcome_v1", 21))
        ]
        b1._set_tenant(conn, parents.tenant)
        _read_denied(conn, parents.tenant, RaiseException, "AGENT_OUTCOME_CALLER_INVALID")
    with app.begin() as conn:
        b1._set_tenant(conn, parents.tenant)
        assert conn.execute(_READ, {"tenant_id": parents.tenant, "sink_key_sha256": _SINK}).all() == []
        _read_denied(conn, parents.other_tenant, RaiseException, "AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH")
        with pytest.raises(DBAPIError) as denied, conn.begin_nested():
            conn.exec_driver_sql("SELECT sink_key_sha256 FROM dayu_platform.agent_run_outcome_commits")
        assert isinstance(denied.value.orig, InsufficientPrivilege)
    with audit.begin() as conn:
        b1._set_tenant(conn, parents.tenant)
        _read_denied(conn, parents.tenant, InsufficientPrivilege)


def test_frozen_o01_reads_under_app_temporary_type_namespace(
    outcome_owner: tuple[Engine, Engine, Engine, b1._Parents, bool],
) -> None:
    """在真实 app 会话中验证首次执行时的内建类型解析与固定返回行类型。"""
    _, app, _, parents, qualified = outcome_owner
    with app.begin() as conn:
        b1._set_tenant(conn, parents.tenant)
        conn.exec_driver_sql("CREATE TEMP TABLE json (fixture integer)")
        conn.exec_driver_sql("CREATE TEMP TABLE uuid (fixture integer)")
        conn.exec_driver_sql("CREATE TEMP TABLE text (fixture integer)")
        if not qualified:
            _read_denied(conn, parents.tenant, RaiseException, "AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH")
        else:
            assert conn.execute(_READ, {"tenant_id": parents.tenant, "sink_key_sha256": _SINK}).all() == []


def _native_request(
    conn: Connection, parents: b1._Parents,
) -> dict[str, UUID | str | int | bytes]:
    """复用原 C1 向量中的 opaque 字节，生成与实际合成 B1 父键对应的 O01 原生入参。"""
    row = conn.execute(text(b1._RESERVE), {
        "tenant": parents.tenant, "job": parents.job, "attempt": parents.attempt, "fence": 1, "token": b1._TOKEN,
    }).mappings().one()
    correlation, host = row["id"], row["reserved_host_run_id"]
    assert isinstance(correlation, UUID) and isinstance(host, str)
    seed = golden._request()
    sink = _domain_hash(_SINK_DOMAIN, _canonical({
        "schema_version": 1, "tenant_id": parents.tenant.hex, "job_run_id": parents.job.hex,
        "correlation_id": correlation.hex, "reserved_host_run_id": host,
    }))
    wire: dict[str, str | int] = json.loads(seed.envelope_bytes)
    wire.update(
        tenant_id=parents.tenant.hex, job_run_id=parents.job.hex, correlation_id=correlation.hex,
        reserved_host_run_id=host, sink_key_sha256=sink, original_attempt_id=parents.attempt.hex,
        original_fence=1, original_token_sha256=b1._TOKEN, initial_completing_attempt_id=parents.attempt.hex,
        initial_completing_fence=1, initial_completing_token_sha256=b1._TOKEN,
    )
    envelope = _canonical(wire)
    return {
        "tenant_id": parents.tenant, "sink_key_sha256": sink, "job_run_id": parents.job, "correlation_id": correlation,
        "reserved_host_run_id": host, "original_invocation_attempt_id": parents.attempt,
        "original_invocation_attempt_fence": 1, "original_invocation_attempt_token_sha256": b1._TOKEN,
        "completing_attempt_id": parents.attempt, "completing_attempt_fence": 1,
        "completing_attempt_token_sha256": b1._TOKEN, "host_outcome": seed.host_outcome.value,
        "envelope_bytes": envelope, "envelope_sha256": _domain_hash(_ENVELOPE_DOMAIN, envelope),
        "result_schema_name": seed.result_schema_name, "result_schema_version": seed.result_schema_version,
        "result_document_bytes": seed.result_document_bytes, "result_document_sha256": seed.result_document_sha256,
        "authorizing_attempt_id": parents.attempt, "authorizing_fence": 1, "authorizing_token_sha256": b1._TOKEN,
    }


def test_o01_native_commit_read_and_exact_replay(
    outcome_owner: tuple[Engine, Engine, Engine, b1._Parents, bool],
) -> None:
    """在真实 app 登录经 B1 写入合成原生请求，提交后逐列读回并核对同键重放。"""
    bootstrap, app, _, parents, qualified = outcome_owner
    with app.begin() as conn:
        b1._set_tenant(conn, parents.tenant)
        request = _native_request(conn, parents)
        first_backend = conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        if qualified:
            conn.exec_driver_sql("CREATE TEMP TABLE json (fixture integer)")
            conn.exec_driver_sql("CREATE TEMP TABLE uuid (fixture integer)")
            conn.exec_driver_sql("CREATE TEMP TABLE text (fixture integer)")
        written = dict(conn.execute(_COMMIT, request).mappings().one())
        committed = written.pop("committed_at")
        assert isinstance(committed, datetime)
        assert written == {key: request[key] for key in postgres_agent_outcomes.AGENT_RUN_OUTCOME_ROW_FIELDS[:-1]}
    with app.begin() as conn:
        b1._set_tenant(conn, parents.tenant)
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != first_backend
        read = dict(conn.execute(_READ, request).mappings().one())
        assert read == {**written, "committed_at": committed}
        assert dict(conn.execute(_COMMIT, {**request, "authorizing_fence": None}).mappings().one()) == read
    with bootstrap.begin() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_run_outcome_commits").scalar_one() == 1
