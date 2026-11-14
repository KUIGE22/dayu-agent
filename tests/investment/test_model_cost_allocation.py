"""验证冻结收件方权重、字节序和最小单位守恒。"""

from itertools import permutations

import pytest

from dayu.investment.domain.model_cost_allocation import ModelCostRecipientV1, allocate_model_cost_v1

_RECIPIENTS = (
    ModelCostRecipientV1(b"\xff", 500_000),
    ModelCostRecipientV1(b"\0", 0),
    ModelCostRecipientV1(b"\x01", 250_000),
    ModelCostRecipientV1(b"\x01\0", 250_000),
)


def test_model_cost_remainder_goes_to_first_positive_recipients_in_binary_order() -> None:
    for recipients in permutations(_RECIPIENTS):
        allocations = allocate_model_cost_v1(3, recipients)
        assert [(entry.recipient.identity_bytes, entry.allocated_minor) for entry in allocations] == [
            (b"\x01", 1), (b"\x01\0", 1), (b"\xff", 1),
        ]


@pytest.mark.parametrize("charge", (0, 1, 100, 60, 10**38 - 1))
def test_model_cost_conserves_effective_charge_at_each_version(charge: int) -> None:
    allocations = allocate_model_cost_v1(charge, _RECIPIENTS)
    assert sum(entry.allocated_minor for entry in allocations) == charge
    assert all(entry.allocated_minor >= 0 for entry in allocations)
    assert [entry.recipient.weight_ppm for entry in allocations] == [250_000, 250_000, 500_000]


@pytest.mark.parametrize("charge", (-40, 10**38))
def test_model_cost_rejects_signed_adjustment_and_out_of_range_charge(charge: int) -> None:
    with pytest.raises(ValueError, match="effective_charge_minor"):
        allocate_model_cost_v1(charge, _RECIPIENTS)


@pytest.mark.parametrize("recipient", (
    ModelCostRecipientV1(b"\xff", 0),
    ModelCostRecipientV1(b"", 0),
    ModelCostRecipientV1(b"other", -1),
    ModelCostRecipientV1(b"other", 1),
))
def test_model_cost_rejects_duplicate_empty_or_invalid_weight(recipient: ModelCostRecipientV1) -> None:
    with pytest.raises(ValueError):
        allocate_model_cost_v1(1, (_RECIPIENTS[0], recipient, *_RECIPIENTS[2:]))


def test_model_cost_rejects_non_integer_inputs_and_missing_recipient() -> None:
    with pytest.raises(TypeError, match="effective_charge_minor"):
        allocate_model_cost_v1(True, _RECIPIENTS)
    with pytest.raises(TypeError, match="权重"):
        allocate_model_cost_v1(1, (*_RECIPIENTS[:3], ModelCostRecipientV1(b"other", True)))
    with pytest.raises(ValueError, match="清单"):
        allocate_model_cost_v1(1, _RECIPIENTS[:3])
