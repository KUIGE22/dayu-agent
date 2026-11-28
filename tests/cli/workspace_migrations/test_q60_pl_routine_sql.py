"""S3原节点、S1复用与250份原字节逐项静态拒绝回归。"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from dayu.investment.domain.evidence import JsonValue
from tests.cli.workspace_migrations.test_q60_pl_expression import expression_request
from tests.cli.workspace_migrations.test_q60_pl_sql_statement import UntrustedFixture
from utils.q60_body_contract import SourceSpan
from utils.q60_pg16_ast import array, record
from utils.q60_pl_routine_sql import analyze_s3, inspect_s3
from utils.q60_pl_scope import ConflictPolicy
from utils.q60_pl_sql_statement import SqlCommand, StatementRequest, StatementShape

_SAMPLES = Path('/tmp/q60_task19/revised-batches.json')


def test_orchestration_keeps_s1_and_sql_refusals() -> None:
    """参数无；返回无；静态SQL绕过S1、来源或RETURN门禁抛断言。"""
    expression = expression_request('BEGIN PERFORM 1; RETURN 1; END')
    statement = StatementRequest(expression, StatementShape(SqlCommand.PERFORM), 'step')
    request = expression.body
    result = analyze_s3(request, statements=(statement,))
    assert not result.accepted and result.sqlstate == '0A000'
    assert 'Q60_PL_SQL_TRUSTED_PREDECESSOR_REQUIRED' in result.reason
    fixture = UntrustedFixture()
    result = analyze_s3(request, statements=(statement,), trusted=fixture, consumer=fixture)
    assert not result.accepted and result.evidence and not result.returns.proved
    assert all(node.rejection_reason for node in result.coverage)
    for changed in (replace(expression, node_path=('fake',)), replace(expression, policy=ConflictPolicy.COLUMN),
                    replace(expression, body=replace(request, source_sha256='drift'))):
        assert 'REQUEST_INVALID' in analyze_s3(request, statements=(replace(statement, expression=changed),)).reason
    span = SourceSpan(request.body_span.start + 1, request.body_span.end)
    assert 'IDENTITY_MISMATCH' in analyze_s3(replace(request, body_span=span,
                                                   expected_nodes=(('test_expression', span),))).reason
    assert not analyze_s3(replace(request, source_sha256='bad')).accepted


@pytest.mark.parametrize('body,exception,collection', (
    ('BEGIN RETURN 1; EXCEPTION WHEN others THEN RETURN 0; END', True, False),
    ('BEGIN PERFORM 1; RETURN 1; END', False, False),
))
def test_original_inspection(body: str, exception: bool, collection: bool) -> None:
    """参数为原正文和结构标志；返回无；异常或SQL节点识别错误抛断言。"""
    inspection = inspect_s3(expression_request(body).body.source)
    assert inspection.has_exception == exception
    assert inspection.has_collection_return == collection
    assert inspection.semantic_blockers and inspection.provenance_blockers


def test_collection_returns_stay_outside_s3() -> None:
    """参数无；返回无；NEXT与QUERY被当成静态SQL或普通RETURN抛断言。"""
    source = b'CREATE FUNCTION q.f() RETURNS SETOF int LANGUAGE plpgsql AS $$BEGIN RETURN NEXT 1; RETURN QUERY SELECT 2; RETURN; END$$'
    inspection = inspect_s3(source)
    assert inspection.has_collection_return and not inspection.static_paths
    assert 'Q60_PL_COLLECTION_REQUIRES_S5' in inspection.semantic_blockers


@pytest.mark.skipif(not _SAMPLES.exists(), reason='任务19精确原文清单缺失')
def test_exact_250_static_refusals() -> None:
    """参数无；返回无；逐id/摘要/原AST或分类漂移抛断言，不伪造真实数据库环境。"""
    document: JsonValue = json.loads(_SAMPLES.read_text())
    samples = [record(item) for item in array(document) if record(item)['revised_batch'] == 'S3-static-sql']
    assert len(samples) == len({str(item['id']) for item in samples}) == 250
    for sample in samples:
        source = str(sample['source']).encode()
        assert sha256(source).hexdigest() == sample['sha256'] and sample['projected'] is False
        inspection = inspect_s3(source)
        assert inspection.ast.source_sha256 == sample['sha256']
        assert inspection.semantic_blockers and inspection.provenance_blockers
        assert not inspection.has_collection_return
