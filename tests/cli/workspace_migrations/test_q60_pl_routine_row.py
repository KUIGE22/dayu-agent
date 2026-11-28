"""S4 原文逐项结算与编排拒绝边界；外部工作量标签不是生产分派。"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from tests.cli.workspace_migrations.test_q60_pl_expression import expression_request
from utils.q60_body_contract import RejectionCode
from utils.q60_pg16_ast import array, record
from utils.q60_pl_routine_row import RowRefusal, analyze_s4, inspect_s4
from utils.run_q60_dependency_closed import _unit_source

_SAMPLES = Path('/tmp/q60_task19/revised-batches.json')


def test_s4_default_refusal_and_bad_identity() -> None:
    """参数无；返回无；标量成功解析、空描述或坏摘要绕过拒绝抛断言。"""
    body = expression_request().body
    for request in (body, replace(body, source_sha256="drift")):
        result = analyze_s4(request)
        assert not result.accepted and result.sqlstate == "0A000"
        assert result.rejection == RejectionCode.COMPLETE and not result.returns.proved
        assert RowRefusal.RETURN.value in result.reason
        assert all(node.rejection_reason and not node.evidence_paths for node in result.coverage)
    assert not inspect_s4(b"SELECT 1").parsed


def test_original_s4_forty_sources_and_sixteen_catalog_failures() -> None:
    """参数无；返回无；40项原字节摘要、16项真实原解析错误或默认拒绝漂移抛断言；样本缺失skip。"""
    if not _SAMPLES.exists():
        pytest.skip("任务19原文工作量清单不存在")
    rows = tuple(record(row) for row in array(json.loads(_SAMPLES.read_bytes()))
                 if str(record(row)["revised_batch"]).startswith("S4"))
    assert len(rows) == 40
    failed = 0
    for row in rows:
        source = str(row["source"]).encode()
        assert sha256(source).hexdigest() == row["sha256"]
        inspection = inspect_s4(source)
        assert inspection.reason
        if not inspection.parsed:
            failed += 1
            assert RowRefusal.PARSER.value in inspection.reason
            assert "is not a known variable" in inspection.reason
    assert failed == 16


def test_original_sources_match_current_graph_selectors() -> None:
    """参数无；返回无；40项当前图选择器与任务19原文任一不等抛断言；样本缺失skip。"""
    if not _SAMPLES.exists():
        pytest.skip('任务19外部原文缺失')
    root = Path(__file__).resolve().parents[3]
    folder = root / 'docs/plans/q60-formal-20261125'
    graph = record(json.loads((folder / 'body-order-f0-provided-v1.json').read_bytes()))
    plan = record(json.loads((folder / 'install-order-f0-provided-v1.json').read_bytes()))
    steps = {str(record(value)['id']): record(value) for value in array(plan['steps'])}
    for value in array(json.loads(_SAMPLES.read_bytes())):
        row = record(value)
        if str(row['revised_batch']).startswith('S4'):
            identity = str(row['id'])
            source, _ = _unit_source(root, graph, steps[identity], (identity,), steps)
            assert source == str(row['source']).encode()
