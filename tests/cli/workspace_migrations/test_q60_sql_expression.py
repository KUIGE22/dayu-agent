"""表达式结构比较不丢字面量、优先级或语义转换，不以字符串清洗冒充 DDL 等价证明。"""

import pytest

from utils.q60_pg_expression import canonical_expression
from utils.q60_expression_columns import ExpressionColumn

_COLUMNS = {
    "content": ExpressionColumn(1042, -1, "pg_catalog", "bpchar", "bpchar"),
    "state": ExpressionColumn(1043, -1, "pg_catalog", "varchar", "character varying"),
    "first": ExpressionColumn(23, -1, "pg_catalog", "int4", "integer"),
    "second": ExpressionColumn(23, -1, "pg_catalog", "int4", "integer"),
    "third": ExpressionColumn(23, -1, "pg_catalog", "int4", "integer"),
}


@pytest.mark.parametrize(("source", "deparsed"), [
    ("content ~ '^[0-9a-f]{64}$'", "((content)::text ~ '^[0-9a-f]{64}$'::text)"),
    ("state IN ('a','b')", "((state)::text = ANY (ARRAY['a'::text,'b'::text]))"),
    ("first > 0 AND second IS NOT NULL", "((first > 0) AND (second IS NOT NULL))"),
    ("first BETWEEN 1 AND 96", "((first >= 1) AND (first <= 96))"),
    ("octet_length(convert_to(state,'UTF8')) BETWEEN 1 AND 96", "((octet_length(convert_to(state::text,'UTF8'::name)) >= 1) AND (octet_length(convert_to(state::text,'UTF8'::name)) <= 96))"),
    ('content COLLATE "C" ~ \'^[A-Z]{3}$\'', '((content)::text COLLATE pg_catalog."C" ~ \'^[A-Z]{3}$\'::text)'),
])
def test_safe_deparse_differences_have_same_structure(source: str, deparsed: str) -> None:
    """参数为原式与原生反解式；返回无；仅格式/安全原生 text 解析差异被误拒时抛断言。"""
    assert canonical_expression(source, _COLUMNS) == canonical_expression(deparsed, _COLUMNS)


@pytest.mark.parametrize(("source", "wrong"), [
    ("content ~ '^[0-9a-f]{64}$'", "content ~ '^[0-9a-f]{63}$'"),
    ("state IN ('a','b')", "state IN ('a','c')"),
    ("first > 0 AND second > 0 OR third > 0", "first > 0 AND (second > 0 OR third > 0)"),
    ("first::smallint + second > 0", "first::bigint + second > 0"),
    ("first > 0", "first >= 0"),
    ('content COLLATE "C" ~ \'^[A-Z]{3}$\'', 'content COLLATE "POSIX" ~ \'^[A-Z]{3}$\''),
])
def test_literal_precedence_operator_and_cast_changes_are_not_erased(source: str, wrong: str) -> None:
    """参数为正确/错误表达式；返回无；字面量、优先级、运算或转换变化被误判等价时抛断言。"""
    assert canonical_expression(source, _COLUMNS) != canonical_expression(wrong, _COLUMNS)


@pytest.mark.parametrize("source", ["first > 0; DELETE FROM secret", "first > 0 FROM secret"])
def test_unknown_or_extra_syntax_fails_closed(source: str) -> None:
    """参数为未实现或注入语法；返回无；未知结构未拒绝时抛断言。"""
    with pytest.raises(ValueError, match="^Q60_PG_AST_"):
        canonical_expression(source, _COLUMNS)
