"""真实 I 上统一键约束验收：全部计划声明扫描、八个原件缺口及错源/隐式对象负例，全根回滚。"""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import check_q60_install_order as order
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source
from utils.q60_key_constraint import KeySource, compile_key_constraint_source, verify_created_key_constraint
from utils.q60_pg16_ast import array, parse_statement, record

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_POLICY = _ROOT / "docs/plans/q60-formal-20261125/creation-policy-v1.json"
_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_MAINTENANCE_SECONDS = 10.0
_POLL_SECONDS = 0.05
_ROLLBACK = "Q60_KEY_TEST_ROOT_ROLLBACK"
_TABLE = "dayu_platform.q60_key_child"
_UNIQUE = f"ALTER TABLE {_TABLE} ADD CONSTRAINT q60_key_test UNIQUE NULLS NOT DISTINCT (tenant,code);".encode()
_EXCLUDE = f"""ALTER TABLE {_TABLE} ADD CONSTRAINT q60_key_test EXCLUDE USING gist (
 tenant public.gist_uuid_ops WITH OPERATOR(pg_catalog.=),
 code COLLATE pg_catalog."C" public.gist_text_ops WITH OPERATOR(pg_catalog.=),
 (pg_catalog.tstzrange(starts,ends,'[)'::pg_catalog.text)) pg_catalog.range_ops WITH OPERATOR(pg_catalog.&&)
) WHERE (state IN ('ACTIVE','FROZEN','CLOSED')) NOT DEFERRABLE;""".encode()


@dataclass(frozen=True)
class Declaration:
    """固定计划中的真实源、独立AST语义与精确步骤号。"""

    step: str
    source: bytes
    specification: KeySource


class _Rollback(Exception):
    """正例完成后自然退出整个根事务，绝不保留扩展或约束。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本模块独占且最终销毁的真实I集群；返回无；停维护/等待失败抛异常，不裁减目录断言。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _MAINTENANCE_SECONDS
        while True:
            disabled = connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off"
            workers = connection.exec_driver_sql("SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one()
            if disabled and workers == 0:
                break
            assert monotonic() < deadline
            sleep(_POLL_SECONDS)


def _snapshot(engine: Engine) -> bytes:
    """参数为独占真实I引擎；返回全部目录/TOAST/依赖/历史字节；原锁或严格准入失败传播异常。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return json.dumps(tables.capture_table_catalog(connection, witness), sort_keys=True, separators=(",", ":")).encode()


def _restored(state: RealIState, before: bytes, anchor: bytes) -> None:
    """参数为真实I与原目录/anchor；返回无；根回滚、严格I或全字段比较不符抛断言。"""
    assert _snapshot(state.engine) == before and state.anchor.read_bytes() == anchor


def _source(step: dict[str, JsonValue], cache: dict[str, bytes]) -> bytes:
    """参数为冻结步骤与原件缓存；返回原字节selector；原件/单元SHA或形状漂移抛断言。"""
    reference = record(step["source_reference"])
    path = order.text_value(reference["source"])
    raw = cache.setdefault(path, read_source(_ROOT, _ROOT.parent, path))
    assert len(raw) == reference["asset_bytes"] and sha256(raw).hexdigest() == reference["asset_sha256"]
    start, end = array(reference["selector"])
    assert type(start) is int and type(end) is int
    source = raw[start:end]
    assert sha256(source).hexdigest() == reference["sha256"]
    return source


@lru_cache(maxsize=1)
def _declarations() -> tuple[tuple[Declaration, ...], dict[str, bytes], int]:
    """参数无；返回全部原P/U/F/X声明、真父表DDL与CHECK数量；原计划或任何声明解析失败即抛异常。"""
    raw = _POLICY.read_bytes()
    assert sha256(raw).hexdigest() == _POLICY_SHA
    document: JsonValue = json.loads(raw)
    assert isinstance(document, dict)
    declarations: list[Declaration] = []
    tables_by_name: dict[str, bytes] = {}
    cache: dict[str, bytes] = {}
    checks = 0
    for step in order.rows(document, "steps"):
        if step["object_type"] == "table":
            name = order.text_value(step["object"]).removeprefix("table:")
            source = _source(step, cache)
            if "CreateStmt" in parse_statement(source):
                tables_by_name[name] = source
        elif step["object_type"] == "constraint":
            source = _source(step, cache)
            alter = record(parse_statement(source)["AlterTableStmt"])
            command = record(record(array(alter["cmds"])[0])["AlterTableCmd"])
            kind = record(record(command["def"])["Constraint"])["contype"]
            if kind == "CONSTR_CHECK":
                checks += 1
            else:
                declarations.append(Declaration(order.text_value(step["id"]), source, compile_key_constraint_source(source)))
    return tuple(declarations), tables_by_name, checks


def _predecessors(connection: Connection, *, extension: bool) -> None:
    """参数为测试根连接及是否需要扩展；返回无；创建本处理器专用空表/扩展失败传播原异常，全部随根回滚。"""
    if extension:
        connection.exec_driver_sql("CREATE EXTENSION btree_gist WITH SCHEMA public")
    connection.exec_driver_sql("CREATE TABLE dayu_platform.q60_key_parent(id bigint PRIMARY KEY,tenant uuid,code text,UNIQUE(tenant,code))")
    connection.exec_driver_sql(f"CREATE TABLE {_TABLE}(id bigint,tenant uuid,code text,code2 text,starts timestamptz,ends timestamptz,state varchar(16))")


def _result(result: dict[str, JsonValue], source: bytes) -> None:
    """参数为handler结果与原源；返回无；实际OID/owner/完整后像或验证标志失配抛断言。"""
    assert result["validation_status"] == "ran" and result["result"] == "pass"
    assert result["source_semantics_match"] is result["exact_object_delta"] is True
    assert type(result["oid"]) is int and result["oid"] > 0
    row = record(result["catalog_row"])
    assert row["oid"] == str(result["oid"]) and result["source_sha256"] == sha256(source).hexdigest()
    assert isinstance(result["owner"], str) and isinstance(result["catalog"], dict)


def test_all_plan_key_declarations_are_natively_compiled_without_remaining_decl_gap() -> None:
    """参数无；返回无；708个原键声明任一漏解析或8项decl仍未支持抛断言，不把解析数冒称安装数。"""
    declarations, _, checks = _declarations()
    assert Counter(item.specification.kind for item in declarations) == {"p": 87, "u": 223, "f": 396, "x": 2}
    assert len(declarations) == 708 and checks == 1628
    assert sum(item.specification.nulls_not_distinct for item in declarations) == 6
    print("Q60_KEY_DECL: 708/708 native AST PASS; P87/U223/F396/X2; NULLS_NOT_DISTINCT6/6; EXCLUDE2/2; CHECK1628 owned by controller; parse is not install")


@pytest.mark.parametrize("kind", ["p", "u", "und", "ud", "f", "fd", "x", "xd"])
def test_real_common_key_variants_and_implicit_objects(real_i: RealIState, kind: str) -> None:
    """参数为真实I及P/U/F/X变体；返回无；精确索引/触发器/后像或全根恢复失败抛异常。"""
    sources = {
        "p": f"ALTER TABLE {_TABLE} ADD CONSTRAINT q60_key_test PRIMARY KEY(id);".encode(),
        "u": _UNIQUE.replace(b" NULLS NOT DISTINCT", b""), "und": _UNIQUE,
        "ud": _UNIQUE.replace(b";", b" DEFERRABLE INITIALLY DEFERRED;"),
        "f": f"ALTER TABLE {_TABLE} ADD CONSTRAINT q60_key_test FOREIGN KEY(tenant,code) REFERENCES dayu_platform.q60_key_parent(tenant,code) MATCH FULL ON UPDATE CASCADE ON DELETE SET NULL NOT VALID;".encode(),
        "fd": f"ALTER TABLE {_TABLE} ADD CONSTRAINT q60_key_test FOREIGN KEY(id) REFERENCES dayu_platform.q60_key_parent(id) DEFERRABLE INITIALLY DEFERRED;".encode(),
        "x": _EXCLUDE, "xd": _EXCLUDE.replace(b"NOT DEFERRABLE", b"DEFERRABLE INITIALLY DEFERRED"),
    }
    source = sources[kind]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _predecessors(connection, extension=kind.startswith("x"))
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
        result = verify_created_key_constraint(connection, witness, before, source)
        _result(result, source)
        assert result["catalog"] == tables.capture_table_catalog(connection, witness)
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("ordinal", range(8))
def test_all_eight_original_plan_decl_gaps_are_really_created_and_checked(real_i: RealIState, ordinal: int) -> None:
    """参数为真实I及8个原件缺口序号；返回无；真原表/原约束的类型、opclass、operator、WHERE或恢复不符抛异常。"""
    declarations, table_sources, _ = _declarations()
    gaps = [item for item in declarations if item.specification.nulls_not_distinct or item.specification.kind == "x"]
    declaration = gaps[ordinal]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        if declaration.specification.kind == "x":
            connection.exec_driver_sql("CREATE EXTENSION btree_gist WITH SCHEMA public")
        connection.exec_driver_sql(table_sources[declaration.specification.relation].decode(), execution_options={"no_parameters": True})
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(declaration.source.decode(), execution_options={"no_parameters": True})
        result = verify_created_key_constraint(connection, witness, before, declaration.source)
        _result(result, declaration.source)
        print(f"Q60_KEY_ORIGINAL_GAP: {declaration.step} {declaration.specification.name} real create/postcheck PASS")
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


@pytest.mark.parametrize(("source", "actual", "mutation"), [
    (_UNIQUE, _UNIQUE.replace(b" NULLS NOT DISTINCT", b""), ""),
    (_UNIQUE, _UNIQUE.replace(b"tenant,code", b"code,tenant"), ""),
    (_UNIQUE, _UNIQUE.replace(b"tenant,code", b"tenant,code2"), ""),
    (_UNIQUE, _UNIQUE.replace(b";", b" DEFERRABLE INITIALLY DEFERRED;"), ""),
    (_EXCLUDE, _EXCLUDE.replace(b"'[)'", b"'[]'"), ""),
    (_EXCLUDE, _EXCLUDE.replace(b"'FROZEN'", b"'PAUSED'"), ""),
    (_EXCLUDE, _EXCLUDE.replace(b"OPERATOR(pg_catalog.=)", b"OPERATOR(pg_catalog.<>)", 1), ""),
    (_EXCLUDE, _EXCLUDE.replace(b'pg_catalog."C"', b'pg_catalog."POSIX"'), ""),
    (_EXCLUDE, _EXCLUDE, f"ALTER INDEX dayu_platform.q60_key_test SET (fillfactor=80)"),
    (_UNIQUE, _UNIQUE, "CREATE INDEX q60_extra_index ON dayu_platform.q60_key_child(id)"),
    (_UNIQUE, _UNIQUE, "CREATE TYPE dayu_platform.q60_extra_type AS (id integer)"),
    (_UNIQUE, _UNIQUE, "ALTER TABLE dayu_platform.organizations SET (fillfactor=80)"),
])
def test_wrong_actual_ddl_never_passes_correct_original_source(real_i: RealIState, source: bytes, actual: bytes, mutation: str) -> None:
    """参数为真实I、正确源与错误实际DDL/目录；返回无；错源/额外对象被接纳或根恢复失败抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _predecessors(connection, extension=b"EXCLUDE" in source)
        before = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(actual.decode(), execution_options={"no_parameters": True})
        if mutation:
            connection.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        verify_created_key_constraint(connection, witness, before, source)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


def test_opclass_wrong_source_is_rejected_by_real_identity(real_i: RealIState) -> None:
    """参数为独占真实I；返回无；同族同类型替代opclass的实际OID不同必须拒绝，随后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _predecessors(connection, extension=True)
        connection.exec_driver_sql("CREATE OPERATOR CLASS dayu_platform.q60_uuid_alias FOR TYPE uuid USING gist FAMILY public.gist_uuid_ops AS STORAGE public.gbtreekey32")
        before = tables.capture_table_catalog(connection, witness)
        actual = _EXCLUDE.replace(b"public.gist_uuid_ops", b"dayu_platform.q60_uuid_alias")
        connection.exec_driver_sql(actual.decode(), execution_options={"no_parameters": True})
        verify_created_key_constraint(connection, witness, before, _EXCLUDE)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


def test_missing_btree_gist_is_native_42704_not_silently_installed(real_i: RealIState) -> None:
    """参数为真实I且没有测试扩展的库；返回无；缺opclass必须原生42704，不自动装扩展，随后全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        _predecessors(connection, extension=False)
        assert connection.exec_driver_sql("SELECT count(*) FROM pg_extension WHERE extname='btree_gist'").scalar_one() == 0
        connection.exec_driver_sql(_EXCLUDE.decode(), execution_options={"no_parameters": True})
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42704"
    _restored(real_i, original, anchor)
