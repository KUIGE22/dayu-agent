"""真实 I 独占库上的类型/视图创建后验收与错误 DDL 拒绝；每例全根回滚，不安装业务闭包。"""

from hashlib import sha256
import json
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy import Engine

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import check_q60_install_order as order
from utils import q60_table_post_create as tableguard
from utils.q60_type_view import verify_created_type, verify_created_view

pytestmark = pytest.mark.integration
_TYPE_SOURCE = b"""CREATE TYPE dayu_platform.q60_verified_type AS (
 request_id uuid, amount numeric(12,2), code character(8), tags text[]
);"""
_VIEW_SOURCE = b"""CREATE VIEW dayu_platform.q60_verified_view WITH (security_barrier=true) AS
SELECT o.id,o.slug AS organization_slug FROM dayu_platform.organizations AS o WHERE o.status='active';"""
_ROLLBACK = "Q60_TYPE_VIEW_TEST_ROOT_ROLLBACK"
_MAINTENANCE_QUIESCE_SECONDS = 10.0
_MAINTENANCE_POLL_SECONDS = 0.05


class _Rollback(Exception):
    """正例验收后由根事务上下文自然回滚，不使用保存点或残留新对象。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_physical_catalog_maintenance(real_i: RealIState) -> None:
    """参数为本模块独占真实 I 集群；返回无；维护未静止或配置失败抛断言/原异常。

    只暂停该测试最终销毁的集群后台维护，并等待既有 worker 退出；目录断言仍保留
    系统 TOAST 的统计、冻结与全部其它字段，不以忽略字段或容差掩盖物理目录变化。
    """
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum = 'off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _MAINTENANCE_QUIESCE_SECONDS
        while True:
            disabled = connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off"
            workers = connection.exec_driver_sql(
                "SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker'"
            ).scalar_one()
            if disabled and workers == 0:
                break
            assert monotonic() < deadline, "Q60_TYPE_VIEW_TEST_CATALOG_MAINTENANCE_NOT_QUIESCENT"
            sleep(_MAINTENANCE_POLL_SECONDS)


def _snapshot(engine: Engine) -> bytes:
    """参数为独占真实I引擎；返回含TOAST/全部依赖的完整目录字节；原锁、严格准入或读取失败传播异常。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        catalog = tableguard.capture_table_catalog(connection, witness)
        return json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()


def _assert_result(result: dict[str, JsonValue], kind: str, source: bytes) -> None:
    """参数为handler结果、类名和源；返回无；实际OID、owner或逐项验收标志失配抛断言。"""
    assert result["validation_status"] == "ran" and result["result"] == "pass"
    assert result["source_semantics_match"] is result["exact_object_delta"] is True
    assert result["classid"] == kind and type(result["oid"]) is int and result["oid"] > 0
    assert isinstance(result["owner"], str) and isinstance(result["owner_name"], str)
    assert isinstance(result["catalog_row"], dict) and isinstance(result["column_rows"], list)
    assert result["catalog_row"]["oid"] == str(result["oid"])
    assert isinstance(result["row_type_rows"], list) and len(result["row_type_rows"]) == 2
    assert result["source_sha256"] == sha256(source).hexdigest()


def _assert_restored(state: RealIState, before: bytes, anchor: bytes) -> None:
    """参数为真实I、原目录和anchor字节；返回无；全根回滚或严格I/M3准入不成立抛异常。"""
    assert _snapshot(state.engine) == before and state.anchor.read_bytes() == anchor
    with state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() == ["0010_agent_run_outcomes"]
        assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalars().all() == ["0009_human_sessions"]
        assert connection.exec_driver_sql("SELECT to_regtype('dayu_platform.q60_verified_type'),to_regclass('dayu_platform.q60_verified_view')").one() == (None, None)
    assert _snapshot(state.engine) == before


def test_real_composite_type_and_builtin_array_are_independently_verified(real_i: RealIState) -> None:
    """参数为独占真实I；返回无；复合属性/真实OID/隐式数组不符或根回滚残留抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(_TYPE_SOURCE.decode(), execution_options={"no_parameters": True})
        result = verify_created_type(connection, witness, before, _TYPE_SOURCE)
        _assert_result(result, "pg_catalog.pg_type", _TYPE_SOURCE)
        assert result["oid"] == connection.exec_driver_sql("SELECT 'dayu_platform.q60_verified_type'::regtype::oid::bigint").scalar_one()
        assert result["relation_oid"] != result["oid"]
        raise _Rollback(_ROLLBACK)
    _assert_restored(real_i, original, anchor)


def test_real_planned_composite_array_dependency_chain(real_i: RealIState) -> None:
    """参数为独占真实I；返回无；计划式自定义复合数组依赖或根回滚不符抛断言。"""
    sources = (
        b"CREATE TYPE dayu_platform.q60_effect_ref AS (effect_id uuid,effect_version bigint,effect_sha256 character(64));",
        b"CREATE TYPE dayu_platform.q60_commit_result AS (effects dayu_platform.q60_effect_ref[],result_bytes bytea,replayed boolean);",
    )
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        for source in sources:
            before = tableguard.capture_table_catalog(connection, witness)
            connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
            _assert_result(verify_created_type(connection, witness, before, source), "pg_catalog.pg_type", source)
        raise _Rollback(_ROLLBACK)
    _assert_restored(real_i, original, anchor)


@pytest.mark.parametrize("predicate", [True, False])
def test_real_view_query_literal_and_all_body_column_dependencies(real_i: RealIState, predicate: bool) -> None:
    """参数为真实I及是否带过滤；返回无；源query/未输出过滤列依赖或全根恢复不符抛断言。"""
    source = _VIEW_SOURCE if predicate else _VIEW_SOURCE.replace(b" WHERE o.status='active'", b"")
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        result = verify_created_view(connection, witness, before, source)
        _assert_result(result, "pg_catalog.pg_class", source)
        body = result["body"]
        assert isinstance(body, dict) and body["validation_status"] == "ran" and body["result"] == "pass"
        assert body["parent_oid"] == connection.exec_driver_sql("SELECT 'dayu_platform.organizations'::regclass::oid::bigint").scalar_one()
        assert body["column_numbers"] == ([1, 2, 4] if predicate else [1, 2])
        raise _Rollback(_ROLLBACK)
    _assert_restored(real_i, original, anchor)


@pytest.mark.parametrize(("actual", "mutation"), [
    (_TYPE_SOURCE.replace(b"numeric(12,2)", b"numeric(12,3)"), ""),
    (_TYPE_SOURCE.replace(b"character(8)", b"character(9)"), ""),
    (_TYPE_SOURCE.replace(b"request_id uuid", b"request_id text"), ""),
    (_TYPE_SOURCE.replace(b"tags text[]", b"tags text"), ""),
    (_TYPE_SOURCE.replace(b"request_id uuid, amount", b"unexpected uuid, amount"), ""),
    (_TYPE_SOURCE, "ALTER TYPE dayu_platform.q60_verified_type OWNER TO dayu_platform_app"),
    (_TYPE_SOURCE, "CREATE TYPE dayu_platform.q60_unexpected AS (id integer)"),
    (_TYPE_SOURCE, "CREATE FUNCTION dayu_platform.q60_unexpected() RETURNS integer LANGUAGE sql AS 'SELECT 1'"),
    (_TYPE_SOURCE, "ALTER TABLE dayu_platform.organizations SET (fillfactor=80)"),
    (_TYPE_SOURCE, "DELETE FROM pg_catalog.pg_depend WHERE classid='pg_type'::regclass AND objid='dayu_platform.q60_verified_type'::regtype"),
])
def test_wrong_type_ddl_cannot_be_blessed_using_correct_original_source(real_i: RealIState, actual: bytes, mutation: str) -> None:
    """参数为真实I、错误实际DDL和附加漂移；返回无；正确原source不能接纳错误对象，拒绝后须全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(actual.decode(), execution_options={"no_parameters": True})
        if mutation:
            connection.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        verify_created_type(connection, witness, before, _TYPE_SOURCE)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_restored(real_i, original, anchor)


@pytest.mark.parametrize(("actual", "mutation"), [
    (_VIEW_SOURCE.replace(b"'active'", b"'suspended'"), ""),
    (_VIEW_SOURCE.replace(b"'active'", b"'active '"), ""),
    (_VIEW_SOURCE.replace(b"o.status=", b"o.slug="), ""),
    (_VIEW_SOURCE.replace(b"o.slug AS", b"o.display_name AS"), ""),
    (_VIEW_SOURCE.replace(b"security_barrier=true", b"security_barrier=false"), ""),
    (_VIEW_SOURCE, "ALTER VIEW dayu_platform.q60_verified_view OWNER TO dayu_platform_app"),
    (_VIEW_SOURCE, "CREATE VIEW dayu_platform.q60_extra AS SELECT 1"),
    (_VIEW_SOURCE, "ALTER TABLE dayu_platform.organizations SET (fillfactor=80)"),
    (_VIEW_SOURCE, "DELETE FROM pg_catalog.pg_depend WHERE classid='pg_rewrite'::regclass AND objid IN (SELECT oid FROM pg_rewrite WHERE ev_class='dayu_platform.q60_verified_view'::regclass) AND refobjid='dayu_platform.organizations'::regclass AND refobjsubid=(SELECT attnum FROM pg_attribute WHERE attrelid='dayu_platform.organizations'::regclass AND attname='status')"),
])
def test_wrong_view_query_or_implicit_delta_is_rejected(real_i: RealIState, actual: bytes, mutation: str) -> None:
    """参数为真实I、错误query/对象/依赖；返回无；同输出或空表不能掩盖语义漂移，拒绝后须全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(actual.decode(), execution_options={"no_parameters": True})
        if mutation:
            connection.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        verify_created_view(connection, witness, before, _VIEW_SOURCE)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_restored(real_i, original, anchor)


@pytest.mark.parametrize(("source", "kind"), [
    (b"CREATE TYPE dayu_platform.q60_verified_type AS ENUM ('YES','NO');", "type"),
    (b"CREATE VIEW dayu_platform.q60_verified_view AS SELECT lower(o.slug) AS slug FROM dayu_platform.organizations o;", "view"),
    (b"CREATE VIEW dayu_platform.q60_verified_view AS SELECT o.id FROM dayu_platform.organizations o WHERE o.status='active' OR o.status='suspended';", "view"),
])
def test_unimplemented_semantics_are_real_pg_fail_closed(real_i: RealIState, source: bytes, kind: str) -> None:
    """参数为真实I、合法但未支持DDL和种类；返回无；不完整语义不得标pass，真实拒绝后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        before = tableguard.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        if kind == "type":
            verify_created_type(connection, witness, before, source)
        else:
            verify_created_view(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    _assert_restored(real_i, original, anchor)


def test_install_order_literal_erasure_does_not_define_query_equivalence() -> None:
    """参数无；返回无；断言旧token确会碰撞，而真实query负例仍由上述PG测试拒绝；失配抛断言。"""
    changed = _VIEW_SOURCE.replace(b"'active'", b"'suspended'")
    assert order.tokens(changed) == order.tokens(_VIEW_SOURCE)
