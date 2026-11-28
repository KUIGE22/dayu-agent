"""I2 单元门禁：真实能力不可伪造、ONLY 精确建模、v6 固定来源和历史字节。"""

from functools import partial
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from tests.cli.workspace_migrations.test_q60_body_pg_analysis_2 import _request
from utils import q60_body_calls as calls
from utils import q60_body_relational as relations
from utils import q60_body_pg_analysis_2 as pg
from utils import q60_runtime_obligations_v6 as audit
from utils.q60_body_contract import TrustedObject, TrustedPredecessors
from utils.q60_body_pg_analysis import PGConnection
from utils.q60_pg16_ast import parse_statement, record

_ROOT = Path(__file__).resolve().parents[3]
_READ = Path.read_bytes


class ForgedCapability:
    """模拟自签实现；即使结构满足协议也不能成为登记权威。"""

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为步骤和地址；永不应调用；被调用抛断言，无返回值。"""
        raise AssertionError("伪造能力不应被调用")


@pytest.mark.parametrize("kind", ("dictionary", "self_signed"))
def test_structural_protocol_does_not_authenticate_forgery(kind: str) -> None:
    """参数为伪造类型；桥在接触数据库之前拒绝字典或自签协议；漏拒绝抛断言。"""
    capability = cast(TrustedPredecessors, {}) if kind == "dictionary" else ForgedCapability()
    driver = cast(PGConnection, None)
    with pytest.raises(ValueError, match="真实来源能力"):
        pg.trusted_registry(driver, capability)
    request = _request()
    for result in (calls.analyze_sql_body(driver, request, predecessors=capability, consumer="s"),
                   relations.analyze_sql_body(driver, request, predecessors=capability, consumer="s")):
        assert not result.accepted and result.sqlstate == "0A000"


@pytest.mark.parametrize("only,expected", ((True, "false"), (False, "true")))
def test_only_rangevar_model_matches_omitted_false(only: bool, expected: str) -> None:
    """参数为 ONLY 标志和期望枚举；正向模型保留真实 inh，不删除任何字段；不符抛断言。"""
    statement = "PREPARE q AS SELECT v FROM " + ("ONLY " if only else "") + "b.t"
    dump = relations._utility_dump(statement)
    assert ":inh " + expected in dump
    assert ":relname t" in dump and ":schemaname b" in dump


@pytest.mark.parametrize("body", ("SELECT b.f(VARIADIC ARRAY[1])", "SELECT b.f(x=>1)",
    "SELECT b.f(DISTINCT 1)", "SELECT b.f(NULL)", "SELECT b.f('1')", "SELECT b.f(1) OVER ()"))
def test_user_name_permission_cannot_relax_call_semantics(body: str) -> None:
    """参数为带用户名字的非法调用；即使允许枚举用户名，特殊调用和 unknown 仍拒绝；失败抛断言。"""
    select = record(parse_statement(body.encode())["SelectStmt"])
    targets = select["targetList"]
    assert isinstance(targets, list)
    expression = record(record(targets[0])["ResTarget"])["val"]
    with pytest.raises(ValueError):
        calls._raw_expression(expression, allow_user_calls=True)


def _mutate(path: Path, *, target: str) -> bytes:
    """参数为读取路径和变异目标；返回追加单字节的目标或原字节；读错误传播。"""
    raw = _READ(path)
    return raw + b"\n" if path == _ROOT / target else raw


@pytest.mark.parametrize("target", tuple(audit.pins.SOURCE_PINS))
def test_v6_rejects_every_single_byte_source_drift(target: str) -> None:
    """参数为逐份固定来源；单字节变异必须拒绝，不能现读改签；漏拒绝抛断言。"""
    with patch.object(Path, "read_bytes", autospec=True, side_effect=partial(_mutate, target=target)):
        with pytest.raises(ValueError, match="Q60_OBLIGATION_INPUT_DRIFT"):
            audit.build_report(_ROOT)


def test_v6_preserves_every_runtime_obligation_and_settles_49() -> None:
    """参数无；真实重算保留 v5 全部业务义务、运行未验与49原件结算；漂移抛断言。"""
    before = audit.previous.validate_report((_ROOT / audit.previous._V5_REPORT).read_bytes(), _ROOT)
    after = audit.validate_report((_ROOT / audit.REPORT).read_bytes(), _ROOT)
    assert after["format"] == "DAYU_Q60_RUNTIME_OBLIGATIONS_V6"
    for key in ("counts", "check_contracts", "pending_steps", "extension_blockers", "replacement_blockers",
                "acl_blockers", "generated_blockers", "selected_asset_pins", "runtime_validation_status",
                "runtime_handler_execution_verified", "installable", "body_requires_graph_complete"):
        assert after[key] == before[key]
    assert record(after["counts"])["runtime_verified_steps"] == 0
    assert after["installable"] is False
    settlement = record(after["i2_static_settlement"])
    assert settlement["total"] == settlement["source_sha_equal"] == 49
    assert settlement["cumulative_static_pass"] == 5
    assert settlement["call_unlocked"] == settlement["relation_unlocked"] == 0
    rows = settlement["rows"]
    assert isinstance(rows, list)
    assert sum(record(row)["accepted_static"] is False for row in rows) == 44
    assert all(record(row)["sql_executed"] is False for row in rows)


def test_v6_report_drift_is_not_resigned() -> None:
    """参数无；报告单字节变异拒绝，原始错误不能被当前重算改签；漏拒绝抛断言。"""
    with pytest.raises(ValueError, match="REPORT_PIN_DRIFT"):
        audit.validate_report((_ROOT / audit.REPORT).read_bytes() + b"\n")
    with patch.object(audit, "build_report", return_value={}):
        with pytest.raises(ValueError, match="REPORT_DRIFT"):
            audit.validate_report((_ROOT / audit.REPORT).read_bytes())
