"""关系查询源作用域、封闭树解析及冻结契约的离线回归。"""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from tests.integration.investment.test_b0_q60_body_pg_analysis_2 import _sql_sources
from utils.q60_post_create import compile_function_source
from utils import q60_body_relational as relational
from utils.q60_body_contract import AnalysisEnvironment, BodyInput, FunctionABI, ObjectPredecessor, SourceSpan, TypeIdentity


def make_request(body: str, result_oid: int = 23, parameters: tuple[int, ...] = ()) -> BodyInput:
    """参数为正文、返回和参数 OID；返回离线请求；未知类型抛 KeyError。"""
    names = {16: 'bool', 20: 'int8', 21: 'int2', 23: 'int4'}
    inputs = tuple(TypeIdentity(oid, 'pg_catalog.' + names[oid]) for oid in parameters)
    declaration = ','.join(f'p{i+1} {t.sql_name}' for i, t in enumerate(inputs))
    source = (f'CREATE FUNCTION b.f({declaration}) RETURNS pg_catalog.{names[result_oid]} LANGUAGE sql '
        f'SET search_path=pg_catalog,pg_temp AS $body${body}$body$').encode()
    start = source.index(b'$body$') + len(b'$body$')
    span = SourceSpan(start, start + len(body.encode()))
    try:
        nodes = relational.source_nodes(source, span)
    except ValueError:
        nodes = (('SelectStmt', span),)
    return BodyInput(source, sha256(source).hexdigest(), span,
        FunctionABI('b', 'f', tuple(f'p{i+1}' for i in range(len(inputs))), inputs,
            TypeIdentity(result_oid, 'pg_catalog.' + names[result_oid])),
        AnalysisEnvironment(1, '1', 10, 'pg_catalog, pg_temp', 'on', False,
            (('search_path', 'pg_catalog, pg_temp'),), (11,), sha256(b'[]').hexdigest()), (), nodes)


@pytest.mark.parametrize(('body', 'expected'), [
    ('SELECT 1 FROM b.t', (('b', 't'),)),
    ('SELECT 1 FROM t', ((None, 't'),)),
    ('WITH t AS (SELECT 1) SELECT 1 FROM t', ()),
    ('WITH t AS (SELECT 1 FROM t) SELECT 1 FROM t', ((None, 't'),)),
    ('WITH t AS (SELECT 1) SELECT 1 FROM b.t', (('b', 't'),)),
    ('WITH t AS (SELECT 1), u AS (SELECT 1 FROM t) SELECT 1 FROM u', ()),
    ('WITH t AS (SELECT 1) SELECT 1 FROM (WITH t AS (SELECT 1 FROM t) SELECT 1 FROM t) q', ()),
    ('SELECT 1 FROM (WITH t AS (SELECT 1) SELECT 1 FROM t) q,t', ((None, 't'),)),
    ('WITH t AS (SELECT 1 FROM b.hidden) SELECT 1', (('b', 'hidden'),)),
    ('SELECT EXISTS(SELECT 1 FROM b.t)', (('b', 't'),)),
    ('SELECT 1 FROM b.t a JOIN b.u b ON true', (('b', 't'), ('b', 'u'))),
])
def test_cte_lexical_visibility(body: str, expected: tuple[tuple[str | None, str], ...]) -> None:
    """参数为 CTE 遮蔽/限定名反例和预期；返回无；误把物理关系当 CTE 时断言失败。"""
    assert relational.base_relations(body.encode()) == expected


@pytest.mark.parametrize('body', [
    'SELECT 1', 'VALUES(1,2),(3,4)', 'SELECT a.x FROM (VALUES(1)) a(x)',
    'WITH q(x) AS (VALUES(1)) SELECT q.x FROM q',
    'SELECT a.x FROM (VALUES(1)) a(x) JOIN LATERAL (SELECT a.x) b ON true',
    'SELECT EXISTS(SELECT 1)', 'SELECT (SELECT a.x) FROM (VALUES(1)) a(x)',
    'SELECT 1,2', 'SELECT 1 WHERE true', 'SELECT $1',
])
def test_supported_source_has_complete_nodes(body: str) -> None:
    """参数为关系语法正例；返回无；源区间或节点覆盖缺失时断言失败。"""
    request = make_request(body)
    nodes = relational.source_nodes(request.source, request.body_span)
    assert nodes == request.expected_nodes
    assert nodes[0] == ('SelectStmt', request.body_span)
    assert all(span.extract(request.source) for _, span in nodes)


@pytest.mark.parametrize('body', [
    'SELECT abs(1)', "SELECT 'x'", 'SELECT NULL', 'SELECT 1+2', 'SELECT 1 ORDER BY 1',
    'WITH RECURSIVE q AS (SELECT 1) SELECT 1', 'SELECT 1 UNION SELECT 2',
    'SELECT 1 FROM (VALUES(1)) a(x) LEFT JOIN (VALUES(1)) b(x) ON true',
    'SELECT 1 FROM (VALUES(1)) a(x) NATURAL JOIN (VALUES(1)) b(x)',
    'SELECT 1 IN (SELECT 1)', 'INSERT INTO b.t VALUES(1)', 'SELECT 1; SELECT 2',
])
def test_unsupported_nodes_fail_closed(body: str) -> None:
    """参数为域外语法；返回无；任何未证节点被接纳时断言失败。"""
    request = make_request(body)
    with pytest.raises(ValueError):
        relational.source_nodes(request.source, request.body_span)


@pytest.mark.parametrize('raw', ['', '{}', '{UNKNOWN :x 1}', '{ALIAS :aliasname a}',
    '{ALIAS :aliasname a :colnames <> :extra 1}', '{ALIAS :aliasname a :aliasname b :colnames <>}',
    '{ALIAS :aliasname a :colnames <>} garbage', '{ALIAS :aliasname a :colnames <>',
    '{ALIAS :aliasname a :colnames :x}', '{ALIAS :aliasname "a :colnames <>}', '\x00',
    '{RANGETBLENTRY :rtekind 100}', '{ALIAS :aliasname 18446744073709551616 :colnames <>}',
])
def test_tree_transport_rejects_corruption(raw: str) -> None:
    """参数为截断/未知/重复/尾随树；返回无；畸形树通过时断言失败。"""
    with pytest.raises(ValueError):
        relational.parse_relational_tree(raw)


def test_structural_tree_and_limits() -> None:
    """参数无；验证列表/转义/整数与所有资源界限；不符时断言失败。"""
    parsed = relational.parse_relational_tree('{ALIAS :aliasname a\\ b :colnames ("x" "y")}')
    assert parsed == {'tag': 'ALIAS', 'fields': {'aliasname': 'a b', 'colnames': ['x', 'y']}}
    for raw in ('(' * 66 + '1' + ')' * 66, 'x' * 1_048_577, '()' * 125001):
        with pytest.raises(ValueError):
            relational.parse_relational_tree(raw)


def test_false_receipts_do_not_authorize_physical_relations() -> None:
    """参数无；离线确认任意自报 receipt 仍拒绝且不触碰连接；未拒绝抛断言。"""
    # 被拒绝路径无需构造或连接任何数据库。
    request = make_request('SELECT x FROM b.t')
    request = replace(request, predecessors=(ObjectPredecessor(1259, 12345, 0, 'b.t', 'a' * 64, True),))
    assert relational.base_relations(request.body_span.extract(request.source)) == (('b', 't'),)



def test_semantic_descriptor_type_checks() -> None:
    """参数无；验证列向量、布尔冒充整数和未知表达式；畸形结构未拒绝时断言失败。"""
    request = make_request('SELECT 1')
    for value in (True, None, '1'):
        with pytest.raises(ValueError):
            relational._number(value)
    with pytest.raises(ValueError):
        relational._expr({'tag': 'FUNCEXPR', 'fields': {}}, (), request)
    with pytest.raises(ValueError):
        relational._rte_columns({'rtekind': 0}, (), request)
    with pytest.raises(ValueError):
        relational._vector(['b', 1], 'o')


def test_exact_14_plus_2_sources_remain_statically_rejected() -> None:
    """参数无；只读重放16份原字节并核对冻结报告摘要；拒绝集合/摘要漂移时断言失败。"""
    identities = frozenset(('a073:s0004', 'a090:s0003', 'a118:s0002', 'a071:s0001',
        'a132:s0025', 'a105:s0007', 'a034:s0001', 'a035:s0001', 'a041:s0005', 'a052:s0004',
        'a053:s0001', 'a057:s0003', 'a061:s0004', 'a050:s0003', 'a057:s0006', 'a123:s0013'))
    report = Path('docs/plans/q60-body-verifier-20261126/i0-2-report.md').read_text()
    checked: set[str] = set()
    for identity, source in _sql_sources():
        if identity not in identities:
            continue
        specification = compile_function_source(source)
        digest = sha256(source).hexdigest()
        assert any(f'| {identity} |' in line and digest in line for line in report.splitlines())
        start = source.index(specification.body.encode())
        span = SourceSpan(start, start + len(specification.body.encode()))
        with pytest.raises(ValueError):
            relational.source_nodes(source, span)
        checked.add(identity)
    assert checked == identities
