"""固定行形状与完整可信影像核对；纯单元不签发前驱权威。"""

from dataclasses import replace
import json

import pytest

from tests.cli.workspace_migrations.test_q60_pl_expression import expression_request
from tests.cli.workspace_migrations.test_q60_pl_tupledesc import _ROW, _TYPE
from utils.q60_body_contract import TrustedObject
from utils.q60_pl_row import (
    RowBindingContext, _relation_image, authenticate_row, check_field_assignment,
    check_row_return, check_whole_assignment,
)
from utils.q60_pl_tupledesc import RecordDescription


def registered_image() -> TrustedObject:
    """参数无；返回纯测试目录影像；无异常，不是执行器可信能力。"""
    attributes = [{"attnum": c.attnum, "attname": c.name, "atttypid": c.type.oid,
        "atttypmod": c.type.typmod, "attcollation": c.type.collation_oid,
        "attisdropped": c.dropped, "attnotnull": c.not_null} for c in _ROW.columns]
    return TrustedObject((1259, 70000, 0), "q.t", 10, "null", "[]\n" + json.dumps([attributes]),
                         json.dumps({"reltype": 70001}), "source", "creator", 1)


def test_fixed_whole_field_and_return_preserve_type_and_null() -> None:
    """参数无；返回无；同型整行/逐列/返回或typed-null物理顺序错误抛断言。"""
    for null in (False, True):
        state = RecordDescription(_ROW, null)
        assert check_whole_assignment(_ROW, state) == state
        assert check_field_assignment(state, "i", _TYPE) == _TYPE
        assert check_row_return(_ROW.row_type, state, _ROW) == (_TYPE,)
    with pytest.raises(ValueError, match="UNSHAPED"):
        check_whole_assignment(_ROW, RecordDescription(None))
    with pytest.raises(ValueError, match="ABI"):
        check_row_return(_TYPE, RecordDescription(_ROW), _ROW)


@pytest.mark.parametrize("case", ("field", "dropped", "unshaped", "type", "typmod", "collation", "row"))
def test_row_operation_negative_matrix(case: str) -> None:
    """参数为单处形状变异；返回无；未知字段或未证转换被静默接受抛断言。"""
    state = RecordDescription(_ROW)
    with pytest.raises(ValueError):
        if case in ("field", "dropped"):
            check_field_assignment(state, "missing" if case == "field" else "gone", _TYPE)
        elif case == "unshaped":
            check_field_assignment(RecordDescription(None), "i", _TYPE)
        elif case == "row":
            check_whole_assignment(replace(_ROW, frontier_sha256="other"), state)
        else:
            changed = replace(_TYPE, oid=25) if case == "type" else (
                replace(_TYPE, typmod=7) if case == "typmod" else replace(_TYPE, collation_oid=100))
            check_field_assignment(state, "i", changed)


@pytest.mark.parametrize("case", ("valid", "address", "signature", "oid", "modifier", "column", "dropped"))
def test_catalog_complete_image_comparison(case: str) -> None:
    """参数为完整影像变异；返回无；遗漏目录字段比对抛断言。"""
    image, row = registered_image(), _ROW
    if case == "address":
        image = replace(image, address=(1259, 70001, 0))
    elif case == "signature":
        image = replace(image, signature="q.other")
    elif case == "oid":
        image = replace(image, image='{"reltype":70002}')
    elif case == "modifier":
        row = replace(row, row_type=replace(row.row_type, typmod=1))
    elif case == "column":
        row = replace(row, columns=(replace(row.columns[0], not_null=True), row.columns[1]))
    elif case == "dropped":
        row = replace(row, columns=(row.columns[0],))
    if case == "valid":
        _relation_image(row, image)
    else:
        with pytest.raises(ValueError):
            _relation_image(row, image)


class SelfSigned:
    """协议替身仅用于证明不能冒充运行内执行器。"""

    def authenticate(self, consumer: str, address: tuple[int, int, int]) -> TrustedObject:
        """参数为消费者及地址；返回替身；应在调用前拒绝，不抛异常。"""
        return registered_image()


def test_self_signed_protocol_is_not_authority() -> None:
    """参数无；返回无；实现同名协议即获得权威抛断言。"""
    body = expression_request().body
    body = replace(body, predecessors=(_ROW.predecessor,))
    with pytest.raises(ValueError, match="EXECUTOR_CAPABILITY"):
        authenticate_row(RowBindingContext(body, "consumer", SelfSigned()), _ROW)
