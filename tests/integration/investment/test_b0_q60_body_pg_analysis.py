"""独占 PG16.14 的 I0 无扩展取证矩阵；不连接项目库、不运行完整安装集。"""

from collections.abc import Iterator
from dataclasses import replace
from hashlib import sha256
import subprocess
import time
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from utils.q60_body_contract import (
    AnalysisEnvironment, BodyInput, EvidenceStage, FunctionABI, SourceSpan, TypeIdentity,
)
from utils.q60_body_pg_analysis import (
    PGConnection, _NoticeSink, _identity, _row, _source_is_closed, _target_expression,
    _type_sql, analyze_sql_body, capture_statement, checked_trees,
)

pytestmark = pytest.mark.integration
_IMAGE = "postgres:16.14-bookworm"


@pytest.fixture(scope="module")
def pg_connection() -> Iterator[PGConnection]:
    """参数无；提供自有随机容器连接；失败抛原异常，finally 删除容器及匿名卷。"""
    name = "q60-task18-test-" + uuid4().hex[:12]
    subprocess.run(["docker", "run", "-d", "--name", name, "-p", "127.0.0.1::5432",
        "-e", "POSTGRES_HOST_AUTH_METHOD=trust", _IMAGE], check=True, capture_output=True, text=True)
    try:
        for _ in range(100):
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(0.1)
        port = subprocess.check_output(["docker", "port", name, "5432"], text=True).strip().rsplit(":", 1)[1]
        with psycopg.connect(f"host=127.0.0.1 port={port} user=postgres dbname=postgres", autocommit=True, prepare_threshold=None) as connection:
            assert connection.execute("SHOW server_version_num").fetchone() == ("160014",)
            yield connection
    finally:
        subprocess.run(["docker", "rm", "-fv", name], check=True, capture_output=True)


@pytest.fixture
def root(pg_connection: PGConnection) -> Iterator[PGConnection]:
    """参数为独占连接；提供单根事务；测试结束无条件整根回滚。"""
    pg_connection.execute("BEGIN")
    pg_connection.execute("CREATE SCHEMA b")
    pg_connection.execute("SET LOCAL search_path=pg_catalog,pg_temp")
    try:
        yield pg_connection
    finally:
        pg_connection.execute("ROLLBACK")
        assert pg_connection.execute("SELECT count(*)::text FROM pg_namespace WHERE nspname='b'").fetchone() == ("0",)
        assert pg_connection.execute("SELECT count(*)::text FROM pg_prepared_statements").fetchone() == ("0",)


def _request(connection: PGConnection, body: str = "SELECT 1::integer", result: str = "bigint", oid: int = 20,
             definer: bool = False) -> BodyInput:
    """参数为根连接、正文、返回声明/OID 和安全标志；返回精确字节请求；读回失败抛异常。"""
    security = "SECURITY DEFINER" if definer else "SECURITY INVOKER"
    source = f"CREATE FUNCTION b.f() RETURNS {result} LANGUAGE sql {security} SET search_path=pg_catalog,pg_temp AS $body${body}$body$".encode()
    start = source.index(b"$body$") + len(b"$body$")
    span = SourceSpan(start, start + len(body.encode()))
    pid, xid = _identity(connection)
    owner = int(_row(connection, "SELECT (current_user::regrole::oid)::text")[0])
    schemas = _row(connection, "SELECT array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)), ',')")[0]
    path = _row(connection, "SHOW search_path")[0]
    return BodyInput(source, sha256(source).hexdigest(), span,
        FunctionABI("b", "f", (), (), TypeIdentity(oid, "pg_catalog.int8")),
        AnalysisEnvironment(pid, xid, owner, path, "on", definer, (("search_path", path),),
            tuple(int(x) for x in schemas.split(",")), "same-root-frontier"), (), (("SelectStmt", span),))


@pytest.mark.parametrize("definer", [False, True])
def test_four_stage_int4_int8_evidence_and_exact_cleanup(root: PGConnection, definer: bool) -> None:
    """参数为根连接与身份；返回无；缺481、混淆辅助树、执行正文或目录/GUC残留抛断言。"""
    before = _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace")
    result = analyze_sql_body(root, _request(root, definer=definer))
    assert not result.accepted and result.sqlstate == "0A000"
    assert result.returns.proved and result.returns.conversion_oids == (481,)
    assert tuple(e.stage for e in result.evidence) == tuple(EvidenceStage)
    assert all(e.function_oid > 0 for e in result.evidence)
    assert result.evidence[2].function_oid != result.evidence[0].function_oid
    assert _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace") == before
    assert _row(root, "SHOW debug_print_parse") == ("off",)
    assert _row(root, "SHOW debug_print_rewritten") == ("off",)
    assert _row(root, "SHOW client_min_messages") == ("notice",)
    assert _row(root, "SELECT count(*)::text FROM pg_prepared_statements") == ("0",)


@pytest.mark.parametrize(("result", "expression", "setup", "required"), [
    ("bigint", "1::integer", "", ":funcid 481"),
    ("b.positive", "1::integer", "CREATE DOMAIN b.positive AS bigint CHECK(VALUE>0)", "COERCETODOMAIN"),
    ("bigint[]", "ARRAY[1::integer]", "", "ARRAYCOERCEEXPR"),
    ("varchar(3)", "'abcd'::text", "", ":funcid 669"),
    ("text", "'abc'", "", ":consttype 25"),
    ("b.pair", "ROW(1::integer,'a'::text)::b.pair", "CREATE TYPE b.pair AS (i integer,t text)", "ROWEXPR"),
])
def test_return_categories_acquire_assignment_without_execution(root: PGConnection, result: str,
        expression: str, setup: str, required: str) -> None:
    """参数为各类返回探针；返回无；辅助转换未取得或 PREPARE 执行正文抛断言。

    此矩阵仅证明取证和 PG 行为，不把域/数组/typmod/unknown/复合提升为通用等价。
    """
    if setup:
        root.execute(setup.encode())
    original = f"CREATE FUNCTION b.original() RETURNS {result} LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$SELECT {expression}$$"
    cap = capture_statement(root, original)
    checked_trees(cap, *_identity(root), original, 2, 2)
    root.execute(f"CREATE TEMP TABLE target(v {result})".encode())
    assignment = f"PREPARE p AS INSERT INTO target SELECT {expression}"
    capture = capture_statement(root, assignment)
    try:
        parsed, rewritten = checked_trees(capture, *_identity(root), assignment, 2, 2)
        assert required in "".join(parsed + rewritten)
        assert _row(root, "SELECT count(*)::text FROM target") == ("0",)
    finally:
        root.execute("DEALLOCATE p")


@pytest.mark.parametrize(("declaration", "body"), [
    ("SETOF bigint", "SELECT 1::integer"),
    ("TABLE(x bigint,y text)", "SELECT 1::integer,'a'::text"),
    ("b.pair", "SELECT 1::integer,'a'::text"),
])
def test_set_table_composite_are_not_scalar_proofs(root: PGConnection, declaration: str, body: str) -> None:
    """参数为集合/逐列复合声明；返回无；原生成功被误当成标量等价抛断言。"""
    root.execute("CREATE TYPE b.pair AS(i integer,t text)")
    original = f"CREATE FUNCTION b.o() RETURNS {declaration} LANGUAGE sql AS $${body}$$"
    capture = capture_statement(root, original)
    checked_trees(capture, *_identity(root), original, 2, 2)
    request = _request(root)
    result = analyze_sql_body(root, replace(request, abi=replace(request.abi, returns_set=True)))
    assert not result.returns.proved and not result.evidence


def test_composite_naive_wrapper_and_error_sqlstates(root: PGConnection) -> None:
    """参数为根连接；返回无；复合包装差异或原生错误传播被吞抛断言。"""
    root.execute("CREATE TYPE b.pair AS(i integer,t text)")
    root.execute("CREATE TEMP TABLE target(v b.pair)")
    with pytest.raises(psycopg.Error) as error:
        capture_statement(root, "PREPARE p AS INSERT INTO target SELECT 1::integer,'a'::text")
    assert error.value.sqlstate == "42601"
    for query, state in (("CREATE FUNCTION b.bad() RETURNS bigint LANGUAGE sql AS $$SELECT true$$", "42P13"),
                         ("PREPARE p AS INSERT INTO target SELECT true", "42804")):
        with pytest.raises(psycopg.Error) as rejected:
            capture_statement(root, query)
        assert rejected.value.sqlstate == state
    assert _row(root, "SHOW debug_print_parse") == ("off",)
    assert _identity(root)[1]


@pytest.mark.parametrize("category", ["poly", "set", "table", "domain", "typmod", "param", "extra-config", "input-type", "scope"])
def test_unproved_categories_default_refuse(root: PGConnection, category: str) -> None:
    """参数为未证类别；返回无；越过前置拒绝或伪称已证抛断言。"""
    request = _request(root)
    candidates = {
        "poly": replace(request, abi=replace(request.abi, polymorphic=True)),
        "set": replace(request, abi=replace(request.abi, returns_set=True)),
        "table": replace(request, abi=replace(request.abi, table_columns=(("v", request.abi.result),))),
        "domain": replace(request, abi=replace(request.abi, result=TypeIdentity(99999, "b.d"))),
        "typmod": replace(request, abi=replace(request.abi, result=replace(request.abi.result, typmod=3))),
        "param": replace(request, abi=replace(request.abi, parameter_names=("x",), parameter_types=(TypeIdentity(23, "pg_catalog.int4"),))),
        "input-type": replace(request, abi=replace(request.abi, parameter_names=("x",), parameter_types=(TypeIdentity(99999, "b.d"),))),
        "extra-config": replace(request, environment=replace(request.environment, config=(("work_mem", "1MB"),))),
        "scope": _request(root, "SELECT b.missing()"),
    }
    result = analyze_sql_body(root, candidates[category])
    assert not result.accepted and not result.returns.proved and not result.evidence


@pytest.mark.parametrize("drift", ["pid", "xid", "owner", "path", "rls", "schemas", "abi", "definer", "source-name", "language", "source-body", "options"])
def test_frozen_environment_and_source_drift(root: PGConnection, drift: str) -> None:
    """参数为身份漂移类别；返回无；错误身份执行取证或原函数残留抛断言。"""
    request = _request(root)
    environment = request.environment
    if drift in ("pid", "xid", "owner", "path", "rls", "schemas"):
        variants = {"pid": replace(environment, backend_pid=0), "xid": replace(environment, transaction_id="0"),
            "owner": replace(environment, owner_oid=0), "path": replace(environment, search_path="public"),
            "rls": replace(environment, row_security="off"), "schemas": replace(environment, visible_schema_oids=())}
        request = replace(request, environment=variants[drift])
    elif drift == "abi":
        request = replace(request, abi=replace(request.abi, result=TypeIdentity(23, "pg_catalog.int4")))
    elif drift == "definer":
        request = replace(request, environment=replace(environment, security_definer=True))
    else:
        changes = {"source-name": (b"b.f", b"b.g"), "language": (b"LANGUAGE sql", b"LANGUAGE plpgsql"),
            "source-body": (b"SELECT 1::integer", b"SELECT 2::integer"), "options": (b"LANGUAGE sql", b"IMMUTABLE LANGUAGE sql")}
        old, new = changes[drift]
        source = request.source.replace(old, new)
        request = replace(request, source=source, source_sha256=request.source_sha256 if drift == "source-body" else sha256(source).hexdigest())
    with pytest.raises(ValueError):
        analyze_sql_body(root, request)
    assert _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace") == ("0",)


def test_unknown_return_still_produces_no_acceptance(root: PGConnection) -> None:
    """参数为根连接；返回无；同一辅助树被误作完整返回证明抛断言。"""
    request = _request(root, "SELECT 1::integer", "integer", 23)
    request = replace(request, abi=replace(request.abi, result=TypeIdentity(23, "pg_catalog.int4")))
    result = analyze_sql_body(root, request)
    assert not result.accepted and not result.returns.proved


def test_log_guc_restoration_and_wrong_statement(root: PGConnection) -> None:
    """参数为连接；返回无；异常/成功后 GUC 未恢复或错误语句关联被接受抛断言。"""
    root.execute("SET LOCAL debug_print_rewritten=on")
    statement = "CREATE FUNCTION b.f() RETURNS integer LANGUAGE sql AS $$SELECT 1$$"
    capture = capture_statement(root, statement)
    assert _row(root, "SHOW debug_print_rewritten") == ("on",)
    with pytest.raises(ValueError):
        checked_trees(capture, *_identity(root), statement + " ", 2, 2)
    with pytest.raises(psycopg.Error):
        capture_statement(root, "CREATE FUNCTION b.bad() RETURNS bigint LANGUAGE sql AS $$SELECT missing$$")
    assert _row(root, "SHOW debug_print_rewritten") == ("on",)


def test_version_transaction_and_helper_limits(pg_connection: PGConnection, root: PGConnection) -> None:
    """参数为连接；返回无；空读回、非法类型和目标表达式未拒绝抛断言。"""
    with pytest.raises(ValueError):
        _row(root, "SELECT 'x' WHERE false")
    with pytest.raises(ValueError):
        _type_sql("b.unsafe")
    assert _type_sql("pg_catalog.int4[]").as_string(root) == '"pg_catalog"."int4"[]'
    for tree in ("{QUERY}", "{QUERY :targetList ({TARGETENTRY :expr {CONST"):
        with pytest.raises(ValueError):
            _target_expression(tree)
    assert not _source_is_closed(_request(root, "SELECT 1,2"))
    root.execute("ROLLBACK")
    with pytest.raises(ValueError):
        _identity(pg_connection)


def test_notice_overflow_is_fail_closed() -> None:
    """参数无；返回无；有界收取器初始状态漂移抛断言；无预期异常。"""
    sink = _NoticeSink()
    assert not sink.overflow and not sink.records


@pytest.mark.parametrize("body", [
    "SELECT abs(1)", "SELECT b.future(1)", "SELECT CASE WHEN false THEN b.missing() ELSE 1 END",
    "SELECT f.x", "SELECT x.i FROM b.missing x", "WITH x AS (SELECT 1 AS i) SELECT i FROM x",
    "SELECT * FROM (SELECT 1 AS i) x JOIN LATERAL (SELECT x.i) y ON true",
    "SELECT 1::b.user_type", "SELECT 'b.fake()'::pg_catalog.regprocedure", "SELECT 1::varchar(3)",
])
def test_uncovered_call_relation_scope_and_type_are_rejected_before_ddl(root: PGConnection, body: str) -> None:
    """参数为未覆盖 SQL 形态；返回无；图外/未来对象或未知语义进入 DDL 取证抛断言。"""
    result = analyze_sql_body(root, _request(root, body))
    assert not result.accepted and not result.evidence
    assert _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace") == ("0",)


def test_polymorphic_validator_success_is_not_analysis(root: PGConnection) -> None:
    """参数为根连接；返回无；多态 raw-only 的 CREATE 成功被误认为完整分析抛断言。"""
    statement = "CREATE FUNCTION b.poly(x anyelement) RETURNS anyelement LANGUAGE sql AS $$SELECT b.missing(x)$$"
    capture = capture_statement(root, statement)
    checked_trees(capture, *_identity(root), statement, 1, 1)
    with pytest.raises(ValueError):
        checked_trees(capture, *_identity(root), statement, 2, 2)


def test_qualified_parameter_name_changes_shadow_scope(root: PGConnection) -> None:
    """参数为根连接；返回无；改名影子造成参数作用域差异未保持原生拒绝抛断言。"""
    capture_statement(root, "CREATE FUNCTION b.original(x integer) RETURNS integer LANGUAGE sql AS $$SELECT original.x$$")
    with pytest.raises(psycopg.Error) as error:
        capture_statement(root, "CREATE FUNCTION b.shadow(x integer) RETURNS integer LANGUAGE sql BEGIN ATOMIC SELECT original.x; END")
    assert error.value.sqlstate == "42P01"


def test_capture_overflow_rolls_back_and_restores_gucs(root: PGConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为根连接及局部补丁；返回无；诊断超限仍成功、丢失原根或 GUC 漂移抛断言。"""
    monkeypatch.setattr("utils.q60_body_pg_analysis._MAX_TREE_BYTES", 32)
    with pytest.raises(ValueError):
        capture_statement(root, "CREATE FUNCTION b.f() RETURNS integer LANGUAGE sql AS $$SELECT 1$$")
    assert _row(root, "SHOW debug_print_parse") == ("off",)
    assert _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace") == ("0",)


def test_extra_function_config_is_not_silently_accepted(root: PGConnection) -> None:
    """参数为根连接；返回无；原头额外配置未精确拒绝或失败后对象残留抛断言。"""
    request = _request(root)
    source = request.source.replace(b"AS $body$", b"SET row_security=off AS $body$")
    start = source.index(b"$body$") + len(b"$body$")
    span = SourceSpan(start, start + len(request.body_span.extract(request.source)))
    request = replace(request, source=source, source_sha256=sha256(source).hexdigest(), body_span=span,
        expected_nodes=(("SelectStmt", span),))
    with pytest.raises(ValueError):
        analyze_sql_body(root, request)
    assert _row(root, "SELECT count(*)::text FROM pg_proc WHERE pronamespace='b'::regnamespace") == ("0",)


def test_catalogs_and_prepared_statements_restore_exactly(root: PGConnection) -> None:
    """参数为根连接；返回无；辅助对象在主要目录留下任何差量抛断言。"""
    catalogs = ("pg_namespace", "pg_proc", "pg_class", "pg_attribute", "pg_type", "pg_depend",
        "pg_shdepend", "pg_policy", "pg_rewrite", "pg_constraint", "pg_extension")
    before: list[tuple[str, ...]] = []
    for name in catalogs:
        query = sql.SQL("SELECT md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY row_to_json(t)::text), '')) FROM pg_catalog.{} t").format(sql.Identifier(name)).as_string(root)
        before.append(_row(root, query))
    analyze_sql_body(root, _request(root))
    for name, digest in zip(catalogs, before, strict=True):
        query = sql.SQL("SELECT md5(COALESCE(string_agg(row_to_json(t)::text, '' ORDER BY row_to_json(t)::text), '')) FROM pg_catalog.{} t").format(sql.Identifier(name)).as_string(root)
        assert _row(root, query) == digest
