"""P0 原文解析与任务19样本回归；语法成功不作语义或安装通过证明。"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

from pglast.parser import ParseError
import pytest

from dayu.investment.domain.evidence import JsonValue
from utils.q60_body_contract import ObjectPredecessor, SourceSpan, TypeIdentity
from utils.q60_pg16_ast import array, record
from utils.q60_pl_ast import NodeOrigin, bind_declaration, body_span, parse_procedure, source_tokens
from utils.q60_pl_tupledesc import CatalogType, ColumnDescription, TupleDescription

_SAMPLES = Path('/tmp/q60_task19')
_TYPE = TypeIdentity(23, 'pg_catalog.int4')
_RECEIPT = ObjectPredecessor(1247, 23, 0, 'pg_catalog.int4', 'receipt', True)


class Catalog:
    """纯内存目录夹具；不执行 SQL，不生成过程 AST。"""

    def resolve_type(self, type_source: str) -> CatalogType:
        """参数为原类型；返回冻结类型；未知抛 ValueError。"""
        if type_source != 'integer':
            raise ValueError('unknown type')
        return CatalogType(_TYPE, _RECEIPT, 'frontier')

    def resolve_row(self, type_source: str) -> TupleDescription:
        """参数为原类型；返回冻结列描述；未知抛 ValueError。"""
        if type_source != 'q.t%ROWTYPE':
            raise ValueError('unknown row')
        return TupleDescription(_RECEIPT, _TYPE, (ColumnDescription(1, 'i', _TYPE),), 'frontier')


def test_original_unicode_and_synthetic_nodes() -> None:
    """参数无；返回无；UTF-8 定位或合成节点冒充原文抛断言。"""
    source = 'CREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $$\nBEGIN\n RAISE NOTICE \'中文\';\n NULL;\nEND$$'.encode()
    ast = parse_procedure(source)
    assert ast.source == source and ast.source_sha256 == sha256(source).hexdigest()
    assert ast.parser_version[0] == 16
    assert all(t.span.extract(source).decode() == t.text for t in ast.tokens)
    assert any(t.text == 'NULL' for t in ast.tokens)
    assert any(n.origin == NodeOrigin.SYNTHETIC and n.line_anchor is None for n in ast.nodes)
    assert any(n.origin == NodeOrigin.DERIVED for n in ast.nodes)
    for node in ast.nodes:
        if node.origin == NodeOrigin.SOURCE:
            assert node.line_anchor is not None
            node.line_anchor.extract(source)
    tokens = source_tokens('中.x'.encode(), SourceSpan(0, len('中.x'.encode())))
    assert tokens[0].span == SourceSpan(0, 3)


@pytest.mark.parametrize('source', [
    b'CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$SELECT 1$$',
    b"CREATE FUNCTION f() RETURNS int LANGUAGE plpgsql AS 'BEGIN RETURN 1; END'",
    b'CREATE FUNCTION f() RETURNS int LANGUAGE plpgsql AS $$$$',
    b'SELECT 1; SELECT 2',
])
def test_unsupported_source_representation(source: bytes) -> None:
    """参数为范围外表示；返回无；未拒绝抛断言。"""
    with pytest.raises((ValueError, ParseError)):
        body_span(source)


def test_declarations_are_receipt_bound_not_fake_ast() -> None:
    """参数无；返回无；声明用假类型或未来对象背书抛断言。"""
    catalog = Catalog()
    scalar = bind_declaration('integer', catalog, (_RECEIPT,), 'frontier', row=False)
    assert scalar.type == _TYPE and scalar.row is None
    row = bind_declaration('q.t%ROWTYPE', catalog, (_RECEIPT,), 'frontier', row=True)
    assert row.row is not None and row.row.field('i').type == _TYPE
    assert bind_declaration('record', catalog, (), '', row=True).unshaped_record
    for predecessors, frontier in [((), 'frontier'), ((_RECEIPT,), 'drift'), ((replace(_RECEIPT, installed=False),), 'frontier')]:
        for name, is_row in [('integer', False), ('q.t%ROWTYPE', True)]:
            with pytest.raises(ValueError):
                bind_declaration(name, catalog, predecessors, frontier, row=is_row)
    for name, is_row in [('q.no_type', False), ('q.missing%ROWTYPE', True)]:
        with pytest.raises(ValueError):
            bind_declaration(name, catalog, (_RECEIPT,), 'frontier', row=is_row)


@pytest.mark.skipif(not (_SAMPLES / 'functions.json').exists(), reason='任务19外部样本不存在')
def test_all_561_original_sources_and_46_exact_failures() -> None:
    """参数无；返回无；原文/摘要、515/46计数或失败id集合漂移抛断言。"""
    document: JsonValue = json.loads((_SAMPLES / 'functions.json').read_text())
    errors: JsonValue = json.loads((_SAMPLES / 'original-parse-errors.json').read_text())
    expected = {str(record(item)['id']): str(record(item)['error']) for item in array(errors)}
    failed: dict[str, str] = {}
    parsed = 0
    samples = array(document)
    assert len(samples) == 561
    for item in samples:
        sample = record(item)
        source = str(sample['source']).encode()
        assert sha256(source).hexdigest() == sample['sha256']
        try:
            ast = parse_procedure(source)
            assert ast.body_span.extract(source).decode() == sample['body']
            parsed += 1
        except ParseError as error:
            failed[str(sample['id'])] = str(error)
    assert parsed == 515 and failed == expected


@pytest.mark.skipif(not (_SAMPLES / 'vectors.json').exists(), reason='任务19外部矩阵不存在')
def test_task19_positive_negative_vectors_remain_distinct() -> None:
    """参数无；返回无；误把语法可解析的缺调用负例当语义成功抛断言。"""
    document: JsonValue = json.loads((_SAMPLES / 'vectors.json').read_text())
    samples = {str(record(v)['id']): record(v) for v in array(document)}
    for name in ('default_positive', 'default_negative', 'conflict_positive', 'conflict_negative',
                 'exception_record_positive', 'exception_record_negative'):
        sample = samples[name]
        source = ('CREATE FUNCTION q.f(' + str(sample['args']) + ') RETURNS ' + str(sample['result'])
                  + ' LANGUAGE plpgsql AS $$' + str(sample['body']) + '$$').encode()
        ast = parse_procedure(source)
        assert ast.body_span.extract(source).decode() == sample['body']
    assert samples['default_negative']['expected'] == '42883'


def test_case_temporaries_and_into_rows_are_synthetic() -> None:
    """参数无；返回无；CASE 隐含变量或 INTO 目标行冒充原文抛断言。"""
    source = b"CREATE FUNCTION f(x int) RETURNS int LANGUAGE plpgsql AS $$DECLARE a int; BEGIN CASE x WHEN 1 THEN a:=2; ELSE a:=3; END CASE; SELECT 1 INTO a; RETURN a; END$$"
    ast = parse_procedure(source)
    generated = [n for n in ast.nodes if n.origin == NodeOrigin.SYNTHETIC]
    assert any(n.kind == 'PLpgSQL_var' for n in generated)
    assert any(n.kind == 'PLpgSQL_expr' for n in generated)
    assert any(n.kind == 'PLpgSQL_row' for n in generated)
    assert all(n.line_anchor is None for n in generated)
