"""原人工决策四级优先规则的完整真值、类型与前缀 CPU 回归。

全部布尔样本仅为 TEST_ONLY；不证明实际来源、阈值、账本或完整简报接线。
"""

from dataclasses import FrozenInstanceError, MISSING, fields, replace

import pytest

from dayu.investment.domain.human_decision_precedence import (
    BriefConditionCode,
    BriefConditionEvaluation,
    BriefPrecedenceFacts,
    BriefPrecedenceSelection,
    ShadowBriefVerdict,
    evaluate_brief_precedence,
)

# Root 独立展开原四行规则；完整 64 项预期不通过产品函数生成。
_FULL_MATRIX = (
    (
        (False, False, False, False, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, False, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, False, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, False, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, True, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, True, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, True, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, False, True, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, False, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, False, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, False, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, False, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, True, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, True, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, False, True, True, True, False),
        2,
        "CONTINUE_PROMOTION_NOT_MET",
        "CONTINUE_SHADOW",
        (
            (0, "PAUSE_SAFETY_OR_INTEGRITY", False),
            (1, "CONTINUE_OPEN_OR_SAMPLE", False),
            (2, "CONTINUE_PROMOTION_NOT_MET", True),
        ),
    ),
    (
        (False, False, True, True, True, True),
        3,
        "PROMOTE_ALL_MET",
        "PROMOTE_MORE_SHADOW",
        (
            (0, "PAUSE_SAFETY_OR_INTEGRITY", False),
            (1, "CONTINUE_OPEN_OR_SAMPLE", False),
            (2, "CONTINUE_PROMOTION_NOT_MET", False),
            (3, "PROMOTE_ALL_MET", True),
        ),
    ),
    (
        (False, True, False, False, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, False, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, False, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, False, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, True, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, True, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, True, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, False, True, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, False, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, False, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, False, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, False, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, True, False, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, True, False, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, True, True, False),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (False, True, True, True, True, True),
        1,
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_SHADOW",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", False), (1, "CONTINUE_OPEN_OR_SAMPLE", True)),
    ),
    (
        (True, False, False, False, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, False, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, False, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, False, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, True, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, True, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, True, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, False, True, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, False, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, False, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, False, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, False, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, True, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, True, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, True, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, False, True, True, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, False, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, False, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, False, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, False, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, True, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, True, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, True, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, False, True, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, False, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, False, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, False, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, False, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, True, False, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, True, False, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, True, True, False),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
    (
        (True, True, True, True, True, True),
        0,
        "PAUSE_SAFETY_OR_INTEGRITY",
        "PAUSE_AND_INVESTIGATE",
        ((0, "PAUSE_SAFETY_OR_INTEGRITY", True),),
    ),
)

_FACT_FIELDS = (
    "pause_triggered",
    "open_continuation_overdue",
    "minimum_sample_met",
    "minimum_epoch_duration_met",
    "recovery_slo_met",
    "promotion_thresholds_met",
)
_CODES = (
    BriefConditionCode.PAUSE_SAFETY_OR_INTEGRITY,
    BriefConditionCode.CONTINUE_OPEN_OR_SAMPLE,
    BriefConditionCode.CONTINUE_PROMOTION_NOT_MET,
    BriefConditionCode.PROMOTE_ALL_MET,
)
_VERDICTS = (
    ShadowBriefVerdict.PAUSE_AND_INVESTIGATE,
    ShadowBriefVerdict.CONTINUE_SHADOW,
    ShadowBriefVerdict.CONTINUE_SHADOW,
    ShadowBriefVerdict.PROMOTE_MORE_SHADOW,
)


def _all_met() -> BriefPrecedenceFacts:
    """给出全部最低门槛满足、无暂停或逾期的 TEST_ONLY 样本。

    Args:
        无。
    Returns:
        六项完整测试事实，不是实际来源或生产默认参数。
    Raises:
        TypeError: 测试数据类型不符。
    """
    return BriefPrecedenceFacts(False, False, True, True, True, True)


def _prefix(last: int) -> tuple[BriefConditionEvaluation, ...]:
    """构造合法前缀供值对象负例使用，不计算真实业务结论。

    Args:
        last: 零至三的测试最后一个 ordinal。
    Returns:
        完整有序前缀。
    Raises:
        IndexError: 测试序号超出四项映射。
    """
    return tuple(BriefConditionEvaluation(i, _CODES[i], i == last) for i in range(last + 1))


@pytest.mark.parametrize("flags,ordinal,code,verdict,expected_prefix", _FULL_MATRIX)
def test_all_64_independent_complete_assignments(
    flags: tuple[bool, bool, bool, bool, bool, bool],
    ordinal: int,
    code: str,
    verdict: str,
    expected_prefix: tuple[tuple[int, str, bool], ...],
) -> None:
    """全部六位输入均核对结论和每条原序前缀，不能只断言末项。

    Args:
        flags: 完整六位独立测试输入。
        ordinal: 原规则预期首匹配序号。
        code: 原规则预期条件。
        verdict: 原规则预期结论。
        expected_prefix: 独立完整前缀字面量。
    Returns:
        无。
    Raises:
        AssertionError: 任一条件、次序或结论与原表不符。
    """
    result = evaluate_brief_precedence(BriefPrecedenceFacts(*flags))
    assert type(result) is BriefPrecedenceSelection
    assert result.verdict.value == verdict
    assert (
        tuple((row.precedence_ordinal, row.condition_code.value, row.matched) for row in result.evaluated_conditions)
        == expected_prefix
    )
    assert result.evaluated_conditions[-1].precedence_ordinal == ordinal
    assert result.evaluated_conditions[-1].condition_code.value == code
    assert len(result.evaluated_conditions) == ordinal + 1
    assert sum(row.matched for row in result.evaluated_conditions) == 1


def test_independent_matrix_is_complete_unique_and_original_literals_are_closed() -> None:
    """64 项覆盖全部组合，三结论与四 code 不增加替代拼写。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 独立矩阵不完整或原 literal 被改变。
    """
    assert len(_FULL_MATRIX) == len({case[0] for case in _FULL_MATRIX}) == 64
    assert [sum(case[1] == ordinal for case in _FULL_MATRIX) for ordinal in range(4)] == [32, 30, 1, 1]
    assert {value.value for value in ShadowBriefVerdict} == {
        "CONTINUE_SHADOW",
        "PAUSE_AND_INVESTIGATE",
        "PROMOTE_MORE_SHADOW",
    }
    assert {value.value for value in BriefConditionCode} == {
        "PAUSE_SAFETY_OR_INTEGRITY",
        "CONTINUE_OPEN_OR_SAMPLE",
        "CONTINUE_PROMOTION_NOT_MET",
        "PROMOTE_ALL_MET",
    }


def test_all_six_facts_are_required_without_defaults() -> None:
    """完整 API 不为未知来源隐式提供 bool 默认值。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 缺省字段被引入。
    """
    descriptors = fields(BriefPrecedenceFacts)
    assert tuple(item.name for item in descriptors) == _FACT_FIELDS
    assert all(item.default is MISSING and item.default_factory is MISSING for item in descriptors)


@pytest.mark.parametrize("field", _FACT_FIELDS)
@pytest.mark.parametrize("bad", [None, 0, 1, "false", 0.0, ()])
def test_every_fact_requires_exact_bool_even_after_pause_true(field: str, bad: bool) -> None:
    """暂停为真也不能掩盖六个字段中任何运行时非法类型。

    Args:
        field: 每个必要事实字段。
        bad: 装饰器注入的错误运行时布尔类型。
    Returns:
        无。
    Raises:
        AssertionError: 后续错误类型被提前返回绕过。
    """
    paused = replace(_all_met(), pause_triggered=True)
    with pytest.raises(TypeError):
        replace(paused, **{field: bad})


@pytest.mark.parametrize("bad", [None, (), {}, "facts", True])
def test_public_function_requires_exact_facts(bad: BriefPrecedenceFacts) -> None:
    """公共函数不把任意字典或真值容器转为事实。

    Args:
        bad: 装饰器注入的错误运行时类型。
    Returns:
        无。
    Raises:
        AssertionError: 替代输入类型被接纳。
    """
    with pytest.raises(TypeError):
        evaluate_brief_precedence(bad)


@pytest.mark.parametrize("bad", [True, False, 0.0, "0", None])
def test_condition_ordinal_is_exact_integer(bad: int) -> None:
    """布尔和数值同值别名不能成为原 ordinal。

    Args:
        bad: 装饰器注入的错误运行时序号类型。
    Returns:
        无。
    Raises:
        AssertionError: 非精确整数被接纳。
    """
    with pytest.raises(TypeError):
        BriefConditionEvaluation(bad, _CODES[0], True)


@pytest.mark.parametrize("bad", [-1, 4, 1 << 31])
def test_condition_ordinal_closed_range(bad: int) -> None:
    """四行以外的 ordinal 不参与选择。

    Args:
        bad: 越界序号。
    Returns:
        无。
    Raises:
        AssertionError: 越界序号被接纳。
    """
    with pytest.raises(ValueError):
        BriefConditionEvaluation(bad, _CODES[0], True)


@pytest.mark.parametrize("bad", [None, "PAUSE_SAFETY_OR_INTEGRITY", ShadowBriefVerdict.CONTINUE_SHADOW])
def test_condition_code_is_exact_enum(bad: BriefConditionCode) -> None:
    """同值文本及不同枚举不能冒充封闭条件。

    Args:
        bad: 装饰器注入的错误运行时条件类型。
    Returns:
        无。
    Raises:
        AssertionError: 替代枚举类型被接纳。
    """
    with pytest.raises(TypeError):
        BriefConditionEvaluation(0, bad, True)


@pytest.mark.parametrize("bad", [None, 0, 1, "false", 0.0])
def test_matched_is_exact_bool(bad: bool) -> None:
    """matched 不作隐式 truthiness 转换。

    Args:
        bad: 装饰器注入的错误运行时匹配类型。
    Returns:
        无。
    Raises:
        AssertionError: 非精确布尔被接纳。
    """
    with pytest.raises(TypeError):
        BriefConditionEvaluation(0, _CODES[0], bad)


@pytest.mark.parametrize("ordinal,code", [(0, _CODES[1]), (1, _CODES[0]), (2, _CODES[3]), (3, _CODES[2])])
def test_ordinal_and_original_condition_mapping_cannot_be_spliced(ordinal: int, code: BriefConditionCode) -> None:
    """既有序号和封闭 code 不允许拼接。

    Args:
        ordinal: 合法序号。
        code: 不属于该序号的条件。
    Returns:
        无。
    Raises:
        AssertionError: 交叉映射被接纳。
    """
    with pytest.raises(ValueError):
        BriefConditionEvaluation(ordinal, code, True)


@pytest.mark.parametrize("ordinal", range(4))
def test_selection_requires_exact_corresponding_verdict(ordinal: int) -> None:
    """同样的 CONTINUE 结论仍保留不同原因的完整前缀。

    Args:
        ordinal: 每种首匹配位置。
    Returns:
        无。
    Raises:
        AssertionError: 结论映射或前缀丢失。
    """
    result = BriefPrecedenceSelection(_VERDICTS[ordinal], _prefix(ordinal))
    assert len(result.evaluated_conditions) == ordinal + 1
    wrong = ShadowBriefVerdict.CONTINUE_SHADOW if ordinal in (0, 3) else ShadowBriefVerdict.PROMOTE_MORE_SHADOW
    with pytest.raises(ValueError):
        replace(result, verdict=wrong)


@pytest.mark.parametrize(
    "case",
    ["empty", "missing_zero", "false_tail", "multiple_true", "post_match", "duplicate", "reorder", "gap", "extra"],
)
def test_selection_requires_complete_first_match_prefix(case: str) -> None:
    """空、丢前序、重排、重复及命中后附加均不能伪造完整前缀。

    Args:
        case: 结构反例。
    Returns:
        无。
    Raises:
        AssertionError: 结构反例被接受。
    """
    false_rows = tuple(BriefConditionEvaluation(i, _CODES[i], False) for i in range(4))
    true_rows = tuple(BriefConditionEvaluation(i, _CODES[i], True) for i in range(4))
    if case == "empty":
        bad = ()
    elif case == "missing_zero":
        bad = (true_rows[1],)
    elif case == "false_tail":
        bad = (false_rows[0],)
    elif case == "multiple_true":
        bad = (true_rows[0], true_rows[1])
    elif case == "post_match":
        bad = (true_rows[0], false_rows[1])
    elif case == "duplicate":
        bad = (false_rows[0], true_rows[0])
    elif case == "reorder":
        bad = (false_rows[1], true_rows[0])
    elif case == "gap":
        bad = (false_rows[0], true_rows[2])
    else:
        bad = (*false_rows, true_rows[3])
    with pytest.raises(ValueError):
        BriefPrecedenceSelection(ShadowBriefVerdict.CONTINUE_SHADOW, bad)


@pytest.mark.parametrize("bad", [None, "CONTINUE_SHADOW", BriefConditionCode.CONTINUE_OPEN_OR_SAMPLE])
def test_selection_requires_exact_verdict_enum(bad: ShadowBriefVerdict) -> None:
    """结果不接受同值文本或其他枚举。

    Args:
        bad: 装饰器注入的错误运行时结论类型。
    Returns:
        无。
    Raises:
        AssertionError: 替代结论类型被接纳。
    """
    with pytest.raises(TypeError):
        BriefPrecedenceSelection(bad, _prefix(1))


@pytest.mark.parametrize("bad", [None, [], list(_prefix(1)), "prefix"])
def test_selection_requires_exact_tuple(bad: tuple[BriefConditionEvaluation, ...]) -> None:
    """不将可变列表或其他容器转成合法前缀。

    Args:
        bad: 装饰器注入的错误运行时容器。
    Returns:
        无。
    Raises:
        AssertionError: 替代容器被接纳。
    """
    with pytest.raises(TypeError):
        BriefPrecedenceSelection(ShadowBriefVerdict.CONTINUE_SHADOW, bad)


@pytest.mark.parametrize("bad", [(None,), ("condition",)])
def test_selection_requires_exact_condition_child(bad: tuple[BriefConditionEvaluation, ...]) -> None:
    """元组正确也不能夹带未知子项。

    Args:
        bad: 装饰器注入的错误运行时子项。
    Returns:
        无。
    Raises:
        AssertionError: 未知子项被接纳。
    """
    with pytest.raises(TypeError):
        BriefPrecedenceSelection(ShadowBriefVerdict.CONTINUE_SHADOW, bad)


class _FactsSubclass(BriefPrecedenceFacts):
    """精确类型负例，不增加行为。"""


class _ConditionSubclass(BriefConditionEvaluation):
    """精确类型负例，不增加行为。"""


class _OrdinalSubclass(int):
    """精确内置整数负例，不增加行为。"""


def test_subclass_rejection_and_frozen_slotted_values() -> None:
    """子类不能成为公共输入或条件子项，正常值不能赋值修改。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 类型或不可变契约失效。
    """
    facts = _all_met()
    with pytest.raises(TypeError):
        evaluate_brief_precedence(_FactsSubclass(False, False, True, True, True, True))
    with pytest.raises(TypeError):
        BriefConditionEvaluation(_OrdinalSubclass(0), _CODES[0], True)
    with pytest.raises(TypeError):
        BriefPrecedenceSelection(ShadowBriefVerdict.PAUSE_AND_INVESTIGATE, (_ConditionSubclass(0, _CODES[0], True),))
    result = evaluate_brief_precedence(facts)
    condition = result.evaluated_conditions[0]
    for value in (facts, condition, result):
        assert "__dict__" not in dir(value)
    with pytest.raises(FrozenInstanceError):
        facts.__setattr__("pause_triggered", True)
    with pytest.raises(FrozenInstanceError):
        condition.__setattr__("matched", True)
    with pytest.raises(FrozenInstanceError):
        result.__setattr__("verdict", ShadowBriefVerdict.CONTINUE_SHADOW)
