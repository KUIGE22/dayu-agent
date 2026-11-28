"""完整挑战摘要的纯值变异边界。"""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest

from dayu.investment.domain.human_session import (
    HumanDecisionAction, human_decision_challenge_sha256_v1,
)
from tests.investment.test_human_session import _challenge

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("field", "value"), [
    ("tenant_id", UUID(int=1)), ("brief_input_id", UUID(int=2)), ("brief_input_version", 3),
    ("brief_input_sha256", "c" * 64), ("brief_id", UUID(int=3)), ("brief_version", 4),
    ("brief_sha256", "d" * 64), ("operation_id", UUID(int=4)),
])
def test_challenge_digest_binds_each_target_field(field: str, value: UUID | str | int) -> None:
    """参数为目标字段及合法漂移；验证摘要改变且原值稳定；未绑定抛断言。"""
    original = _challenge()
    digest = human_decision_challenge_sha256_v1(original)
    changed = replace(original, target=replace(original.target, **{field: value}))
    assert digest == human_decision_challenge_sha256_v1(original)
    assert digest != human_decision_challenge_sha256_v1(changed) and len(digest) == 32


def test_challenge_digest_binds_action_nonce_and_both_times() -> None:
    """参数无；验证动作、随机挑战、签发和截止全部影响摘要；任一漏绑定抛断言。"""
    original = _challenge()
    digest = human_decision_challenge_sha256_v1(original)
    for changed in (
        replace(original, action=HumanDecisionAction.DEFER), replace(original, challenge_id=UUID(int=9)),
        replace(original, issued_at=original.issued_at - timedelta(seconds=1)),
        replace(original, expires_at=original.expires_at + timedelta(seconds=1)),
    ):
        assert human_decision_challenge_sha256_v1(changed) != digest
