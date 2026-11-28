"""S3标量目标、行数与来源边界；替身不能签发过程语义通过。"""

from dataclasses import replace

import pytest

from tests.cli.workspace_migrations.test_q60_pl_expression import expression_request, sql_result
from utils.q60_body_contract import BodyAnalysisResult, ObjectPredecessor, TrustedObject, TrustedPredecessors
from utils.q60_pl_sql_statement import (
    SqlCommand, SqlRefusal, StatementRequest, StatementShape, analyze_statement, cardinality_error, target_mapping,
)


class UntrustedFixture:
    """测试协议替身，明确不代表执行器可信登记；只能测试拒绝不能测试接受。"""

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为测试消费者和地址；返回伪登记；特定消费者抛ValueError以测试漂移拒绝。"""
        if consumer == 'drift':
            raise ValueError('revoked')
        return TrustedObject(address, 'test', 10, '', '', '', 'test', 'step', 1)

    def analyze_statement(self, request: StatementRequest, trusted: TrustedPredecessors) -> BodyAnalysisResult:
        """参数为测试请求及来源；返回伪SQL成功；无预期异常。"""
        return sql_result(request.expression)


class RefusingConsumer:
    """绑定失败的SQL桥替身，用于区分语义拒绝和来源认证失败。"""

    def analyze_statement(self, request: StatementRequest, trusted: TrustedPredecessors) -> BodyAnalysisResult:
        """参数为原请求和来源；无返回；始终抛绑定失败ValueError。"""
        raise ValueError('column binding unproved')


@pytest.mark.parametrize('strict', (False, True))
@pytest.mark.parametrize('targets,columns,expected', ((1, 2, (1,)), (2, 1, (1, None)), (1, 0, (None,))))
def test_column_mapping(strict: bool, targets: int, columns: int, expected: tuple[int | None, ...]) -> None:
    """参数为STRICT及列数；返回无；混淆行数与strict_multi_assignment抛断言。"""
    shape = StatementShape(SqlCommand.SELECT, True, strict, target_columns=targets, result_columns=columns)
    mapping = target_mapping(shape)
    assert mapping.source_columns == expected
    assert mapping.discarded_columns == tuple(range(targets + 1, columns + 1))
    with pytest.raises(ValueError, match='42804'):
        target_mapping(replace(shape, strict_multi_assignment=True))


@pytest.mark.parametrize('command', list(SqlCommand))
def test_cardinality_and_dml_shapes(command: SqlCommand) -> None:
    """参数为命令种类；返回无；零/多行、无目标或DML返回规则错误抛断言。"""
    dml = command in (SqlCommand.INSERT, SqlCommand.UPDATE, SqlCommand.DELETE)
    if command == SqlCommand.PERFORM:
        assert cardinality_error(StatementShape(command, result_columns=2), 2) is None
        return
    shape = StatementShape(command, True, False, dml, 1, 1)
    assert cardinality_error(shape, 0) is None
    assert cardinality_error(shape, 1) is None
    assert cardinality_error(shape, 2) == ('P0003' if dml else None)
    assert cardinality_error(replace(shape, strict=True), 0) == 'P0002'
    assert cardinality_error(replace(shape, strict=True), 2) == 'P0003'
    assert cardinality_error(replace(shape, too_many_rows=True), 2) == 'P0003'
    assert cardinality_error(StatementShape(command, returning=dml, result_columns=1), 0) == '42601'
    if dml:
        assert cardinality_error(StatementShape(command), 3) is None


@pytest.mark.parametrize('shape', (
    StatementShape(SqlCommand.SELECT, target_columns=-1),
    StatementShape(SqlCommand.SELECT, result_columns=-1),
    StatementShape(SqlCommand.SELECT, into=True),
    StatementShape(SqlCommand.SELECT, strict=True),
    StatementShape(SqlCommand.SELECT, returning=True),
    StatementShape(SqlCommand.UPDATE, into=True, target_columns=1),
    StatementShape(SqlCommand.PERFORM, into=True, target_columns=1),
    StatementShape(SqlCommand.DELETE, result_columns=1),
))
def test_invalid_shapes(shape: StatementShape) -> None:
    """参数为矛盾语境；返回无；漏拒绝抛断言。"""
    with pytest.raises(ValueError):
        shape.validate()


def test_mapping_and_count_validation() -> None:
    """参数无；返回无；无目标映射、负行数或匹配列数处理错误抛断言。"""
    with pytest.raises(ValueError):
        target_mapping(StatementShape(SqlCommand.PERFORM))
    with pytest.raises(ValueError):
        cardinality_error(StatementShape(SqlCommand.PERFORM), -1)
    assert target_mapping(StatementShape(SqlCommand.SELECT, True, target_columns=1,
                                       result_columns=1, strict_multi_assignment=True)).source_columns == (1,)


def test_evidence_refusals() -> None:
    """参数无；返回无；自签来源或伪SQL成功绕过过程桥抛断言。"""
    expression = expression_request('BEGIN PERFORM 1; RETURN 1; END')
    predecessor = ObjectPredecessor(1259, 42, 0, 'q.t', 'receipt', True)
    expression = replace(expression, body=replace(expression.body, predecessors=(predecessor,)))
    request = StatementRequest(expression, StatementShape(SqlCommand.PERFORM), 'step')
    fixture = UntrustedFixture()
    assert analyze_statement(request).refusal == SqlRefusal.SOURCE
    assert analyze_statement(request, fixture).refusal == SqlRefusal.BRIDGE
    result = analyze_statement(request, fixture, fixture)
    assert result.refusal == SqlRefusal.CONTEXT and result.sql is not None
    assert analyze_statement(replace(request, consumer_step='drift'), fixture).refusal == SqlRefusal.SOURCE
    assert analyze_statement(replace(request, consumer_step='')).refusal == SqlRefusal.REQUEST
    assert analyze_statement(replace(request, shape=StatementShape(SqlCommand.SELECT, strict=True))).refusal == SqlRefusal.REQUEST
    assert analyze_statement(request, fixture, RefusingConsumer()).refusal == SqlRefusal.CONTEXT
    invalid = replace(expression, state=replace(expression.state, key=''))
    assert analyze_statement(replace(request, expression=invalid), fixture).refusal == SqlRefusal.REQUEST
