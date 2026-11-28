"""P0 固定行/RECORD 描述身份与前驱边界纯单元测试。"""

from dataclasses import replace

import pytest

from utils.q60_body_contract import ObjectPredecessor, TypeIdentity
from utils.q60_pl_tupledesc import CatalogType, ColumnDescription, RecordDescription, TupleDescription

_TYPE = TypeIdentity(23, 'pg_catalog.int4')
_RECEIPT = ObjectPredecessor(1259, 70000, 0, 'q.t', 'receipt', True)
_ROW = TupleDescription(_RECEIPT, TypeIdentity(70001, 'q.t'),
                        (ColumnDescription(1, 'i', _TYPE), ColumnDescription(2, 'gone', _TYPE, True)), 'frontier')


def test_fixed_and_record_identity() -> None:
    """参数无；返回无；描述身份、删除槽或未赋形边界错误抛断言。"""
    _ROW.validate((_RECEIPT,), 'frontier')
    assert len(_ROW.identity) == 64 and _ROW.identity == replace(_ROW).identity
    assert _ROW.field('i').attnum == 1
    assert RecordDescription(_ROW, True).field('i') == _ROW.columns[0]
    for name in ('gone', 'missing'):
        with pytest.raises(ValueError):
            _ROW.field(name)
    with pytest.raises(ValueError, match='UNSHAPED'):
        RecordDescription(None).field('i')
    with pytest.raises(ValueError):
        RecordDescription(None, True)
    variants = [replace(_ROW, frontier_sha256='drift'),
        replace(_ROW, row_type=replace(_ROW.row_type, oid=70002)),
        replace(_ROW, predecessor=replace(_RECEIPT, receipt_sha256='other')),
        replace(_ROW, columns=(_ROW.columns[0],)),
        replace(_ROW, columns=(replace(_ROW.columns[0], type=replace(_TYPE, typmod=8)),)),
        replace(_ROW, columns=(replace(_ROW.columns[0], type=replace(_TYPE, collation_oid=100)),))]
    assert all(row.identity != _ROW.identity for row in variants)


@pytest.mark.parametrize('case', ['missing', 'future', 'receipt', 'frontier', 'type', 'duplicate', 'order', 'name', 'column_type', 'negative', 'empty_frontier'])
def test_descriptor_rejects_drift_and_invalid_columns(case: str) -> None:
    """参数为变异类别；返回无；图外/未来/漂移/物理列错误未拒绝抛断言。"""
    rows = {
        'missing': _ROW,
        'future': replace(_ROW, predecessor=replace(_RECEIPT, installed=False)),
        'receipt': replace(_ROW, predecessor=replace(_RECEIPT, receipt_sha256='')),
        'frontier': replace(_ROW, frontier_sha256='other'),
        'type': replace(_ROW, row_type=replace(_TYPE, oid=0)),
        'duplicate': replace(_ROW, columns=(_ROW.columns[0], _ROW.columns[0])),
        'order': replace(_ROW, columns=tuple(reversed(_ROW.columns))),
        'name': replace(_ROW, columns=(replace(_ROW.columns[0], name=''),)),
        'column_type': replace(_ROW, columns=(replace(_ROW.columns[0], type=replace(_TYPE, oid=0)),)),
        'negative': replace(_ROW, columns=(replace(_ROW.columns[0], attnum=0),)),
        'empty_frontier': _ROW,
    }
    with pytest.raises(ValueError):
        rows[case].validate(() if case == 'missing' else (rows[case].predecessor,),
                            '' if case == 'empty_frontier' else 'frontier')


def test_scalar_types_also_require_verified_receipts() -> None:
    """参数无；返回无；标量目录类型绕过前驱校验抛断言。"""
    binding = CatalogType(_TYPE, _RECEIPT, 'frontier')
    binding.validate((_RECEIPT,), 'frontier')
    for invalid in (replace(binding, type=replace(_TYPE, oid=0)),
                    replace(binding, predecessor=replace(_RECEIPT, installed=False)),
                    replace(binding, frontier_sha256='other')):
        with pytest.raises(ValueError):
            invalid.validate((_RECEIPT,), 'frontier')
