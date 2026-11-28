"""任务32：自有断网 PG16.14 的返回 ABI、unknown 时机与集合协议反例。"""

from collections.abc import Iterator
from dataclasses import replace
import json
from pathlib import Path
import re
import socket
import subprocess
from threading import Thread
import time
from uuid import uuid4

import psycopg
import pytest

from tests.integration.investment.test_b0_q60_body_calls import _relay
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _request, _type
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_body_contract import BodyAnalysisResult, BodyInput
from utils.q60_body_pg_analysis import PGConnection, StatementCapture
from utils.q60_body_returns import verify_return_abi

pytestmark = pytest.mark.integration
_OUTPUT = Path("workspace/tmp/q60-task32")
_IMAGE = "postgres:16.14-bookworm"
_READY_ATTEMPTS = 100
_READY_DELAY = 0.1
_JOIN_SECONDS = 10
# PG16.14 pg_type.h 的 IsPolymorphicType 两族；不把 any 或 unknown 当多态具体化。
_POLYMORPHIC_TYPES = frozenset(("anyarray", "anyelement", "anynonarray", "anyenum",
    "anyrange", "anymultirange", "anycompatible", "anycompatiblearray",
    "anycompatiblenonarray", "anycompatiblerange", "anycompatiblemultirange"))


@pytest.fixture(scope="module")
def pg_connection() -> Iterator[PGConnection]:
    """参数无；返回本任务独占连接；启动或测试失败也删除容器/匿名卷，异常传播。"""
    name = "q60-task32-" + uuid4().hex[:12]
    subprocess.run(["docker", "run", "-d", "--network", "none", "--name", name,
                    "--label", "q60.task=32", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", _IMAGE],
                   check=True, capture_output=True)
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    try:
        for _ in range(_READY_ATTEMPTS):
            if subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                              capture_output=True).returncode == 0:
                break
            time.sleep(_READY_DELAY)
        inspect = subprocess.check_output(["docker", "inspect", "-f",
            "{{.HostConfig.NetworkMode}} {{json .HostConfig.PortBindings}} {{json .HostConfig.Binds}}", name], text=True).strip()
        assert inspect == "none {} null"
        (_OUTPUT / "container.txt").write_text(name + "\n" + inspect + "\n")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            relay = Thread(target=_relay, args=(listener, name), daemon=True)
            relay.start()
            try:
                with psycopg.connect(host="127.0.0.1", port=listener.getsockname()[1], user="postgres",
                        dbname="postgres", sslmode="disable", autocommit=True, prepare_threshold=None) as connection:
                    assert connection.execute("SHOW server_version_num").fetchone() == ("160014",)
                    yield connection
            finally:
                relay.join(timeout=_JOIN_SECONDS)
                assert not relay.is_alive()
    finally:
        receipt = subprocess.check_output(["docker", "rm", "-fv", name], text=True)
        (_OUTPUT / "container-removal.txt").write_text(receipt)
        assert not subprocess.check_output(["docker", "ps", "-aq", "--filter", "name=^/" + name + "$"], text=True).strip()


@pytest.fixture
def root(pg_connection: PGConnection) -> Iterator[PGConnection]:
    """参数为自有连接；返回新根事务；每例回滚并断言函数/schema/准备语句无残留，错误传播。"""
    pg_connection.execute("BEGIN; CREATE SCHEMA b; SET LOCAL search_path=pg_catalog,pg_temp")
    try:
        yield pg_connection
    finally:
        pg_connection.execute("ROLLBACK")
        assert pg_connection.execute("SELECT count(*)::text FROM pg_namespace WHERE nspname='b'").fetchone() == ("0",)
        assert pg_connection.execute("SELECT count(*)::text FROM pg_prepared_statements").fetchone() == ("0",)


def _capture(root: PGConnection, name: str, result: str, body: str, arguments: str = "") -> StatementCapture:
    """参数为根、名称、返回声明、可信探针正文与参数；返回同步树；原生错误原样传播。"""
    statement = f"CREATE FUNCTION b.{name}({arguments}) RETURNS {result} LANGUAGE sql AS $q${body}$q$"
    captured = pg._capture(root, statement)
    path = _OUTPUT / (name + ".json")
    path.write_text(json.dumps({"statement": statement, "pid": captured.backend_pid,
        "xid": captured.transaction_id, "sha256": captured.statement_sha256,
        "notices": [{"message": n.message, "detail": n.detail, "state": n.state} for n in captured.notices]}, indent=2))
    return captured


def _fails(root: PGConnection, statement: str, state: str) -> None:
    """参数为根、探针 SQL 与预期 SQLSTATE；返回无；不匹配抛断言，保存点恢复根。"""
    with pytest.raises(psycopg.Error) as caught:
        with root.transaction():
            root.execute(statement.encode())
    assert caught.value.sqlstate == state


def test_all_builtin_scalar_and_array_return_shapes(root: PGConnection) -> None:
    """参数为根；穷举本镜像内置可声明具体类型的同型/多列错误；失败抛断言。"""
    rows = root.execute("""SELECT t.oid::text,t.typname,t.typtype::text,
        EXISTS(SELECT 1 FROM pg_type e WHERE e.typarray=t.oid)::text
        FROM pg_type t WHERE t.typnamespace='pg_catalog'::regnamespace
        AND t.oid<16384 AND t.typisdefined AND t.typtype IN ('b','r','m') ORDER BY t.oid""").fetchall()
    assert rows
    for oid, name, kind, is_array in rows:
        qualified = 'pg_catalog."' + name + '"'
        capture = _capture(root, "type_" + oid, qualified, "SELECT $1", qualified)
        assert len(capture.notices) == 4
        assert any(":paramtype " + oid + " " in notice.detail for notice in capture.notices)
        _fails(root, f"CREATE FUNCTION b.bad_{oid}({qualified}) RETURNS {qualified} LANGUAGE sql AS $$SELECT $1,$1$$", "42P13")
    (_OUTPUT / "builtin-types.json").write_text(json.dumps(rows, indent=2))


def test_all_builtin_pseudotypes_follow_validator_exceptions(root: PGConnection) -> None:
    """参数为根；穷举伪类型的record/void/多态例外与禁止返回；失败抛断言。"""
    rows = root.execute("SELECT oid::text,typname,typcategory::text FROM pg_type "
        "WHERE typnamespace='pg_catalog'::regnamespace AND typtype='p' ORDER BY oid").fetchall()
    assert rows
    for oid, name, category in rows:
        qualified = 'pg_catalog."' + name + '"'
        if name == "record":
            _capture(root, "pseudo_" + oid, qualified, "SELECT 1,true")
        elif name == "void":
            _capture(root, "pseudo_" + oid, qualified, "SELECT 1")
        elif name in _POLYMORPHIC_TYPES:
            capture = _capture(root, "pseudo_" + oid, qualified, "SELECT $1", qualified)
            assert len(capture.notices) == 2
        else:
            _fails(root, f"CREATE FUNCTION b.pseudo_{oid}() RETURNS {qualified} LANGUAGE sql AS $$SELECT 1$$", "42P13")
    (_OUTPUT / "builtin-pseudotypes.json").write_text(json.dumps(rows, indent=2))


@pytest.mark.parametrize(("body", "oid", "parameters"), [
    ("SELECT 1", 20, ()), ("SELECT $1", 16, (16,)),
    ("SELECT $1", 21, (21,)), ("SELECT $1", 23, (23,)),
    ("SELECT $1", 20, (20,)), ("SELECT $1", 20, (23,)),
    ("SELECT $1", 1000, (1000,)), ("SELECT $1", 1005, (1005,)),
    ("SELECT $1", 1007, (1007,)), ("SELECT $1", 1016, (1016,)),
    ("SELECT $1", 1016, (1007,)), ("SELECT '{}'::jsonb", 3802, ()),
])
def test_existing_proofs_have_complete_return_conversion(root: PGConnection, body: str, oid: int,
                                                        parameters: tuple[int, ...]) -> None:
    """参数为根与已有支持域；返回无；独立复核不得丢481或数组元素证据，失败抛断言。"""
    request = _request(root, body, _type(oid), tuple(_type(item) for item in parameters))
    analysis = pg.analyze_sql_body(root, request)
    proof = verify_return_abi(request, analysis)
    assert proof.proved, proof.reason
    assert proof.conversion_oids == analysis.returns.conversion_oids


def test_unknown_is_resolved_before_function_return_check(root: PGConnection) -> None:
    """参数为根；返回无；实证函数unknown先成text，INSERT直接上下文不同，失败抛断言。"""
    capture = _capture(root, "unknown_text", "text", "SELECT '1'")
    assert ":consttype 25 " in capture.notices[2].detail
    _fails(root, "CREATE FUNCTION b.unknown_int() RETURNS bigint LANGUAGE sql AS $$SELECT '1'$$", "42P13")
    root.execute("CREATE TEMP TABLE ret_unknown(v bigint)")
    assignment = pg._capture(root, "PREPARE unknown_bridge AS INSERT INTO ret_unknown SELECT '1'")
    assert any(":consttype 20 " in n.detail for n in assignment.notices)
    root.execute("DEALLOCATE unknown_bridge")
    _capture(root, "unknown_explicit", "bigint", "SELECT '1'::bigint")
    _fails(root, "CREATE FUNCTION b.bad_unknown() RETURNS bigint LANGUAGE sql AS $$SELECT 'x'::bigint$$", "22P02")


@pytest.mark.parametrize(("declaration", "body", "readback", "table_type", "state"), [
    ("varchar(3)", "SELECT 'abcdef'::varchar", "SELECT length(b.tm())::text", "varchar(3)", "22001"),
    ("char(3)", "SELECT 'abcdef'::char(6)", "SELECT length(b.tm())::text", "char(3)", "22001"),
    ("numeric(3,1)", "SELECT 12345.67::numeric", "SELECT b.tm()::text", "numeric(3,1)", "22003"),
])
def test_function_typmod_is_not_table_column_typmod(root: PGConnection, declaration: str, body: str,
                                                   readback: str, table_type: str, state: str) -> None:
    """参数为根及长度/精度案例；返回无；同声明函数不执行表列typmod，失败抛断言。"""
    _capture(root, "tm", declaration, body)
    assert root.execute(readback.encode()).fetchone() == (("12345.67",) if declaration.startswith("numeric") else ("6",))
    root.execute(("CREATE TEMP TABLE typmod_target(v " + table_type + ")").encode())
    _fails(root, "INSERT INTO typmod_target " + body, state)


def test_collation_propagation_is_not_return_type_oid(root: PGConnection) -> None:
    """参数为根；返回无；相同text OID而显式C与POSIX节点不同；失败抛断言。"""
    first = _capture(root, "coll_c", "text", 'SELECT $1 COLLATE "C"', "text")
    second = _capture(root, "coll_posix", "text", 'SELECT $1 COLLATE "POSIX"', "text")
    assert first.notices[2].detail != second.notices[2].detail
    assert ":collOid 950 " in first.notices[2].detail
    assert ":collOid 951 " in second.notices[2].detail
    assert root.execute("SELECT pg_collation_for(b.coll_c('a'))::text").fetchone() == ('"default"',)
    _fails(root, 'CREATE FUNCTION b.bad_coll() RETURNS int LANGUAGE sql AS $$SELECT 1 COLLATE "C"$$', "42804")


def test_domain_constraints_are_runtime_obligations(root: PGConnection) -> None:
    """参数为根；返回无；域CREATE可过但约束/NOT NULL运行时失败，失败抛断言。"""
    root.execute("CREATE DOMAIN b.positive AS bigint CHECK(VALUE>0); CREATE DOMAIN b.nonnull AS bigint NOT NULL")
    _capture(root, "domain_good", "b.positive", "SELECT 1")
    _capture(root, "domain_bad", "b.positive", "SELECT -1")
    _capture(root, "domain_null", "b.nonnull", "SELECT NULL::bigint")
    assert root.execute("SELECT b.domain_good()::text").fetchone() == ("1",)
    _fails(root, "SELECT b.domain_bad()", "23514")
    _fails(root, "SELECT b.domain_null()", "23502")
    _fails(root, "CREATE FUNCTION b.domain_type() RETURNS b.positive LANGUAGE sql AS $$SELECT true$$", "42P13")


def test_composite_flat_row_and_dropped_columns(root: PGConnection) -> None:
    """参数为根；返回无；整行/逐列/丢弃列与单列表桥差别有直接反例，失败抛断言。"""
    root.execute("CREATE TABLE b.rowtype(a bigint, gone text, z boolean); ALTER TABLE b.rowtype DROP COLUMN gone")
    _capture(root, "row_flat", "b.rowtype", "SELECT 1,true")
    _capture(root, "row_whole", "b.rowtype", "SELECT ROW(1,true)::b.rowtype")
    assert root.execute("SELECT (b.row_flat()).a::text,(b.row_whole()).z::text").fetchone() == ("1", "true")
    _fails(root, "CREATE FUNCTION b.row_bad() RETURNS b.rowtype LANGUAGE sql AS $$SELECT true,1$$", "42P13")
    root.execute("CREATE TEMP TABLE row_target(v b.rowtype)")
    _fails(root, "PREPARE row_naive AS INSERT INTO row_target SELECT 1,true", "42601")
    _fails(root, "CREATE FUNCTION b.row_many() RETURNS b.rowtype LANGUAGE sql AS $$SELECT 1,true,3$$", "42P13")


def test_setof_table_order_and_scalar_cardinality(root: PGConnection) -> None:
    """参数为根；返回无；集合/标量基数及OUT顺序不能互换，失败抛断言。"""
    _capture(root, "set_good", "SETOF bigint", "SELECT 1 UNION ALL SELECT 2")
    _capture(root, "scalar_many", "bigint", "SELECT 1 UNION ALL SELECT 2")
    assert root.execute("SELECT count(*)::text FROM b.set_good()").fetchone() == ("2",)
    assert root.execute("SELECT b.scalar_many()::text").fetchone() == ("1",)
    _capture(root, "table_good", "TABLE(a bigint,z boolean)", "SELECT 1,true")
    assert root.execute("SELECT a::text,z::text FROM b.table_good()").fetchone() == ("1", "true")
    _fails(root, "CREATE FUNCTION b.table_order() RETURNS TABLE(a bigint,z boolean) LANGUAGE sql AS $$SELECT true,1$$", "42P13")
    _fails(root, "CREATE FUNCTION b.table_arity() RETURNS TABLE(a bigint,z boolean) LANGUAGE sql AS $$SELECT 1$$", "42P13")
    _fails(root, "CREATE FUNCTION b.set_bad() RETURNS SETOF bigint LANGUAGE sql AS $$SELECT true$$", "42P13")
    _capture(root, "table_names", "TABLE(a bigint,z bigint)", "SELECT 2 AS z,1 AS a")
    assert root.execute("SELECT a::text,z::text FROM b.table_names()").fetchone() == ("2", "1")


def test_array_element_conversion_and_domain_array(root: PGConnection) -> None:
    """参数为根；返回无；数组转换需元素481与域元素约束，失败抛断言。"""
    _capture(root, "array_good", "bigint[]", "SELECT $1", "integer[]")
    assert root.execute("SELECT b.array_good(ARRAY[1,2])::text").fetchone() == ("{1,2}",)
    _fails(root, "CREATE FUNCTION b.array_bad() RETURNS bigint[] LANGUAGE sql AS $$SELECT ARRAY[true]$$", "42P13")
    root.execute("CREATE DOMAIN b.positive AS bigint CHECK(VALUE>0)")
    _capture(root, "domain_array", "b.positive[]", "SELECT ARRAY[-1]::bigint[]")
    _fails(root, "SELECT b.domain_array()", "23514")


def test_polymorphic_validator_skips_semantics(root: PGConnection) -> None:
    """参数为根；返回无；多态缺调用仅有utility树，执行才报错，失败抛断言。"""
    capture = _capture(root, "poly", "anyelement", "SELECT b.missing($1)", "anyelement")
    assert len(capture.notices) == 2
    _fails(root, "SELECT b.poly(1)", "42883")
    _capture(root, "poly_good", "anyelement", "SELECT $1", "anyelement")
    assert root.execute("SELECT b.poly_good(1)::text").fetchone() == ("1",)


def test_return_next_is_pl_control_flow_not_sql_return_coercion(root: PGConnection) -> None:
    """参数为根；返回无；SQL集合与PL追加/延迟转换分离，失败抛断言。"""
    root.execute("CREATE FUNCTION b.next_good() RETURNS SETOF bigint LANGUAGE plpgsql AS $$BEGIN RETURN NEXT 1; RETURN NEXT 2; RETURN; END$$")
    assert root.execute("SELECT count(*)::text FROM b.next_good()").fetchone() == ("2",)
    _fails(root, "CREATE FUNCTION b.next_scalar() RETURNS bigint LANGUAGE plpgsql AS $$BEGIN RETURN NEXT 1; END$$", "42804")
    _fails(root, "CREATE FUNCTION b.next_sql() RETURNS SETOF bigint LANGUAGE sql AS $$RETURN NEXT 1$$", "42601")
    root.execute("CREATE FUNCTION b.next_bad() RETURNS SETOF bigint LANGUAGE plpgsql AS $$BEGIN RETURN NEXT 'bad'::text; RETURN; END$$")
    _fails(root, "SELECT * FROM b.next_bad()", "22P02")


def test_void_dml_is_not_single_scalar_result(root: PGConnection) -> None:
    """参数为根；返回无；void DML与缺RETURNING标量不同，失败抛断言。"""
    root.execute("CREATE TABLE b.target(v int)")
    _capture(root, "void_good", "void", "INSERT INTO b.target VALUES(1)")
    assert root.execute("SELECT count(*)::text FROM b.target").fetchone() == ("0",)
    _fails(root, "CREATE FUNCTION b.void_bad() RETURNS int LANGUAGE sql AS $$INSERT INTO b.target VALUES(1)$$", "42P13")


@pytest.fixture
def live_analysis(root: PGConnection) -> tuple[BodyInput, BodyAnalysisResult]:
    """参数为根；返回真实int4→int8请求与完整证据；分析失败抛断言。"""
    request = _request(root)
    result = pg.analyze_sql_body(root, request)
    assert result.accepted
    return request, result


@pytest.mark.parametrize(("old", "new"), [
    (":funcid 481", ":funcid 754"), (":funcformat 2", ":funcformat 1"),
    (":location -1", ":location 0"), (":funccollid 0", ":funccollid 950"),
    (":vartypmod -1", ":vartypmod 7"), (":vartype 23", ":vartype 20"),
    (":varattno 1", ":varattno 2"), (":funcretset false", ":funcretset true"),
    (":consttype 23", ":consttype 25"),
])
def test_return_conversion_mutations(live_analysis: tuple[BodyInput, BodyAnalysisResult], old: str, new: str) -> None:
    """参数为真实证据与字段攻击；返回无；转换链、源、typmod、collation错误必须拒绝。"""
    request, analysis = live_analysis
    assignment = analysis.evidence[-1]
    pattern = re.escape(old).replace(r"\ ", r"\s+") + r"\b"
    assert any(re.search(pattern, tree) for tree in assignment.trees)
    mutated = replace(assignment, trees=tuple(re.sub(pattern, new, tree) for tree in assignment.trees))
    evidence = (*analysis.evidence[:-1], mutated)
    result = replace(analysis, evidence=evidence, returns=replace(analysis.returns, evidence=evidence))
    assert not verify_return_abi(request, result).proved
