"""任务23专用 network-none PG16.14 调用矩阵；容器由本轮建立并在验证结束清理。"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
import os
import socket
import subprocess
from threading import Thread
from uuid import uuid4
import time

import psycopg
import pytest

from utils import q60_body_calls as calls
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_body_contract import BodyInput, ObjectPredecessor, TypeIdentity
from utils.q60_body_pg_analysis import PGConnection, StatementCapture, capture_statement
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _request as original_request

pytestmark = pytest.mark.integration
_CAPTURE = pg._capture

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
    external = os.environ.get("Q60_TASK23_CONTAINER")
    name = external or "q60-task23-calls-" + uuid4().hex[:12]
    if external is None:
        subprocess.run(["docker", "run", "-d", "--network", "none", "--name", name,
            "--label", "q60.task=23", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "postgres:16.14-bookworm"], check=True, capture_output=True)
    assert subprocess.check_output(["docker", "inspect", "-f", '{{index .Config.Labels "q60.task"}}', name], text=True).strip() == "23"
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
        if external is None:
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



def _request(connection: PGConnection, body: str, oid: int = 20,
             parameters: tuple[int, ...] = (), definer: bool = False) -> BodyInput:
    """参数为连接、正文及类型 OID；返回调用模块独立清单的冻结请求；语法错误传播。"""
    names = {20: "int8", 21: "int2", 23: "int4"}
    request = original_request(connection, body, TypeIdentity(oid, "pg_catalog." + names[oid]),
        tuple(TypeIdentity(t, "pg_catalog." + names[t]) for t in parameters), definer=definer)
    predecessors = calls.bootstrap_predecessors()
    request = replace(request, predecessors=predecessors, environment=replace(request.environment,
        predecessor_sha256=calls.predecessor_digest(predecessors)))
    try:
        nodes = calls.source_nodes(request.source, request.body_span)
    except ValueError:
        return request
    return replace(request, expected_nodes=nodes)


@pytest.mark.parametrize(("body", "oid", "parameters", "oids"), [
    ("SELECT abs($1)", 23, (23,), (1397,)),
    ("SELECT pg_catalog.abs($1)", 20, (20,), (1396,)),
    ("SELECT abs(1)", 23, (), (1397,)),
    ("SELECT abs($1::bigint)", 20, (23,), (481, 1396)),
    ("SELECT abs(pg_catalog.int8($1))", 20, (23,), (481, 1396)),
    ("SELECT pg_catalog.int8pl($1,$2)", 20, (23,21), (481,754,463)),
])
def test_native_unique_overload_and_conversion_chain(root: PGConnection, body: str, oid: int,
        parameters: tuple[int, ...], oids: tuple[int, ...]) -> None:
    """参数为重载/转换正例；返回无；唯一目录目标、完整证据或目录回滚不符抛断言。"""
    request = _request(root, body, oid, parameters)
    before = pg._snapshot(root)
    result = calls.analyze_sql_body(root, request)
    assert result.accepted, result.reason
    assert result.returns.proved and result.returns.conversion_oids == ()
    tree = pg.parse_complete_tree(result.evidence[0].trees[1])
    bound_calls: list[int] = []
    calls._typed(root, pg._expression(pg._query(tree, 1)), request, bound_calls)
    assert tuple(bound_calls) == oids
    assert len(result.evidence) == 2 and all(len(e.trees) == 2 for e in result.evidence)
    assert all(c.evidence_paths and c.rejection_reason is None for c in result.coverage)
    assert pg._snapshot(root) == before


@pytest.mark.parametrize("body", ["SELECT abs('1')", "SELECT abs(NULL)", "SELECT b.outside(1)",
    "SELECT jsonb_build_object('x',1)", "SELECT pg_catalog.array_append(ARRAY[1],2)",
    "SELECT abs(VARIADIC ARRAY[1])", "SELECT abs(x=>1)"])
def test_unknown_variadic_polymorphic_and_outside_refused(root: PGConnection, body: str) -> None:
    """参数为未证调用；返回无；分析前放行或副作用抛断言。"""
    before = pg._snapshot(root)
    result = calls.analyze_sql_body(root, _request(root, body))
    assert not result.accepted and result.sqlstate == "0A000"
    assert pg._snapshot(root) == before


def test_real_42725_and_missing_overload_preserve_native_sqlstate(root: PGConnection) -> None:
    """参数为根连接；返回无；真实重载歧义或原生找不到签名被伪造抛断言。"""
    root.execute("CREATE FUNCTION pg_catalog.abs(integer,bigint) RETURNS bigint LANGUAGE sql AS $$SELECT $2$$")
    root.execute("CREATE FUNCTION pg_catalog.abs(bigint,integer) RETURNS bigint LANGUAGE sql AS $$SELECT $1$$")
    with pytest.raises(psycopg.Error) as error:
        calls.analyze_sql_body(root, _request(root, "SELECT abs(1,1)"))
    assert error.value.sqlstate == "42725"
    with pytest.raises(psycopg.Error) as error:
        calls.analyze_sql_body(root, _request(root, "SELECT abs(1,2,3)"))
    assert error.value.sqlstate == "42883"


@pytest.mark.parametrize(("declaration", "body", "category"), [
    ("x integer DEFAULT 1", "SELECT $1", "default"),
    ("VARIADIC x integer[]", "SELECT 1", "variadic"),
    ("x anyelement", "SELECT 1", "polymorphic"),
])
def test_user_callee_even_with_forged_graph_receipt_refused(root: PGConnection, declaration: str,
        body: str, category: str) -> None:
    """参数为真实默认/变参/多态目标；返回无；伪造已安装 receipt 成为信任来源抛断言。"""
    root.execute(f"CREATE FUNCTION b.outside({declaration}) RETURNS integer LANGUAGE sql AS $${body}$$".encode())
    oid = int(pg._row(root, "SELECT oid::text FROM pg_proc WHERE pronamespace='b'::regnamespace AND proname='outside'")[0])
    expression = "SELECT b.outside()" if category == "default" else "SELECT b.outside(1)"
    captured = capture_statement(root, f"CREATE FUNCTION b.probe() RETURNS integer LANGUAGE sql AS $${expression}$$")
    assert ":funcid " + str(oid) in captured.notices[2].detail
    request = _request(root, expression, 23)
    request = replace(request, predecessors=(ObjectPredecessor(1255, oid, 0, "b.outside", "f"*64, True),))
    result = calls.analyze_sql_body(root, request)
    assert not result.accepted and "来源不可信" in result.reason


@pytest.mark.parametrize("drift", ["path", "owner", "acl", "callee-owner", "nodes", "return", "pid"])
def test_authority_and_scope_drift_fail_closed(root: PGConnection, drift: str) -> None:
    """参数为环境/权限/清单漂移；返回无；误接纳或目录残留抛断言。"""
    request = _request(root, "SELECT abs($1)", 20, (20,))
    if drift == "path":
        request = replace(request, environment=replace(request.environment, search_path="public"))
    elif drift == "owner":
        request = replace(request, environment=replace(request.environment, owner_oid=0))
    elif drift == "pid":
        request = replace(request, environment=replace(request.environment, backend_pid=0))
    elif drift == "acl":
        root.execute("REVOKE EXECUTE ON FUNCTION pg_catalog.abs(bigint) FROM PUBLIC")
    elif drift == "callee-owner":
        root.execute("CREATE ROLE wrong_owner")
        root.execute("ALTER FUNCTION pg_catalog.abs(bigint) OWNER TO wrong_owner")
    elif drift == "nodes":
        request = replace(request, expected_nodes=request.expected_nodes[:-1])
    else:
        request = _request(root, "SELECT abs($1)", 20, (23,))
    before = pg._snapshot(root)
    try:
        result = calls.analyze_sql_body(root, request)
    except ValueError:
        pass
    else:
        assert not result.accepted
    assert pg._snapshot(root) == before


def test_temp_function_not_visible_for_unqualified_resolution(root: PGConnection) -> None:
    """参数为根连接；返回无；pg_temp 函数抢占非限定函数解析抛断言。"""
    root.execute("CREATE TEMP TABLE initialize_temp(i integer)")
    root.execute("CREATE FUNCTION pg_temp.abs(bigint) RETURNS bigint LANGUAGE sql AS $$SELECT 99::bigint$$")
    result = calls.analyze_sql_body(root, _request(root, "SELECT abs($1)", 20, (20,)))
    assert result.accepted and ":funcid 1396" in result.evidence[0].trees[1]


@pytest.mark.parametrize("mutation", ["missing", "receipt", "digest", "cast-edge"])
def test_actual_target_and_conversion_must_be_trusted_graph_predecessors(root: PGConnection, mutation: str) -> None:
    """参数为图/转换目录变异；返回无；图外真实目标或伪造 receipt 被接纳抛断言。"""
    request = _request(root, "SELECT int8pl($1,$2)", 20, (23,21))
    if mutation == "missing":
        predecessors = tuple(p for p in request.predecessors if p.object_oid != 481)
        request = replace(request, predecessors=predecessors, environment=replace(request.environment,
            predecessor_sha256=calls.predecessor_digest(predecessors)))
    elif mutation == "receipt":
        predecessors = (replace(request.predecessors[0], receipt_sha256="f"*64),) + request.predecessors[1:]
        request = replace(request, predecessors=predecessors)
    elif mutation == "digest":
        request = replace(request, environment=replace(request.environment, predecessor_sha256="f"*64))
    else:
        root.execute("UPDATE pg_cast SET castcontext='e' WHERE castsource=23 AND casttarget=20")
    before = pg._snapshot(root)
    try:
        result = calls.analyze_sql_body(root, request)
    except ValueError:
        pass
    else:
        assert not result.accepted
    assert pg._snapshot(root) == before


@dataclass(frozen=True)
class _CaptureMutation:
    """一次真实命令取证之后破坏其传输或绑定，检验消费者拒绝与清理。"""

    mutation: str

    def __call__(self, connection: PGConnection, statement: str) -> StatementCapture:
        """参数为连接与原命令；返回受损回执；原生 PG 错误传播。"""
        capture = _CAPTURE(connection, statement)
        notices = list(capture.notices)
        if self.mutation == "pid":
            return replace(capture, backend_pid=0)
        if self.mutation == "xid":
            return replace(capture, transaction_id="0")
        if self.mutation == "sha":
            return replace(capture, statement_sha256="f"*64)
        if self.mutation == "missing":
            return replace(capture, notices=tuple(notices[:-1]))
        if self.mutation == "order":
            notices.reverse()
        elif self.mutation == "state":
            notices[2] = replace(notices[2], state="XX000")
        else:
            for index in (2,3):
                detail = notices[index].detail
                if self.mutation == "truncate":
                    detail = detail[:-5]
                elif self.mutation == "unknown":
                    detail = detail.replace("{FUNCEXPR", "{UNKNOWN")
                elif self.mutation == "field":
                    detail = detail.replace(":funcresulttype 23", ":funcresulttype 23 :extra 0")
                elif self.mutation == "datum":
                    detail = detail.replace("[ 1 0 0 0 0 0 0 0 ]", "[ 2 0 0 0 0 0 0 0 ]")
                elif self.mutation == "fake-cast":
                    detail = detail.replace(":funcformat 0", ":funcformat 2")
                else:
                    detail = detail.replace(":funcid 1397", ":funcid 481")
                notices[index] = replace(notices[index], detail=detail)
        return replace(capture, notices=tuple(notices))


@pytest.mark.parametrize("mutation", ["pid", "xid", "sha", "missing", "order", "state", "truncate",
    "unknown", "field", "datum", "fake-cast", "wrong-callee"])
def test_real_capture_corruption_fails_closed_and_rolls_back(root: PGConnection,
        mutation: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为真实取证损坏种类与注入器；返回无；误接纳或目录/GUC残留抛断言。"""
    request = _request(root, "SELECT abs(1)", 23)
    before = pg._snapshot(root)
    pretty = pg._row(root, "SHOW debug_pretty_print")
    monkeypatch.setattr(pg, "_capture", _CaptureMutation(mutation))
    assert not calls.analyze_sql_body(root, request).accepted
    assert pg._snapshot(root) == before
    assert pg._row(root, "SHOW debug_pretty_print") == pretty


@pytest.mark.parametrize("definer", [False, True])
def test_non_superuser_owner_and_shared_dependency(root: PGConnection, definer: bool) -> None:
    """参数为真实 invoker/definer 模式；返回无；普通 owner 的权限或共享 owner 边未核验抛断言。"""
    root.execute("CREATE ROLE q60_task23_owner")
    root.execute("GRANT pg_read_all_settings TO q60_task23_owner")
    root.execute("ALTER SCHEMA b OWNER TO q60_task23_owner")
    root.execute("SET LOCAL ROLE q60_task23_owner")
    request = _request(root, "SELECT abs($1)", 20, (20,), definer)
    assert request.environment.owner_oid != 10
    assert calls.analyze_sql_body(root, request).accepted
