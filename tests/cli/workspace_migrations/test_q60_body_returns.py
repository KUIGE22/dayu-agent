"""返回 ABI 的纯单元门禁：拒绝未实现类别、伪造阶段和转换清单。"""

from dataclasses import replace

import pytest

from tests.cli.workspace_migrations.test_q60_body_pg_analysis_2 import _request, _VAR
from utils import q60_body_pg_analysis_2 as pg
from utils.q60_body_contract import (
    BodyAnalysisResult, EvidenceStage, RejectionCode, ReturnConversionEvidence,
    TreeEvidence, TypeIdentity,
)
from utils.q60_body_returns import _conversion, _stages, verify_return_abi


def _analysis() -> BodyAnalysisResult:
    """参数无；返回仅用于关联攻击的非权威合成信封；无预期异常。"""
    request = _request()
    evidence = tuple(TreeEvidence(stage, 1, "1", request.source_sha256, 100,
        request.source_sha256, ("x",) * (4 if stage is EvidenceStage.ASSIGNMENT else 2))
        for stage in (EvidenceStage.PARSE, EvidenceStage.REWRITE, EvidenceStage.ASSIGNMENT))
    returns = ReturnConversionEvidence("scalar", True, "非权威测试信封", (481,), evidence)
    return BodyAnalysisResult(True, "00000", None, "非权威测试信封", (), evidence, returns)


@pytest.mark.parametrize("category", ["setof", "table", "polymorphic", "typmod", "collation", "text", "domain", "wrong_name"])
def test_unsupported_abi_is_explicitly_refused(category: str) -> None:
    """参数为未实现类别；返回无；不得因上游声称成功而扩大支持域，失败抛断言。"""
    request = _request()
    abi = request.abi
    if category == "setof":
        abi = replace(abi, returns_set=True)
    elif category == "table":
        abi = replace(abi, table_columns=(("v", abi.result),))
    elif category == "polymorphic":
        abi = replace(abi, polymorphic=True)
    elif category == "typmod":
        abi = replace(abi, result=replace(abi.result, typmod=8))
    elif category == "collation":
        abi = replace(abi, result=replace(abi.result, collation_oid=950))
    elif category == "text":
        abi = replace(abi, result=TypeIdentity(25, "pg_catalog.text"))
    elif category == "domain":
        abi = replace(abi, result=TypeIdentity(17000, "b.domain"))
    else:
        abi = replace(abi, result=TypeIdentity(20, "b.int8"))
    proof = verify_return_abi(replace(request, abi=abi), _analysis())
    assert not proof.proved and "本次未实现" in proof.reason


@pytest.mark.parametrize("attack", ["body_failed", "return_failed", "detached", "missing", "order", "pid", "xid", "oid", "source", "digest", "create_digest", "trees", "zero_oid"])
def test_stage_correlations_cannot_be_forged(attack: str) -> None:
    """参数为关联攻击；返回无；每类缺失或错配必须拒绝，失败抛断言。"""
    request = _request()
    analysis = _analysis()
    evidence = analysis.evidence
    if attack == "body_failed":
        analysis = replace(analysis, accepted=False, sqlstate="0A000", rejection=RejectionCode.COMPLETE)
    elif attack == "return_failed":
        analysis = replace(analysis, returns=replace(analysis.returns, proved=False))
    elif attack == "detached":
        analysis = replace(analysis, returns=replace(analysis.returns, evidence=()))
    else:
        if attack == "missing":
            evidence = evidence[:-1]
        elif attack == "order":
            evidence = tuple(reversed(evidence))
        elif attack == "zero_oid":
            evidence = tuple(replace(item, function_oid=0) for item in evidence)
        else:
            item = evidence[-1]
            if attack == "pid":
                item = replace(item, backend_pid=2)
            elif attack == "xid":
                item = replace(item, transaction_id="2")
            elif attack == "oid":
                item = replace(item, function_oid=101)
            elif attack == "source":
                item = replace(item, source_sha256="0" * 64)
            elif attack == "digest":
                item = replace(item, statement_sha256="")
            elif attack == "create_digest":
                evidence = (replace(evidence[0], statement_sha256="0" * 64), *evidence[1:])
            else:
                item = replace(item, trees=item.trees[:-1])
            evidence = (*evidence[:-1], item)
        analysis = replace(analysis, evidence=evidence, returns=replace(analysis.returns, evidence=evidence))
    with pytest.raises(ValueError, match="Q60_RETURNS"):
        _stages(request, analysis)
    assert not verify_return_abi(request, analysis).proved


def test_missing_return_conversion_is_not_same_type_proof() -> None:
    """参数无；返回无；源int4 VAR不能冒充已执行int8返回转换，失败抛断言。"""
    with pytest.raises(ValueError):
        _conversion(pg.parse_complete_tree(_VAR), 23, 20)
    with pytest.raises(ValueError, match="本次未实现"):
        _conversion(pg.parse_complete_tree(_VAR), 23, 16)


def test_corrupt_input_is_not_reported_as_supported() -> None:
    """参数无；返回无；损坏原文摘要在任何证明前抛ValueError，失败抛断言。"""
    with pytest.raises(ValueError):
        verify_return_abi(replace(_request(), source_sha256="0" * 64), _analysis())
