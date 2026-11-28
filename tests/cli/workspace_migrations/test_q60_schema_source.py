"""离线校验五份固定 CREATE SCHEMA 原字节和编译器拒绝边界。"""

import json

import pytest

from utils import check_q60_install_order as order
from utils.q60_schema_post_create import compile_schema_source
from utils.run_q60_creation_slice import _source

_POLICY = "docs/plans/q60-formal-20261125/install-order-f0-provided-v1.json"
_EXPECTED = {
    "a076:s0002": "dayu_outcome_held",
    "a100:s0001": "dayu_ineligible_identity",
}
_AUTHORIZATION = {
    "a122:s0002": b"CREATE SCHEMA dayu_fill_control AUTHORIZATION CURRENT_USER;",
    "a124:s0003": b"CREATE SCHEMA dayu_fill_source AUTHORIZATION CURRENT_USER;",
    "a017:s0001": b"CREATE SCHEMA dayu_shadow_execution AUTHORIZATION dayu_platform_function_owner;",
}


def test_five_original_schema_sources() -> None:
    """参数无；返回无；活动策略、原 selector 或 schema 编译结果漂移抛异常。"""
    root = order._ROOT
    policy = json.loads((root / _POLICY).read_bytes())
    steps = {order.text_value(step["id"]): step
             for step in order.rows(policy, "steps") if step["object_type"] == "schema"}
    assert steps.keys() == _EXPECTED.keys() | _AUTHORIZATION.keys()
    for identity, step in steps.items():
        assert step["static_unresolved"] == []
        source = _source(root, step)
        if identity in _AUTHORIZATION:
            assert source.strip().endswith(_AUTHORIZATION[identity])
            with pytest.raises(ValueError, match="Q60_SCHEMA_SOURCE_UNSUPPORTED"):
                compile_schema_source(source)
        else:
            assert compile_schema_source(source) == _EXPECTED[identity]


@pytest.mark.parametrize(("source", "name"), [
    (b"CREATE SCHEMA q60_schema_check;", "q60_schema_check"),
    (b"  create /* namespace */ schema Q60_Schema_Check; -- end", "q60_schema_check"),
    (b'CREATE SCHEMA "Upper;""Name";', 'Upper;"Name'),
    ('CREATE SCHEMA "évidence";'.encode(), "évidence"),
])
def test_simple_schema_names(source: bytes, name: str) -> None:
    """参数为受支持原文和 PG 名称；返回无；解析失配抛断言。"""
    assert compile_schema_source(source) == name


@pytest.mark.parametrize("source", [
    b"CREATE SCHEMA IF NOT EXISTS q60_schema_check;",
    b"CREATE SCHEMA q60_schema_check AUTHORIZATION CURRENT_USER;",
    b"CREATE SCHEMA AUTHORIZATION CURRENT_USER;",
    b"CREATE SCHEMA q60_schema_check CREATE TABLE marker(id integer);",
    b"CREATE SCHEMA q60_schema_check GRANT USAGE ON SCHEMA q60_schema_check TO PUBLIC;",
    b"CREATE SCHEMA first; CREATE SCHEMA second;",
    b"CREATE SCHEMA q60_schema_check;;",
    b"CREATE SCHEMA q60_schema_check",
    b"CREATE SCHEMA public.q60_schema_check;",
    b"CREATE SCHEMA;",
    b"CREATE SCHEMA pg_reserved;",
    b"CREATE SCHEMA information_schema;",
    b"CREATE SCHEMA " + b"a" * 64 + b";",
    b'CREATE SCHEMA U&"D\\0061ta";',
    b"CREATE SCHEMA invalid\x00;",
    b"CREATE SCHEMA broken_\xff;",
])
def test_unsupported_source_is_rejected(source: bytes) -> None:
    """参数为越界 SQL 原字节；返回无；若编译未抛 ValueError 则测试失败。"""
    with pytest.raises(ValueError):
        compile_schema_source(source)
