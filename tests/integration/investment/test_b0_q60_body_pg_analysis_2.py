"""任务22的独占 network-none PG16.14 实库矩阵，不连接项目数据库。"""

from collections.abc import Iterator
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import os
import socket
import subprocess
from threading import Thread
import time
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from utils.q60_body_contract import AnalysisEnvironment, BodyInput, FunctionABI, SourceSpan, TypeIdentity
from utils import q60_body_pg_analysis_2 as bridge
from utils.q60_body_pg_analysis import PGConnection, StatementCapture, capture_statement, checked_trees
from utils.q60_pg16_ast import array, record, parse_statement
from utils.q60_post_create import compile_function_source
from utils.check_q60_install_order import tokens as sql_tokens
from utils.run_q60_dependency_closed import _unit_source

pytestmark = pytest.mark.integration
_IMAGE = "postgres:16.14-bookworm"


def _relay(listener: socket.socket, container: str) -> None:
    """参数为本机监听器和自有容器；转发唯一 libpq 流；网络断开结束，子进程始终回收。"""
    client, _ = listener.accept()
    process = subprocess.Popen(["docker", "exec", "-i", container, "bash", "-c",
        "exec 3<>/dev/tcp/127.0.0.1/5432; cat <&3 & cat >&3; kill $!"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert process.stdin is not None and process.stdout is not None
    upstream = Thread(target=_upload, args=(client, process), daemon=True)
    upstream.start()
    try:
        while data := os.read(process.stdout.fileno(), 65536):
            client.sendall(data)
    finally:
        client.close()
        process.terminate()
        process.wait(timeout=10)
        upstream.join(timeout=10)


def _upload(client: socket.socket, process: subprocess.Popen[bytes]) -> None:
    """参数为唯一客户和 docker exec 管道；转发客户端字节；EOF 关闭输入，无返回。"""
    assert process.stdin is not None
    try:
        while data := client.recv(65536):
            process.stdin.write(data)
            process.stdin.flush()
    except OSError:
        return
    finally:
        process.stdin.close()


@pytest.fixture(scope="module")
def pg_connection() -> Iterator[PGConnection]:
    """参数无；提供自有隔离 PG 连接；任何错误均清理容器、匿名卷和本机中继。"""
    name = "q60-task22-test-" + uuid4().hex[:12]
    subprocess.run(["docker", "run", "-d", "--network", "none", "--name", name,
        "-e", "POSTGRES_HOST_AUTH_METHOD=trust", _IMAGE], check=True, capture_output=True)
    try:
        for _ in range(100):
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(0.1)
        assert subprocess.check_output(["docker", "inspect", "-f", "{{.HostConfig.NetworkMode}}", name], text=True).strip() == "none"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            relay = Thread(target=_relay, args=(listener, name), daemon=True)
            relay.start()
            with psycopg.connect(host="127.0.0.1", port=listener.getsockname()[1], user="postgres", dbname="postgres",
                    sslmode="disable", autocommit=True, prepare_threshold=None) as connection:
                assert connection.execute("SHOW server_version_num").fetchone() == ("160014",)
                yield connection
            relay.join(timeout=10)
            assert not relay.is_alive()
    finally:
        subprocess.run(["docker", "rm", "-fv", name], check=True, capture_output=True)


@pytest.fixture
def root(pg_connection: PGConnection) -> Iterator[PGConnection]:
    """参数为独占连接；提供隔离根事务；结束无条件整根回滚并检查资源。"""
    pg_connection.execute("BEGIN")
    pg_connection.execute("CREATE SCHEMA b")
    pg_connection.execute("SET LOCAL search_path=pg_catalog,pg_temp")
    try:
        yield pg_connection
    finally:
        pg_connection.execute("ROLLBACK")
        assert pg_connection.execute("SELECT count(*)::text FROM pg_prepared_statements").fetchone() == ("0",)
        assert pg_connection.execute("SELECT count(*)::text FROM pg_namespace WHERE nspname='b'").fetchone() == ("0",)


def _request(connection: PGConnection, body: str = "SELECT 1", result: TypeIdentity = TypeIdentity(20, "pg_catalog.int8"),
             parameters: tuple[TypeIdentity, ...] = (), definer: bool = False) -> BodyInput:
    """参数为连接、正文、返回/输入类型和身份；返回原字节及独立节点清单；失败抛异常。"""
    inputs = ",".join(f"p{i+1} {t.sql_name}" for i, t in enumerate(parameters))
    security = "SECURITY DEFINER" if definer else "SECURITY INVOKER"
    source = f"CREATE FUNCTION b.f({inputs}) RETURNS {result.sql_name} LANGUAGE sql {security} SET search_path=pg_catalog,pg_temp AS $body${body}$body$".encode()
    start = source.index(b"$body$") + len(b"$body$")
    span = SourceSpan(start, start + len(body.encode()))
    row = bridge._row(connection, "SELECT pg_backend_pid()::text,pg_current_xact_id()::text,(current_user::regrole::oid)::text,current_setting('search_path'),current_setting('row_security')")
    visible = bridge._row(connection, "SELECT array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)),',')")[0]
    try:
        nodes = tuple((kind, span) for kind, span, _ in bridge.source_nodes(source, span))
    except ValueError:
        nodes = (("SelectStmt", span),)
    return BodyInput(source, sha256(source).hexdigest(), span,
        FunctionABI("b", "f", tuple(f"p{i+1}" for i in range(len(parameters))), parameters, result),
        AnalysisEnvironment(int(row[0]), row[1], int(row[2]), row[3], row[4], definer,
            (("search_path", row[3]),), tuple(int(x) for x in visible.split(",")), sha256(b"[]").hexdigest()), (), nodes)


@pytest.mark.parametrize(("body", "oid", "parameters"), [
    ("SELECT 1", 20, ()), ("SELECT 1", 23, ()),
    ("SELECT $1", 20, (23,)), ("SELECT $2", 20, (16, 23)),
    ("SELECT $1", 16, (16,)), ("SELECT $1", 21, (21,)), ("SELECT $1", 20, (20,)),
    ("SELECT $1", 1016, (1007,)), ("SELECT $1", 1007, (1007,)),
    ("SELECT $1", 1005, (1005,)), ("SELECT $1", 1000, (1000,)),
    ("SELECT ARRAY[1,2]", 1016, ()), ("SELECT ARRAY[[1,2],[3,4]]", 1016, ()),
    ("SELECT ARRAY[$1,$2]", 1016, (23,23)),
])
@pytest.mark.parametrize("definer", [False, True])
def test_proved_closed_domain(root: PGConnection, body: str, oid: int, parameters: tuple[int, ...], definer: bool) -> None:
    """参数为闭域正例和身份；返回无；字段、节点覆盖、转换或十五目录回滚不符抛断言。"""
    result_type = _type(oid)
    request = _request(root, body, result_type, tuple(_type(t) for t in parameters), definer)
    before = bridge._snapshot(root)
    result = bridge.analyze_sql_body(root, request)
    assert result.accepted and result.returns.proved and result.sqlstate == "00000"
    assert result.rejection is None
    assert result.coverage and all(c.evidence_paths and c.rejection_reason is None for c in result.coverage)
    assert result.returns.conversion_oids == ((481,) if oid in (20,1016) and (body != "SELECT $1" or parameters[0] not in (20,1016)) else ())
    assert bridge._snapshot(root) == before
    assert root.execute("SHOW debug_print_parse").fetchone() == ("off",)
    assert root.execute("SHOW client_min_messages").fetchone() == ("notice",)


def _type(oid: int) -> TypeIdentity:
    """参数为闭域 OID；返回规范类型身份；未知 OID 抛 KeyError。"""
    names = {16:"bool",20:"int8",21:"int2",23:"int4",3802:"jsonb",1000:"bool[]",1005:"int2[]",1007:"int4[]",1016:"int8[]"}
    return TypeIdentity(oid, "pg_catalog." + names[oid])


@pytest.mark.parametrize("body", ["SELECT p1", "SELECT f.p1", "SELECT p1 FROM pg_class", "SELECT abs(1)", "SELECT 'x'", "SELECT NULL", "SELECT 1::integer", "SELECT 1,2", "SELECT ARRAY[]", "SELECT 2147483648", "SELECT 1; SELECT 2", "SELECT 1 AS x", "SELECT 1 WHERE false"])
def test_unproved_source_rejected_before_ddl(root: PGConnection, body: str) -> None:
    """参数为作用域/调用/unknown 等反例；返回无；未证源进入 DDL 或放行抛断言。"""
    before = bridge._snapshot(root)
    result = bridge.analyze_sql_body(root, _request(root, body, parameters=(_type(23),)))
    assert not result.accepted and not result.evidence
    assert bridge._snapshot(root) == before


@pytest.mark.parametrize("category", ["set", "table", "poly", "domain", "composite", "typmod", "collation", "predecessor", "nodes"])
def test_unproved_abi_rejected(root: PGConnection, category: str) -> None:
    """参数为未证 ABI/前驱/覆盖类别；返回无；伪造信息进入 CREATE 抛断言。"""
    request = _request(root)
    changes = {
        "set": replace(request.abi, returns_set=True), "table": replace(request.abi, table_columns=(("x",_type(20)),)),
        "poly": replace(request.abi, polymorphic=True), "domain": replace(request.abi, result=TypeIdentity(99999,"b.d")),
        "composite": replace(request.abi, result=TypeIdentity(99998,"b.c")), "typmod": replace(request.abi, result=replace(_type(20),typmod=3)),
        "collation": replace(request.abi, result=replace(_type(20),collation_oid=100)),
    }
    if category in changes:
        request = replace(request, abi=changes[category])
    elif category == "nodes":
        request = replace(request, expected_nodes=request.expected_nodes[:-1])
    else:
        request = replace(request, environment=replace(request.environment,predecessor_sha256="fake"))
        with pytest.raises(ValueError, match="前驱"):
            bridge.analyze_sql_body(root, request)
        return
    assert not bridge.analyze_sql_body(root, request).accepted


@pytest.mark.parametrize("drift", ["pid","xid","owner","path","rls","visible","config","off","acl","event","extra-catalog"])
def test_environment_catalog_authority_and_cleanup(root: PGConnection, drift: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为漂移和注入工具；返回无；漂移被接纳或目录残留抛断言。"""
    request = _request(root)
    env = request.environment
    variants = {"pid": replace(env,backend_pid=0),"xid":replace(env,transaction_id="0"),"owner":replace(env,owner_oid=0),
        "path":replace(env,search_path="public"),"rls":replace(env,row_security="off"),"visible":replace(env,visible_schema_oids=()),"config":replace(env,config=())}
    if drift in variants:
        request = replace(request,environment=variants[drift])
    elif drift == "off":
        root.execute("SET LOCAL check_function_bodies=off")
    elif drift == "acl":
        root.execute("REVOKE EXECUTE ON FUNCTION pg_catalog.int8(integer) FROM PUBLIC")
    elif drift == "event":
        root.execute("CREATE FUNCTION b.ev() RETURNS event_trigger LANGUAGE plpgsql AS $$BEGIN END$$")
        root.execute("CREATE EVENT TRIGGER ev ON ddl_command_end EXECUTE FUNCTION b.ev()")
    else:
        monkeypatch.setattr(bridge,"capture_statement",_capture_with_extra_table)
    before = bridge._snapshot(root)
    try:
        result = bridge.analyze_sql_body(root,request)
    except ValueError:
        pass
    else:
        assert not result.accepted
    assert bridge._snapshot(root) == before


def _capture_with_extra_table(connection: PGConnection, statement: str) -> StatementCapture:
    """参数为连接和命令；返回真实取证并注入额外目录写；PG 错误原样传播。"""
    captured = capture_statement(connection,statement)
    connection.execute("CREATE TABLE b.unexpected(i integer)")
    return captured


@pytest.mark.parametrize(("body","parameters","target","state"),[("SELECT $2",(23,),20,"42P02"),("SELECT $1",(16,),20,"42P13"),("SELECT ARRAY[[1],[2,3]]",(),1016,None)])
def test_native_errors_are_not_swallowed(root: PGConnection, body: str, parameters: tuple[int,...], target: int, state: str | None) -> None:
    """参数为原生失败及不执行的形状约束；返回无；错误丢失或清理失败抛断言。"""
    request = _request(root,body,_type(target),tuple(_type(p) for p in parameters))
    before = bridge._snapshot(root)
    if state is not None:
        with pytest.raises(psycopg.Error) as error:
            bridge.analyze_sql_body(root,request)
        assert error.value.sqlstate == state
    else:
        # 不执行意味着运行期数组维度错误不在安装证明范围内。
        assert bridge.analyze_sql_body(root,request).accepted
    assert bridge._snapshot(root) == before


@pytest.mark.parametrize(("setup", "declaration", "body", "probe", "marker", "bad", "state"), [
    ("CREATE DOMAIN b.d AS bigint CHECK(VALUE>0)", "b.d", "SELECT 1", "PREPARE pc AS INSERT INTO target SELECT 1", "COERCETODOMAIN", "CREATE FUNCTION b.bad() RETURNS b.d LANGUAGE sql AS $$SELECT true$$", "42P13"),
    ("CREATE TYPE b.pair AS(i integer,t text)", "b.pair", "SELECT 1,'a'::text", "PREPARE pc AS INSERT INTO target SELECT ROW(1,'a'::text)::b.pair", "ROWEXPR", "PREPARE bad AS INSERT INTO target SELECT 1,'a'::text", "42601"),
    ("", "varchar(3)", "SELECT 'abcd'::text", "PREPARE pc AS INSERT INTO target SELECT 'abcd'::text", ":funcid 669", "CREATE FUNCTION b.bad() RETURNS bigint LANGUAGE sql AS $$SELECT true$$", "42P13"),
    ("", "bigint[]", "SELECT ARRAY[[1,2],[3,4]]", "PREPARE pc AS INSERT INTO target SELECT ARRAY[[1,2],[3,4]]", "ARRAYCOERCEEXPR", "CREATE FUNCTION b.bad() RETURNS bigint[] LANGUAGE sql AS $$SELECT ARRAY[true]$$", "42P13"),
    ("", "text", "SELECT 'abc'", "PREPARE pc AS INSERT INTO target SELECT 'abc'", ":consttype 25", "CREATE FUNCTION b.bad() RETURNS bigint LANGUAGE sql AS $$SELECT 'abc'::text$$", "42P13"),
])
def test_category_positive_and_adversarial_evidence(root: PGConnection, setup: str, declaration: str, body: str,
        probe: str, marker: str, bad: str, state: str) -> None:
    """参数为各类真实正例与对抗例；返回无；类别证据、原码或辅助零行不符抛断言。

    这些取证不是对尚未实现的域/复合/typmod/unknown 的通用等价声明。
    """
    if setup:
        root.execute(setup.encode())
    original = f"CREATE FUNCTION b.category() RETURNS {declaration} LANGUAGE sql AS $${body}$$"
    original_capture = capture_statement(root,original)
    assert tuple(n.message for n in original_capture.notices) == ("parse tree:","rewritten parse tree:") * 2
    root.execute(f"CREATE TEMP TABLE target(v {declaration})".encode())
    captured = capture_statement(root,probe)
    try:
        assert marker in "".join(n.detail for n in captured.notices)
        assert root.execute("SELECT count(*)::text FROM target").fetchone() == ("0",)
        with pytest.raises(psycopg.Error) as error:
            capture_statement(root,bad)
        assert error.value.sqlstate == state
    finally:
        root.execute("DEALLOCATE pc")
    if declaration == "varchar(3)":
        assert ":funcid 669" not in "".join(n.detail for n in original_capture.notices)


@pytest.mark.parametrize(("declaration","body"),[("SETOF bigint","SELECT 1 UNION ALL SELECT 2"),("TABLE(x bigint,y text)","SELECT 1,'a'::text")])
def test_set_and_table_require_full_descriptors(root: PGConnection, declaration: str, body: str) -> None:
    """参数为 SETOF/TABLE 正例；返回无；多列描述被标量化或反例未保留原码抛断言。"""
    captured = capture_statement(root,f"CREATE FUNCTION b.category() RETURNS {declaration} LANGUAGE sql AS $${body}$$")
    assert len(captured.notices) == 4
    with pytest.raises(psycopg.Error) as error:
        capture_statement(root,f"CREATE FUNCTION b.bad() RETURNS {declaration} LANGUAGE sql AS $$SELECT true$$")
    assert error.value.sqlstate == "42P13"
    request = _request(root)
    request = replace(request,abi=replace(request.abi,returns_set=True))
    assert not bridge.analyze_sql_body(root,request).accepted


def test_polymorphic_validator_missing_body_and_prepare_domain_scope(root: PGConnection) -> None:
    """参数为根连接；返回无；多态漏树或域参数具体化被误认通用等价抛断言。"""
    captured = capture_statement(root,"CREATE FUNCTION b.poly(x anyelement) RETURNS anyelement LANGUAGE sql AS $$SELECT b.missing($1)$$")
    assert len(captured.notices) == 2
    with pytest.raises(ValueError):
        checked_trees(captured, int(bridge._row(root,"SELECT pg_backend_pid()::text")[0]),
            bridge._row(root,"SELECT pg_current_xact_id()::text")[0],
            "CREATE FUNCTION b.poly(x anyelement) RETURNS anyelement LANGUAGE sql AS $$SELECT b.missing($1)$$",2,2)
    root.execute("CREATE DOMAIN b.d AS integer CHECK(VALUE>0)")
    root.execute("CREATE TEMP TABLE target(v bigint)")
    captured = capture_statement(root,"PREPARE pc(b.d) AS INSERT INTO target SELECT $1")
    try:
        assert ":paramtype " + bridge._row(root,"SELECT 'b.d'::regtype::oid::text")[0] in "".join(n.detail for n in captured.notices)
        assert root.execute("SELECT parameter_types::text FROM pg_prepared_statements WHERE name='pc'").fetchone() == ("{b.d}",)
    finally:
        root.execute("DEALLOCATE pc")
    request = _request(root,"SELECT $1",parameters=(TypeIdentity(int(bridge._row(root,"SELECT 'b.d'::regtype::oid::text")[0]),"b.d"),))
    assert not bridge.analyze_sql_body(root,request).accepted


def test_rewrite_rls_and_named_scope_are_evidenced_but_refused(root: PGConnection) -> None:
    """参数为根连接；返回无；一般重写/RLS/函数名限定作用域被当作位置参数等价抛断言。"""
    root.execute("CREATE TABLE b.t(i integer)")
    root.execute("CREATE VIEW b.v AS SELECT i FROM b.t")
    captured = capture_statement(root,"CREATE FUNCTION b.viewbody() RETURNS integer LANGUAGE sql AS $$SELECT i FROM b.v$$")
    analyzed = captured.notices[2].detail
    rewritten = captured.notices[3].detail
    assert ":relid " + bridge._row(root,"SELECT 'b.v'::regclass::oid::text")[0] in analyzed
    assert ":relid " + bridge._row(root,"SELECT 'b.t'::regclass::oid::text")[0] in rewritten
    root.execute("ALTER TABLE b.t ENABLE ROW LEVEL SECURITY")
    root.execute("ALTER TABLE b.t FORCE ROW LEVEL SECURITY")
    root.execute("CREATE POLICY p ON b.t USING(i>0)")
    root.execute("CREATE ROLE q60_task22_rls")
    root.execute("GRANT USAGE,CREATE ON SCHEMA b TO q60_task22_rls")
    root.execute("GRANT SELECT ON b.t TO q60_task22_rls")
    root.execute("SET LOCAL ROLE q60_task22_rls")
    captured = capture_statement(root,"CREATE FUNCTION b.rlsbody() RETURNS integer LANGUAGE sql AS $$SELECT i FROM b.t$$")
    assert ":hasRowSecurity true" in "".join(n.detail for n in captured.notices)
    root.execute("RESET ROLE")
    capture_statement(root,"CREATE FUNCTION b.original(x integer) RETURNS integer LANGUAGE sql AS $$SELECT original.x$$")
    with pytest.raises(psycopg.Error) as error:
        capture_statement(root,"PREPARE pc(integer) AS SELECT original.x")
    assert error.value.sqlstate == "42P01"
    for body in ("SELECT i FROM b.v", "SELECT i FROM b.t", "SELECT original.x"):
        assert not bridge.analyze_sql_body(root,_request(root,body,parameters=(_type(23),))).accepted


def test_non_superuser_owner_shared_dependency(root: PGConnection) -> None:
    """参数为根连接；返回无；普通 owner 权限及共享 owner 边未验或误用 superuser 身份抛断言。"""
    root.execute("CREATE ROLE q60_task22_owner")
    root.execute("GRANT pg_read_all_settings TO q60_task22_owner")
    root.execute("ALTER SCHEMA b OWNER TO q60_task22_owner")
    root.execute("SET LOCAL ROLE q60_task22_owner")
    request = _request(root,"SELECT $1",parameters=(_type(23),),definer=True)
    assert request.environment.owner_oid != 10
    assert bridge.analyze_sql_body(root,request).accepted


def _sql_sources() -> tuple[tuple[str,bytes],...]:
    """参数无；只读重放 v6 的 SQL 来源；返回49份原文；来源不一致抛异常，不执行安装步骤。"""
    repository = Path(__file__).resolve().parents[3]
    directory = repository / "docs/plans/q60-formal-20261125"
    runtime = record(json.loads((directory / "dependency-closed-run-v6.json").read_bytes()))
    graph = record(json.loads((directory / "body-order-f0-provided-v1.json").read_bytes()))
    order = record(json.loads((directory / "install-order-f0-provided-v1.json").read_bytes()))
    steps = {str(record(s)["id"]): record(s) for s in array(order["steps"])}
    sources: list[tuple[str,bytes]] = []
    for value in array(runtime["not_run_after_stop_units"]):
        members = tuple(str(v) for v in array(record(value)["members"]))
        for identity in members:
            step = steps[identity]
            if step["object_type"] != "function":
                continue
            source, _ = _unit_source(repository,graph,step,members,steps)
            if sql_tokens(source)[:2] != ("create", "function"):
                continue
            spec = compile_function_source(source)
            if spec.language == "sql":
                sources.append((identity,source))
    assert len(sources) == 49
    return tuple(sources)


@pytest.mark.parametrize("identity",["a083:s0003","a086:s0003","a097:s0003","a110:s0001","a113:s0003"])
def test_five_original_jsonb_functions_full_closed_proof(root: PGConnection, identity: str) -> None:
    """参数为冻结原函数 ID；返回无；改写源字节、源哈希漂移或完整证明失败抛断言。"""
    root.execute("CREATE SCHEMA dayu_platform")
    original = dict(_sql_sources())[identity]
    expected = {"a083:s0003":"189d9d5b91587e55c92bcca3f5c957476c78c9b8c2f74a4c3b10bbddadd516cb",
        "a086:s0003":"b74477626cf3d4d07d01ed94ee96c9bc9b9d66922623bbb5388d4fcea6fa8c71",
        "a097:s0003":"dfa36fffce4a6fd8ce1033699f74a0fe4621f7e4ec672d69506c2d24334a0130",
        "a110:s0001":"7cd4067bddbd18b2cbe6bd54e38de2e998bbe325ccf1cbcef6e8ff07df74617e",
        "a113:s0003":"2f7b39f69926e4aa0b494aebf7b346c7b294e625a2c145a29fb987b9e8be2a52"}
    assert sha256(original).hexdigest() == expected[identity]
    spec = compile_function_source(original)
    statement = record(parse_statement(original)["CreateFunctionStmt"])
    names = tuple(str(record(record(v)["String"])["sval"]) for v in array(statement["funcname"]))
    start = original.index(spec.body.encode())
    span = SourceSpan(start,start+len(spec.body.encode()))
    base = _request(root,result=_type(3802))
    request = replace(base,source=original,source_sha256=sha256(original).hexdigest(),body_span=span,
        abi=replace(base.abi,schema=names[0],name=names[1]),
        expected_nodes=tuple((kind,span) for kind,span,_ in bridge.source_nodes(original,span)))
    before = bridge._snapshot(root)
    result = bridge.analyze_sql_body(root,request)
    assert result.accepted and result.returns.proved and not result.returns.conversion_oids
    assert all(c.evidence_paths and c.rejection_reason is None for c in result.coverage)
    assert {c.kind for c in result.coverage} == {"SelectStmt","ResTarget","TypeCast","TypeName","String","A_Const"}
    assert bridge._snapshot(root) == before


@pytest.mark.parametrize("body",["SELECT '{\"x\":1}'::jsonb", "/* 中文 */ SELECT '{\"说明\":\"内容\"}'::pg_catalog.jsonb"])
def test_jsonb_literal_cast_source_is_not_generic_unknown(root: PGConnection, body: str) -> None:
    """参数为 JSONB 原生显式字面量转换；返回无；限定名/中文位置/直接赋值不符抛断言。"""
    assert bridge.analyze_sql_body(root,_request(root,body,_type(3802))).accepted
    assert not bridge.analyze_sql_body(root,_request(root,"SELECT '{}'",_type(3802))).accepted
    assert not bridge.analyze_sql_body(root,_request(root,"SELECT $1::jsonb",_type(3802),(_type(23),))).accepted


def test_jsonb_bad_input_and_io_authority(root: PGConnection) -> None:
    """参数为根连接；返回无；无效输入错误被吞或伪造内置输入函数获准抛断言。"""
    request = _request(root,"SELECT 'invalid json'::jsonb",_type(3802))
    with pytest.raises(psycopg.Error) as error:
        bridge.analyze_sql_body(root,request)
    assert error.value.sqlstate == "22P02"
    request = _request(root,"SELECT '{}'::jsonb",_type(3802))
    root.execute("UPDATE pg_proc SET prosrc='json_in' WHERE oid=3806")
    with pytest.raises(ValueError,match="输入函数"):
        bridge.analyze_sql_body(root,request)


def test_all_49_exact_source_gate_partition() -> None:
    """参数无；只读验证49份原文的源门禁分区；误接纳剩余44项或集合漂移抛断言。"""
    accepted: set[str] = set()
    rejected: set[str] = set()
    for identity,source in _sql_sources():
        body = compile_function_source(source).body.encode()
        start = source.index(body)
        try:
            bridge.source_nodes(source,SourceSpan(start,start+len(body)))
        except ValueError:
            rejected.add(identity)
        else:
            accepted.add(identity)
    assert accepted == {"a083:s0003","a086:s0003","a097:s0003","a110:s0001","a113:s0003"}
    assert len(rejected) == 44


@pytest.mark.parametrize("pretty",["on","off"])
def test_debug_pretty_print_restored_on_success_and_error(root: PGConnection, pretty: str) -> None:
    """参数为入口 pretty 配置；返回无；成功/PG 原码失败后配置或准备资源未恢复抛断言。"""
    root.execute(sql.SQL("SET LOCAL debug_pretty_print={}").format(sql.Literal(pretty)))
    assert bridge.analyze_sql_body(root,_request(root)).accepted
    assert bridge._row(root,"SHOW debug_pretty_print") == (pretty,)
    with pytest.raises(psycopg.Error):
        bridge.analyze_sql_body(root,_request(root,"SELECT $2",parameters=(_type(23),)))
    assert bridge._row(root,"SHOW debug_pretty_print") == (pretty,)


def test_unknown_context_counterexample_is_not_relaxed(root: PGConnection) -> None:
    """参数为根连接；返回无；SQL 返回与 INSERT unknown 解析的上下文差异被抹平抛断言。"""
    with pytest.raises(psycopg.Error) as error:
        capture_statement(root,"CREATE FUNCTION b.unknown_bad() RETURNS bigint LANGUAGE sql AS $$SELECT '1'$$")
    assert error.value.sqlstate == "42P13"
    root.execute("CREATE TEMP TABLE target(v bigint)")
    captured = capture_statement(root,"PREPARE pc AS INSERT INTO target SELECT '1'")
    try:
        assert ":consttype 20" in "".join(n.detail for n in captured.notices)
        assert root.execute("SELECT count(*)::text FROM target").fetchone() == ("0",)
    finally:
        root.execute("DEALLOCATE pc")
    assert not bridge.analyze_sql_body(root,_request(root,"SELECT '1'")).accepted


def test_declared_multidimensional_array_scope_is_explicitly_refused(root: PGConnection) -> None:
    """参数为根连接；返回无；PG 折叠声明维度被冒称为已证作用域或域类型抛断言。"""
    root.execute("CREATE TEMP TABLE target(v bigint[])")
    captured = capture_statement(root,"PREPARE pc(integer[][]) AS INSERT INTO target SELECT $1")
    try:
        assert ":paramtype 1007" in "".join(n.detail for n in captured.notices)
        assert root.execute("SELECT parameter_types::oid[]::text FROM pg_prepared_statements WHERE name='pc'").fetchone() == ("{1007}",)
    finally:
        root.execute("DEALLOCATE pc")
    request = _request(root,"SELECT $1",_type(1016),(TypeIdentity(1007,"pg_catalog.int4[][]"),))
    assert not bridge.analyze_sql_body(root,request).accepted


def _capture_with_extra_subobject_dependency(connection: PGConnection, statement: str) -> StatementCapture:
    """参数为连接和命令；返回真实回执并注入异常 subid 边；PG 错误原样传播。"""
    captured = capture_statement(connection,statement)
    connection.execute("INSERT INTO pg_depend(classid,objid,objsubid,refclassid,refobjid,refobjsubid,deptype) SELECT 1255,p.oid,1,2615,p.pronamespace,0,'n' FROM pg_proc p WHERE p.oid='b.f()'::regprocedure")
    return captured


def test_extra_function_subobject_dependency_cannot_hide_in_delta(root: PGConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为根连接和注入工具；返回无；额外 subid 边被快照排除逻辑隐藏或未回滚抛断言。"""
    monkeypatch.setattr(bridge,"capture_statement",_capture_with_extra_subobject_dependency)
    before = bridge._snapshot(root)
    with pytest.raises(ValueError,match="依赖"):
        bridge.analyze_sql_body(root,_request(root))
    assert bridge._snapshot(root) == before
