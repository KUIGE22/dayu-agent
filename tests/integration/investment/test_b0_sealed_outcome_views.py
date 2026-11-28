"""在独占 PostgreSQL 核对六个封存结果视图的目录和读取边界。"""

from collections.abc import Iterator
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from uuid import UUID, uuid4

import pytest
from psycopg.errors import InsufficientPrivilege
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
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_FIXTURE = Path(__file__).with_name("fixtures") / "sealed_outcome_views"
_FILES = (
    ("p1.sql", "f1b81534457ddf658a430396cf78d4d934d30d3cffc651deae306ac6288a93a4"),
    ("views.sql", "f49ac88270f0f8cb895cfea2345e95a1b76097a0b83a486371277eb2e22044c5"),
    ("view-acl.sql", "1250e0db1c1311c17fbb9d9fa3c9cc2d09593d48457c27b5af9c2a8851d566c8"),
)
_SCHEMA = "dayu_platform"
_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_PARENT = "common_outcome_snapshots"
_CHILDREN = (
    "shadow_portfolio_snapshots",
    "portfolio_outcomes",
    "unit_outcomes",
    "assessment_correctness_labels",
    "pair_deltas",
    "assessment_calibration_metrics",
)
_BOUNDARY = (
    "tenant_id",
    "experiment_id",
    "experiment_version",
    "experiment_config_sha256",
    "outcome_snapshot_id",
    "outcome_snapshot_version",
    "outcome_snapshot_sha256",
    "horizon_id",
    "cost_cutoff_at",
    "cost_set_id",
    "cost_set_version",
    "cost_set_sha256",
    "evaluation_version",
)
_STAMP = datetime(2026, 10, 24, tzinfo=timezone.utc)
_HASH = "e" * 64
_COLUMNS = text("""
SELECT a.attname::text, t.typname::text
FROM pg_catalog.pg_attribute AS a JOIN pg_catalog.pg_type AS t ON t.oid = a.atttypid
WHERE a.attrelid = CAST(:relation AS regclass) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attnum
""")


@pytest.fixture(scope="module")
def sealed_views_pg() -> Iterator[tuple[PlatformCluster, Engine]]:
    """启动专属 PG16.14 并安装原 0008 和冻结视图子集，失败时传播并清理。"""
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        run_alembic_upgrade(cluster.bootstrap_dsn)
        with engine.begin() as conn:
            assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            assert conn.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
            for name, expected in _FILES:
                content = (_FIXTURE / name).read_bytes()
                assert sha256(content).hexdigest() == expected
                conn.exec_driver_sql(content.decode(), execution_options={"no_parameters": True})
                if name == "p1.sql":
                    conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {_OWNER}")
        yield cluster, engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _insert_fixture(conn: Connection, table: str, overrides: dict[str, SqlScalar]) -> None:
    """参数为夹具连接、封闭表名和指定字段。填充合成行，数据库或列类型不符时失败。"""
    assert table in (_PARENT, *_CHILDREN)
    defaults: dict[str, SqlScalar] = {
        "uuid": uuid4(),
        "int4": 1,
        "int8": 1,
        "varchar": "x",
        "bpchar": _HASH,
        "timestamptz": _STAMP,
        "numeric": 1,
        "bytea": b"x",
    }
    fields: dict[str, SqlScalar] = {
        name: overrides[name] if name in overrides else defaults[kind]
        for name, kind in conn.execute(_COLUMNS, {"relation": f"{_SCHEMA}.{table}"})
    }
    assert overrides.keys() <= fields.keys()
    column_sql = ", ".join(fields)
    bind_sql = ", ".join(f":{name}" for name in fields)
    conn.execute(text(f"INSERT INTO {_SCHEMA}.{table} ({column_sql}) VALUES ({bind_sql})"), fields)


def _assert_view_acl(conn: Connection, table: str, view: str) -> None:
    """参数为目录连接、基础表和视图名称。核对 owner、选项、ACL，漂移时抛断言。"""
    row = conn.execute(
        text("""
        SELECT c.relkind::text, c.reloptions, c.relowner = CAST(:owner AS regrole),
               pg_catalog.pg_get_viewdef(c.oid, false),
               ARRAY(
                   SELECT r.rolname::text || ':' || a.privilege_type
                   FROM pg_catalog.aclexplode(c.relacl) AS a
                   LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = a.grantee
                   WHERE a.grantee <> c.relowner
                     AND a.grantor = c.relowner AND NOT a.is_grantable
                   ORDER BY r.rolname, a.privilege_type
               ),
               (SELECT count(*) FROM pg_catalog.aclexplode(c.relacl) AS a WHERE a.grantee <> c.relowner)
        FROM pg_catalog.pg_class AS c WHERE c.oid = CAST(:view AS regclass)
    """),
        {"view": view, "owner": _OWNER},
    ).one()
    kind, options, correct_owner, definition, grants, grant_count = row
    assert (kind, options, correct_owner, grants, grant_count) == (
        "v",
        ["security_barrier=true"],
        True,
        [f"{_APP}:SELECT"],
        1,
    )
    cols = conn.execute(_COLUMNS, {"relation": f"{_SCHEMA}.{table}"}).all()
    assert conn.execute(_COLUMNS, {"relation": view}).all() == cols
    if table == "portfolio_outcomes":
        assert [name for name, _ in cols][17:20] == ["cost_set_sha256", "cost_set_state", "evaluation_version"]
    projection = ", ".join(f"c.{name}" for name, _ in cols)
    assert isinstance(definition, str)
    normalized = " ".join(definition.split())
    assert normalized.startswith(f"SELECT {projection} FROM ({_SCHEMA}.{table} c ")
    prefix = f"SELECT {projection} FROM ({_SCHEMA}.{table} c JOIN {_SCHEMA}.{_PARENT} p ON "
    suffix = " WHERE ((p.snapshot_state)::text = 'SEALED'::text);"
    assert normalized.startswith(prefix) and normalized.endswith(suffix)
    condition = normalized[len(prefix) : -len(suffix)]
    condition = condition.replace("::text", "").replace("(", "").replace(")", "")
    assert re.split(r"\s+AND\s+", condition.strip()) == [f"c.{name} = p.{name}" for name in _BOUNDARY]


def test_original_sealed_views_use_exact_projection_and_acl(sealed_views_pg: tuple[PlatformCluster, Engine]) -> None:
    """参数为隔离集群。核对六视图和七基础关系的真实目录及权限，漂移时抛断言。"""
    _, engine = sealed_views_pg
    with engine.begin() as conn:
        for table in _CHILDREN:
            _assert_view_acl(conn, table, f"{_SCHEMA}.sealed_{table}_v1")
        rows = conn.execute(
            text("""
            SELECT c.relname::text, c.relrowsecurity, c.relforcerowsecurity,
                   pg_catalog.has_any_column_privilege(:app, c.oid, 'SELECT'),
                   pg_catalog.has_table_privilege(:audit, c.oid, 'SELECT'),
                   pg_catalog.has_table_privilege(:owner, c.oid, 'SELECT'),
                   pg_catalog.has_any_column_privilege(:owner, c.oid, 'SELECT'),
                   EXISTS (
                       SELECT 1 FROM pg_catalog.aclexplode(c.relacl) AS a WHERE a.grantee = 0
                   ) OR EXISTS (
                       SELECT 1 FROM pg_catalog.pg_attribute AS a
                       CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) AS p
                       WHERE a.attrelid = c.oid AND p.grantee = 0
                   )
            FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema AND c.relname::text = ANY(:tables)
        """),
            {"app": _APP, "audit": _AUDIT, "owner": _OWNER, "schema": _SCHEMA, "tables": [_PARENT, *_CHILDREN]},
        ).all()
        assert {tuple(row) for row in rows} == {
            (name, True, True, False, True, name != _PARENT, True, False) for name in (_PARENT, *_CHILDREN)
        }
        columns = (
            conn.execute(
                text("""
            SELECT a.attname::text FROM pg_catalog.pg_attribute AS a
            WHERE a.attrelid = CAST(:parent AS regclass) AND a.attnum > 0 AND NOT a.attisdropped
              AND pg_catalog.has_column_privilege(:owner, a.attrelid, a.attnum, 'SELECT')
        """),
                {"parent": f"{_SCHEMA}.{_PARENT}", "owner": _OWNER},
            )
            .scalars()
            .all()
        )
        assert set(columns) == {*_BOUNDARY, "snapshot_state"}
        grants = conn.execute(
            text("""
            SELECT c.relname::text, NULL::text AS column_name, r.rolname::text,
                   a.privilege_type, a.is_grantable, a.grantor = c.relowner
            FROM pg_catalog.pg_class AS c
            CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS a
            LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = a.grantee
            WHERE c.relnamespace = CAST(:schema AS regnamespace) AND c.relname::text = ANY(:relations)
              AND a.grantee <> c.relowner
            UNION ALL
            SELECT c.relname::text, p.attname::text, r.rolname::text,
                   a.privilege_type, a.is_grantable, a.grantor = c.relowner
            FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_attribute AS p ON p.attrelid = c.oid
            CROSS JOIN LATERAL pg_catalog.aclexplode(p.attacl) AS a
            LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = a.grantee
            WHERE c.relnamespace = CAST(:schema AS regnamespace) AND c.relname::text = ANY(:relations)
              AND p.attnum > 0 AND NOT p.attisdropped
        """),
            {"schema": _SCHEMA, "relations": [_PARENT, *_CHILDREN, *(f"sealed_{table}_v1" for table in _CHILDREN)]},
        ).all()
        assert {tuple(row) for row in grants} == {
            *((table, None, _AUDIT, "SELECT", False, True) for table in (_PARENT, *_CHILDREN)),
            *((table, None, _OWNER, "SELECT", False, True) for table in _CHILDREN),
            *((_PARENT, column, _OWNER, "SELECT", False, True) for column in (*_BOUNDARY, "snapshot_state")),
            *((f"sealed_{table}_v1", None, _APP, "SELECT", False, True) for table in _CHILDREN),
        }
        assert (
            tuple(
                conn.execute(
                    text("""
            SELECT rolcanlogin, rolinherit, rolsuper, rolbypassrls
            FROM pg_catalog.pg_roles WHERE rolname = :owner
        """),
                    {"owner": _OWNER},
                ).one()
            )
            == (False, False, False, False)
        )


def _boundary(tenant: UUID) -> dict[str, SqlScalar]:
    """参数为测试租户。返回完整合成封存键，无业务读取。"""
    return {
        "tenant_id": tenant,
        "experiment_id": uuid4(),
        "experiment_version": 1,
        "experiment_config_sha256": _HASH,
        "outcome_snapshot_id": uuid4(),
        "outcome_snapshot_version": 1,
        "outcome_snapshot_sha256": _HASH,
        "horizon_id": "fixture",
        "cost_cutoff_at": _STAMP,
        "cost_set_id": uuid4(),
        "cost_set_version": 1,
        "cost_set_sha256": _HASH,
        "evaluation_version": 1,
    }


def test_sealed_views_only_expose_complete_same_tenant_sealed_boundary(
    sealed_views_pg: tuple[PlatformCluster, Engine],
) -> None:
    """参数为隔离集群。以独立 app 和 audit 登录核对完整边界及可见性，失配时抛断言。"""
    cluster, engine = sealed_views_pg
    tenant, other = uuid4(), uuid4()
    sealed, cut, draft, foreign = _boundary(tenant), _boundary(tenant), _boundary(tenant), _boundary(other)
    with engine.begin() as conn:
        for boundary, state in ((sealed, "SEALED"), (cut, "CUT_SEALED"), (draft, "DRAFT"), (foreign, "SEALED")):
            _insert_fixture(conn, _PARENT, {**boundary, "snapshot_state": state})
        for table in _CHILDREN:
            for boundary in (sealed, cut, draft, foreign):
                fields = {**boundary, "cost_set_state": "SEALED"} if table == "portfolio_outcomes" else boundary
                _insert_fixture(conn, table, fields)
            # 同一 snapshot UUID 下逐字段制造错配。视图必须匹配完整边界。
            for field in _BOUNDARY:
                if field == "tenant_id":
                    value: SqlScalar = other
                else:
                    alternatives: dict[type, SqlScalar] = {
                        UUID: uuid4(),
                        int: 2,
                        str: "a" * 48,
                        datetime: datetime(2026, 10, 25, tzinfo=timezone.utc),
                    }
                    value = alternatives[type(sealed[field])]
                _insert_fixture(conn, table, {**sealed, field: value})

    for member in (_APP, _AUDIT):
        login = create_temporary_login(cluster, "postgres", member_of=member)
        runtime = create_engine(login.dsn, hide_parameters=True)
        try:
            with runtime.begin() as conn:
                assert conn.exec_driver_sql("SELECT session_user").scalar_one() == login.role
                if member == _AUDIT:
                    conn.exec_driver_sql(f"SET LOCAL ROLE {_AUDIT}")
                    for table in _CHILDREN:
                        assert conn.exec_driver_sql(f"SELECT count(*) FROM {_SCHEMA}.{table}").scalar_one() == 17
                    continue
                for table in _CHILDREN:
                    view = f"{_SCHEMA}.sealed_{table}_v1"
                    assert conn.exec_driver_sql(f"SELECT count(*) FROM {view}").scalar_one() == 0
                    for base in (_PARENT, table):
                        with pytest.raises(DBAPIError) as error, conn.begin_nested():
                            conn.exec_driver_sql(f"SELECT tenant_id FROM {_SCHEMA}.{base}")
                        assert isinstance(error.value.orig, InsufficientPrivilege)
                for bound, expected in ((uuid4(), None), (tenant, sealed), (other, foreign)):
                    conn.execute(
                        text("SELECT pg_catalog.set_config('app.tenant_id', :tenant, true)"), {"tenant": str(bound)}
                    )
                    for table in _CHILDREN:
                        names = ", ".join(_BOUNDARY)
                        visible = conn.exec_driver_sql(f"SELECT {names} FROM {_SCHEMA}.sealed_{table}_v1").all()
                        assert [tuple(row) for row in visible] == (
                            [] if expected is None else [tuple(expected[field] for field in _BOUNDARY)]
                        )
        finally:
            runtime.dispose()
            drop_temporary_login(cluster, login)
