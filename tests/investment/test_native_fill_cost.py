"""BUY 算术模块的边界、精确性及费用分离测试。"""

from collections.abc import Callable
from decimal import Decimal
from typing import cast

import pytest

from dayu.investment.domain.native_fill_cost import (
    NativeBuyCostInputError,
    NativeBuyCostRuleV1,
    UnverifiedNativeBuyCostBasisV1,
    compute_native_buy_cost_basis_v1,
)


_RULE: NativeBuyCostRuleV1 = NativeBuyCostRuleV1.TRADE_PRICE_FEE_EXPENSE_V1
_MAX: int = 10**38 - 1


def test_positive_fee_is_separate_from_trade_price_basis() -> None:
    result = compute_native_buy_cost_basis_v1(7, 123, 861, 19, _RULE)
    assert result == UnverifiedNativeBuyCostBasisV1(7, 123, 861, 19)
    assert result.unit_cost_minor * result.quantity == result.acquisition_notional_minor


def test_zero_fee_and_large_exact_values_are_valid() -> None:
    result = compute_native_buy_cost_basis_v1(1, _MAX, _MAX, 0, _RULE)
    assert result.unit_cost_minor == _MAX
    assert result.fee_expense_minor == 0

    quantity: int = 2**63 + 1
    price: int = 2**63 + 3
    notional: int = quantity * price
    assert notional < _MAX
    large = compute_native_buy_cost_basis_v1(quantity, price, notional, 2**63 + 9, _RULE)
    assert large.acquisition_notional_minor == notional
    assert large.fee_expense_minor == 2**63 + 9


def test_bounded_grid_preserves_exact_arithmetic_and_fee_separation() -> None:
    for quantity in range(1, 9):
        for price in range(1, 13):
            for fee in (0, 1, 7):
                notional: int = quantity * price
                result = compute_native_buy_cost_basis_v1(quantity, price, notional, fee, _RULE)
                assert result.quantity == quantity
                assert result.unit_cost_minor == price
                assert result.acquisition_notional_minor == notional
                assert result.fee_expense_minor == fee


def test_product_overflow_and_notional_mismatch_are_rejected() -> None:
    with pytest.raises(NativeBuyCostInputError, match="乘积超出"):
        compute_native_buy_cost_basis_v1(_MAX, 2, 0, 0, _RULE)
    with pytest.raises(NativeBuyCostInputError, match="必须精确等于"):
        compute_native_buy_cost_basis_v1(3, 5, 16, 0, _RULE)


@pytest.mark.parametrize(
    ("quantity", "price", "notional", "fee"),
    [
        (0, 1, 0, 0),
        (1, 0, 0, 0),
        (-1, 1, 0, 0),
        (1, -1, 0, 0),
        (1, 1, -1, 0),
        (1, 1, 1, -1),
        (_MAX + 1, 1, 1, 0),
        (1, _MAX + 1, 1, 0),
        (1, 1, _MAX + 1, 0),
        (1, 1, 1, _MAX + 1),
    ],
)
def test_numeric_domain_boundaries_are_rejected(
    quantity: int, price: int, notional: int, fee: int
) -> None:
    with pytest.raises(NativeBuyCostInputError):
        compute_native_buy_cost_basis_v1(quantity, price, notional, fee, _RULE)


@pytest.mark.parametrize("invalid", [True, False, 1.0, Decimal("1"), None, "1"])
def test_non_exact_int_numeric_inputs_are_rejected(invalid: bool | float | Decimal | None | str) -> None:
    # 仅把外部无效值送入运行时边界，验证生产代码拒绝 bool/float/Decimal/None/str。
    bad_quantity: int = cast(int, invalid)
    with pytest.raises(NativeBuyCostInputError, match="精确 int"):
        compute_native_buy_cost_basis_v1(bad_quantity, 1, 1, 0, _RULE)


def test_rule_must_be_exact_supported_enum_member() -> None:
    with pytest.raises(NativeBuyCostInputError, match="必须显式选择"):
        compute_native_buy_cost_basis_v1(1, 1, 1, 0, cast(NativeBuyCostRuleV1, "TRADE_PRICE_FEE_EXPENSE_V1"))


def test_missing_rule_uses_python_binding_type_error() -> None:
    # 该 Callable cast 仅用于故意少传必需的第五个参数，验证 Python 原生参数绑定错误。
    four_argument_call: Callable[[int, int, int, int], UnverifiedNativeBuyCostBasisV1] = cast(
        Callable[[int, int, int, int], UnverifiedNativeBuyCostBasisV1],
        compute_native_buy_cost_basis_v1,
    )
    with pytest.raises(TypeError):
        four_argument_call(1, 2, 2, 0)


def test_result_is_frozen_and_slots_based() -> None:
    result = compute_native_buy_cost_basis_v1(2, 9, 18, 3, _RULE)
    with pytest.raises((AttributeError, TypeError)):
        setattr(result, "fee_expense_minor", 0)  # 负例：对象创建后禁止修改。
    assert not hasattr(result, "__dict__")
