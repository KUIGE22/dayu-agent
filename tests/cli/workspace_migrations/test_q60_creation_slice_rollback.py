"""回滚证据必须保留系统 TOAST 的全部原字段，不能通过删除维护字段来让目录比对变绿。"""

import pytest

from dayu.investment.domain.evidence import JsonValue
from utils.run_q60_creation_slice import _catalog_bytes


@pytest.mark.parametrize(("field", "changed"), [
    ("relpages", 25), ("reltuples", 28), ("relfrozenxid", "734"),
    ("relallvisible", 25), ("relowner", "11"), ("relname", "wrong_toast"),
])
def test_every_system_toast_change_remains_a_byte_mismatch(field: str, changed: JsonValue) -> None:
    """参数为维护/身份字段和漂移值；返回无；原断言投影删除或归一化任何变化时抛断言。"""
    row: dict[str, JsonValue] = {"oid": "2836", "relname": "pg_toast_1255", "relowner": "10",
        "relpages": 1, "reltuples": 3, "relfrozenxid": "723", "relallvisible": 1}
    before: dict[str, JsonValue] = {"toast_relations": [row]}
    altered = dict(row)
    altered[field] = changed
    after: dict[str, JsonValue] = {"toast_relations": [altered]}
    assert _catalog_bytes(before) != _catalog_bytes(after)
