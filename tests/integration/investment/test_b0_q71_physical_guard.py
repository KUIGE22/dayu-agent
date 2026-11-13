"""在原 0008 的独占 PostgreSQL 验证 Q71 两个物理守卫与延迟父键。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment.conftest import (
    PlatformCluster,
    _cleanup_cluster,
    _start_cluster,
    create_temporary_login,
    drop_temporary_login,
    run_alembic_upgrade,
)
from tests.integration.investment.test_b0_f0_predecessor_lineage import _await_f0_lock_wait
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "q71"
_SQL_FILES = (
    ("p1.sql", "0fb5cd9a9aa6a486ead0e5337e8bbe9686c46b9c218da3fea2dd735d183bf787"),
    ("parent-acl.sql", "ab81e4ea87efdf9f0e0382b57e8f26ee378374c6f5fbdf72acb26e23646142b1"),
    ("q71.sql", "d8b0dfef28135e261a65d1d740be0fd312af49f979d2bca1950a4ab23977f4f9"),
)
_PARENT = "dayu_platform.model_cost_sets"
_CHILD = "dayu_platform.model_cost_set_entries"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_OWNER = "dayu_platform_function_owner"
_FK = "fk_cost_set_entry_policy_cut"
_PHASE_ERROR = "QUANT_PARENT_PHASE_INVALID"
_STORAGE_ERROR = "QUANT_STORAGE_PROFILE_VIOLATION"
_STAMP = datetime(2026, 10, 24, tzinfo=timezone.utc)
_WAIT_SECONDS = 15
_PARENT_KEYS = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "experiment_config_sha256",
    "horizon_id",
    "evaluation_version",
    "cost_cutoff_at",
    "cost_set_id",
    "cost_set_version",
    "cost_knowledge_cut_id",
    "cost_knowledge_cut_version",
    "cost_knowledge_cut_sha256",
    "cost_allocation_policy_version",
    "cost_allocation_policy_sha256",
    "cost_recipient_manifest_sha256",
    "shared_pool_recipient_id",
    "shared_pool_recipient_sha256",
    "cost_base_currency",
)
_ROW_FILTER = "tenant_id = :tenant_id AND cost_set_id = :cost_set_id AND cost_set_version = :cost_set_version"


@pytest.fixture(scope="module")
def q71_pg() -> Iterator[tuple[PlatformCluster, Engine]]:
    """启动独占 PG16.14 及原 0008，安装冻结 Q70/Q71 子集，失败时传播异常并清理。"""
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        run_alembic_upgrade(cluster.bootstrap_dsn)
        with engine.begin() as connection:
            assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
            for name, expected in _SQL_FILES:
                content = (_FIXTURE / name).read_bytes()
                assert sha256(content).hexdigest() == expected
                connection.exec_driver_sql(content.decode("utf-8"), execution_options={"no_parameters": True})
                if name == "p1.sql":
                    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA dayu_platform TO {_OWNER}")
        yield cluster, engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _digest(label: str) -> str:
    """参数为合成标签。返回固定 SHA-256 文本，UTF-8 编码错误时抛异常。"""
    return sha256(label.encode("utf-8")).hexdigest()


def _insert(connection: Connection, table: str, fields: dict[str, SqlScalar]) -> None:
    """参数为连接、固定测试表和具名合成字段。插入一行，数据库拒绝时传播异常。"""
    assert table in {_PARENT, _CHILD}
    columns = ", ".join(fields)
    binds = ", ".join(f":{name}" for name in fields)
    connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({binds})"), fields)


def _seed(engine: Engine) -> dict[str, SqlScalar]:
    """参数为独占引擎。提交一条合成 DRAFT 父行并返回其字段，数据库失败时传播异常。"""
    tenant = uuid4()
    parent: dict[str, SqlScalar] = {
        "tenant_id": tenant,
        "experiment_id": uuid4(),
        "experiment_version": 1,
        "experiment_config_sha256": _digest("config"),
        "cost_set_id": uuid4(),
        "cost_set_version": 1,
        "cost_set_sha256": _digest("cost-set"),
        "cost_knowledge_cut_id": uuid4(),
        "cost_knowledge_cut_version": 1,
        "cost_knowledge_commit_ordinal": 3,
        "cost_knowledge_manifest_root_sha256": _digest("cut-manifest"),
        "cost_knowledge_commit_sha256": _digest("cut-commit"),
        "cost_knowledge_cut_sha256": _digest("cut"),
        "horizon_id": "fixture-horizon",
        "evaluation_version": 1,
        "idempotency_request_id": uuid4(),
        "request_identity_sha256": _digest("request"),
        "cost_cutoff_at": _STAMP,
        "cost_base_currency": "USD",
        "cost_allocation_policy_version": 1,
        "cost_allocation_policy_sha256": _digest("allocation-policy"),
        "cost_recipient_manifest_sha256": _digest("recipients"),
        "shared_pool_recipient_id": uuid4(),
        "shared_pool_recipient_sha256": _digest("shared-pool"),
        "expected_invocation_count": 1,
        "invocation_population_manifest_root_sha256": _digest("invocations"),
        "expected_entry_count": 1,
        "total_effective_cost_minor": 1,
        "entry_manifest_root_sha256": _digest("entries"),
        "state": "DRAFT",
        "row_version": 0,
        "created_at": _STAMP,
        "sealed_at": None,
    }
    with engine.begin() as connection:
        connection.execute(
            text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:tenant, :slug, 'Q71 synthetic fixture', 'active')
        """),
            {"tenant": tenant, "slug": f"q71-{tenant.hex}"},
        )
        _insert(connection, _PARENT, parent)
    return parent


def _entry(parent: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """参数为合成父行。返回独立构造的 Q71 项目，缺少已知字段时抛异常。"""
    return {
        **{name: parent[name] for name in _PARENT_KEYS},
        "cost_set_sha256": parent["cost_set_sha256"],
        "cost_set_state": "SEALED",
        "cut_cost_knowledge_commit_ordinal": parent["cost_knowledge_commit_ordinal"],
        "cut_cost_knowledge_manifest_root_sha256": parent["cost_knowledge_manifest_root_sha256"],
        "cut_cost_knowledge_commit_sha256": parent["cost_knowledge_commit_sha256"],
        "invocation_id": uuid4(),
        "invocation_version": 1,
        "intent_sha256": _digest("intent"),
        "cost_resolution_id": uuid4(),
        "cost_resolution_version": 1,
        "cost_resolution_sha256": _digest("resolution"),
        "cost_knowledge_commit_ordinal": 2,
        "cost_knowledge_manifest_root_sha256": _digest("resolution-manifest"),
        "cost_knowledge_commit_sha256": _digest("resolution-commit"),
        "allocation_set_id": uuid4(),
        "allocation_set_version": 1,
        "allocation_sha256": _digest("allocation"),
        "recipient_kind": "SHARED_POOL",
        "shared_recipient_id": parent["shared_pool_recipient_id"],
        "shared_recipient_sha256": parent["shared_pool_recipient_sha256"],
        "shared_weight_ppm": 1_000_000,
        "shared_allocated_minor": 1,
        "effective_minor": 1,
        "effective_cost_basis": "ACTUAL",
        "billing_status": "MATCHED",
        "resolution_delta_minor": 0,
        "entry_ordinal": 0,
        "entry_sha256": _digest("entry"),
        "created_at": _STAMP,
    }


def _set_tenant(connection: Connection, tenant: SqlScalar) -> None:
    """参数为连接和测试租户。设置事务内租户，数据库拒绝时传播异常。"""
    connection.execute(text("SELECT pg_catalog.set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)})


def _seal(connection: Connection, parent: dict[str, SqlScalar]) -> bool:
    """参数为连接及父键。封存 DRAFT 并返回是否写入，数据库失败时传播异常。"""
    rows = (
        connection.execute(
            text(f"""
        UPDATE {_PARENT} SET state = 'SEALED', sealed_at = :created_at, row_version = row_version + 1
        WHERE {_ROW_FILTER} AND state = 'DRAFT' RETURNING row_version
    """),
            parent,
        )
        .scalars()
        .all()
    )
    assert rows in ([], [1])
    return rows == [1]


def _read_state(engine: Engine, parent: dict[str, SqlScalar]) -> tuple[str, int, int]:
    """参数为独占引擎及父键。返回独立会话读到的父状态、版本和子行数，失配时抛异常。"""
    with engine.connect() as connection:
        state, version = connection.execute(
            text(f"SELECT state, row_version FROM {_PARENT} WHERE {_ROW_FILTER}"), parent
        ).one()
        entries = connection.execute(text(f"SELECT count(*) FROM {_CHILD} WHERE {_ROW_FILTER}"), parent).scalar_one()
    assert isinstance(state, str) and type(version) is int and type(entries) is int
    return state, version, entries


def _assert_check(error: DBAPIError, message: str) -> None:
    """参数为数据库错误和预期诊断。核验 Q71 稳定拒绝码，失配时抛断言。"""
    cause = error.orig
    assert isinstance(cause, CheckViolation)
    assert cause.sqlstate == "23514" and cause.diag.message_primary == message


def _assert_foreign_key(error: DBAPIError) -> None:
    """参数为数据库错误。核验拒绝来自原 23 列外键，失配时抛断言。"""
    cause = error.orig
    assert isinstance(cause, ForeignKeyViolation)
    assert cause.sqlstate == "23503" and cause.diag.constraint_name == _FK


def test_q71_committed_entry_uses_original_deferred_key_and_is_immutable(
    q71_pg: tuple[PlatformCluster, Engine],
) -> None:
    """参数为隔离集群。核验原延迟外键、先插后封和不可变约束，失配时抛断言。"""
    _, engine = q71_pg
    parent = _seed(engine)
    child = _entry(parent)
    with engine.begin() as connection:
        assert (
            connection.execute(
                text("""
            SELECT cardinality(conkey), cardinality(confkey), condeferrable, condeferred,
                   confmatchtype::text, confupdtype::text, confdeltype::text,
                   confrelid = CAST(:parent AS regclass)
            FROM pg_catalog.pg_constraint
            WHERE conrelid = CAST(:child AS regclass) AND conname = :key
        """),
                {"parent": _PARENT, "child": _CHILD, "key": _FK},
            ).one()
            == (23, 23, True, True, "f", "a", "r", True)
        )
        _set_tenant(connection, parent["tenant_id"])
        _insert(connection, _CHILD, child)
        assert _seal(connection, parent)
        connection.exec_driver_sql(f"SET CONSTRAINTS dayu_platform.{_FK} IMMEDIATE")

    with engine.begin() as connection:
        for query in (f"UPDATE {_CHILD} SET effective_minor = 2", f"DELETE FROM {_CHILD}"):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                connection.execute(text(f"{query} WHERE {_ROW_FILTER}"), parent)
            _assert_check(error.value, _STORAGE_ERROR)
    assert _read_state(engine, parent) == ("SEALED", 1, 1)
    with engine.connect() as connection:
        assert connection.execute(
            text(f"SELECT entry_sha256, effective_minor FROM {_CHILD} WHERE {_ROW_FILTER}"), parent
        ).one() == (child["entry_sha256"], 1)


@pytest.mark.parametrize("failure", ["premature-check", "unsealed-commit", "digest-drift"])
def test_q71_deferred_failure_rolls_back_the_whole_transaction(
    q71_pg: tuple[PlatformCluster, Engine],
    failure: str,
) -> None:
    """参数为隔离集群及失败阶段。核验实际外键错误与整个事务回滚，失配时抛断言。"""
    _, engine = q71_pg
    parent = _seed(engine)
    child = _entry(parent)
    if failure == "digest-drift":
        child["cost_set_sha256"] = _digest("different-final-parent")
    with pytest.raises(DBAPIError) as error, engine.begin() as connection:
        _set_tenant(connection, parent["tenant_id"])
        _insert(connection, _CHILD, child)
        if failure == "premature-check":
            connection.exec_driver_sql(f"SET CONSTRAINTS dayu_platform.{_FK} IMMEDIATE")
        elif failure == "digest-drift":
            assert _seal(connection, parent)
    _assert_foreign_key(error.value)
    assert _read_state(engine, parent) == ("DRAFT", 0, 0)


@pytest.mark.parametrize("failure", ["missing-parent", "different-tenant", "unset-tenant", "mapped-cut-field"])
def test_q71_parent_guard_fails_closed(q71_pg: tuple[PlatformCluster, Engine], failure: str) -> None:
    """参数为隔离集群和单点偏离。核验同租户父可见性及映射拒绝，失配时抛断言。"""
    _, engine = q71_pg
    parent = _seed(engine)
    child = _entry(parent)
    if failure == "missing-parent":
        child["cost_set_id"] = uuid4()
    elif failure == "mapped-cut-field":
        child["cut_cost_knowledge_manifest_root_sha256"] = _digest("other-cut-manifest")
    with pytest.raises(DBAPIError) as error, engine.begin() as connection:
        if failure != "unset-tenant":
            _set_tenant(connection, uuid4() if failure == "different-tenant" else parent["tenant_id"])
        _insert(connection, _CHILD, child)
    _assert_check(error.value, _PHASE_ERROR)
    assert _read_state(engine, parent) == ("DRAFT", 0, 0)


def _waiting_writer(engine: Engine, backend: Queue[int], parent: dict[str, SqlScalar], *, append: bool) -> bool:
    """参数为测试引擎、PID 队列、父行和操作。返回实际封存结果，数据库失败时传播异常。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        _set_tenant(connection, parent["tenant_id"])
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        backend.put(pid)
        if append:
            _insert(connection, _CHILD, _entry(parent))
        return _seal(connection, parent)


@pytest.mark.parametrize("seal_first", [True, False], ids=["seal-first", "append-first"])
@pytest.mark.parametrize("commit_first", [True, False], ids=["commit-first", "rollback-first"])
def test_q71_append_and_seal_observe_actual_parent_lock(
    q71_pg: tuple[PlatformCluster, Engine],
    seal_first: bool,
    commit_first: bool,
) -> None:
    """参数为隔离集群、持锁顺序及终态。见证实际阻塞、释放和回读，失配时抛断言。"""
    _, engine = q71_pg
    parent = _seed(engine)
    backend: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as first, engine.connect() as observer:
            _set_tenant(first, parent["tenant_id"])
            if seal_first:
                assert _seal(first, parent)
            else:
                _insert(first, _CHILD, _entry(parent))
            first_pid = first.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(first_pid) is int
            contender = pool.submit(_waiting_writer, engine, backend, parent, append=seal_first)
            _await_f0_lock_wait(observer, backend.get(timeout=_WAIT_SECONDS), first_pid)
            if not commit_first:
                first.rollback()
            elif not seal_first:
                assert _seal(first, parent)

        if seal_first and commit_first:
            with pytest.raises(DBAPIError) as error:
                contender.result(timeout=_WAIT_SECONDS)
            _assert_check(error.value, _PHASE_ERROR)
        else:
            assert contender.result(timeout=_WAIT_SECONDS) is (not commit_first)
    child_committed = (seal_first and not commit_first) or (not seal_first and commit_first)
    assert _read_state(engine, parent) == ("SEALED", 1, int(child_committed))


def test_q71_role_edges_preserve_original_raw_write_boundary(q71_pg: tuple[PlatformCluster, Engine]) -> None:
    """参数为隔离集群。用独立应用和审计登录核验 RLS、调用及原始写入 ACL，失配时抛断言。"""
    cluster, engine = q71_pg
    parent = _seed(engine)
    with engine.begin() as connection:
        assert (
            connection.execute(
                text("""
            SELECT p.proname::text, p.prosecdef, p.proowner = CAST(:owner AS regrole),
                   t.tgtype::integer, t.tgenabled::text
            FROM pg_catalog.pg_trigger AS t JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
            WHERE t.tgrelid = CAST(:child AS regclass) AND NOT t.tgisinternal
            ORDER BY p.proname
        """),
                {"owner": _OWNER, "child": _CHILD},
            ).all()
            == [
                ("guard_q071_parent_phase_v1", True, True, 7, "O"),
                ("guard_q071_storage_v1", True, True, 27, "O"),
            ]
        )
        _set_tenant(connection, parent["tenant_id"])
        _insert(connection, _CHILD, _entry(parent))
        assert _seal(connection, parent)

    for member in (_APP, _AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as connection:
                assert connection.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                _set_tenant(connection, uuid4())
                read = text(f"SELECT count(*) FROM {_CHILD} WHERE {_ROW_FILTER}")
                assert connection.execute(read, parent).scalar_one() == 0
                if member == _AUDIT:
                    connection.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
                else:
                    _set_tenant(connection, parent["tenant_id"])
                assert connection.execute(read, parent).scalar_one() == 1
                with pytest.raises(DBAPIError) as error, connection.begin_nested():
                    _insert(connection, _CHILD, {**_entry(parent), "entry_ordinal": 1})
                assert isinstance(error.value.orig, InsufficientPrivilege)
                for query in (
                    f"UPDATE {_PARENT} SET row_version = 2 WHERE {_ROW_FILTER}",
                    f"SELECT tenant_id FROM {_PARENT} WHERE {_ROW_FILTER} FOR UPDATE",
                    "SELECT dayu_platform.guard_q071_parent_phase_v1()",
                    "SELECT dayu_platform.guard_q071_storage_v1()",
                ):
                    with pytest.raises(DBAPIError) as error, connection.begin_nested():
                        connection.execute(text(query), parent)
                    assert isinstance(error.value.orig, InsufficientPrivilege)
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
    assert _read_state(engine, parent) == ("SEALED", 1, 1)
