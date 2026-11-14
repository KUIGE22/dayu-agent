"""按冻结收件方身份的规范字节分摊模型费用。"""

from dataclasses import dataclass

from dayu.investment.domain.execution_math import MAX_MINOR_UNITS, PPM_SCALE


@dataclass(frozen=True, slots=True)
class ModelCostRecipientV1:
    """冻结清单中的一个完整规范身份及其百万分比权重。"""

    identity_bytes: bytes
    weight_ppm: int


@dataclass(frozen=True, slots=True)
class ModelCostAllocationV1:
    """一个正权重收件方及其非负整数最小单位金额。"""

    recipient: ModelCostRecipientV1
    allocated_minor: int


def allocate_model_cost_v1(
    effective_charge_minor: int, recipients: tuple[ModelCostRecipientV1, ...],
) -> tuple[ModelCostAllocationV1, ...]:
    """按 §12.4 将本版本的有效费用分给四个冻结收件方。

    调用方提供已核验的三臂和共享池清单及完整身份字节。返回按规范字节排序的
    正权重条目，余数按同一顺序逐一分配。身份、权重或金额非法时抛出异常。
    """
    if type(effective_charge_minor) is not int:
        raise TypeError("effective_charge_minor 必须是内置整数")
    if not 0 <= effective_charge_minor <= MAX_MINOR_UNITS:
        raise ValueError("effective_charge_minor 超出非负最小单位范围")
    if type(recipients) is not tuple:
        raise TypeError("收件方清单必须是元组")
    if len(recipients) != 4:
        raise ValueError("收件方清单必须包含三个臂和一个共享池")
    for recipient in recipients:
        if type(recipient) is not ModelCostRecipientV1:
            raise TypeError("收件方必须是 ModelCostRecipientV1")
        if type(recipient.identity_bytes) is not bytes or type(recipient.weight_ppm) is not int:
            raise TypeError("收件方身份和权重必须是内置 bytes 和 int")
        if not recipient.identity_bytes or not 0 <= recipient.weight_ppm <= PPM_SCALE:
            raise ValueError("收件方身份不能为空，权重必须落在 ppm 范围内")
    if len({recipient.identity_bytes for recipient in recipients}) != len(recipients):
        raise ValueError("收件方身份必须唯一")
    if sum(recipient.weight_ppm for recipient in recipients) != PPM_SCALE:
        raise ValueError("收件方权重合计必须为 1000000 ppm")

    ordered = sorted((recipient for recipient in recipients if recipient.weight_ppm > 0),
                     key=lambda recipient: recipient.identity_bytes)
    quotients = tuple(effective_charge_minor * recipient.weight_ppm // PPM_SCALE for recipient in ordered)
    remainder = effective_charge_minor - sum(quotients)
    return tuple(
        ModelCostAllocationV1(recipient, quotient + (ordinal < remainder))
        for ordinal, (recipient, quotient) in enumerate(zip(ordered, quotients, strict=True))
    )
