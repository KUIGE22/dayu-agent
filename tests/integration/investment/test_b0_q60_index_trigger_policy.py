"""独占真实 PBFEI/I 库上的 index/trigger/policy 正反例；每例原根回滚并重核完整 I 目录。"""

from collections.abc import Callable
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import q60_index_trigger_policy as handlers
from utils import q60_table_post_create as tableguard

pytestmark = pytest.mark.integration
_TABLE = "dayu_platform.q60_itp_probe"
_PREPARE = """CREATE TABLE dayu_platform.q60_itp_probe (
 tenant_id uuid NOT NULL, other_tenant_id uuid NULL, label text NOT NULL, other text NULL, amount bigint NOT NULL
);
CREATE FUNCTION dayu_platform.q60_itp_trigger() RETURNS trigger LANGUAGE plpgsql AS
 $body$ BEGIN RETURN NEW; END; $body$;
CREATE FUNCTION dayu_platform.q60_itp_other_trigger() RETURNS trigger LANGUAGE plpgsql AS
 $body$ BEGIN RETURN NEW; END; $body$;"""
_INDEX = b'''CREATE INDEX q60_itp_index ON dayu_platform.q60_itp_probe USING btree
 (tenant_id pg_catalog.uuid_ops ASC NULLS LAST,
 label COLLATE pg_catalog."C" pg_catalog.text_ops DESC NULLS FIRST);'''
_TRIGGER = b"""CREATE TRIGGER q60_itp_trigger BEFORE INSERT OR UPDATE OR DELETE
 ON dayu_platform.q60_itp_probe FOR EACH ROW
 EXECUTE FUNCTION dayu_platform.q60_itp_trigger('alpha', 'O''Brien', '');"""
_CONSTRAINT_TRIGGER = b"""CREATE CONSTRAINT TRIGGER q60_itp_constraint_trigger AFTER INSERT OR UPDATE
 ON dayu_platform.q60_itp_probe DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
 EXECUTE FUNCTION dayu_platform.q60_itp_trigger();"""
_WHEN_TRIGGER = b"""CREATE TRIGGER q60_itp_when_trigger AFTER UPDATE
 ON dayu_platform.q60_itp_probe FOR EACH ROW WHEN (OLD.label = 'closed')
 EXECUTE FUNCTION dayu_platform.q60_itp_trigger();"""
_UPDATE_OF_TRIGGER = b"""CREATE TRIGGER q60_itp_update_of_trigger BEFORE UPDATE OF tenant_id
 ON dayu_platform.q60_itp_probe FOR EACH ROW
 EXECUTE FUNCTION dayu_platform.q60_itp_trigger();"""
_POLICY = b"""CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe AS RESTRICTIVE
 FOR ALL TO dayu_platform_app, dayu_platform_function_owner
 USING ((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)
 WITH CHECK ((label = 'Original'::text) AND amount > 0);"""
_HANDLERS: dict[str, Callable[[Connection, MigrationLockWitness, dict[str, JsonValue], bytes], dict[str, JsonValue]]] = {
    "index": handlers.verify_created_index, "trigger": handlers.verify_created_trigger,
    "policy": handlers.verify_created_policy,
}
_SOURCES = {"index": _INDEX, "trigger": _TRIGGER, "policy": _POLICY}
_AUTOVACUUM_TIMEOUT_SECONDS = 30.0
_POLL_INTERVAL_SECONDS = 0.1


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为本模块独占真实 I；返回无；关闭该临时集群 autovacuum 并等待零 worker，超时/设置失败抛异常。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum = 'off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _AUTOVACUUM_TIMEOUT_SECONDS
        while connection.exec_driver_sql("SELECT pg_catalog.current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_ITP_EXCLUSIVE_AUTOVACUUM_NOT_QUIET")
            time.sleep(_POLL_INTERVAL_SECONDS)


def _baseline(state: RealIState) -> dict[str, JsonValue]:
    """参数为独占真实 I；返回持锁的完整表目录、头及原历史；准入/查询失败传播异常。"""
    with state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return tableguard.capture_table_catalog(connection, witness)


def _assert_original(state: RealIState, before: dict[str, JsonValue]) -> None:
    """参数为真实 I 及原根前像；返回无；任意目录/权限/原历史变化或版本不符抛断言。"""
    assert _baseline(state) == before
    with state.engine.begin() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalars().all() == ["0010_agent_run_outcomes"]
        assert connection.exec_driver_sql("SELECT version_num FROM dayu_human_session_v1.alembic_version").scalars().all() == ["0009_human_sessions"]


def _execute(connection: Connection, source: bytes) -> None:
    """参数为真实原连接与原 DDL；执行后返回无；原生 PG 语法/权限错误传播，不重写字节。"""
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})


@pytest.mark.parametrize("kind", ("index", "trigger", "policy"))
def test_actual_create_is_verified_with_source_and_exact_catalog_delta(real_i: RealIState, kind: str) -> None:
    """参数为独占真实 I 和对象类别；返回无；真实属性、OID/owner、原根回滚不符时抛断言。"""
    original = _baseline(real_i)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _SOURCES[kind])
        result = _HANDLERS[kind](connection, witness, before, _SOURCES[kind])
        assert result["validation_status"] == "ran" and result["result"] == "pass"
        assert type(result["oid"]) is int and result["oid"] > 0
        assert result["source_semantics_match"] is result["exact_object_delta"] is True
        assert isinstance(result["catalog_row"], dict) and isinstance(result["catalog"], dict)
        assert result["owner"] == connection.exec_driver_sql("SELECT relowner::text FROM pg_catalog.pg_class WHERE oid=%s::regclass", (_TABLE,)).scalar_one()
        print(f"Q60_ITP_PASS: {kind} actual_oid={result['oid']} owner={result['owner_name']}; source/delta ran pass; root rolled back")
        connection.rollback()
    _assert_original(real_i, original)


@pytest.mark.parametrize("source", (_CONSTRAINT_TRIGGER, _WHEN_TRIGGER, _UPDATE_OF_TRIGGER))
def test_extended_trigger_catalog_semantics_and_dependencies_are_verified(real_i: RealIState, source: bytes) -> None:
    """参数为独占真实 I 与扩展触发器源；返回无；约束/延迟/WHEN/UPDATE OF/依赖或整根回滚不符抛断言。"""
    original = _baseline(real_i)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, source)
        result = handlers.verify_created_trigger(connection, witness, before, source)
        assert result["result"] == "pass" and result["source_semantics_match"] is True
        assert isinstance(result["when"], dict)
        connection.rollback()
    _assert_original(real_i, original)


@pytest.mark.parametrize(("source", "wrong"), [
    (_CONSTRAINT_TRIGGER, _CONSTRAINT_TRIGGER.replace(b"INITIALLY DEFERRED", b"INITIALLY IMMEDIATE")),
    (_CONSTRAINT_TRIGGER, _CONSTRAINT_TRIGGER.replace(b"AFTER INSERT OR UPDATE", b"AFTER DELETE")),
    (_WHEN_TRIGGER, _WHEN_TRIGGER.replace(b"OLD.label", b"NEW.label")),
    (_WHEN_TRIGGER, _WHEN_TRIGGER.replace(b"'closed'", b"'open'")),
    (_UPDATE_OF_TRIGGER, _UPDATE_OF_TRIGGER.replace(b"tenant_id", b"other_tenant_id", 1)),
])
def test_extended_trigger_wrong_catalog_semantics_are_rejected(
    real_i: RealIState, source: bytes, wrong: bytes,
) -> None:
    """参数为真实 I、正确源和错误 DDL；返回无；错误延迟/事件/行值/字面量/列绑定通过或回滚不全抛断言。"""
    assert wrong != source
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, wrong)
        handlers.verify_created_trigger(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


@pytest.mark.parametrize(("kind", "old", "new"), [
    ("index", b"uuid_ops ASC NULLS LAST", b"uuid_ops DESC NULLS FIRST"),
    ("index", b" DESC NULLS FIRST", b" ASC NULLS LAST"),
    ("index", b'pg_catalog."C"', b'pg_catalog."default"'),
    ("index", b"pg_catalog.text_ops", b"pg_catalog.text_pattern_ops"),
    ("index", b"(tenant_id", b"(other_tenant_id"),
    ("index", b"CREATE INDEX", b"CREATE UNIQUE INDEX"),
    ("trigger", b"BEFORE", b"AFTER"),
    ("trigger", b" OR DELETE", b""),
    ("trigger", b"FOR EACH ROW", b"FOR EACH STATEMENT"),
    ("trigger", b"FUNCTION dayu_platform.q60_itp_trigger", b"FUNCTION dayu_platform.q60_itp_other_trigger"),
    ("trigger", b"'alpha'", b"'ALPHA'"),
    ("trigger", b"'O''Brien'", b"'O''Brian'"),
    ("policy", b"RESTRICTIVE", b"PERMISSIVE"),
    ("policy", b"FOR ALL", b"FOR UPDATE"),
    ("policy", b"dayu_platform_app, dayu_platform_function_owner", b"PUBLIC"),
    ("policy", b"'app.tenant_id'", b"'app.other_tenant_id'"),
    ("policy", b"'Original'", b"'original'"),
    ("policy", b"amount > 0", b"amount >= 0"),
    ("policy", b"true", b"false"),
])
def test_wrong_ddl_cannot_pass_correct_source(real_i: RealIState, kind: str, old: bytes, new: bytes) -> None:
    """参数为真实 I、类别与错误 DDL 变体；返回无；执行后用正确 source 未被拒绝或回滚不全抛断言。"""
    source = _SOURCES[kind]
    mutation = source.replace(old, new)
    assert mutation != source
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, mutation)
        _HANDLERS[kind](connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


@pytest.mark.parametrize("kind", ("index", "trigger", "policy"))
@pytest.mark.parametrize("extra", (
    "CREATE TABLE dayu_platform.q60_itp_extra(id integer)",
    "ALTER TABLE dayu_platform.q60_itp_probe ALTER COLUMN other SET NOT NULL",
    "ALTER FUNCTION dayu_platform.q60_itp_trigger() COST 123",
))
def test_extra_objects_and_old_mutation_reject(real_i: RealIState, kind: str, extra: str) -> None:
    """参数为真实 I、类别及额外对象/旧对象修改；返回无；全集/旧行防线漏检或根回滚不全抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _SOURCES[kind])
        _execute(connection, extra.encode())
        _HANDLERS[kind](connection, witness, before, _SOURCES[kind])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


@pytest.mark.parametrize("kind", ("index", "trigger", "policy"))
def test_preexisting_object_is_not_adopted(real_i: RealIState, kind: str) -> None:
    """参数为真实 I 与对象类别；返回无；把既有对象当作本步新增、或未恢复原 I 时抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        _execute(connection, _SOURCES[kind])
        before = tableguard.capture_table_catalog(connection, witness)
        _HANDLERS[kind](connection, witness, before, _SOURCES[kind])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


@pytest.mark.parametrize(("kind", "source"), [
    ("index", _INDEX.replace(b"tenant_id pg_catalog.uuid_ops", b"(tenant_id::text)")),
    ("index", _INDEX[:-1] + b" INCLUDE (other);"),
    ("trigger", _TRIGGER.replace(b"CREATE TRIGGER", b"CREATE CONSTRAINT TRIGGER")),
    ("trigger", _TRIGGER.replace(b"FOR EACH ROW", b"FOR EACH ROW WHEN (NEW.amount > 0)")),
    ("policy", _POLICY.replace(b"amount > 0", b"CASE WHEN amount > 0 THEN true ELSE false END")),
    ("policy", _POLICY.replace(b"amount > 0", b"EXISTS (SELECT 1)")),
    ("policy", _POLICY.replace(b"amount > 0", b"pg_catalog.length(label) > 0")),
])
def test_unsupported_source_fails_closed_after_actual_create(real_i: RealIState, kind: str, source: bytes) -> None:
    """参数为真实 I、类别及未支持原语义；返回无；已创建对象借未知源放行或回滚不全时抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _SOURCES[kind])
        _HANDLERS[kind](connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError)
    expected = "55000" if b"CASE" in source or b"EXISTS" in source or b"WHEN" in source else "0A000"
    assert refused.value.orig.sqlstate == expected
    _assert_original(real_i, original)


@pytest.mark.parametrize(("kind", "source"), [
    ("index", b"CREATE UNIQUE INDEX q60_itp_index ON dayu_platform.q60_itp_probe (tenant_id, label DESC NULLS LAST);"),
    ("index", b"CREATE INDEX q60_itp_index ON dayu_platform.q60_itp_probe (tenant_id, label) WHERE true;"),
    ("index", b"CREATE INDEX q60_itp_index ON dayu_platform.q60_itp_probe (tenant_id, label) WHERE label = 'Original' AND other IS NULL;"),
    ("trigger", b"CREATE TRIGGER q60_itp_trigger AFTER INSERT ON dayu_platform.q60_itp_probe FOR EACH ROW EXECUTE FUNCTION dayu_platform.q60_itp_trigger();"),
    ("trigger", b"CREATE TRIGGER q60_itp_trigger AFTER TRUNCATE ON dayu_platform.q60_itp_probe FOR EACH STATEMENT EXECUTE FUNCTION dayu_platform.q60_itp_trigger('semi;colon', 'Unicode\xe4\xb8\xad\xe6\x96\x87');"),
    ("policy", b"CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe USING (true);"),
    ("policy", b"CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe AS PERMISSIVE FOR SELECT TO PUBLIC USING (label ~ '^Original$' AND other IS NULL);"),
    ("policy", b"CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe FOR INSERT TO dayu_platform_app WITH CHECK (label IN ('Original', 'Other'));"),
    ("policy", b"CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe FOR DELETE USING (label = 'Original' OR other IS NULL AND amount > 0);"),
])
def test_supported_defaults_events_and_boolean_forms(real_i: RealIState, kind: str, source: bytes) -> None:
    """参数为真实 I、类别及明确支持的原语义；返回无；默认值/事件/字面量/布尔结构误判或残留抛断言。"""
    original = _baseline(real_i)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, source)
        result = _HANDLERS[kind](connection, witness, before, source)
        assert result["result"] == "pass" and result["source_semantics_match"] is True
        connection.rollback()
    _assert_original(real_i, original)


def test_partial_index_predicate_mismatch_is_rejected(real_i: RealIState) -> None:
    """参数为独占真实 I；返回无；部分索引已创建谓词与源不等价却通过，或全根未恢复时抛断言。"""
    source = b"CREATE INDEX q60_itp_index ON dayu_platform.q60_itp_probe (tenant_id, label) WHERE label = 'Original';"
    wrong = source.replace(b"'Original'", b"'Other'")
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, wrong)
        handlers.verify_created_index(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == "Q60_INDEX_PREDICATE_MISMATCH"
    _assert_original(real_i, original)


@pytest.mark.parametrize(("kind", "extra"), [
    ("index", _INDEX.replace(b"INDEX q60_itp_index", b"INDEX q60_itp_extra_index")),
    ("trigger", _TRIGGER.replace(b"TRIGGER q60_itp_trigger", b"TRIGGER q60_itp_extra_trigger")),
    ("policy", _POLICY.replace(b"POLICY q60_itp_policy", b"POLICY q60_itp_extra_policy")),
])
def test_extra_same_kind_object_is_rejected(real_i: RealIState, kind: str, extra: bytes) -> None:
    """参数为真实 I、类别与额外同类 DDL；返回无；多索引/触发器/策略被忽略或根回滚不全抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _SOURCES[kind])
        _execute(connection, extra)
        _HANDLERS[kind](connection, witness, before, _SOURCES[kind])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


@pytest.mark.parametrize(("kind", "drop"), [
    ("index", "DROP INDEX dayu_platform.q60_itp_index"),
    ("trigger", "DROP TRIGGER q60_itp_trigger ON dayu_platform.q60_itp_probe"),
    ("policy", "DROP POLICY q60_itp_policy ON dayu_platform.q60_itp_probe"),
])
def test_missing_object_is_rejected(real_i: RealIState, kind: str, drop: str) -> None:
    """参数为真实 I、类别及删去刚创建对象的 DDL；返回无；缺对象被放行或根回滚不全抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _SOURCES[kind])
        _execute(connection, drop.encode())
        _HANDLERS[kind](connection, witness, before, _SOURCES[kind])
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _assert_original(real_i, original)


def test_policy_operator_precedence_is_not_erased(real_i: RealIState) -> None:
    """参数为真实 I；返回无；仅改变 AND/OR 优先级的错误 DDL 未被正确原文拒绝时抛断言。"""
    source = b"CREATE POLICY q60_itp_policy ON dayu_platform.q60_itp_probe USING (label = 'Original' OR other IS NULL AND amount > 0);"
    wrong = source.replace(b"label = 'Original' OR other IS NULL AND amount > 0", b"(label = 'Original' OR other IS NULL) AND amount > 0")
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, wrong)
        handlers.verify_created_policy(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == "Q60_POLICY_EXPRESSION_SOURCE_MISMATCH"
    _assert_original(real_i, original)


def test_policy_shadowed_function_binding_cannot_pass(real_i: RealIState) -> None:
    """参数为真实 I；返回无；同名用户函数借词法同名冒充 pg_catalog 绑定或残留时抛断言。"""
    original = _baseline(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _execute(connection, _PREPARE.encode())
        _execute(connection, b"CREATE FUNCTION dayu_platform.current_setting(text,boolean) RETURNS text LANGUAGE sql AS 'SELECT $1';")
        connection.exec_driver_sql("SET LOCAL search_path = dayu_platform, pg_catalog")
        before = tableguard.capture_table_catalog(connection, witness)
        _execute(connection, _POLICY)
        handlers.verify_created_policy(connection, witness, before, _POLICY)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == "Q60_POLICY_EXPRESSION_UNSUPPORTED"
    _assert_original(real_i, original)
