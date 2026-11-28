"""在隔离 PG16 核对原 Main 0008 平台表与行类型集合。"""

import pytest
from sqlalchemy import Engine

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_baseline_relations import read_f0_baseline_relations
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import query_all
from tests.integration.investment.test_b0_f0_predecessor_lineage import original_pg as original_pg

pytestmark = pytest.mark.integration

_TABLES = (
    "agent_run_correlations", "api_tokens", "candidate_intake_receipts", "claim_conflicts", "claim_versions",
    "claims", "companies", "evidence_links", "facts", "job_attempt_receipts", "job_attempts", "job_definitions",
    "job_events", "job_leases", "job_runs", "job_schedule_occurrences", "job_schedules", "organizations",
    "permissions", "research_bundle_locators", "research_candidates", "role_permissions", "roles", "securities",
    "source_definitions", "source_health_alert_outbox", "source_health_snapshots", "source_health_states",
    "source_subscriptions", "source_sync_operations", "source_sync_runs", "user_roles", "users",
    "workspace_import_markers",
)
_PUBLIC = {"companies", "securities", "source_definitions"}
_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_MUTATE_INTERNAL_TRIGGER = """DO $$
DECLARE trigger_name name;
BEGIN
    SELECT tr.tgname INTO STRICT trigger_name
    FROM pg_catalog.pg_trigger AS tr
    JOIN pg_catalog.pg_constraint AS k ON k.oid = tr.tgconstraint
    JOIN pg_catalog.pg_proc AS p ON p.oid = tr.tgfoid
    WHERE k.conname = 'fk_candidate_intake_receipts_security'
      AND tr.tgrelid = 'dayu_platform.candidate_intake_receipts'::regclass
      AND p.proname = 'RI_FKey_check_ins';
    EXECUTE '{before}' || pg_catalog.quote_ident(trigger_name) || '{after}';
END;
$$"""


def test_baseline_relation_population_binds_actual_table_and_rowtype_oids(original_pg: Engine) -> None:
    """确认 34 张固定名称的表、精确 RLS 以及本库实际 OID。

    Args:
        original_pg: 处于原 Main 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 关系集合、角色、RLS 或目录身份不同。
    """

    with original_pg.connect() as connection, connection.begin():
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("CREATE TEMP TABLE fixture_namespace_anchor (value integer)")
        connection.exec_driver_sql("CREATE TYPE pg_temp.jsonb AS (value integer)")
        connection.exec_driver_sql("SET LOCAL search_path = public, pg_catalog")
        baseline = read_f0_baseline(connection, witness)
        assert connection.exec_driver_sql("SHOW search_path").scalar_one() == "public, pg_catalog"
        tables = baseline.relations
        assert len(baseline.sources) == 8
        assert baseline.sources[0].down_revision is None
        assert tuple(item.down_revision for item in baseline.sources[1:]) == tuple(
            item.revision for item in baseline.sources[:-1]
        )
        assert baseline.sources[-1].revision == "0008_candidate_intake"
        assert tuple(table.name for table in tables) == _TABLES
        assert len({table.relation_oid for table in tables}) == len(tables) == 34
        assert len({table.rowtype_oid for table in tables}) == len(tables)
        assert {table.name for table in tables if not table.rls_enabled and not table.rls_forced} == _PUBLIC
        assert sum(table.rls_enabled and table.rls_forced for table in tables) == 31
        assert sum(len(table.columns) for table in tables) == 475
        assert sum(len(table.constraints) for table in tables) == 395
        assert sum(len(table.indexes) for table in tables) == 137
        assert len({key.oid for table in tables for key in table.constraints}) == 395
        assert len({index.oid for table in tables for index in table.indexes}) == 137
        assert len({oid for table in tables for key in table.constraints for oid in key.ri_trigger_oids}) == 352
        assert sum(len(table.policies) for table in tables) == 31
        assert len({policy.role_oid for table in tables for policy in table.policies}) == 1
        assert len({trigger.oid for table in tables for trigger in table.triggers}) == 25
        assert len({routine.oid for routine in baseline.routines}) == 24
        schema = baseline.schema_acl
        assert schema.oid == connection.exec_driver_sql("SELECT 'dayu_platform'::regnamespace::oid").scalar_one()
        assert {(grant.grantee_oid, grant.privilege) for grant in schema.grants} == {
            (schema.owner_oid, "USAGE"), (schema.owner_oid, "CREATE"),
            (schema.app_oid, "USAGE"), (schema.audit_oid, "USAGE"),
        }
        assert len({schema.owner_oid, schema.app_oid, schema.audit_oid}) == 3
        assert query_all(connection, """
            SELECT p.oid::pg_catalog.int8, p.proowner::pg_catalog.int8, p.proacl::pg_catalog.text
            FROM pg_catalog.pg_proc AS p
            WHERE p.pronamespace = 'dayu_platform'::pg_catalog.regnamespace
            ORDER BY p.oid
        """) == sorted((row.oid, row.owner_oid, row.raw_acl) for row in baseline.routines)
        assert query_all(connection, """
            SELECT p.oid::pg_catalog.int8, g.grantor::pg_catalog.int8, g.grantee::pg_catalog.int8,
                g.privilege_type, g.is_grantable
            FROM pg_catalog.pg_proc AS p CROSS JOIN LATERAL
                pg_catalog.aclexplode(coalesce(p.proacl, pg_catalog.acldefault('f', p.proowner))) AS g
            WHERE p.pronamespace = 'dayu_platform'::pg_catalog.regnamespace
            ORDER BY p.oid, g.grantee
        """) == sorted(
            (row.oid, grant.grantor_oid, grant.grantee_oid, grant.privilege, grant.grantable)
            for row in baseline.routines for grant in row.effective_grants
        )
        assert any(row.default_acl and row.raw_acl is None and row.effective_grants[0].grantee_oid == 0
                   for row in baseline.routines)
        assert sum(len(table.acl.grants) for table in tables) == 351
        assert sum(len(table.acl.columns) for table in tables) == 74
        assert all(
            len(column.grants) == 1
            and (column.grants[0].grantor_oid, column.grants[0].grantee_oid, column.grants[0].privilege)
            == (schema.owner_oid, schema.app_oid, "UPDATE")
            for table in tables for column in table.acl.columns
        )
        assert (schema.raw_acl, schema.default_acls_absent) == query_all(connection, """
            SELECT n.nspacl::pg_catalog.text, NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_default_acl AS d
                WHERE d.defaclnamespace = n.oid
                   OR (d.defaclnamespace = 0 AND d.defaclrole = n.nspowner)
            )
            FROM pg_catalog.pg_namespace AS n WHERE n.oid = 'dayu_platform'::pg_catalog.regnamespace
        """)[0]
        assert query_all(connection, """
            SELECT c.oid::pg_catalog.int8, c.relacl::pg_catalog.text,
                a.attnum, a.attname::pg_catalog.text, a.attacl::pg_catalog.text
            FROM pg_catalog.pg_class AS c
            JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid
            WHERE c.relnamespace = 'dayu_platform'::pg_catalog.regnamespace AND c.relkind = 'r' AND a.attnum > 0
            ORDER BY c.relname COLLATE pg_catalog."C", a.attnum
        """) == [
            (table.relation_oid, table.acl.raw_acl, column.number, column.name, column.raw_acl)
            for table in tables for column in table.acl.attribute_acls
        ]
        assert sum(column.raw_acl is None for table in tables for column in table.acl.attribute_acls) == 401
        securities = next(table for table in tables if table.name == "securities")
        candidate = next(table for table in tables if table.name == "candidate_intake_receipts")
        security_key = next(key for key in candidate.constraints if key.name == "fk_candidate_intake_receipts_security")
        assert security_key.referenced_relation_oid == securities.relation_oid
        assert security_key.index_oid == next(
            index.oid for index in securities.indexes if index.name == "uq_securities_company_id_id_ticker"
        )
        assert [(column.number, column.name) for table in tables if table.name == "job_runs"
                for column in table.columns[-3:]] == [
            (20, "original_available_at"), (21, "request_payload_schema_name"),
            (22, "request_payload_schema_version"),
        ]
        assert query_all(connection, """
            SELECT c.relname::text, c.oid::bigint, t.oid::bigint, c.relowner::bigint, c.relrowsecurity,
                   c.relforcerowsecurity, t.typrelid = c.oid, t.typowner = c.relowner, t.typname = c.relname
            FROM pg_catalog.pg_type AS t JOIN pg_catalog.pg_class AS c ON t.typrelid = c.oid
            WHERE t.typnamespace = 'dayu_platform'::regnamespace AND t.typtype = 'c'
            ORDER BY t.typname COLLATE pg_catalog."C"
        """) == [
            (table.name, table.relation_oid, table.rowtype_oid, table.owner_oid, table.rls_enabled, table.rls_forced,
             True, True, True)
            for table in tables
        ]


def test_baseline_retains_native_acl_order_separately_from_grant_meaning(original_pg: Engine) -> None:
    """参数为独占原 0008。核对重排 ACL 后的原始字节与权限，失配时抛断言。"""
    with original_pg.connect() as connection, connection.begin() as transaction:
        witness = acquire_migration_lock(connection)
        before = next(table for table in read_f0_baseline(connection, witness).relations
                      if table.name == "candidate_intake_receipts")
        connection.exec_driver_sql(
            "REVOKE SELECT, INSERT ON TABLE dayu_platform.candidate_intake_receipts FROM dayu_platform_app",
        )
        connection.exec_driver_sql(
            "GRANT SELECT, INSERT ON TABLE dayu_platform.candidate_intake_receipts TO dayu_platform_app",
        )
        after = next(table for table in read_f0_baseline(connection, witness).relations
                     if table.relation_oid == before.relation_oid)
        assert before.acl.grants == after.acl.grants and before.acl.columns == after.acl.columns
        assert before.acl.raw_acl != after.acl.raw_acl
        assert after.acl.raw_acl == connection.exec_driver_sql("""
            SELECT relacl::pg_catalog.text FROM pg_catalog.pg_class
            WHERE oid = 'dayu_platform.candidate_intake_receipts'::pg_catalog.regclass
        """).scalar_one()
        transaction.rollback()


def test_baseline_version_header_binds_native_catalog_and_head(original_pg: Engine) -> None:
    """核对 original_pg 的技术版本表、原 ACL 及 head 的完整实际身份。

    Returns:
        无。

    Raises:
        AssertionError: 物理目录、唯一版本行或原 owner 权限与返回证据不符。
    """
    with original_pg.begin() as connection:
        witness = acquire_migration_lock(connection)
        baseline = read_f0_baseline(connection, witness)
        version = baseline.version
        assert query_all(connection, """
            SELECT n.oid, n.nspowner, n.nspacl::text, c.oid, c.reltype, c.relowner, v.version_num, a.attnum,
                   a.atttypid, a.atttypmod, a.attcollation, a.attnotnull, k.oid, k.conindid,
                   c.relacl::text, a.attacl::text
            FROM ONLY public.alembic_version AS v
            JOIN pg_catalog.pg_class AS c ON c.oid = v.tableoid
            JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
            JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid AND a.attnum = 1
            JOIN pg_catalog.pg_constraint AS k ON k.conrelid = c.oid AND k.contype = 'p'
        """) == [(
            version.schema_oid, version.schema_owner_oid, version.schema_raw_acl,
            version.relation_oid, version.rowtype_oid, version.owner_oid, version.head,
            version.column.number, version.column.type_oid, version.column.type_modifier,
            version.column.collation_oid, version.column.not_null, version.primary_key.oid,
            version.primary_index.oid, version.acl.raw_acl, version.acl.attribute_acls[0].raw_acl,
        )]
        assert version.head == "0008_candidate_intake"
        assert version.column.formatted_type == "character varying(32)"
        assert version.column.default_sql is None
        assert version.primary_key.name == version.primary_index.name == "alembic_version_pkc"
        assert version.primary_key.index_oid == version.primary_index.oid
        assert version.acl.raw_acl is None and version.acl.attribute_acls[0].raw_acl is None
        assert version.acl.columns == ()
        assert query_all(connection, """
            SELECT g.grantor, g.grantee, g.privilege_type, g.is_grantable
            FROM pg_catalog.pg_class AS c CROSS JOIN LATERAL
                pg_catalog.aclexplode(coalesce(c.relacl, pg_catalog.acldefault('r', c.relowner))) AS g
            WHERE c.oid = 'public.alembic_version'::pg_catalog.regclass
            ORDER BY g.grantee, g.privilege_type COLLATE pg_catalog."C"
        """) == [
            (grant.grantor_oid, grant.grantee_oid, grant.privilege, grant.grantable)
            for grant in version.acl.grants
        ]
        assert len(baseline.relations) == 34


def test_baseline_version_header_retains_existing_public_schema_acl(original_pg: Engine) -> None:
    """确认 original_pg 的现有 public schema 授权原值独立保留。

    Returns:
        无。

    Raises:
        AssertionError: 版本表的身份或命名空间原始 ACL 与目录不符。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        witness = acquire_migration_lock(connection)
        before = read_f0_baseline_relations(connection, witness).version
        connection.exec_driver_sql("GRANT CREATE ON SCHEMA public TO dayu_platform_audit")
        after = read_f0_baseline_relations(connection, witness).version
        assert after.schema_raw_acl != before.schema_raw_acl
        assert after.schema_raw_acl == connection.exec_driver_sql("""
            SELECT nspacl::text FROM pg_catalog.pg_namespace WHERE oid = 'public'::pg_catalog.regnamespace
        """).scalar_one()
        assert (after.schema_oid, after.schema_owner_oid, after.relation_oid, after.acl) == (
            before.schema_oid, before.schema_owner_oid, before.relation_oid, before.acl,
        )
        transaction.rollback()


@pytest.mark.parametrize("statements", (
    pytest.param(("CREATE TABLE dayu_platform.unexpected (id int)",), id="extra-table"),
    pytest.param(("DROP TABLE dayu_platform.candidate_intake_receipts",), id="missing-table"),
    pytest.param((
        "DROP TABLE dayu_platform.candidate_intake_receipts",
        "CREATE VIEW dayu_platform.candidate_intake_receipts AS SELECT 1 AS id",
    ), id="same-name-view"),
    pytest.param((
        "DROP TABLE dayu_platform.candidate_intake_receipts",
        "CREATE UNLOGGED TABLE dayu_platform.candidate_intake_receipts (id int)",
        "ALTER TABLE dayu_platform.candidate_intake_receipts ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE dayu_platform.candidate_intake_receipts FORCE ROW LEVEL SECURITY",
    ), id="same-name-unlogged"),
    pytest.param(("CREATE SEQUENCE dayu_platform.unexpected",), id="extra-sequence"),
    pytest.param(("ALTER TABLE dayu_platform.organizations NO FORCE ROW LEVEL SECURITY",), id="private-no-force"),
    pytest.param(("ALTER TABLE dayu_platform.companies ENABLE ROW LEVEL SECURITY",), id="public-rls-enabled"),
    pytest.param(("ALTER TABLE dayu_platform.candidate_intake_receipts OWNER TO dayu_platform_audit",), id="owner"),
    pytest.param(("UPDATE public.alembic_version SET version_num = '0007_strict_evidence'",), id="head"),
    pytest.param(("INSERT INTO public.alembic_version VALUES ('0007_strict_evidence')",), id="two-heads"),
    pytest.param(("DELETE FROM public.alembic_version",), id="version-empty"),
    pytest.param((
        "ALTER TABLE public.alembic_version ALTER COLUMN version_num TYPE varchar(64)",
    ), id="version-typmod"),
    pytest.param((
        "ALTER TABLE public.alembic_version ALTER COLUMN version_num TYPE integer USING 1",
    ), id="version-type"),
    pytest.param(("ALTER TABLE public.alembic_version RENAME COLUMN version_num TO other",), id="version-column"),
    pytest.param((
        "ALTER TABLE public.alembic_version ADD COLUMN other text",
        "ALTER TABLE public.alembic_version DROP COLUMN other",
    ), id="version-dropped-slot"),
    pytest.param(("ALTER TABLE public.alembic_version DROP CONSTRAINT alembic_version_pkc",), id="version-no-pk"),
    pytest.param((
        "ALTER TABLE public.alembic_version RENAME CONSTRAINT alembic_version_pkc TO other",
    ), id="version-pk-name"),
    pytest.param((
        "CREATE INDEX extra_version ON public.alembic_version (version_num)",
    ), id="version-extra-index"),
    pytest.param((
        "ALTER INDEX public.alembic_version_pkc SET (fillfactor = 80)",
    ), id="version-index-options"),
    pytest.param((
        "GRANT SELECT ON public.alembic_version TO PUBLIC",
    ), id="version-table-acl"),
    pytest.param((
        "GRANT SELECT (version_num) ON public.alembic_version TO PUBLIC",
    ), id="version-column-acl"),
    pytest.param((
        "ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY",
    ), id="version-rls"),
    pytest.param((
        "CREATE POLICY extra_version ON public.alembic_version USING (true)",
    ), id="version-policy"),
    pytest.param((
        "CREATE FUNCTION public.version_trigger() RETURNS trigger LANGUAGE plpgsql "
        "AS 'BEGIN RETURN NEW; END;'",
        "CREATE TRIGGER version_trigger BEFORE INSERT ON public.alembic_version "
        "FOR EACH ROW EXECUTE FUNCTION public.version_trigger()",
    ), id="version-trigger"),
    pytest.param(("ALTER TABLE dayu_platform.organizations ADD COLUMN unexpected text",), id="extra-column"),
    pytest.param((
        "ALTER TABLE dayu_platform.organizations ADD COLUMN unexpected text",
        "ALTER TABLE dayu_platform.organizations DROP COLUMN unexpected",
    ), id="unproved-dropped-slot"),
    pytest.param((
        "ALTER TABLE dayu_platform.organizations ALTER COLUMN display_name DROP NOT NULL",
    ), id="nullability"),
    pytest.param((
        "ALTER TABLE dayu_platform.organizations ALTER COLUMN version SET DEFAULT 2",
    ), id="default"),
    pytest.param((
        "CREATE FUNCTION public.transaction_timestamp() RETURNS timestamptz "
        "LANGUAGE sql AS 'SELECT pg_catalog.transaction_timestamp()'",
        "ALTER TABLE dayu_platform.organizations ALTER COLUMN created_at SET DEFAULT public.transaction_timestamp()",
        "SET LOCAL search_path = public, pg_catalog",
    ), id="same-name-default-function"),
    pytest.param((
        "ALTER TABLE dayu_platform.companies ALTER COLUMN country_code TYPE character varying(3)",
    ), id="typmod"),
    pytest.param((
        'ALTER TABLE dayu_platform.companies ALTER COLUMN legal_name TYPE text COLLATE "C"',
    ), id="collation"),
    pytest.param((
        "ALTER TABLE dayu_platform.companies ALTER COLUMN legal_name SET STORAGE PLAIN",
    ), id="storage"),
    pytest.param((
        "ALTER TABLE dayu_platform.candidate_intake_receipts DROP CONSTRAINT ck_candidate_intake_receipts_raw_bytes",
        "ALTER TABLE dayu_platform.candidate_intake_receipts "
        "ADD CONSTRAINT ck_candidate_intake_receipts_raw_bytes CHECK (raw_bytes >= 1)",
    ), id="check-expression"),
    pytest.param((
        "ALTER TABLE dayu_platform.candidate_intake_receipts DROP CONSTRAINT fk_candidate_intake_receipts_security",
        "ALTER TABLE dayu_platform.candidate_intake_receipts ADD CONSTRAINT fk_candidate_intake_receipts_security "
        "FOREIGN KEY (company_id, security_id, security_ticker) "
        "REFERENCES dayu_platform.securities (company_id, id, ticker) ON DELETE CASCADE",
    ), id="fk-delete-action"),
    pytest.param((
        "CREATE INDEX pk_unexpected ON dayu_platform.companies (legal_name)",
    ), id="extra-index"),
    pytest.param((
        "DROP INDEX dayu_platform.uq_evidence_links_fact_target",
        "CREATE UNIQUE INDEX uq_evidence_links_fact_target ON dayu_platform.evidence_links "
        "(tenant_id, claim_version_id, relation, fact_id)",
    ), id="partial-index-predicate"),
    pytest.param((
        "ALTER INDEX dayu_platform.pk_companies SET (fillfactor = 75)",
    ), id="index-storage-option"),
    pytest.param((
        _MUTATE_INTERNAL_TRIGGER.format(
            before="ALTER TABLE dayu_platform.candidate_intake_receipts DISABLE TRIGGER ", after="",
        ),
    ), id="internal-fk-trigger-disabled"),
    pytest.param((
        _MUTATE_INTERNAL_TRIGGER.format(
            before="ALTER TRIGGER ", after=" ON dayu_platform.candidate_intake_receipts RENAME TO unexpected_ri",
        ),
    ), id="internal-fk-trigger-renamed"),
    pytest.param((
        "ALTER POLICY tenant_isolation ON dayu_platform.organizations TO dayu_platform_audit",
    ), id="policy-role"),
    pytest.param((
        "GRANT CREATE ON SCHEMA dayu_platform TO dayu_platform_app",
    ), id="schema-create-grant"),
    pytest.param((
        "GRANT USAGE ON SCHEMA dayu_platform TO PUBLIC",
    ), id="schema-public-grant"),
    pytest.param((
        "GRANT UPDATE ON dayu_platform.agent_run_correlations TO dayu_platform_app",
    ), id="extra-table-grant"),
    pytest.param((
        "REVOKE SELECT ON dayu_platform.candidate_intake_receipts FROM dayu_platform_audit",
    ), id="missing-audit-grant"),
    pytest.param((
        "GRANT SELECT ON dayu_platform.candidate_intake_receipts TO dayu_platform_audit WITH GRANT OPTION",
    ), id="grant-option"),
    pytest.param((
        "GRANT UPDATE (raw_sha256) ON dayu_platform.candidate_intake_receipts TO dayu_platform_app",
    ), id="extra-column-grant"),
    pytest.param((
        "REVOKE UPDATE (observed_at) ON dayu_platform.agent_run_correlations FROM dayu_platform_app",
    ), id="missing-column-grant"),
    pytest.param((
        "ALTER DEFAULT PRIVILEGES IN SCHEMA dayu_platform GRANT INSERT ON TABLES TO dayu_platform_audit",
    ), id="schema-default-acl"),
    pytest.param((
        "ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO dayu_platform_app",
    ), id="bootstrap-global-default-acl"),
    pytest.param((
        "ALTER ROLE dayu_platform_app BYPASSRLS",
    ), id="app-bypass"),
    pytest.param((
        "ALTER ROLE dayu_platform_audit NOINHERIT",
    ), id="audit-inherit"),
    pytest.param((
        "ALTER ROLE dayu_platform_app SET search_path = pg_catalog",
    ), id="role-global-config"),
    pytest.param((
        "ALTER ROLE dayu_platform_audit IN DATABASE postgres SET search_path = pg_catalog",
    ), id="role-database-config"),
    pytest.param((
        "CREATE ROLE external_fixture NOLOGIN",
        "GRANT external_fixture TO dayu_platform_app",
    ), id="outgoing-role-membership"),
    pytest.param((
        "CREATE ROLE external_fixture NOLOGIN",
        "GRANT dayu_platform_audit TO external_fixture",
    ), id="incoming-role-membership"),
    pytest.param((
        "ALTER POLICY tenant_isolation ON dayu_platform.organizations USING (true)",
    ), id="policy-expression"),
    pytest.param((
        "CREATE POLICY unexpected ON dayu_platform.companies USING (true)",
    ), id="public-policy-added"),
    pytest.param((
        "ALTER TABLE dayu_platform.job_leases DISABLE TRIGGER job_leases_single_release_trigger",
    ), id="explicit-trigger-disabled"),
    pytest.param((
        "ALTER FUNCTION dayu_platform.job_leases_single_release() SET search_path = pg_catalog",
    ), id="routine-config"),
    pytest.param((
        "GRANT EXECUTE ON FUNCTION dayu_platform.guard_evidence_append_only() TO PUBLIC",
    ), id="routine-acl"),
    pytest.param((
        "ALTER FUNCTION dayu_platform.guard_evidence_append_only() OWNER TO dayu_platform_audit",
    ), id="routine-owner"),
    pytest.param((
        "CREATE OR REPLACE FUNCTION dayu_platform.job_leases_single_release() RETURNS trigger "
        "LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END;'",
    ), id="routine-body"),
    pytest.param((
        "ALTER TABLE dayu_platform.organizations RENAME TO previous_organizations",
        """CREATE TABLE dayu_platform.organizations (
               id uuid NOT NULL, slug text NOT NULL, display_name text NOT NULL, status text NOT NULL,
               created_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
               updated_at timestamptz NOT NULL DEFAULT transaction_timestamp()
           )""",
        """INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
           VALUES ('b65727fd-5970-45de-8c0f-b170cf51a9b4', 'fixture', 'Fixture', 'active')""",
        "ALTER TABLE dayu_platform.organizations ADD COLUMN version integer NOT NULL DEFAULT 2",
        "ALTER TABLE dayu_platform.organizations ALTER COLUMN version SET DEFAULT 1",
        "ALTER TABLE dayu_platform.organizations ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE dayu_platform.organizations FORCE ROW LEVEL SECURITY",
        "ALTER TABLE dayu_platform.previous_organizations SET SCHEMA public",
    ), id="fast-default-historical-value"),
))
def test_baseline_relation_population_rejects_drift(original_pg: Engine, statements: tuple[str, ...]) -> None:
    """对单项合成目录或版本偏离返回固定拒绝。

    Args:
        original_pg: 处于原 Main 0008 的独占 PostgreSQL engine。
        statements: 在当前测试事务内制造偏离的固定 SQL。

    Returns:
        无。

    Raises:
        AssertionError: 漂移被接受或诊断错误。
    """

    with original_pg.connect() as connection, connection.begin() as transaction:
        witness = acquire_migration_lock(connection)
        for statement in statements:
            connection.exec_driver_sql(statement)
        with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
            read_f0_baseline_relations(connection, witness)
        transaction.rollback()


def test_baseline_relation_population_rejects_other_transaction_witness(original_pg: Engine) -> None:
    """在物理连接复用时拒绝上一根事务的迁移锁见证。

    Args:
        original_pg: 处于原 Main 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 旧事务见证被接受或诊断错误。
    """

    with original_pg.connect() as connection:
        with connection.begin():
            old = acquire_migration_lock(connection)
        with connection.begin():
            current = acquire_migration_lock(connection)
            assert old.top_xid8 != current.top_xid8
            with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_LOCK_IDENTITY_INVALID$"):
                read_f0_baseline_relations(connection, old)
