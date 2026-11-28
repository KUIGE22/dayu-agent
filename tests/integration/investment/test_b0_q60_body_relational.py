"""任务24自有 network-none PG16.14 的关系绑定与对抗矩阵，不连接项目库。"""

from collections.abc import Iterator
from dataclasses import replace
import socket
import subprocess
from threading import Thread
import time
from uuid import uuid4

import psycopg
import pytest

from tests.cli.workspace_migrations.test_q60_body_relational import make_request
from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _relay
from utils import q60_body_pg_analysis_2 as scalar
from utils import q60_body_relational as relational
from utils.q60_body_contract import BodyInput, ObjectPredecessor
from utils.q60_body_pg_analysis import PGConnection

pytestmark = pytest.mark.integration


@pytest.fixture(scope='module')
def pg_connection() -> Iterator[PGConnection]:
    """参数无；提供唯一自有隔离 PG16.14 连接；失败也删除容器和匿名卷，原生错误传播。"""
    name = 'q60-task24-' + uuid4().hex[:12]
    subprocess.run(['docker', 'run', '-d', '--network', 'none', '--name', name,
        '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16.14-bookworm'], check=True, capture_output=True)
    try:
        for _ in range(100):
            ready = subprocess.run(['docker', 'exec', name, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(0.1)
        assert subprocess.check_output(['docker', 'inspect', '-f', '{{.HostConfig.NetworkMode}}', name], text=True).strip() == 'none'
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            relay = Thread(target=_relay, args=(listener, name), daemon=True)
            relay.start()
            with psycopg.connect(host='127.0.0.1', port=listener.getsockname()[1], user='postgres', dbname='postgres',
                    sslmode='disable', autocommit=True, prepare_threshold=None) as connection:
                yield connection
            relay.join(timeout=10)
            assert not relay.is_alive()
    finally:
        subprocess.run(['docker', 'rm', '-fv', name], check=True, capture_output=True)


@pytest.fixture
def root(pg_connection: PGConnection) -> Iterator[PGConnection]:
    """参数为隔离连接；提供原根事务与 schema；无条件回滚并检查准备语句泄漏。"""
    pg_connection.execute('BEGIN')
    pg_connection.execute('CREATE SCHEMA b')
    pg_connection.execute('SET LOCAL search_path=pg_catalog,pg_temp')
    try:
        yield pg_connection
    finally:
        pg_connection.execute('ROLLBACK')
        assert pg_connection.execute('SELECT count(*)::text FROM pg_prepared_statements').fetchone() == ('0',)


def request_for(connection: PGConnection, body: str, result_oid: int = 23, parameters: tuple[int, ...] = ()) -> BodyInput:
    """参数为原根连接与正文/ABI；返回经本根环境绑定的请求；目录读回错误原样传播。"""
    request = make_request(body, result_oid, parameters)
    row = scalar._row(connection, "SELECT pg_backend_pid()::text,pg_current_xact_id()::text,(current_user::regrole::oid)::text,current_setting('search_path'),current_setting('row_security')")
    visible = scalar._row(connection, "SELECT array_to_string(ARRAY(SELECT oid FROM pg_namespace WHERE nspname=ANY(current_schemas(true)) ORDER BY array_position(current_schemas(true),nspname)),',')")[0]
    return replace(request, environment=replace(request.environment, backend_pid=int(row[0]), transaction_id=row[1],
        owner_oid=int(row[2]), search_path=row[3], row_security=row[4], visible_schema_oids=tuple(int(x) for x in visible.split(','))))


@pytest.mark.parametrize(('body', 'oid', 'parameters'), [
    ('SELECT a.x FROM (VALUES(1)) a(x)', 23, ()),
    ('WITH q(x) AS (VALUES(1)) SELECT q.x FROM q', 23, ()),
    ('WITH q(x) AS (VALUES(1)) SELECT s.x FROM (WITH q(x) AS (VALUES(2)) SELECT q.x FROM q) s', 23, ()),
    ('WITH q(x) AS (VALUES(1)), r AS (SELECT q.x FROM q) SELECT r.x FROM r', 23, ()),
    ('SELECT a.x FROM (VALUES(1,2)) a(x,y)', 23, ()),
    ('SELECT b.x FROM (VALUES(1)) a(x) JOIN LATERAL (SELECT a.x) b ON true', 23, ()),
    ('SELECT b.y FROM (SELECT 1 AS x,2 AS y) b', 23, ()),
    ('SELECT a.x FROM (VALUES(1)) a(x) CROSS JOIN (VALUES(2)) b(y)', 23, ()),
    ('SELECT EXISTS(SELECT 1 FROM (VALUES(1)) a(x))', 16, ()),
    ('SELECT (SELECT a.x) FROM (VALUES(1)) a(x)', 23, ()),
    ('SELECT (SELECT b.x FROM (VALUES(1),(2)) b(x))', 23, ()),
    ('SELECT EXISTS(SELECT 1,2)', 16, ()),
    ('SELECT 1 WHERE false', 23, ()),
    ('SELECT $1 FROM (VALUES(1)) a(x)', 23, (23,)),
])
def test_relational_closed_domain(root: PGConnection, body: str, oid: int, parameters: tuple[int, ...]) -> None:
    """参数为关系正例及 ABI；返回无；绑定/覆盖/同型证明或回滚失败抛断言。"""
    request = request_for(root, body, oid, parameters)
    before = scalar._snapshot(root)
    result = relational.analyze_sql_body(root, request)
    assert result.accepted, result.reason
    assert result.returns.proved and len(result.evidence) == 3
    assert all(c.evidence_paths and c.rejection_reason is None for c in result.coverage)
    assert scalar._snapshot(root) == before


@pytest.mark.parametrize(('body', 'oid', 'state'), [
    ('SELECT a.missing FROM (VALUES(1)) a(x)', 23, '42703'),
    ('SELECT a.x FROM (VALUES(1)) a(x),(VALUES(2)) a(x)', 23, '42712'),
    ('SELECT x FROM (VALUES(1)) a(x),(VALUES(2)) b(x)', 23, '42702'),
    ('SELECT b.x FROM (VALUES(1)) a(x),(SELECT a.x) b', 23, '42P01'),
    ('SELECT a.x FROM (VALUES(1)) a(x)', 16, '42P13'),
    ('SELECT (SELECT 1,2)', 23, '42601'),
])
def test_native_binding_errors_preserved(root: PGConnection, body: str, oid: int, state: str) -> None:
    """参数为歧义/缺列/相关/返回类型反例；返回无；原生 SQLSTATE 丢失或目录残留抛断言。"""
    request = request_for(root, body, oid)
    before = scalar._snapshot(root)
    with pytest.raises(psycopg.Error) as error:
        relational.analyze_sql_body(root, request)
    assert error.value.sqlstate == state
    assert scalar._snapshot(root) == before


@pytest.mark.parametrize('variant', ['outside', 'receipt', 'schema', 'owner', 'acl', 'rls', 'view', 'cte-self', 'unused-cte'])
def test_user_relations_never_self_authenticate(root: PGConnection, variant: str) -> None:
    """参数为图外/伪来源/权限/RLS/重写反例；返回无；自报来源触发 CREATE 或获准抛断言。"""
    root.execute('CREATE TABLE b.t(x integer)')
    if variant == 'schema':
        body = 'SELECT x FROM public.t'
    elif variant == 'cte-self':
        body = 'WITH t AS (SELECT x FROM t) SELECT x FROM t'
    elif variant == 'unused-cte':
        body = 'WITH t AS (SELECT x FROM b.t) SELECT 1'
    else:
        body = 'SELECT x FROM b.t'
    if variant == 'owner':
        root.execute('CREATE ROLE other_owner')
        root.execute('ALTER TABLE b.t OWNER TO other_owner')
    elif variant == 'acl':
        root.execute('REVOKE ALL ON b.t FROM PUBLIC')
    elif variant == 'rls':
        root.execute('ALTER TABLE b.t ENABLE ROW LEVEL SECURITY')
        root.execute('ALTER TABLE b.t FORCE ROW LEVEL SECURITY')
    elif variant == 'view':
        root.execute('CREATE VIEW b.v AS SELECT x FROM b.t')
        body = 'SELECT x FROM b.v'
    request = request_for(root, body)
    if variant == 'receipt':
        oid = int(scalar._row(root, "SELECT 'b.t'::regclass::oid::text")[0])
        request = replace(request, predecessors=(ObjectPredecessor(1259, oid, 0, 'b.t', 'a' * 64, True),))
    before = scalar._snapshot(root)
    result = relational.analyze_sql_body(root, request)
    assert not result.accepted and not result.evidence
    assert '前驱' in result.reason or '可信' in result.reason
    assert scalar._snapshot(root) == before


@pytest.mark.parametrize('variant', ['path', 'coverage', 'set', 'type', 'predecessor', 'extra-config'])
def test_unproved_inputs_rejected(root: PGConnection, variant: str) -> None:
    """参数为输入漂移；返回无；未证输入触发 CREATE 或放行时断言失败。"""
    request = request_for(root, 'SELECT a.x FROM (VALUES(1)) a(x)')
    if variant == 'path':
        request = replace(request, environment=replace(request.environment, search_path='pg_catalog'))
    elif variant == 'coverage':
        request = replace(request, expected_nodes=request.expected_nodes[:-1])
    elif variant == 'set':
        request = replace(request, abi=replace(request.abi, returns_set=True))
    elif variant == 'type':
        request = replace(request, abi=replace(request.abi, result=replace(request.abi.result, oid=99999)))
    elif variant == 'predecessor':
        request = replace(request, predecessors=(ObjectPredecessor(1255, 99999, 0, 'b.c', 'fake', True),))
    else:
        request = replace(request, environment=replace(request.environment, config=()))
        with pytest.raises(ValueError):
            relational.analyze_sql_body(root, request)
        return
    assert not relational.analyze_sql_body(root, request).accepted


@pytest.mark.parametrize('variant', ['rls', 'view'])
def test_native_rewrite_evidence_rejected(root: PGConnection, variant: str) -> None:
    """参数为 RLS/view 类别；返回无；实际分析/重写差异被误当等价时断言失败。"""
    root.execute('CREATE TABLE b.t(x integer)')
    if variant == 'rls':
        root.execute('CREATE ROLE reader')
        root.execute('GRANT USAGE,CREATE ON SCHEMA b TO reader')
        root.execute('GRANT SELECT ON b.t TO reader')
        root.execute('ALTER TABLE b.t ENABLE ROW LEVEL SECURITY')
        root.execute('ALTER TABLE b.t FORCE ROW LEVEL SECURITY')
        root.execute('SET LOCAL ROLE reader')
        body = 'SELECT x FROM b.t'
    else:
        root.execute('CREATE VIEW b.v AS SELECT x FROM b.t')
        body = 'SELECT x FROM b.v'
    request = request_for(root, body)
    capture = scalar._capture(root, request.source.decode())
    assert len(capture.notices) == 4
    if variant == 'rls':
        assert ':hasRowSecurity true' in capture.notices[3].detail
    else:
        assert ':subquery {QUERY' in capture.notices[3].detail
    with pytest.raises(ValueError):
        relational._checked(capture, request, request.source.decode())


@pytest.mark.parametrize('body', [
    'SELECT 1,2', 'SELECT a.x FROM (VALUES(1)) a(x) ORDER BY a.x',
    'SELECT (SELECT 1) WHERE true', 'SELECT a.x FROM (VALUES(1)) a(x) JOIN (VALUES(2)) b(y) ON false',
    'WITH q(x) AS MATERIALIZED (VALUES(1)) SELECT q.x FROM q',
])
def test_additional_return_and_query_boundaries(root: PGConnection, body: str) -> None:
    """参数为返回边界与其它正例；返回无；未证语法获准或同源正例未闭合抛断言。"""
    request = request_for(root, body)
    if body == 'SELECT 1,2':
        with pytest.raises(psycopg.Error) as error:
            relational.analyze_sql_body(root, request)
        assert error.value.sqlstate == '42P13'
    else:
        result = relational.analyze_sql_body(root, request)
        if 'ORDER BY' in body:
            assert not result.accepted
        else:
            assert result.accepted, result.reason


def test_typmod_collation_and_source_identity(root: PGConnection) -> None:
    """参数为原根连接；返回无；伪造类型元数据、源摘要或节点位置获得许可时断言失败。"""
    request = request_for(root, 'SELECT a.x FROM (VALUES(1)) a(x)')
    for result_type in (replace(request.abi.result, typmod=3), replace(request.abi.result, collation_oid=100)):
        assert not relational.analyze_sql_body(root, replace(request, abi=replace(request.abi, result=result_type))).accepted
    with pytest.raises(ValueError):
        relational.analyze_sql_body(root, replace(request, source_sha256='f' * 64))


def test_unicode_comments_and_explicit_binding_paths(root: PGConnection) -> None:
    """参数为原根连接；返回无；UTF8 位置或具体绑定路径缺失时断言失败。"""
    request = request_for(root, '-- 中文注释\nSELECT a.x FROM (VALUES(1)) a(x)')
    result = relational.analyze_sql_body(root, request)
    assert result.accepted, result.reason
    kinds = {coverage.kind: coverage for coverage in result.coverage}
    assert '.fields.targetList[0].fields.expr' in kinds['ColumnRef'].evidence_paths[0]
    assert '.fields.rtable[0].fields.subquery' in kinds['RangeSubselect'].evidence_paths[0] or '.fields.rtable[0]' in kinds['RangeSubselect'].evidence_paths[0]
    assert kinds['A_Const'].span.extract(request.source).startswith(b'1')


@pytest.mark.parametrize('variant', ['pid', 'xid', 'digest', 'missing', 'state'])
def test_evidence_identity_and_completeness(root: PGConnection, variant: str) -> None:
    """参数为诊断漂移类别；返回无；错会话、摘要、缺树或错误状态被接纳时断言失败。"""
    request = request_for(root, 'SELECT a.x FROM (VALUES(1)) a(x)')
    capture = scalar._capture(root, request.source.decode())
    if variant == 'pid':
        capture = replace(capture, backend_pid=0)
    elif variant == 'xid':
        capture = replace(capture, transaction_id='0')
    elif variant == 'digest':
        capture = replace(capture, statement_sha256='f' * 64)
    elif variant == 'missing':
        capture = replace(capture, notices=capture.notices[:-1])
    else:
        capture = replace(capture, notices=(replace(capture.notices[0], state='0A000'),) + capture.notices[1:])
    with pytest.raises(ValueError):
        relational._checked(capture, request, request.source.decode())


@pytest.mark.parametrize('variant', ['column', 'level', 'type', 'nullingrels'])
def test_native_var_descriptor_rejects_drift(root: PGConnection, variant: str) -> None:
    """参数为 VAR 绑定漂移；返回无；列号/相关层级/类型/nullingrels 不符未拒绝时断言失败。"""
    request = request_for(root, 'SELECT a.x FROM (VALUES(1)) a(x)')
    capture = scalar._capture(root, request.source.decode())
    _, _, tree, _ = relational._checked(capture, request, request.source.decode())
    fields = relational._fields(tree, 'QUERY')
    target = relational._fields(relational._items(fields['targetList'])[0], 'TARGETENTRY')
    variable = relational._fields(target['expr'], 'VAR')
    if variant == 'column':
        variable['varattno'] = 99
    elif variant == 'level':
        variable['varlevelsup'] = 99
    elif variant == 'type':
        variable['vartype'] = 16
    else:
        variable['varnullingrels'] = ['b', 1]
    with pytest.raises(ValueError):
        relational._query(tree, (), request)
