"""真实八 revision 上验收独立 M3 新装、重复安装、中段回滚及无 Q60 时零写入。"""

from collections.abc import Iterator
from argparse import Namespace
from contextlib import contextmanager
import os
from pathlib import Path

from psycopg import Error as PgError
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from alembic import command

from dayu.cli.workspace_migrations.human_sessions import m3_alembic_config, migrate_human_sessions, upgrade_human_session_schema
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.cli.commands import init as init_command
from dayu.investment.storage.human_session_migrations import schema
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.postgres_human_sessions import PostgresHumanDecisionRepository, PostgresHumanSessionVerifierRepository
from tests.integration.investment.m3_trusted_human_session_fixture import _verifier_login
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.investment.test_human_session import _verified

pytestmark = pytest.mark.integration


def _baseline(engine: Engine) -> bytes:
    """参数为独占管理引擎；返回完整原 F0 基线规范字节，原头或目录漂移抛异常。"""
    with engine.begin() as connection:
        return capture_f0_baseline_receipt(connection, acquire_migration_lock(connection)).catalog_bytes


def _migrate(engine: Engine) -> None:
    """参数为测试库管理引擎；调用 init 正式插件不使用 stamp；配置或迁移失败传播异常。"""
    assert migrate_human_sessions({
        "DAYU_PLATFORM_POSTGRES_DSN": engine.url.render_as_string(hide_password=False),
        "DAYU_HUMAN_SESSION_VERIFIER_DSN": engine.url.set(username="dayu_human_session_verifier").render_as_string(hide_password=False),
    }) is True


@pytest.fixture(scope="module")
def installed_pg() -> Iterator[Engine]:
    """参数无；实际执行原八迁移和 M3 插件，产出独占 PG；失败传播并清理本模块资源。"""
    with contextmanager(_original_cluster)() as engine:
        before = _baseline(engine)
        _migrate(engine)
        assert _baseline(engine) == before
        yield engine


def _counts(engine: Engine) -> tuple[int, ...]:
    """参数为已安装引擎；返回五张业务表行数，不计迁移元数据；读取失败传播异常。"""
    names = ("subject_mappings", "mapping_revocations", "sessions", "session_revocations", "decisions")
    with engine.connect() as connection:
        return tuple(int(connection.exec_driver_sql(f"SELECT count(*) FROM dayu_human_session_v1.{name}").scalar_one()) for name in names)


def _catalog(engine: Engine) -> str:
    """参数为管理引擎；返回原对象 OID、定义和 ACL 的稳定目录快照；类型漂移抛断言。"""
    with engine.connect() as connection:
        result = connection.exec_driver_sql("""SELECT jsonb_build_object(
          'functions',(SELECT jsonb_agg(jsonb_build_array(p.oid,pg_get_functiondef(p.oid),p.proacl::text) ORDER BY p.proname)
             FROM pg_proc p WHERE p.pronamespace='dayu_human_session_v1'::regnamespace),
          'tables',(SELECT jsonb_agg(jsonb_build_array(c.oid,c.relname,c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity) ORDER BY c.relname)
             FROM pg_class c WHERE c.relnamespace='dayu_human_session_v1'::regnamespace AND c.relkind='r'))::text""").scalar_one()
    assert type(result) is str
    return result


def test_clean_install_keeps_original_platform_head_guards_and_acl_bytes(installed_pg: Engine) -> None:
    """参数为真实新装场景；断言独立0009、原0008、无Q60、业务表为空；失配抛断言。"""
    assert _counts(installed_pg) == (0, 0, 0, 0, 0)
    with installed_pg.begin() as connection:
        require_human_session_schema(connection, acquire_migration_lock(connection))
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == "0008_candidate_intake"
        assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalar_one() == "0009_human_sessions"
        assert connection.exec_driver_sql("SELECT to_regclass('dayu_platform.human_decision_briefs')").scalar_one() is None
    print("M3_CLEAN_INSTALL: PASS; platform=0008; M3=0009; original baseline/guards/ACL bytes unchanged")


def test_repeated_init_is_exact_and_does_not_reinstall_objects(installed_pg: Engine) -> None:
    """参数为已装场景；重复正式插件后目录 OID/定义/ACL 和原基线逐字节不变；失配抛断言。"""
    original, installed = _baseline(installed_pg), _catalog(installed_pg)
    _migrate(installed_pg)
    _migrate(installed_pg)
    assert _baseline(installed_pg) == original and _catalog(installed_pg) == installed
    assert _counts(installed_pg) == (0, 0, 0, 0, 0)
    print("M3_REPEAT_INIT: PASS; object identity/definition/ACL and original baseline unchanged")


def _stop_before_credentials() -> str:
    """参数无；迁移结束后不进入交互或凭据持久化；恒抛成功退出，不返回。"""
    raise SystemExit(0)


def test_actual_cli_init_dispatches_both_original_and_m3_migrations(
    installed_pg: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """参数为真实库、独占工作区和环境补丁；真实 CLI 持工作区锁运行两插件，交互前退出且原目录不变；失配抛断言。"""
    environment = {
        "DAYU_PLATFORM_ENABLED": "1", "DAYU_PLATFORM_PROFILE": "production",
        "DAYU_PLATFORM_POSTGRES_DSN": installed_pg.url.render_as_string(hide_password=False),
        "DAYU_PLATFORM_OBJECT_STORAGE": "M3_TEST_OBJECT_STORAGE", "DAYU_PLATFORM_REDIS_URL": "M3_TEST_REDIS",
        "DAYU_PLATFORM_AUTH_KEY": "M3_TEST_AUTH",
        "DAYU_HUMAN_SESSION_VERIFIER_DSN": installed_pg.url.set(username="dayu_human_session_verifier").render_as_string(hide_password=False),
        "DAYU_HUMAN_SESSION_AUTHORITY_ID": "00000000-0000-0000-0000-000000000017",
        "DAYU_HUMAN_SESSION_ISSUER": "https://idp.invalid", "DAYU_HUMAN_SESSION_AUDIENCE": "migration-only",
        "DAYU_HUMAN_SESSION_JWKS_URL": "https://idp.invalid/jwks",
        "DAYU_HUMAN_SESSION_ASSERTION_STATUS_URL": "https://idp.invalid/status",
        "DAYU_HUMAN_SESSION_CLIENT_ID": "migration-only", "DAYU_HUMAN_SESSION_CLIENT_SECRET": "unused-test-value",
        "DAYU_O20_PROFILE_SCHEMA": "DISABLED",
    }
    for name in tuple(os.environ):
        if name.startswith(("DAYU_PLATFORM_", "DAYU_HUMAN_SESSION_", "DAYU_O20_")):
            monkeypatch.delenv(name)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(init_command, "_prompt_provider_selection", _stop_before_credentials)
    before = _baseline(installed_pg), _catalog(installed_pg)
    with pytest.raises(SystemExit) as completed:
        init_command.run_init_command(Namespace(base=str(tmp_path), overwrite=False, reset=False))
    assert completed.value.code == 0
    output = capsys.readouterr().out
    assert "平台库已升级到最新 Alembic head" in output and "M3 独立 schema 已升级并核验" in output
    assert (_baseline(installed_pg), _catalog(installed_pg)) == before
    print("M3_REAL_CLI_INIT: PASS; both managed plugins executed; original baseline and M3 identity unchanged")


def test_middle_ddl_failure_rolls_back_roles_schema_tables_and_original_head(monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为故障注入；实际创建前两表后失败，根回滚包含新角色/schema/元数据且原字节不变；失配抛断言。"""
    with contextmanager(_original_cluster)() as engine:
        before = _baseline(engine)
        prefix = schema.M3_SCHEMA_DDL.split("CREATE TABLE dayu_human_session_v1.sessions", maxsplit=1)[0]
        broken = prefix + """DO $failure$ BEGIN
          IF to_regclass('dayu_human_session_v1.mapping_revocations') IS NULL THEN
            RAISE EXCEPTION 'M3_TEST_DID_NOT_REACH_MIDDLE';
          END IF;
          RAISE EXCEPTION 'M3_TEST_MIDDLE_FAILURE';
        END; $failure$;"""
        with monkeypatch.context() as patch:
            patch.setattr(schema, "M3_SCHEMA_DDL", broken)
            with pytest.raises(DBAPIError) as refused:
                _migrate(engine)
        assert isinstance(refused.value.orig, PgError)
        assert refused.value.orig.diag.message_primary == "M3_TEST_MIDDLE_FAILURE"
        assert _baseline(engine) == before
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT to_regnamespace('dayu_human_session_v1')").scalar_one() is None
            assert connection.exec_driver_sql("SELECT to_regrole('dayu_human_session_verifier')").scalar_one() is None
            assert connection.exec_driver_sql("SELECT to_regrole('dayu_published_brief_ack_owner')").scalar_one() is None
        print("M3_MIDDLE_ROLLBACK: PASS; new roles/schema/tables absent; original head/catalog bytes unchanged")


def test_nested_transaction_is_not_a_migration_root(installed_pg: Engine) -> None:
    """参数为已装正式库；嵌套保存点不能冒充根事务准入，原目录与 M3 定义不变；未拒绝抛断言。"""
    before = _baseline(installed_pg), _catalog(installed_pg)
    with installed_pg.begin() as connection, connection.begin_nested():
        config = m3_alembic_config()
        config.attributes["connection"] = connection
        with pytest.raises(PlatformMigrationAdmissionError, match="^M3_MIGRATION_ROOT_TRANSACTION_REQUIRED$"):
            command.upgrade(config, "head")
    assert (_baseline(installed_pg), _catalog(installed_pg)) == before


def test_repeatable_read_cannot_enter_migration(installed_pg: Engine) -> None:
    """参数为正式库；非 READ COMMITTED 事务在任何新 DDL 前拒绝，目录保持不变；未拒绝抛断言。"""
    before = _baseline(installed_pg), _catalog(installed_pg)
    with installed_pg.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin(), pytest.raises(PlatformMigrationAdmissionError, match="^M3_BOOTSTRAP_AUTHORITY_REQUIRED$"):
            upgrade_human_session_schema(connection)
    assert (_baseline(installed_pg), _catalog(installed_pg)) == before


def test_partial_namespace_is_not_adopted_or_repaired() -> None:
    """参数无；未知半成品 namespace 必须拒绝而非补权限/伪造版本，根回滚保留原0008字节；失配抛断言。"""
    with contextmanager(_original_cluster)() as engine:
        before = _baseline(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE SCHEMA dayu_human_session_v1")
            with pytest.raises(PlatformMigrationAdmissionError, match="^M3_PARTIAL_SCHEMA_DENIED$"):
                upgrade_human_session_schema(connection)
        assert _baseline(engine) == before
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT to_regnamespace('dayu_human_session_v1')").scalar_one() is None


def test_missing_q60_rejects_register_and_decision_without_any_row_write(installed_pg: Engine) -> None:
    """参数为无 Q60 的真实新装库；独立 verifier/原 app 两入口均稳定拒绝且五表及原基线不变；失配抛断言。"""
    verified = _verified()
    before = _baseline(installed_pg), _counts(installed_pg)
    verifier = _verifier_login(installed_pg, verified.challenge.target.tenant_id)
    try:
        with pytest.raises(HumanSessionRepositoryError) as refused:
            PostgresHumanSessionVerifierRepository(verifier).register(verified)
        failure = refused.value.__context__
        assert isinstance(failure, DBAPIError) and isinstance(failure.orig, PgError)
        assert failure.orig.diag.message_primary == "M3_Q60_NOT_INSTALLED"
        with pytest.raises(HumanSessionRepositoryError) as rejected:
            PostgresHumanDecisionRepository(installed_pg).record(verified, b"unavailable original bearer")
        failure = rejected.value.__context__
        assert isinstance(failure, DBAPIError) and isinstance(failure.orig, PgError)
        assert failure.orig.diag.message_primary == "M3_Q60_NOT_INSTALLED"
    finally:
        verifier.dispose()
    assert (_baseline(installed_pg), _counts(installed_pg)) == before
    print("M3_Q60_ABSENT: PASS; stable rejection; zero business rows; original baseline unchanged")
