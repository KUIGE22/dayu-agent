"""在原 0008 的独占 PG16 核验 Q03–Q06 原 S 存储守卫及实际外键。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from queue import Queue
from uuid import UUID, uuid4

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

_FIXTURE = Path(__file__).with_name("fixtures") / "q03_q06"
_SQL_FILES = (
    ("p1.sql", "eef51a3313248f653421a878996038146eb9a88ac89b147bcbfe431646313c0e"),
    ("q03-q06.sql", "33a857b90f8eeba197e817b46c7ba815884331d0916256ce097f1305d5803a4e"),
)
_SCHEMA = "dayu_platform"
_ARTIFACTS = "quant_artifacts"
_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_TIMESTAMP = datetime(2026, 10, 24, tzinfo=timezone.utc)
_WAIT_SECONDS = 15
_ARTIFACT_BYTES = b"synthetic snapshot fixture"
_MANIFEST_BYTES = b'{"fixture":"snapshot"}'
_RECEIPT_BYTES = b"synthetic foreign-key-only fixture receipt"
_STORAGE_ERROR = "QUANT_STORAGE_PROFILE_VIOLATION"


@dataclass(frozen=True, slots=True)
class _SnapshotTable:
    """固定快照关系、键和已封存的守卫目录期望。"""

    name: str
    key_prefix: str
    guard: str
    body_sha256: str
    parent_digest: str
    parent_fk: str
    bytes_column: str

    @property
    def name_sql(self) -> str:
        """返回固定关系名，无数据库读取及异常。"""
        return f"{_SCHEMA}.{self.name}"

    @property
    def where_sql(self) -> str:
        """返回租户及完整主键条件，无数据库读取及异常。"""
        return f"tenant_id = :tenant_id AND {self.key_prefix}_id = :{self.key_prefix}_id AND {self.key_prefix}_version = :{self.key_prefix}_version"


_TABLES = (
    _SnapshotTable(
        "quant_data_snapshots",
        "data_snapshot",
        "q003_storage_v1",
        "848f36ef4f1f65df860299154555002a8268a0acf2e3d9e46d820c29058b378c",
        "artifact_content_sha256",
        "fk_data_snapshot_artifact",
        "manifest_bytes",
    ),
    _SnapshotTable(
        "quant_market_event_snapshots",
        "market_event_snapshot",
        "q004_storage_v1",
        "e46928fa019558518162c21ce3342f1e068ce4b37e621d8503170d17287a9ead",
        "artifact_content_sha256",
        "fk_market_event_snapshot_artifact",
        "manifest_bytes",
    ),
    _SnapshotTable(
        "quant_input_snapshots",
        "input_snapshot",
        "q005_storage_v1",
        "98bacf39cde22a14752ae86a3f579b4d1c38bb3c1139211c2cfa6df1925401c8",
        "data_snapshot_sha256",
        "fk_input_snapshot_data",
        "manifest_bytes",
    ),
    _SnapshotTable(
        "quant_valuation_snapshots",
        "valuation_snapshot",
        "q006_storage_v1",
        "60788b79f6185d45cafd1f6d49c6eb6b52ff9e958ae3d9bb39a3b794c3f698d1",
        "input_snapshot_sha256",
        "fk_valuation_snapshot_input",
        "values_bytes",
    ),
)
_RELATIONS = frozenset((_ARTIFACTS, *(table.name for table in _TABLES)))


@pytest.fixture(scope="module")
def snapshot_guard_pg() -> Iterator[tuple[PlatformCluster, Engine]]:
    """启动原 0008 独占 PG16.14 并装入校验过的夹具，最终清理本用例资源。"""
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
            connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
        yield cluster, engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _digest(label: str) -> str:
    """参数为合成标签。返回确定性 SHA-256，编码失败时传播异常。"""
    return sha256(label.encode("utf-8")).hexdigest()


def _insert(connection: Connection, table: str, fields: dict[str, SqlScalar]) -> None:
    """参数为连接、固定关系和合成列值。插入单行，数据库拒绝时传播异常。"""
    assert table in _RELATIONS
    columns = ", ".join(fields)
    values = ", ".join(f":{name}" for name in fields)
    connection.execute(text(f"INSERT INTO {_SCHEMA}.{table} ({columns}) VALUES ({values})"), fields)


def _set_tenant(connection: Connection, tenant: SqlScalar) -> None:
    """参数为连接与合成租户。设置事务租户，数据库失败时传播异常。"""
    connection.execute(text("SELECT pg_catalog.set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)})


def _seal(
    connection: Connection,
    table: _SnapshotTable,
    row: dict[str, SqlScalar],
    *,
    version: int = 1,
    mutate_bytes: bool = False,
) -> None:
    """参数为连接、表、行键、版本及受测字节变更。尝试封存，数据库拒绝时传播异常。"""
    extra_assignment = f", {table.bytes_column} = :changed_bytes" if mutate_bytes else ""
    digest = f"{table.key_prefix}_sha256"
    actual = connection.execute(
        text(f"""
            UPDATE {table.name_sql}
            SET state = 'SEALED', row_version = :new_version, sealed_at = :stamp, {digest} = :new_digest
                {extra_assignment}
            WHERE {table.where_sql}
            RETURNING row_version, {digest}
        """),
        {
            **row,
            "new_version": version,
            "stamp": _TIMESTAMP,
            "new_digest": _digest(f"{table.guard}:sealed"),
            "changed_bytes": b"changed synthetic bytes",
        },
    ).one()
    assert actual == (version, _digest(f"{table.guard}:sealed"))


def _ids(prefix: str) -> dict[str, SqlScalar]:
    """参数为固定字段前缀。返回合成键与初始摘要，编码失败时抛异常。"""
    return {f"{prefix}_id": uuid4(), f"{prefix}_version": 1, f"{prefix}_sha256": _digest(f"{prefix}:draft")}


def _rows(tenant: UUID, artifact_id: UUID) -> tuple[dict[str, SqlScalar], ...]:
    """参数为测试租户与 Q02 父 ID。构造四张表的合成 DRAFT 前像，编码失败时传播异常。"""
    data = _ids("data_snapshot")
    market = _ids("market_event_snapshot")
    inputs = _ids("input_snapshot")
    valuation = _ids("valuation_snapshot")
    base: dict[str, SqlScalar] = {
        "tenant_id": tenant,
        "state": "DRAFT",
        "row_version": 0,
        "created_at": _TIMESTAMP,
        "sealed_at": None,
    }
    source: dict[str, SqlScalar] = {
        "artifact_id": artifact_id,
        "artifact_version": 1,
        "artifact_content_sha256": sha256(_ARTIFACT_BYTES).hexdigest(),
        "as_of_at": _TIMESTAMP,
        "cutoff_at": _TIMESTAMP,
        "calendar_snapshot_sha256": _digest("calendar"),
        "manifest_bytes": _MANIFEST_BYTES,
    }
    data_parent = {**data, "data_snapshot_sha256": _digest("q003_storage_v1:sealed")}
    market_parent = {**market, "market_event_snapshot_sha256": _digest("q004_storage_v1:sealed")}
    input_parent = {**inputs, "input_snapshot_sha256": _digest("q005_storage_v1:sealed")}
    return (
        {**base, **data, **source, "timezone_name": "UTC", "corporate_action_policy_sha256": _digest("corp")},
        {**base, **market, **source, "event_policy_sha256": _digest("market")},
        {
            **base,
            **inputs,
            **data_parent,
            **market_parent,
            "input_schema_name": "fixture.input",
            "input_schema_version": 1,
            "manifest_bytes": _MANIFEST_BYTES,
        },
        {
            **base,
            **valuation,
            **input_parent,
            **market_parent,
            "valuation_method": "fixture",
            "currency": "USD",
            "values_bytes": _MANIFEST_BYTES,
        },
    )


def _seed(engine: Engine, selected: _SnapshotTable, *, insert_target: bool = True) -> dict[str, SqlScalar]:
    """参数为隔离引擎、目标表和目标插入标记。提交其依赖并返回目标字段，数据库失败时传播异常。"""
    tenant, artifact_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
                VALUES (:id, :slug, 'Snapshot storage synthetic fixture', 'active')
            """),
            {"id": tenant, "slug": f"q-snapshot-{tenant.hex}"},
        )
        _set_tenant(connection, tenant)
        _insert(
            connection,
            _ARTIFACTS,
            {
                "tenant_id": tenant,
                "artifact_id": artifact_id,
                "artifact_version": 1,
                "artifact_content_sha256": sha256(_ARTIFACT_BYTES).hexdigest(),
                "schema_name": "fixture.artifact",
                "schema_version": 1,
                "media_type": "application/octet-stream",
                "content_mode": "INLINE",
                "inline_bytes": _ARTIFACT_BYTES,
                "resource_reference_bytes": None,
                "producer_receipt_schema_name": "fixture.receipt",
                "producer_receipt_schema_version": 1,
                "producer_receipt_bytes": _RECEIPT_BYTES,
                "producer_receipt_sha256": sha256(_RECEIPT_BYTES).hexdigest(),
                "state": "SEALED",
                "row_version": 2,
                "created_at": _TIMESTAMP,
                "sealed_at": _TIMESTAMP,
            },
        )
        for table, row in zip(_TABLES, _rows(tenant, artifact_id), strict=True):
            if table == selected:
                if insert_target:
                    _insert(connection, table.name, row)
                return row
            _insert(connection, table.name, row)
            _seal(connection, table, row)
    raise AssertionError("invalid synthetic snapshot fixture relation")


def _assert_storage_error(error: DBAPIError) -> None:
    """参数为数据库错误。核验守卫的 SQLSTATE 和固定消息，失配时抛断言。"""
    cause = error.orig
    assert isinstance(cause, CheckViolation)
    assert (cause.sqlstate, cause.diag.message_primary) == ("23514", _STORAGE_ERROR)


def _assert_row(engine: Engine, table: _SnapshotTable, expected: dict[str, SqlScalar]) -> None:
    """参数为引擎、固定表及完整期望。独立回读全部字段，失配时抛断言。"""
    with engine.connect() as connection:
        query = text(f"SELECT * FROM {table.name_sql} WHERE {table.where_sql}")
        assert dict(connection.execute(query, expected).mappings().one()) == expected


def _sealed(table: _SnapshotTable, row: dict[str, SqlScalar]) -> dict[str, SqlScalar]:
    """参数为固定表和前像。返回封存后全部预期字段，编码失败时抛异常。"""
    return {
        **row,
        "state": "SEALED",
        "row_version": 1,
        "sealed_at": _TIMESTAMP,
        f"{table.key_prefix}_sha256": _digest(f"{table.guard}:sealed"),
    }


@pytest.mark.parametrize("table", _TABLES, ids=lambda table: table.guard)
def test_snapshot_draft_seals_once_and_preserves_immutable_columns(
    snapshot_guard_pg: tuple[PlatformCluster, Engine],
    table: _SnapshotTable,
) -> None:
    """参数为隔离集群与固定关系。验证封存、拒绝及独立整行读回，失配时抛断言。"""
    _, engine = snapshot_guard_pg
    draft = _seed(engine, table)
    _assert_row(engine, table, draft)
    with engine.begin() as connection:
        for version, mutate in ((2, False), (1, True)):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                _seal(connection, table, draft, version=version, mutate_bytes=mutate)
            _assert_storage_error(error.value)
        with pytest.raises(DBAPIError) as error, connection.begin_nested():
            connection.execute(text(f"DELETE FROM {table.name_sql} WHERE {table.where_sql}"), draft)
        _assert_storage_error(error.value)
        _seal(connection, table, draft)
    _assert_row(engine, table, _sealed(table, draft))
    with engine.begin() as connection:
        for statement in (
            f"UPDATE {table.name_sql} SET state = 'DRAFT', row_version = 0, sealed_at = NULL",
            f"UPDATE {table.name_sql} SET row_version = 2",
            f"DELETE FROM {table.name_sql}",
        ):
            with pytest.raises(DBAPIError) as error, connection.begin_nested():
                connection.execute(text(f"{statement} WHERE {table.where_sql}"), draft)
            _assert_storage_error(error.value)
    _assert_row(engine, table, _sealed(table, draft))


@pytest.mark.parametrize("table", _TABLES, ids=lambda table: table.guard)
def test_snapshot_fk_rejects_same_parent_key_with_different_digest(
    snapshot_guard_pg: tuple[PlatformCluster, Engine],
    table: _SnapshotTable,
) -> None:
    """参数为隔离集群与关系。核对原四列父键的同键错摘要拒绝，失配时抛断言。"""
    _, engine = snapshot_guard_pg
    draft = _seed(engine, table, insert_target=False)
    with pytest.raises(DBAPIError) as error, engine.begin() as connection:
        _insert(connection, table.name, {**draft, table.parent_digest: _digest("wrong-existing-parent")})
    cause = error.value.orig
    assert isinstance(cause, ForeignKeyViolation)
    assert (cause.sqlstate, cause.diag.constraint_name) == ("23503", table.parent_fk)
    with engine.begin() as connection:
        _insert(connection, table.name, draft)
    _assert_row(engine, table, draft)


def _waiting_seal(engine: Engine, backend: Queue[int], table: _SnapshotTable, draft: dict[str, SqlScalar]) -> None:
    """参数为引擎、PID 队列、关系及前像。等待父事务后封存，数据库拒绝时传播异常。"""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
        pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
        assert type(pid) is int
        backend.put(pid)
        _seal(connection, table, draft)


@pytest.mark.parametrize("table", _TABLES, ids=lambda table: table.guard)
@pytest.mark.parametrize("commit_first", [True, False], ids=["first-commit", "first-rollback"])
def test_snapshot_competing_seals_observe_committed_or_rolled_back_row(
    snapshot_guard_pg: tuple[PlatformCluster, Engine],
    table: _SnapshotTable,
    commit_first: bool,
) -> None:
    """参数为隔离集群、关系和首写终态。验证实际锁等待、回滚及封存结果，失配时抛断言。"""
    _, engine = snapshot_guard_pg
    draft = _seed(engine, table)
    backend: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as first, engine.connect() as observer:
            _seal(first, table, draft)
            pid = first.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert type(pid) is int
            contender = pool.submit(_waiting_seal, engine, backend, table, draft)
            _await_f0_lock_wait(observer, backend.get(timeout=_WAIT_SECONDS), pid)
            if not commit_first:
                first.rollback()
        if commit_first:
            with pytest.raises(DBAPIError) as error:
                contender.result(timeout=_WAIT_SECONDS)
            _assert_storage_error(error.value)
        else:
            contender.result(timeout=_WAIT_SECONDS)
    _assert_row(engine, table, _sealed(table, draft))


def test_snapshot_function_acl_catalog_and_runtime_roles(snapshot_guard_pg: tuple[PlatformCluster, Engine]) -> None:
    """参数为隔离集群。核验守卫目录、应用 RLS 与实际登录权限，失配时抛断言。"""
    cluster, engine = snapshot_guard_pg
    cases = tuple((table, _seed(engine, table)) for table in _TABLES)
    with engine.connect() as connection:
        for table, _ in cases:
            catalog = connection.execute(
                text("""
                SELECT t.tgname::text, t.tgtype::integer, t.tgenabled::text, t.tgdeferrable, t.tginitdeferred,
                       p.proname::text, p.proowner = CAST(:owner AS regrole), p.prosecdef,
                       p.proconfig, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
                       ARRAY(SELECT privilege.grantee
                             FROM pg_catalog.aclexplode(p.proacl) AS privilege
                             WHERE privilege.grantee <> p.proowner)
                FROM pg_catalog.pg_trigger AS t
                JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
                WHERE t.tgrelid = CAST(:table AS regclass) AND NOT t.tgisinternal
            """),
                {"owner": _OWNER, "table": table.name_sql},
            ).one()
            assert catalog == (
                f"tr_{table.guard}",
                27,
                "O",
                False,
                False,
                f"guard_{table.guard}",
                True,
                True,
                ["search_path=pg_catalog, dayu_platform", "row_security=on"],
                table.body_sha256,
                [],
            )
    for member in (_APP, _AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as connection:
                assert connection.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                for table, draft in cases:
                    read = text(f"SELECT count(*) FROM {table.name_sql} WHERE {table.where_sql}")
                    _set_tenant(connection, uuid4())
                    assert connection.execute(read, draft).scalar_one() == 0
                    if member == _AUDIT:
                        connection.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
                    else:
                        _set_tenant(connection, draft["tenant_id"])
                    assert connection.execute(read, draft).scalar_one() == 1
                    for statement in (
                        f"UPDATE {table.name_sql} SET row_version = 2 WHERE {table.where_sql}",
                        f"DELETE FROM {table.name_sql} WHERE {table.where_sql}",
                        f"SELECT {_SCHEMA}.guard_{table.guard}()",
                    ):
                        with pytest.raises(DBAPIError) as error, connection.begin_nested():
                            connection.execute(text(statement), draft)
                        assert isinstance(error.value.orig, InsufficientPrivilege)
                    with pytest.raises(DBAPIError) as error, connection.begin_nested():
                        _insert(connection, table.name, draft)
                    assert isinstance(error.value.orig, InsufficientPrivilege)
                    if member == _AUDIT:
                        connection.exec_driver_sql("RESET ROLE")
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
    for table, draft in cases:
        _assert_row(engine, table, draft)
