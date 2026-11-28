"""独占 PG16.14 的十六目录双视图与精确差量对抗；两参考顺序复现，目标独立，用完清理。"""

from collections.abc import Iterator
from dataclasses import dataclass
import json
from contextlib import contextmanager

import pytest
from sqlalchemy import Connection, Engine, create_engine

from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from dayu.investment.storage.q60_formal.catalog import CATALOG_GROUPS, capture_catalog
from dayu.investment.storage.q60_formal.identity import (
    CatalogError, CatalogSnapshot, ExpectedCatalog, build_reference_candidate, canonical, record,
    compare_catalogs, load_expected, verify_catalogs,
)
from tests.integration.investment.conftest import _cleanup_cluster, _start_cluster, POSTGRES_16_14_IMAGE

pytestmark = pytest.mark.integration
_SOURCE_SHA = "6" * 64
_BASE = """CREATE SCHEMA q60_base;
CREATE ROLE q60_reader;
CREATE ROLE q60_member;
CREATE ROLE q60_owner;
CREATE TABLE q60_base.old_table(id integer PRIMARY KEY, payload text, parent integer REFERENCES q60_base.old_table(id));
CREATE FUNCTION q60_base.external_target(x integer) RETURNS integer LANGUAGE sql IMMUTABLE AS $$ SELECT x $$;
"""
_INSTALL = """CREATE TABLE q60_base.installed (
 id serial PRIMARY KEY, parent integer REFERENCES q60_base.old_table(id),
 body text, amount integer DEFAULT 42 CHECK (amount>0));
CREATE TYPE q60_base.result AS (id integer, body text);
CREATE FUNCTION q60_base.calculate(x integer) RETURNS integer LANGUAGE sql AS $$ SELECT x $$;
CREATE FUNCTION q60_base.calculate(x text) RETURNS text LANGUAGE sql AS $$ SELECT x $$;
GRANT SELECT ON q60_base.installed TO q60_reader;
ALTER EXTENSION plpgsql ADD FUNCTION q60_base.calculate(integer);
CREATE VIEW q60_base.summary AS SELECT i.id, p.payload FROM q60_base.installed i
 LEFT JOIN q60_base.old_table p ON p.id=i.parent WHERE i.amount>0;
CREATE POLICY reader_policy ON q60_base.installed TO q60_reader USING (amount>0);
ALTER TABLE q60_base.installed ENABLE ROW LEVEL SECURITY;
"""


@dataclass(frozen=True)
class _Case:
    """独立封存候选和两个参考完整快照，供目标逐项比较。"""

    expected: ExpectedCatalog
    before: CatalogSnapshot
    after: CatalogSnapshot


@contextmanager
def _engine() -> Iterator[Engine]:
    """参数无；产出空白独占 PG16.14；启动/版本/清理失败传播，不使用其它会话容器。"""
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
            connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
            connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()")
            # 实例刚启动且无其它会话/业务；采集前验证部署窗口要求。
            assert connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one() == 0
        yield engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def _capture(connection: Connection, witness: MigrationLockWitness, source: str = "target") -> CatalogSnapshot:
    """参数为当前根和来源；返回持原锁快照；来源非法、版本/目录错误传播。"""
    assert source in ("reference", "target")
    return capture_catalog(connection, witness,
                           source="reference" if source == "reference" else "target",
                           binary_identity=POSTGRES_16_14_IMAGE)


def _reference(burn: int) -> tuple[CatalogSnapshot, CatalogSnapshot]:
    """参数为参考前的 OID 扰动次数；返回原安装前后快照；目录差异或清理错误传播。"""
    with _engine() as engine:
        with engine.begin() as connection:
            for _ in range(burn):
                connection.exec_driver_sql("CREATE SCHEMA burn; DROP SCHEMA burn")
            connection.exec_driver_sql(_BASE)
        with engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            before = _capture(connection, witness, "reference")
            connection.exec_driver_sql(_INSTALL)
            after = _capture(connection, witness, "reference")
            connection.rollback()
        return before, after
    raise AssertionError("参考实例未产出")


@pytest.fixture(scope="module")
def reference(tmp_path_factory: pytest.TempPathFactory) -> _Case:
    """参数为临时路径工厂；返回两独立参考封存候选；交叉复现/读回不符抛异常。"""
    before, after = _reference(0)
    other_before, other_after = _reference(7)
    external = tuple((row.catalog, row.identity) for row in before.logical
                     if row.catalog == "pg_proc" and "external_target" in row.identity)
    assert len(external) == 1
    candidate = build_reference_candidate(before, after, other_before, other_after,
                                          source_sha256=_SOURCE_SHA, external=external)
    path = tmp_path_factory.mktemp("q60-catalog-seal") / "candidate.json"
    candidate.seal(path)
    for name, snapshot in (("reference-before", before), ("reference-after", after),
                            ("replay-before", other_before), ("replay-after", other_after)):
        # 四份原行/逻辑投影/OID 表均落盘；候选固定摘要保留对应交叉校验账。
        with (path.parent / (name + ".json")).open("x", encoding="utf-8") as stream:
            stream.write(canonical(snapshot.document()))
    assert load_expected(path, candidate.sha256) == candidate
    assert before.raw_sha256 != other_before.raw_sha256
    assert before.logical_sha256 == other_before.logical_sha256
    return _Case(candidate, before, after)


@pytest.fixture(scope="module")
def target(reference: _Case) -> Iterator[Engine]:
    """参数为已独立封存参考；产出第三实例；初始化/清理失败传播。"""
    del reference
    with _engine() as engine:
        with engine.begin() as connection:
            for _ in range(19):
                connection.exec_driver_sql("CREATE SCHEMA burn; DROP SCHEMA burn")
            connection.exec_driver_sql(_BASE)
        yield engine


def test_clean_exact_install_and_raw_rollback(target: Engine, reference: _Case) -> None:
    """参数为目标和独立候选；返回无；隐式对象、N/D 或回滚 Craw 不符抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = _capture(connection, witness)
        connection.exec_driver_sql(_INSTALL)
        after = _capture(connection, witness)
        delta = verify_catalogs(before, after, reference.expected, source_sha256=_SOURCE_SHA)
        assert {row.catalog for row in delta.added} >= {"pg_type", "pg_class", "pg_constraint", "pg_index", "pg_proc", "pg_attribute", "effective_acl"}
        assert delta.dependencies_added and not delta.dependencies_removed and not delta.changed and not delta.removed
        assert any("toast-index" in row.identity for row in delta.added)
        assert any("rowtype" in row.identity for row in delta.added)
        assert any("array" in row.identity for row in delta.added)
        connection.rollback()
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        restored = _capture(connection, witness)
        assert restored.raw == before.raw
        assert len(CATALOG_GROUPS) == 16


_ADVERSARIES = (
    "CREATE TABLE q60_base.extra(id integer)",
    "DROP TABLE q60_base.installed CASCADE",
    "CREATE INDEX extra_implicit_index ON q60_base.installed(body)",
    "ALTER TABLE q60_base.installed ADD CONSTRAINT extra_unique UNIQUE(body)",
    "CREATE TYPE q60_base.extra_row AS (x integer)",
    "GRANT q60_reader TO q60_member WITH ADMIN TRUE",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA q60_base GRANT SELECT ON TABLES TO q60_reader",
    "ALTER EXTENSION plpgsql ADD FUNCTION q60_base.external_target(integer)",
    "ALTER EXTENSION plpgsql DROP FUNCTION q60_base.calculate(integer)",
    "ALTER FUNCTION q60_base.calculate(text) DEPENDS ON EXTENSION plpgsql",
    "ALTER TABLE q60_base.installed OWNER TO q60_owner",
    "GRANT UPDATE ON q60_base.installed TO q60_reader WITH GRANT OPTION",
    "REVOKE SELECT ON q60_base.installed FROM q60_reader",
    "ALTER TABLE q60_base.old_table ADD COLUMN unexpected integer",
    "ALTER TABLE q60_base.old_table OWNER TO q60_owner",
    "GRANT UPDATE(payload) ON q60_base.old_table TO PUBLIC",
    "ALTER FUNCTION q60_base.external_target(integer) COST 123",
    "ALTER TABLE q60_base.installed DROP CONSTRAINT installed_parent_fkey",
    "ALTER TABLE q60_base.installed ADD CONSTRAINT extra_fk FOREIGN KEY(id) REFERENCES q60_base.old_table(id)",
    "ALTER ROLE q60_reader BYPASSRLS",
    "CREATE ROLE extra_role",
    "ALTER FUNCTION q60_base.calculate(integer) SET search_path TO pg_catalog",
    "CREATE FUNCTION q60_base.calculate(x bigint) RETURNS bigint LANGUAGE sql AS $$ SELECT x $$",
    "ALTER TABLE q60_base.installed ALTER COLUMN amount SET DEFAULT 43",
    "ALTER TABLE q60_base.installed ALTER COLUMN body TYPE varchar(40)",
    "COMMENT ON TABLE q60_base.old_table IS 'unexpected'",
)


@pytest.mark.parametrize("mutation", _ADVERSARIES)
def test_catalog_mutations_are_rejected_and_root_restored(target: Engine, reference: _Case, mutation: str) -> None:
    """参数为第三实例、封存候选和单个反例；返回无；任何变异被放行或整根原行恢复失败抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = _capture(connection, witness)
        connection.exec_driver_sql(_INSTALL)
        connection.exec_driver_sql(mutation)
        after = _capture(connection, witness)
        with pytest.raises(CatalogError, match="Q60_CATALOG_"):
            verify_catalogs(before, after, reference.expected, source_sha256=_SOURCE_SHA)
        connection.rollback()
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        assert _capture(connection, witness).raw == before.raw


@pytest.mark.parametrize("stage", ("before", "after"))
def test_external_precondition_drift_is_rejected(target: Engine, reference: _Case, stage: str) -> None:
    """参数为实例、候选和 E 变异时点；返回无；错误外部前置未拒绝抛断言，根自动回滚。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        if stage == "before":
            connection.exec_driver_sql("ALTER FUNCTION q60_base.external_target(integer) COST 123")
        before = _capture(connection, witness)
        connection.exec_driver_sql(_INSTALL)
        if stage == "after":
            connection.exec_driver_sql("ALTER FUNCTION q60_base.external_target(integer) COST 123")
        after = _capture(connection, witness)
        with pytest.raises(CatalogError):
            verify_catalogs(before, after, reference.expected, source_sha256=_SOURCE_SHA)
        connection.rollback()


def test_membership_attributes_and_default_acl_have_full_rows(target: Engine) -> None:
    """参数为目标；返回无；PG16 成员 admin/inherit/set、默认 ACL 与 grantor 采集缺失抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("GRANT q60_reader TO q60_member WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
        connection.exec_driver_sql("ALTER DEFAULT PRIVILEGES IN SCHEMA q60_base GRANT SELECT ON TABLES TO q60_reader")
        snapshot = _capture(connection, witness)
        member = next(row for row in snapshot.raw if row.catalog == "pg_auth_members" and '"admin_option":true' in row.value)
        assert '"admin_option":true' in member.value
        assert '"inherit_option":false' in member.value and '"set_option":false' in member.value
        assert '"grantor":' in member.value
        assert any(row.catalog == "pg_default_acl" for row in snapshot.raw)
        assert all("rolpassword" not in record(json.loads(row.value)) for row in snapshot.raw if row.catalog == "pg_roles")
        connection.rollback()


def test_unknown_node_and_sensitive_object_fail_closed(target: Engine) -> None:
    """参数为目标；返回无；未知 XMLEXPR 树、外部 server 非空未预检拒绝抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("CREATE VIEW q60_base.v AS SELECT XMLPARSE(DOCUMENT '<a/>') AS value")
        with pytest.raises(CatalogError, match="UNKNOWN_NODE:XMLEXPR"):
            _capture(connection, witness)
        connection.rollback()
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("CREATE FOREIGN DATA WRAPPER q60_fdw; CREATE SERVER q60_server FOREIGN DATA WRAPPER q60_fdw")
        with pytest.raises(CatalogError, match="UNSUPPORTED_NONEMPTY:pg_foreign_data_wrapper"):
            _capture(connection, witness)
        connection.rollback()


def test_stale_witness_and_repeatable_read_rejected(target: Engine) -> None:
    """参数为目标；返回无；旧根见证及旧快照隔离未拒绝抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
    with target.begin() as connection:
        with pytest.raises(Exception, match="MIGRATION_LOCK"):
            capture_catalog(connection, witness, source="target", binary_identity=POSTGRES_16_14_IMAGE)
    with target.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            witness = acquire_migration_lock(connection)
            with pytest.raises(CatalogError, match="STALE_SNAPSHOT"):
                _capture(connection, witness)


@pytest.mark.parametrize("mutation", (
    "ALTER EXTENSION plpgsql DROP FUNCTION q60_base.calculate(integer)",
    "ALTER FUNCTION q60_base.calculate(text) DEPENDS ON EXTENSION plpgsql",
))
def test_dependency_only_mutation_is_rejected(target: Engine, reference: _Case, mutation: str) -> None:
    """参数为实例、期望及纯依赖变异；返回无；没有其它对象差异时漏验边增删抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = _capture(connection, witness)
        connection.exec_driver_sql(_INSTALL)
        clean = _capture(connection, witness)
        connection.exec_driver_sql(mutation)
        changed = _capture(connection, witness)
        delta = compare_catalogs(clean, changed)
        assert not delta.added and not delta.removed and not delta.changed
        assert delta.dependencies_added or delta.dependencies_removed
        with pytest.raises(CatalogError, match="EXACT_N_U_D_E"):
            verify_catalogs(before, changed, reference.expected, source_sha256=_SOURCE_SHA)
        connection.rollback()


def test_existing_second_session_and_cross_root_snapshots_rejected(target: Engine) -> None:
    """参数为独占目标；返回无；额外连接或跨根拼接未被拒绝抛断言。"""
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = _capture(connection, witness)
        with target.connect() as other:
            other.exec_driver_sql("SELECT 1")
            with pytest.raises(CatalogError, match="EXCLUSIVE_WINDOW"):
                _capture(connection, witness)
    # 已关闭的第二物理连接还会留在池中，因此释放池，再用新连接验证新根拒绝。
    target.dispose()
    with target.begin() as connection:
        witness = acquire_migration_lock(connection)
        after = _capture(connection, witness)
        with pytest.raises(CatalogError, match="ROOT_IDENTITY"):
            compare_catalogs(before, after)
