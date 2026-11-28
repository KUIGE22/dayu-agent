"""在真实0008和真实0010/I上验证精确扩展并集；不安装诊断父链或 Q60 替身。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import Connection, Engine

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_admission import F0AlembicRequest, _OPERATION, prepare_f0_alembic_operation
from dayu.investment.storage.migrations._f0_alembic_source import assert_f0_alembic_sources
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_extension_manifest import F0ExtensionManifest, F0ExtensionPhase, read_f0_extension_manifest
from dayu.investment.storage.migrations._f0_extension_scope import declared_f0_extension_scope, original_f0_platform_rows
from dayu.investment.storage.migrations._migration_authority_carrier import CarrierIdentity
from dayu.investment.storage.migrations._migration_authority_history import read_locked_migration_authority_history
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from tests.integration.investment import test_b0_f0_extension_catalog as fixture

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_FOWNER = "dayu_platform_function_owner"
_B_ERROR = "^MIGRATION_DAG_ORACLE_MISMATCH$"
_I_ERROR = "^F0_INSTALLED_CATALOG_CONFLICT$"
_SCHEMA_LINES = (
    "CREATE SCHEMA f0_extension_fixture AUTHORIZATION postgres;",
    "REVOKE ALL ON SCHEMA f0_extension_fixture FROM PUBLIC;",
    "GRANT USAGE ON SCHEMA f0_extension_fixture TO f0_extension_reader_b,f0_extension_reader_a;",
)


def _literal() -> str:
    """从独立固定的机制测试 literal 派生平台新增对象，不修改原平台 schema ACL。

    Args:
        无；输入仍由原测试 SHA-256 固定。
    Returns:
        仅含新角色、新表和新函数的专用测试 DDL，不是 Q60 正式资产。
    Raises:
        AssertionError: 原件或三个明确 schema 操作锚漂移。
    """
    raw = fixture._LITERAL
    assert sha256(raw.encode()).hexdigest() == fixture._LITERAL_SHA256
    for line in _SCHEMA_LINES:
        assert raw.count(line) == 1
        raw = raw.replace(line, "")
    return raw.replace("f0_extension_fixture", "dayu_platform")


def _manifest(*, fowner: bool = False) -> F0ExtensionManifest:
    """从独立 literal/golden 派生声明，禁止从 observed 数据反向签发。

    Args:
        fowner: 是否把 echo 函数按原 ALTER OWNER 语义交给已真实安装的 F-owner。
    Returns:
        已由规范测试原件摘要核验的三对象声明。
    Raises:
        AssertionError: 独立 golden 被修改或错型。
        PlatformMigrationAdmissionError: 派生清单不是严格规范值。
    """
    documents = fixture._golden_documents()
    assert tuple(sha256(canonical_json_bytes(document)).hexdigest() for document in documents) == fixture._GOLDEN_DDL
    members: list[JsonValue] = []
    for original in documents:
        if original["kind"] == "schema":
            continue
        document: JsonValue = json.loads(canonical_json_bytes(original).decode().replace("f0_extension_fixture", "dayu_platform"))
        assert isinstance(document, dict)
        definition = document["definition"]
        assert isinstance(definition, dict)
        acl = document["acl"]
        if fowner and definition["name"] == "echo":
            document["owner"] = _FOWNER
            assert isinstance(acl, list)
            changed: list[JsonValue] = []
            for grant in acl:
                assert isinstance(grant, list) and len(grant) == 4
                grantor, grantee, privilege, grantable = grant
                changed.append([_FOWNER if grantor == "postgres" else grantor,
                                _FOWNER if grantee == "postgres" else grantee, privilege, grantable])
            changed.sort(key=canonical_json_bytes)
            acl = changed
            document["acl"] = acl
        body = document["body"]
        assert body is None or isinstance(body, str)
        members.append({
            "kind": document["kind"], "schema_name": "dayu_platform", "name": definition["name"],
            "signature": document["signature"], "owner": document["owner"],
            "ddl_sha256": sha256(canonical_json_bytes(document)).hexdigest(),
            "acl_sha256": sha256(canonical_json_bytes(acl)).hexdigest(),
            "prosrc_sha256": sha256(body.encode()).hexdigest() if body is not None else None,
        })
    raw = canonical_json_bytes({"format": "DAYU_F0_EXPLICIT_EXTENSION_V1", "extension_id": "unit_scope_only", "issuer": "owner", "objects": members})
    return read_f0_extension_manifest(raw, owner_issued_sha256=sha256(raw).hexdigest())


@pytest.fixture(scope="module")
def baseline_pg() -> Iterator[Engine]:
    """参数无；产出实际八迁移后的独占库；起库/迁移/清理失败传播，不使用诊断起库。"""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with contextmanager(_original_cluster)() as engine:
            yield engine


@dataclass(frozen=True, slots=True)
class _Installed:
    """真实安装得到的独占测试前沿；不是合成 I。"""

    engine: Engine
    anchor: Path
    carrier: CarrierIdentity


@pytest.fixture(scope="module")
def installed_pg(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_Installed]:
    """参数为独占目录工厂；经原 provision/anchor/Alembic 生成真实0010/I；失败传播并清理。"""
    directory = tmp_path_factory.mktemp("f0-scope-authority").resolve()
    directory.chmod(0o700)
    anchor = directory / "anchor.json"
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, raising=False)
        with contextmanager(_original_cluster)() as engine:
            with engine.connect() as connection:
                carrier = provision_migration_authority(connection, anchor)
                patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
                config = Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0", attributes={"connection": connection, _OPERATION: uuid4()})
                command.upgrade(config, "head")
            yield _Installed(engine, anchor, carrier)


def _current(connection: Connection, installed: _Installed) -> None:
    """参数为真实I的根连接及真实前沿；原样调用 F0 当前端点只读准入；失败传播，绝不写回执。"""
    lock = acquire_migration_lock(connection)
    history = read_locked_migration_authority_history(connection, lock, installed.carrier)
    assert tuple(receipt.node for receipt in history) == tuple("PBFEI")
    sources = assert_f0_alembic_sources(ScriptDirectory.from_config(Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0")))
    assert prepare_f0_alembic_operation(connection, lock, installed.anchor, installed.carrier, history,
                                      ("0010_agent_run_outcomes",), None, F0AlembicRequest(None, None), sources) is None


def test_declared_b_union_preserves_original_bytes_and_default_remains_closed(baseline_pg: Engine) -> None:
    """参数为真实0008；声明扩展通过且原B字节不变，撤掉显式范围仍拒绝；任何失配抛断言。"""
    with baseline_pg.begin() as connection:
        lock = acquire_migration_lock(connection)
        original = capture_f0_baseline_receipt(connection, lock).catalog_bytes
        connection.exec_driver_sql(_literal(), execution_options={"no_parameters": True})
        with pytest.raises(PlatformMigrationAdmissionError, match=_B_ERROR):
            capture_f0_baseline_receipt(connection, lock)
        manifest = _manifest()
        with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=manifest.source_sha256, phase=F0ExtensionPhase.BASELINE):
            assert capture_f0_baseline_receipt(connection, lock).catalog_bytes == original
        with pytest.raises(PlatformMigrationAdmissionError, match=_B_ERROR):
            capture_f0_baseline_receipt(connection, lock)
        connection.rollback()
    with baseline_pg.begin() as connection:
        assert capture_f0_baseline_receipt(connection, acquire_migration_lock(connection)).catalog_bytes == original


@pytest.mark.parametrize("drift", ("extra", "original", "owner", "constructor", "nested", "other-connection"))
def test_declared_b_scope_never_hides_extra_original_or_forged_objects(baseline_pg: Engine, drift: str) -> None:
    """参数为原库及偏离；精确并集不能隐藏多余对象、原对象变更或伪声明；未拒绝抛断言。"""
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_ERROR), baseline_pg.begin() as connection:
        lock = acquire_migration_lock(connection)
        connection.exec_driver_sql(_literal(), execution_options={"no_parameters": True})
        manifest = _manifest()
        pin = manifest.source_sha256
        if drift == "extra":
            connection.exec_driver_sql("CREATE TABLE dayu_platform.not_declared(id uuid)")
        elif drift == "original":
            connection.exec_driver_sql("ALTER TABLE dayu_platform.companies ADD COLUMN not_declared integer")
        elif drift == "owner":
            connection.exec_driver_sql("ALTER FUNCTION dayu_platform.echo(uuid) OWNER TO f0_extension_reader_a")
        elif drift == "constructor":
            manifest = replace(manifest, objects=(replace(manifest.objects[0], owner="f0_extension_reader_a"), *manifest.objects[1:]))
        with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=pin, phase=F0ExtensionPhase.BASELINE):
            if drift == "nested":
                with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=pin, phase=F0ExtensionPhase.BASELINE):
                    pytest.fail("nested extension scope admitted")
            elif drift == "other-connection":
                with baseline_pg.connect() as other:
                    original_f0_platform_rows(other, ())
            capture_f0_baseline_receipt(connection, lock)


def test_declared_i_union_preserves_real_history_and_original_role_dependencies(installed_pg: _Installed) -> None:
    """参数为真实0010/I；新F-owner函数依赖只在已核范围接受，旧I/原目录不变且默认仍拒绝；失配抛断言。"""
    with installed_pg.engine.begin() as connection:
        lock = acquire_migration_lock(connection)
        original_history = read_locked_migration_authority_history(connection, lock, installed_pg.carrier)
        connection.exec_driver_sql(_literal(), execution_options={"no_parameters": True})
        connection.exec_driver_sql("ALTER FUNCTION dayu_platform.echo(uuid) OWNER TO dayu_platform_function_owner")
        manifest = _manifest(fowner=True)
        with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=manifest.source_sha256, phase=F0ExtensionPhase.INSTALLED):
            sources = assert_f0_alembic_sources(ScriptDirectory.from_config(Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0")))
            assert prepare_f0_alembic_operation(connection, lock, installed_pg.anchor, installed_pg.carrier,
                original_history, ("0010_agent_run_outcomes",), None, F0AlembicRequest(None, None), sources) is None
            assert read_locked_migration_authority_history(connection, lock, installed_pg.carrier) == original_history
        with pytest.raises(PlatformMigrationAdmissionError, match="^F0_CORRELATION_V2_CATALOG_CONFLICT$"):
            prepare_f0_alembic_operation(connection, lock, installed_pg.anchor, installed_pg.carrier,
                original_history, ("0010_agent_run_outcomes",), None, F0AlembicRequest(None, None), sources)
        connection.rollback()
    with installed_pg.engine.begin() as connection:
        _current(connection, installed_pg)


def test_declared_namespace_is_closed_and_original_b_bytes_are_unchanged(baseline_pg: Engine) -> None:
    """参数为真实B；新namespace全部对象纳管才接受，原B规范字节不增加字段；失配抛断言。"""
    with baseline_pg.begin() as connection:
        lock = acquire_migration_lock(connection)
        original = capture_f0_baseline_receipt(connection, lock).catalog_bytes
        connection.exec_driver_sql(fixture._LITERAL, execution_options={"no_parameters": True})
        manifest = fixture._manifest()
        with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=manifest.source_sha256, phase=F0ExtensionPhase.BASELINE):
            assert capture_f0_baseline_receipt(connection, lock).catalog_bytes == original
        connection.rollback()


@pytest.mark.parametrize("drift", ("table", "function", "type", "default-acl", "exit-drift", "exit-identity", "wrong-pin"))
def test_declared_namespace_rejects_undeclared_members_and_exit_drift(baseline_pg: Engine, drift: str) -> None:
    """参数为新namespace偏离；多余对象、默认权限、退出漂移或重建同名对象必须拒绝；未拒绝抛断言。"""
    with pytest.raises(PlatformMigrationAdmissionError, match=_B_ERROR), baseline_pg.begin() as connection:
        lock = acquire_migration_lock(connection)
        connection.exec_driver_sql(fixture._LITERAL, execution_options={"no_parameters": True})
        manifest = fixture._manifest()
        if drift == "table":
            connection.exec_driver_sql("CREATE TABLE f0_extension_fixture.not_declared(id uuid)")
        elif drift == "function":
            connection.exec_driver_sql("CREATE FUNCTION f0_extension_fixture.not_declared() RETURNS integer LANGUAGE sql AS 'SELECT 1'")
        elif drift == "type":
            connection.exec_driver_sql("CREATE TYPE f0_extension_fixture.not_declared AS (id uuid)")
        elif drift == "default-acl":
            connection.exec_driver_sql("ALTER DEFAULT PRIVILEGES IN SCHEMA f0_extension_fixture GRANT SELECT ON TABLES TO f0_extension_reader_a")
        pin = "0" * 64 if drift == "wrong-pin" else manifest.source_sha256
        with declared_f0_extension_scope(connection, lock, manifest, owner_issued_sha256=pin, phase=F0ExtensionPhase.BASELINE):
            if drift == "exit-drift":
                connection.exec_driver_sql("ALTER FUNCTION f0_extension_fixture.echo(uuid) COST 1")
            elif drift == "exit-identity":
                original = fixture._LITERAL
                first = original.index("CREATE FUNCTION f0_extension_fixture.echo(")
                last = original.index("CREATE FUNCTION f0_extension_fixture.guard_rows(")
                connection.exec_driver_sql("DROP FUNCTION f0_extension_fixture.echo(uuid)")
                connection.exec_driver_sql(original[first:last], execution_options={"no_parameters": True})
