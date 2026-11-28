"""原生 PG16 AST 保留全部表达式形态、值与类型；未知节点不被丢弃或当作空表达式。"""

import pytest

from utils.q60_pg_expression import canonical_expression
from utils.q60_expression_columns import ExpressionColumn
from utils.q60_pg16_ast import parse_statement

_COLUMNS = {
    "state": ExpressionColumn(1043, -1, "pg_catalog", "varchar", "character varying"),
    "opened": ExpressionColumn(1184, -1, "pg_catalog", "timestamptz", "timestamp with time zone"),
    "closed": ExpressionColumn(1184, -1, "pg_catalog", "timestamptz", "timestamp with time zone"),
    "amount": ExpressionColumn(20, -1, "pg_catalog", "int8", "bigint"),
    "total": ExpressionColumn(1700, -1, "pg_catalog", "numeric", "numeric"),
    "other": ExpressionColumn(20, -1, "pg_catalog", "int8", "bigint"),
    "caption": ExpressionColumn(25, -1, "pg_catalog", "text", "text"),
    "weighted": ExpressionColumn(1700, 2490372, "pg_catalog", "numeric", "numeric(38,0)"),
    "scaled": ExpressionColumn(1700, 2490374, "pg_catalog", "numeric", "numeric(38,2)"),
}


@pytest.mark.parametrize(("source", "wrong"), [
    ("CASE WHEN state='OPEN' THEN closed IS NULL ELSE closed IS NOT NULL END", "CASE WHEN state='OPEN' THEN closed IS NOT NULL ELSE closed IS NOT NULL END"),
    ("CASE state WHEN 'OPEN' THEN 1 ELSE 0 END > 0", "CASE state WHEN 'OPEN' THEN 0 ELSE 1 END > 0"),
    ("amount::numeric(38,0) = total", "amount::numeric(38,1) = total"),
    ("amount::smallint > 0", "amount::bigint > 0"),
    ("ARRAY[1,2] = ARRAY[1,2]", "ARRAY[1,2] = ARRAY[1,3]"),
    ("ARRAY[[1,2],[3,4]] = ARRAY[[1,2],[3,4]]", "ARRAY[[1,2],[3,4]] = ARRAY[[1,3],[2,4]]"),
    ("(amount+other)*2 > 0", "amount+(other*2) > 0"),
    ("caption COLLATE \"C\" ~ '[A-Z]'", "caption COLLATE \"POSIX\" ~ '[A-Z]'"),
    ("amount IS NOT DISTINCT FROM other", "amount IS DISTINCT FROM other"),
    ("EXTRACT(EPOCH FROM (closed-opened)) > 60", "EXTRACT(DAY FROM (closed-opened)) > 60"),
    ("EXISTS(SELECT 1 FROM public.source AS s WHERE s.id=amount)", "EXISTS(SELECT 1 FROM public.source AS s WHERE s.id=other)"),
    ("(ARRAY[1,2])[1] = 1", "(ARRAY[1,2])[2] = 1"),
    ("amount + 2147483648 > 0", "amount::numeric + 2147483648 > 0"),
])
def test_each_native_form_retains_wrong_ddl_difference(source: str, wrong: str) -> None:
    """参数为原式/故意错式；返回无；任意值、分支、类型、数组、优先级、collation 或绑定变化被抹掉时抛断言。"""
    assert canonical_expression(source, _COLUMNS) != canonical_expression(wrong, _COLUMNS)


def test_native_parser_version_and_multi_statement_escape_fail_closed() -> None:
    """参数无；返回无；解析器未保持 PG16 或越界语句被接受时抛断言。"""
    with pytest.raises(ValueError, match="^Q60_PG_AST_SINGLE_STATEMENT_REQUIRED$"):
        parse_statement(b"SELECT 1; SELECT 2")


def test_between_and_grouping_matches_pg16_without_losing_different_operators() -> None:
    """参数无；返回无；PG 展平同类 AND 不等价、跨 OR 展平或边界值变化被忽略时抛断言。"""
    source = "char_length(caption) BETWEEN 1 AND 256 AND octet_length(convert_to(caption,'UTF8')) BETWEEN 1 AND 256"
    actual = "((char_length(caption)>=1 AND char_length(caption)<=256) AND (octet_length(convert_to(caption,'UTF8'::name))>=1 AND octet_length(convert_to(caption,'UTF8'::name))<=256))"
    assert canonical_expression(source, _COLUMNS) == canonical_expression(actual, _COLUMNS)
    assert canonical_expression(source, _COLUMNS) != canonical_expression(actual.replace("<=256", "<=255"), _COLUMNS)
    assert canonical_expression(source, _COLUMNS) != canonical_expression(actual.replace("<=256) AND", "<=256) OR"), _COLUMNS)


@pytest.mark.parametrize("target", ["numeric(38,0)", "pg_catalog.numeric(38,0)", "decimal(38,0)"])
def test_only_direct_column_exact_catalog_type_modifier_cast_is_identity(target: str) -> None:
    """参数为同一精确目录类型的源别名；返回无；列空转换未折叠或证据类型被改写时抛断言。"""
    assert canonical_expression(f"div(weighted::{target},1)", _COLUMNS) == canonical_expression("div(weighted,1)", _COLUMNS)


@pytest.mark.parametrize(("source", "without_cast"), [
    ("weighted::numeric(38,2)", "weighted"),
    ("scaled::numeric(38,0)", "scaled"),
    ("weighted::numeric(37,0)", "weighted"),
    ("weighted::numeric", "weighted"),
    ("other_relation.weighted::numeric(38,0)", "other_relation.weighted"),
    ("(weighted+1)::numeric(38,0)", "weighted+1"),
    ("(weighted+1)::numeric", "weighted+1"),
    ("div(weighted,1)::numeric(38,0)", "div(weighted,1)"),
    ("div(weighted,1)::numeric", "div(weighted,1)"),
    ("(weighted::numeric(38,2))::numeric(38,0)", "weighted::numeric(38,2)"),
    ("1::numeric(38,0)", "1"),
])
def test_typmod_changes_and_non_column_casts_are_not_folded(source: str, without_cast: str) -> None:
    """参数为不同typmod、表达式、嵌套转换或常量；返回无；新空转换规则误吞这些语义时抛断言。"""
    assert canonical_expression(source, _COLUMNS) != canonical_expression(without_cast, _COLUMNS)


def test_quoted_schema_and_type_segments_cannot_collide_when_joined_with_dots() -> None:
    """参数无；返回无；不同 namespace/name 被点号拼接误认同一实际类型并折叠时抛断言。"""
    columns = {"value": ExpressionColumn(90000, -1, "a.b", "c", '"a.b".c')}
    assert canonical_expression('value::"a.b".c', columns) == canonical_expression("value", columns)
    assert canonical_expression('value::a."b.c"', columns) != canonical_expression("value", columns)


def test_quoted_builtin_alias_is_not_an_actual_catalog_type_identity() -> None:
    """参数无；返回无；把有引号的 decimal 类型名当作实际 numeric 并折叠时抛断言。"""
    assert canonical_expression('weighted::pg_catalog."decimal"(38,0)', _COLUMNS) != canonical_expression("weighted", _COLUMNS)
    assert canonical_expression('weighted::pg_catalog."numeric"(38,0)', _COLUMNS) == canonical_expression("weighted", _COLUMNS)
