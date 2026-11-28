"""P0 声明身份、遮蔽、冲突策略与 SQL 值位置纯单元测试。"""

from dataclasses import replace

import pytest

from utils.q60_body_contract import FunctionABI, SourceSpan, TypeIdentity
from utils.q60_pl_ast import ProcedureAST, parse_procedure, source_tokens
from utils.q60_pl_scope import (BlockIdentity, ConflictPolicy, DeclarationIdentity, Scope,
                               Symbol, effective_policy, map_sql_values, parameter_scope)

_TYPE = TypeIdentity(23, 'pg_catalog.int4')


class Columns:
    """按名字模拟已完成 SQL 作用域分析的可见列，未知用例单独拒绝。"""

    def __init__(self, names: tuple[tuple[str, ...], ...] = ()) -> None:
        """参数为已绑定名字集合；返回无；无预期异常。"""
        self.names = names

    def visible(self, names: tuple[str, ...], path: tuple[str, ...]) -> bool:
        """参数为名字与 AST 路径；返回已确认列存在性；无预期异常。"""
        assert path[-1] == 'ColumnRef'
        return names in self.names


@pytest.fixture
def ast() -> ProcedureAST:
    """参数无；返回带局部声明的原文 AST；解析失败抛异常。"""
    return parse_procedure(b'CREATE FUNCTION f(i int) RETURNS int LANGUAGE plpgsql AS $$DECLARE i int; BEGIN RETURN i; END$$')


def _parameters(ast: ProcedureAST) -> Scope:
    """参数为原 AST；返回函数参数帧；无预期异常。"""
    return parameter_scope(ast, FunctionABI('q', 'f', ('i',), (_TYPE,), _TYPE))


def test_shadow_labels_alias_and_declaration_identity(ast: ProcedureAST) -> None:
    """参数为 AST；返回无；内外块身份、标签限定或别名指向错误抛断言。"""
    parent = _parameters(ast)
    start = ast.source.index(b'i int;')
    span = SourceSpan(start, start + len(b'i int;'))
    block = BlockIdentity(ast.source_sha256, (0,), ast.body_span, 'local')
    identity = DeclarationIdentity(block, 'i', span)
    local = Symbol(identity, _TYPE)
    scope = Scope(block, (local,), parent)
    scope.validate(ast)
    assert scope.resolve(('i',)) == local
    assert scope.resolve(('local', 'i')) == local
    assert scope.resolve(('f', 'i')) == parent.symbols[0]
    assert scope.resolve(('local', 'absent')) is None
    assert scope.resolve(('absent',)) is None
    assert scope.resolve(('unknown', 'i')) is None
    alias = Symbol(replace(identity, name='alias'), _TYPE, alias_of=parent.symbols[0].identity)
    assert alias.target == parent.symbols[0].identity
    assert local.target == identity
    assert scope.resolve(('$1',)) == parent.symbols[0]
    Scope(block, (local, alias), parent).validate(ast)
    with pytest.raises(ValueError):
        scope.resolve(('q', 't', 'i'))


@pytest.mark.parametrize('case', ['source', 'outside', 'duplicate', 'owner', 'span', 'parent_path', 'parent_span'])
def test_invalid_scope_identity(ast: ProcedureAST, case: str) -> None:
    """参数为 AST 与变异；返回无；跨源或错误声明归属未拒绝抛断言。"""
    parent = _parameters(ast)
    block = BlockIdentity(ast.source_sha256, (0,), ast.body_span, 'local')
    symbol = Symbol(DeclarationIdentity(block, 'v', SourceSpan(block.span.start, block.span.start + 1)), _TYPE)
    valid = Scope(block, (symbol,), parent)
    cases = {
        'source': replace(valid, block=replace(block, source_sha256='other')),
        'outside': replace(valid, block=replace(block, span=SourceSpan(0, len(ast.source)))),
        'duplicate': replace(valid, symbols=(symbol, symbol)),
        'owner': replace(valid, symbols=(replace(symbol, identity=replace(symbol.identity, block=parent.block)),)),
        'span': replace(valid, symbols=(replace(symbol, identity=replace(symbol.identity, span=SourceSpan(0, 1))),)),
        'parent_path': replace(valid, block=replace(block, path=(0, 1))),
        'parent_span': replace(valid, parent=replace(parent, block=replace(parent.block, span=SourceSpan(block.span.start + 1, block.span.end)))),
    }
    with pytest.raises(ValueError):
        cases[case].validate(ast)


@pytest.mark.parametrize('policy', list(ConflictPolicy))
def test_three_conflict_policies(ast: ProcedureAST, policy: ConflictPolicy) -> None:
    """参数为 AST 与三种策略；返回无；歧义处理或值位置不符抛断言。"""
    scope = _parameters(ast)
    sql = b'SELECT i FROM q.t'
    if policy == ConflictPolicy.ERROR:
        with pytest.raises(ValueError, match='AMBIGUOUS'):
            map_sql_values(sql, scope, policy, Columns((('i',),)))
    else:
        mappings = map_sql_values(sql, scope, policy, Columns((('i',),)))
        assert len(mappings) == (1 if policy == ConflictPolicy.VARIABLE else 0)
        if mappings:
            assert mappings[0].span.extract(sql) == b'i'
    assert len(map_sql_values(sql, scope, policy, Columns())) == 1
    assert map_sql_values(b'SELECT other FROM q.t', scope, policy, Columns((('other',),))) == ()


def test_only_sql_value_positions_and_utf8(ast: ProcedureAST) -> None:
    """参数为 AST；返回无；函数/类型/关系名被替换或 UTF-8 定位错误抛断言。"""
    scope = _parameters(ast)
    sql = 'SELECT \'中文\', f.i, i(i)::i FROM i'.encode()
    mappings = map_sql_values(sql, scope, ConflictPolicy.VARIABLE, Columns())
    assert tuple(m.span.extract(sql) for m in mappings) == (b'f.i', b'i')
    assert all(m.symbol.identity.parameter_number == 1 for m in mappings)
    assert map_sql_values(b'SELECT 1', scope, ConflictPolicy.ERROR, Columns()) == ()
    for sql in (b'SELECT missing', b'SELECT * FROM q.t', b'SELECT q.t.i FROM q.t',
                b'UPDATE q.t SET i=1', b'SELECT $1', b'SELECT i.field', b'SELECT i FROM q.t JOIN q.u USING(i)'):
        with pytest.raises(ValueError):
            map_sql_values(sql, scope, ConflictPolicy.ERROR, Columns())


def test_source_directive_overrides_frozen_policy(ast: ProcedureAST) -> None:
    """参数为 AST；返回无；指令覆盖错误或静默接受未知指令抛断言。"""
    assert effective_policy(ast, ConflictPolicy.ERROR) == ConflictPolicy.ERROR
    for policy in ConflictPolicy:
        source = ('CREATE FUNCTION f() RETURNS int LANGUAGE plpgsql AS $$\n#variable_conflict '
                  + policy.value + '\nBEGIN RETURN 1; END$$').encode()
        assert effective_policy(parse_procedure(source), ConflictPolicy.ERROR) == policy
    # 构造原文 token 序列测试拒绝边界，不伪造通过的原生过程 AST。
    for body in (b'#unknown x', b'#variable_conflict',
                 b'#variable_conflict use_variable\n#variable_conflict use_column'):
        invalid = replace(ast, tokens=source_tokens(body, SourceSpan(0, len(body))))
        with pytest.raises(ValueError):
            effective_policy(invalid, ConflictPolicy.ERROR)


def test_parameter_abi_is_explicit(ast: ProcedureAST) -> None:
    """参数为 AST；返回无；参数未命名位置丢失或 ABI 不完整未拒绝抛断言。"""
    scope = parameter_scope(ast, FunctionABI('q', 'f', ('',), (_TYPE,), _TYPE))
    assert scope.symbols[0].identity.name == '$1'
    for abi in (FunctionABI('q', 'f', (), (_TYPE,), _TYPE), FunctionABI('q', '', (), (), _TYPE)):
        with pytest.raises(ValueError):
            parameter_scope(ast, abi)


def test_invalid_symbol_type_parameter_and_alias(ast: ProcedureAST) -> None:
    """参数为原 AST；返回无；无效类型、参数号和图外别名未拒绝抛断言。"""
    scope = _parameters(ast)
    symbol = scope.symbols[0]
    for invalid in (replace(symbol, type=replace(_TYPE, oid=0)),
                    replace(symbol, identity=replace(symbol.identity, parameter_number=0)),
                    replace(symbol, alias_of=symbol.identity)):
        with pytest.raises(ValueError):
            replace(scope, symbols=(invalid,)).validate(ast)
