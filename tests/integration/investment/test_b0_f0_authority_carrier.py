"""在隔离 PostgreSQL 验证迁移技术回执表的目录、来源及拒绝边界。"""

from dataclasses import replace

import pytest
from psycopg.errors import CheckViolation, LockNotAvailable
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError, IntegrityError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_carrier import (
    CarrierIdentity,
    provision_migration_authority_carrier,
    read_migration_authority_carrier,
)
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import query_all
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    committed_case_pg as committed_case_pg,
    original_pg as original_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_CARRIER = "public.dayu_migration_authority_receipts_v1"
_CONFLICT = "^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"
_COLUMNS = (
    ("receipt_id", "uuid", True),
    ("operation_id", "uuid", True),
    ("prior_receipt_id", "uuid", False),
    ("receipt_kind", "text", True),
    ("cluster_system_identifier", "text", True),
    ("database_oid", "oid", True),
    ("creator_role_oid", "oid", True),
    ("database_name", "text", True),
    ("creator_role_name", "text", True),
    ("creator_backend_pid", "integer", True),
    ("creator_top_xid8", "text", True),
    ("creator_revision", "text", True),
    ("marker", "text", True),
    ("object_kind", "text", True),
    ("object_oid", "oid", True),
    ("object_name", "text", True),
    ("before_catalog", "jsonb", False),
    ("after_catalog", "jsonb", True),
    ("recorded_at", "timestamp with time zone", True),
)
_DEFAULTS = """
SELECT d.defaclrole::bigint, d.defaclnamespace::bigint, d.defaclobjtype::text, d.defaclacl::text
FROM pg_catalog.pg_default_acl AS d ORDER BY d.oid
"""
_PUBLIC_ACL = "SELECT nspacl::text FROM pg_catalog.pg_namespace WHERE nspname='public'"
_EXTRA_PROVISION_RECEIPT = f"""
INSERT INTO {_CARRIER} (
    receipt_id, operation_id, receipt_kind, cluster_system_identifier, database_oid, creator_role_oid,
    database_name, creator_role_name, creator_backend_pid, creator_top_xid8, creator_revision,
    marker, object_kind, object_oid, object_name, after_catalog
)
SELECT 'fdaf9f69-acf4-409e-bae4-b17b075ddba6'::uuid, '04d4c6c2-4121-4718-92a0-ac0bd183a338'::uuid,
       receipt_kind, cluster_system_identifier, database_oid, creator_role_oid,
       database_name, creator_role_name, creator_backend_pid, creator_top_xid8, creator_revision,
       marker, object_kind, object_oid, object_name, after_catalog
FROM {_CARRIER}
"""
_ROLE_FLAGS = "NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"


def _assert_carrier_catalog(connection: Connection, identity: CarrierIdentity) -> None:
    """用独立目录查询核对原 B5 物理模型和运行期权限缺席。

    Args:
        connection: 装有技术表的隔离 PostgreSQL 连接。
        identity: 本次 provision 返回的表和原 owner 身份。

    Returns:
        无。

    Raises:
        AssertionError: 物理表、列、键或权限与预期不一致。
    """

    assert query_all(connection, f"""
        SELECT c.oid::bigint, c.reltype::bigint, c.relowner::bigint,
               c.relkind::text, c.relpersistence::text, c.relispartition,
               c.relrowsecurity, c.relforcerowsecurity, c.relacl IS NULL,
               pg_catalog.pg_get_userbyid(c.relowner)::text
        FROM pg_catalog.pg_class AS c WHERE c.oid = '{_CARRIER}'::regclass
    """) == [(
        identity.relation_oid, identity.rowtype_oid, identity.creator_role_oid,
        "r", "p", False, False, False, True, identity.creator_role_name,
    )]
    assert query_all(connection, f"""
        SELECT a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
               pg_catalog.pg_get_expr(d.adbin, d.adrelid), a.attacl IS NULL,
               a.attidentity::text, a.attgenerated::text
        FROM pg_catalog.pg_attribute AS a
        LEFT JOIN pg_catalog.pg_attrdef AS d ON (d.adrelid, d.adnum) = (a.attrelid, a.attnum)
        WHERE a.attrelid = '{_CARRIER}'::regclass AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """) == [
        (name, pg_type, required, "transaction_timestamp()" if name == "recorded_at" else None, True, "", "")
        for name, pg_type, required in _COLUMNS
    ]
    constraints = query_all(connection, f"""
        SELECT c.contype::text, c.convalidated, c.condeferrable, c.condeferred,
               (SELECT string_agg(a.attname::text, ',' ORDER BY k.ordinal)
                FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinal)
                JOIN pg_catalog.pg_attribute AS a ON (a.attrelid, a.attnum) = (c.conrelid, k.attnum)),
               CASE WHEN c.contype = 'f' THEN c.confrelid::bigint END,
               CASE WHEN c.contype = 'f' THEN c.confdeltype::text END,
               CASE WHEN c.contype = 'f' THEN a.attname::text END
        FROM pg_catalog.pg_constraint AS c
        LEFT JOIN pg_catalog.pg_attribute AS a
          ON c.contype = 'f' AND (a.attrelid, a.attnum) = (c.confrelid, c.confkey[1])
        WHERE c.conrelid = '{_CARRIER}'::regclass
    """)
    assert all(row[1:4] == (True, False, False) for row in constraints)
    assert {row[0] for row in constraints} == {"c", "f", "p", "u"}
    assert sorted((str(row[0]), *row[4:]) for row in constraints if row[0] != "c") == [
        ("f", "prior_receipt_id", identity.relation_oid, "r", "receipt_id"),
        ("p", "receipt_id", None, None, None),
        ("u", "operation_id,receipt_kind,object_kind,object_name", None, None, None),
    ]
    assert query_all(connection, f"""
        SELECT (SELECT count(*) FROM pg_catalog.pg_index AS i WHERE i.indrelid = c.oid),
               (SELECT count(*) FROM pg_catalog.pg_trigger AS t WHERE t.tgrelid = c.oid AND NOT t.tgisinternal),
               (SELECT count(*) FROM pg_catalog.pg_policy AS p WHERE p.polrelid = c.oid),
               (SELECT count(*) FROM pg_catalog.pg_depend AS d JOIN pg_catalog.pg_class AS s ON s.oid = d.objid
                WHERE d.refobjid = c.oid AND d.classid = 'pg_catalog.pg_class'::regclass AND s.relkind = 'S'),
               pg_catalog.has_table_privilege('dayu_platform_app', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE'),
               pg_catalog.has_table_privilege('dayu_platform_audit', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
        FROM pg_catalog.pg_class AS c WHERE c.oid = '{_CARRIER}'::regclass
    """) == [(2, 0, 0, 0, False, False)]


def _assert_bootstrap_receipt(connection: Connection, identity: CarrierIdentity, pid: int, xid: str) -> None:
    """核对已提交 P 记录的实测数据库和事务身份。

    Args:
        connection: 同一隔离数据库的独立读取连接。
        identity: provision 返回的实际控制关系身份。
        pid: 创建事务所在 PostgreSQL 后端 PID。
        xid: 创建事务的 canonical top XID8 文本。

    Returns:
        无。

    Raises:
        AssertionError: P 记录或运行实际来源与预期不一致。
    """

    assert query_all(connection, f"""
        SELECT receipt_id::text, operation_id::text, prior_receipt_id::text, receipt_kind,
               cluster_system_identifier, database_oid::bigint, database_name,
               creator_role_oid::bigint, creator_role_name, creator_backend_pid, creator_top_xid8,
               creator_revision, marker, object_kind, object_oid::bigint, object_name,
               before_catalog IS NULL, pg_catalog.jsonb_typeof(after_catalog)
        FROM {_CARRIER}
    """) == [(
        str(identity.receipt_id), str(identity.operation_id), None, "BOOTSTRAP_PROVISION",
        identity.cluster_system_identifier, identity.database_oid, identity.database_name,
        identity.creator_role_oid, identity.creator_role_name, pid, xid, "BOOTSTRAP_AUTHORITY_V1",
        "dayu.schema-authority/bootstrap-carrier/v1", "CARRIER", identity.relation_oid, _CARRIER, True, "object",
    )]
    assert query_all(connection, """
        SELECT (pg_catalog.pg_control_system()).system_identifier::text,
               d.oid::bigint, d.datname::text, r.oid::bigint, r.rolname::text
        FROM pg_catalog.pg_database AS d CROSS JOIN pg_catalog.pg_roles AS r
        WHERE d.datname = pg_catalog.current_database() AND r.rolname = session_user
    """) == [(
        identity.cluster_system_identifier, identity.database_oid, identity.database_name,
        identity.creator_role_oid, identity.creator_role_name,
    )]


def test_authority_carrier_provision_commit_and_fresh_read(committed_case_pg: Engine) -> None:
    """在新后端读取已提交控制回执并拒绝重复 provision 和错误身份。

    Args:
        committed_case_pg: 本用例专用的原 0008 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 目录、权限、事务身份或回执验证不符合原约束。
    """

    with committed_case_pg.connect() as operator, committed_case_pg.connect() as reader:
        with operator.begin():
            defaults = query_all(operator, _DEFAULTS)
            public_schema = query_all(operator, _PUBLIC_ACL)
            lock = acquire_migration_lock(operator)
            identity = provision_migration_authority_carrier(operator, lock)
            assert identity.database_oid == lock.database_oid

        with reader.begin():
            fresh_lock = acquire_migration_lock(reader)
            assert fresh_lock.backend_pid != lock.backend_pid
            assert fresh_lock.top_xid8 != lock.top_xid8
            reader.exec_driver_sql("SET LOCAL search_path = pg_catalog, public")
            read_migration_authority_carrier(reader, fresh_lock, identity)
            assert reader.exec_driver_sql("SHOW search_path").scalar_one() == "pg_catalog, public"
            with pytest.raises(DBAPIError) as blocked, operator.begin():
                operator.exec_driver_sql(f"LOCK TABLE ONLY {_CARRIER} IN ROW EXCLUSIVE MODE NOWAIT")
            assert isinstance(blocked.value.orig, LockNotAvailable)
            _assert_carrier_catalog(reader, identity)
            _assert_bootstrap_receipt(reader, identity, lock.backend_pid, lock.top_xid8)
            assert query_all(reader, _DEFAULTS) == defaults
            assert query_all(reader, _PUBLIC_ACL) == public_schema
            assert query_all(reader, "SELECT version_num FROM public.alembic_version") == [("0008_candidate_intake",)]

            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                wrong_rowtype = replace(identity, rowtype_oid=identity.relation_oid)
                read_migration_authority_carrier(reader, fresh_lock, wrong_rowtype)
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                provision_migration_authority_carrier(reader, fresh_lock)
            _assert_bootstrap_receipt(reader, identity, lock.backend_pid, lock.top_xid8)

        with operator.begin():
            operator.exec_driver_sql(f"LOCK TABLE ONLY {_CARRIER} IN ROW EXCLUSIVE MODE NOWAIT")


@pytest.mark.parametrize("drift", (
    pytest.param(f"GRANT SELECT ON TABLE {_CARRIER} TO dayu_platform_audit", id="table-acl"),
    pytest.param(f"ALTER TABLE {_CARRIER} ADD COLUMN unexpected text", id="extra-column"),
    pytest.param(f"UPDATE {_CARRIER} SET after_catalog = '{{}}'::jsonb", id="receipt-dto"),
    pytest.param(_EXTRA_PROVISION_RECEIPT, id="extra-provision-receipt"),
    pytest.param(
        f"UPDATE {_CARRIER} SET after_catalog = jsonb_set(after_catalog, '{{rls_enabled}}', '0'::jsonb)",
        id="receipt-boolean-type-drift",
    ),
    pytest.param(
        f"UPDATE {_CARRIER} SET after_catalog = jsonb_set(after_catalog, '{{columns,0,attnum}}', '1.0'::jsonb)",
        id="receipt-integer-type-drift",
    ),
    pytest.param(f"ALTER TABLE {_CARRIER} DISABLE TRIGGER ALL", id="disabled-self-fk"),
    pytest.param(
        f"ALTER TABLE {_CARRIER} DROP CONSTRAINT ck_migration_authority_pid, "
        "ADD CONSTRAINT ck_migration_authority_pid CHECK (creator_backend_pid >= 0)",
        id="same-name-check-definition",
    ),
))
def test_authority_carrier_read_rejects_drift(original_pg: Engine, drift: str) -> None:
    """验证独占测试库中的目录或 P 记录结构偏离会拒绝读取。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        drift: 固定的合成目录或回执偏离 SQL。

    Returns:
        无。

    Raises:
        AssertionError: 偏离回执未在技术身份核验处被拒绝。
    """

    with original_pg.connect() as operator, operator.begin() as transaction:
        lock = acquire_migration_lock(operator)
        identity = provision_migration_authority_carrier(operator, lock)
        operator.exec_driver_sql(drift)
        operator.exec_driver_sql("SET LOCAL search_path = pg_catalog, public")
        with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
            read_migration_authority_carrier(operator, lock, identity)
        assert operator.exec_driver_sql("SHOW search_path").scalar_one() == "pg_catalog, public"
        transaction.rollback()


@pytest.mark.parametrize("change", (
    pytest.param("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ", id="stale-snapshot-isolation"),
    pytest.param("ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO dayu_platform_audit", id="global-default-acl"),
    pytest.param("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO PUBLIC", id="local-default-acl"),
    pytest.param(f"CREATE ROLE dayu_platform_function_owner {_ROLE_FLAGS}", id="existing-function-owner"),
    pytest.param(f"CREATE ROLE dayu_platform_system_executor {_ROLE_FLAGS}", id="existing-executor"),
))
def test_authority_carrier_provision_rejects_before_ddl(original_pg: Engine, change: str) -> None:
    """在默认权限或名字冲突时验证载体没有被创建或被事后撤权。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        change: 固定的合成前驱偏离 SQL。

    Returns:
        无。

    Raises:
        AssertionError: 存在偏离时执行变更语句或未拒绝 provision。
    """

    with original_pg.connect() as operator, operator.begin() as transaction:
        operator.exec_driver_sql(change)
        defaults = query_all(operator, _DEFAULTS)
        lock = acquire_migration_lock(operator)

        def assert_no_mutation(
            connection: Connection, cursor: DBAPICursor, statement: str,
            parameters: SqlParameters, context: ExecutionContext, executemany: bool,
        ) -> None:
            """仅允许 provision 在拒绝前执行只读目录和锁见证查询。"""
            del connection, cursor, parameters, context, executemany
            assert statement.lstrip().upper().startswith(("SELECT ", "WITH "))

        event.listen(operator, "before_cursor_execute", assert_no_mutation)
        try:
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                provision_migration_authority_carrier(operator, lock)
        finally:
            event.remove(operator, "before_cursor_execute", assert_no_mutation)
        assert query_all(operator, f"SELECT pg_catalog.to_regclass('{_CARRIER}')::text") == [(None,)]
        assert query_all(operator, _DEFAULTS) == defaults
        transaction.rollback()


@pytest.mark.parametrize("invalid", (
    pytest.param("marker = 'dayu.schema-authority/0010-created/v1'", id="mixed-receipt-tuple"),
    pytest.param("creator_top_xid8 = '18446744073709551616'", id="uint64-overflow"),
    pytest.param("cluster_system_identifier = '01'", id="noncanonical-cluster"),
    pytest.param("object_oid = 0", id="zero-oid"),
    pytest.param("prior_receipt_id = receipt_id", id="bootstrap-with-prior"),
    pytest.param("before_catalog = 'null'::jsonb", id="json-null-before"),
    pytest.param("after_catalog = '[]'::jsonb", id="nonobject-dto"),
))
def test_authority_carrier_physical_checks(original_pg: Engine, invalid: str) -> None:
    """绕过调用层向自建测试表写入不合法值并验证实际 CHECK 约束。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        invalid: 仅改动一个固定合成字段的测试 SQL 片段。

    Returns:
        无。

    Raises:
        AssertionError: 物理 CHECK 未拒绝不合法行或回滚后原回执不可读。
    """

    with original_pg.connect() as operator, operator.begin() as transaction:
        lock = acquire_migration_lock(operator)
        identity = provision_migration_authority_carrier(operator, lock)
        with pytest.raises(IntegrityError) as rejected, operator.begin_nested():
            operator.exec_driver_sql(f"UPDATE {_CARRIER} SET {invalid}")
        assert isinstance(rejected.value.orig, CheckViolation)
        read_migration_authority_carrier(operator, lock, identity)
        transaction.rollback()
