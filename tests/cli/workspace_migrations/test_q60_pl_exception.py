"""S2 异常状态、全 handler 验证及原文30项默认拒绝回归。"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from dayu.investment.domain.evidence import JsonValue
from tests.cli.workspace_migrations.test_q60_pl_expression import Consumer, expression_request, sql_result
from utils.q60_body_contract import ObjectPredecessor, TrustedObject
from utils.q60_pg16_ast import array, record
from utils.q60_pl_exception import (
    ConditionCatalog, ExceptionHandler, ExceptionState, leave_handler, match_handler,
    native_raise_option, stacked_diagnostics, transfer_exception, validate_raise_options, validate_sqlstate,
)
from utils.q60_pl_expression import ScalarState
from utils.q60_pl_routine_exception import analyze_s2, inspect_s2

_CATALOG = ConditionCatalog((("division_by_zero", "22012"), ("data_exception", "22000"),
    ("query_canceled", "57014"), ("assert_failure", "P0004")))
_HANDLER = ExceptionHandler(("handler",), ("division_by_zero",))
_BODY = "BEGIN RETURN 1; EXCEPTION WHEN division_by_zero THEN RETURN 2; END"


class Registry:
    """认证调用记录替身；不能被用作真实登记表或安装证据。"""

    def __init__(self, *, invalid: bool = False, reject: bool = False) -> None:
        """参数为身份变异和拒绝开关；返回无；无异常。"""
        self.calls: list[tuple[str, tuple[int, int, int]]] = []
        self.invalid = invalid
        self.reject = reject

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为步骤和地址；返回替身身份；启用拒绝时抛 ValueError。"""
        self.calls.append((consumer, address))
        if self.reject:
            raise ValueError("registry-rejected")
        return TrustedObject(address, "test", 10, "acl", "deps", "image", "source", "prior",
                             0 if self.invalid else 1)


@pytest.mark.parametrize("code,conditions,matched", [
    ("22012", ("division_by_zero",), True), ("22012", ("data_exception",), True),
    ("22012", ("22000",), True), ("22012", ("23505",), False),
    ("57014", ("others",), False), ("P0004", ("others",), False),
    ("57014", ("query_canceled",), True), ("22012", ("others",), True),
])
def test_matching(code: str, conditions: tuple[str, ...], matched: bool) -> None:
    """参数为错误/条件/预期；返回无；匹配或类别/OTHERS规则错误抛断言。"""
    handler = replace(_HANDLER, conditions=conditions)
    assert (match_handler(code, (handler,), _CATALOG) == handler) is matched


@pytest.mark.parametrize("code", ["", "2201", "220123", "22p02", "22!02"])
def test_bad_sqlstate(code: str) -> None:
    """参数为拼错的码；返回无；错误格式未拒绝抛断言。"""
    with pytest.raises(ValueError):
        validate_sqlstate(code)


def test_conditions_validate_all_and_order() -> None:
    """参数无；返回无；未知后继条件被首项遮蔽、空handler或坏目录未拒绝抛断言。"""
    other = replace(_HANDLER, path=("second",), conditions=("others",))
    assert match_handler("22012", (_HANDLER, other), _CATALOG) == _HANDLER
    assert _CATALOG.resolve("22012") == ("22012",)
    for handler in (replace(other, conditions=("division_by_zerro",)),
                    replace(other, path=()), replace(other, conditions=())):
        with pytest.raises(ValueError):
            match_handler("22012", (_HANDLER, handler), _CATALOG)
    for entries in ((("BAD", "22012"),), (("bad", "22x12"),)):
        with pytest.raises(ValueError):
            ConditionCatalog(entries).resolve("bad")


def test_state_rollback_stack_and_unmatched() -> None:
    """参数无；返回无；变量恢复成入口、数据库未回滚或异常栈泄漏抛断言。"""
    variables = ScalarState("after-assignment-2", ())
    failed = ExceptionState(variables, "after-update", ("23505",))
    transfer = transfer_exception(failed, "before-update", "22012", (_HANDLER,), _CATALOG)
    assert transfer.state.variables is variables
    assert transfer.state.database_version == "before-update"
    assert transfer.propagating is None
    assert stacked_diagnostics(transfer.state, ("RETURNED_SQLSTATE", "MESSAGE_TEXT")) == (
        ("RETURNED_SQLSTATE", "22012"), ("MESSAGE_TEXT", None))
    assert leave_handler(transfer.state).stacked == failed.stacked
    unmatched = transfer_exception(failed, "entry", "23505", (_HANDLER,), _CATALOG)
    assert unmatched.propagating == "23505" and unmatched.state.stacked == failed.stacked
    for state, entry in ((failed, ""), (replace(failed, database_version=""), "entry"),
                         (replace(failed, variables=ScalarState("", ())), "entry")):
        with pytest.raises(ValueError):
            transfer_exception(state, entry, "22012", (), _CATALOG)
    empty = replace(failed, stacked=())
    with pytest.raises(ValueError):
        leave_handler(empty)
    for state, items in ((empty, ("RETURNED_SQLSTATE",)), (failed, ("NO_COUNT",)), (failed, ())):
        with pytest.raises(ValueError):
            stacked_diagnostics(state, items)


@pytest.mark.parametrize("options,message,condition", [
    (("UNKNOWN",), False, False), (("HINT", "HINT"), False, False),
    (("MESSAGE",), True, False), (("ERRCODE",), False, True),
])
def test_raise_options(options: tuple[str, ...], message: bool, condition: bool) -> None:
    """参数为非法USING；返回无；重复或未知项未拒绝抛断言。"""
    validate_raise_options(("MESSAGE", "DETAIL", "ERRCODE"), has_message=False, has_condition=False)
    with pytest.raises(ValueError):
        validate_raise_options(options, has_message=message, has_condition=condition)


def test_native_options_and_diagnostics_context() -> None:
    """参数无；返回无；原生枚举、USING表达式或STACKED词法上下文未检查抛断言。"""
    assert native_raise_option(0) == "ERRCODE" and native_raise_option(8) == "SCHEMA"
    for number in (-1, 9, True):
        with pytest.raises(ValueError):
            native_raise_option(number)
    for body in (
        "BEGIN RAISE NOTICE '%',1; RETURN 1; EXCEPTION WHEN OTHERS THEN RETURN 2; END",
        "BEGIN RAISE NOTICE USING MESSAGE=q.no_call(); RETURN 1; EXCEPTION WHEN OTHERS THEN RETURN 2; END",
        "DECLARE s text; BEGIN RETURN 1; EXCEPTION WHEN OTHERS THEN "
        "GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE; RETURN 2; END",
    ):
        assert inspect_s2(expression_request(body).body.source).handlers
    for body, message in (
        ("DECLARE s text; BEGIN GET STACKED DIAGNOSTICS s=RETURNED_SQLSTATE; RETURN 1; "
         "EXCEPTION WHEN OTHERS THEN RETURN 2; END", "STACKED_CONTEXT"),
        ("DECLARE n bigint; BEGIN GET DIAGNOSTICS n=ROW_COUNT; RETURN 1; "
         "EXCEPTION WHEN OTHERS THEN RETURN 2; END", "REQUIRES_S3"),
    ):
        with pytest.raises(ValueError, match=message):
            inspect_s2(expression_request(body).body.source)


def test_routine_identity_registry_and_expression_boundary() -> None:
    """参数无；返回无；跨源、无真实前驱或替身SQL成功被放行抛断言。"""
    expression = expression_request(_BODY)
    request = expression.body
    registry = Registry()
    result = analyze_s2(request, "step", registry, expressions=(expression,),
                        consumer=Consumer(sql_result(expression)))
    assert not result.accepted and result.evidence
    assert "CONTEXT_BINDING" in result.reason and "EXCEPTION_REQUIRES_S2" in result.reason
    predecessor = ObjectPredecessor(1255, 91, 0, "test", "receipt", True)
    with_predecessor = replace(request, predecessors=(predecessor,))
    assert not analyze_s2(with_predecessor, "step", registry).accepted
    assert registry.calls == [("step", (1255, 91, 0))]
    assert "INVALID" in analyze_s2(with_predecessor, "step", Registry(invalid=True)).reason
    assert "registry-rejected" in analyze_s2(with_predecessor, "step", Registry(reject=True)).reason
    assert "CONSUMER_STEP" in analyze_s2(request, "", registry).reason
    assert "SOURCE_IDENTITY" in analyze_s2(replace(request, body_span=replace(request.body_span,
        start=request.body_span.start - 1)), "step", registry).reason
    assert "REQUEST_IDENTITY" in analyze_s2(request, "step", registry,
        expressions=(replace(expression, node_path=("wrong",)),)).reason
    assert not analyze_s2(replace(request, source_sha256="wrong"), "step", registry).accepted
    with pytest.raises(ValueError, match="EXCEPTION_REQUIRED"):
        inspect_s2(expression_request().body.source)


def test_exact_s2_originals() -> None:
    """参数无；返回无；30项原文、既有两项或拒绝结论丢失抛断言；外部样本缺失则skip。"""
    path = Path("/tmp/q60_task19/revised-batches.json")
    if not path.exists():
        pytest.skip("任务19原文样本不存在")
    data: JsonValue = json.loads(path.read_text())
    samples = tuple(record(item) for item in array(data) if record(item)["revised_batch"] == "S2-exception")
    assert len(samples) == 30
    assert sum(item["batch"] == "existing" for item in samples) == 2
    for item in samples:
        source = str(item["source"]).encode()
        assert sha256(source).hexdigest() == item["sha256"] and item["projected"] is False
        inspection = inspect_s2(source)
        assert inspection.handlers and inspection.blockers
