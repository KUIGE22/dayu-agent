"""真人 Service 的协议编排、精确重试、公开回执与关闭边界，不连接数据库。"""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from dayu.investment.composition import PlatformHumanDecisionServiceProtocol
from dayu.investment.domain.human_session import HumanDecisionAction, VerifiedHumanSessionV1, human_decision_challenge_sha256_v1
from dayu.investment.storage.human_session_protocols import HumanDecisionEvidenceV1, HumanSessionRepositoryError
from dayu.services.human_decision_service import HumanDecisionService, HumanDecisionServiceError, UnavailableHumanDecisionService
from dayu.services.human_session_authority import HumanSessionAuthorityError
from tests.investment.test_human_session import _verified


def _evidence(verified: VerifiedHumanSessionV1) -> HumanDecisionEvidenceV1:
    """参数为合成验证事实；返回同一原回执证据；无预期异常。"""
    return HumanDecisionEvidenceV1(UUID(int=88), verified.session_id, verified.challenge.action,
                                    verified.verified_at + timedelta(microseconds=1), verified.authority_id,
                                    verified.policy_version, verified.authenticated_at, verified.verified_at,
                                    verified.expires_at, verified.evidence_reference,
                                    human_decision_challenge_sha256_v1(verified.challenge), None, None)


@pytest.mark.parametrize("action", list(HumanDecisionAction))
def test_three_actions_public_protocol_and_original_fact_retry(action: HumanDecisionAction) -> None:
    """参数为闭集动作；验证三窄协议顺序、同事实重放与公开回执，无返回；失配抛断言。"""
    verified = _verified()
    verified = replace(verified, challenge=replace(verified.challenge, action=action))
    authority, verifier, decisions = MagicMock(), MagicMock(), MagicMock()
    authority.verify.return_value = verified
    verifier.register.return_value = verified
    decisions.record.return_value = decisions.read.return_value = _evidence(verified)
    service = HumanDecisionService(authority, verifier, decisions)
    assert isinstance(service, PlatformHumanDecisionServiceProtocol)
    assert service.platform_service_name == "human_decisions"
    assert service.verify(b"signed assertion", verified.challenge) == verified
    verifier.register.assert_called_once_with(verified)
    first = service.record(verified, b"app bearer")
    assert service.record(verified, b"app bearer") == first
    assert service.read(verified.challenge, b"app bearer") == first
    assert decisions.record.call_count == 2 and authority.verify.call_count == 1
    assert set(vars(service)) == {"_authority", "_verifier", "_decisions", "_closed"}
    challenge = service.challenge(verified.challenge.target, action)
    assert challenge.target == verified.challenge.target
    assert challenge.challenge_id != verified.challenge.challenge_id
    assert (challenge.expires_at - challenge.issued_at).total_seconds() == 300


@pytest.mark.parametrize("failure", ["authority", "verifier", "challenge", "store", "read"])
def test_no_synthetic_or_bearer_fallback_after_any_boundary_failure(failure: str) -> None:
    """参数为边界故障；验证失败不能变成成功，来源失败时零记录；未拒绝抛断言。"""
    verified = _verified()
    authority, verifier, decisions = MagicMock(), MagicMock(), MagicMock()
    authority.verify.return_value = verified
    service = HumanDecisionService(authority, verifier, decisions)
    if failure == "store":
        service.verify(b"assertion", verified.challenge)
    if failure == "authority":
        authority.verify.side_effect = HumanSessionAuthorityError("HUMAN_SESSION_OIDC_DENIED")
    elif failure == "verifier":
        verifier.register.side_effect = HumanSessionRepositoryError("M3_WRITE_DENIED")
    elif failure == "challenge":
        authority.verify.return_value = replace(verified, challenge=replace(verified.challenge, action=HumanDecisionAction.DEFER))
    elif failure == "store":
        decisions.record.side_effect = HumanSessionRepositoryError("M3_DECISION_DENIED")
    else:
        decisions.read.side_effect = HumanSessionRepositoryError("M3_DECISION_NOT_FOUND")
    with pytest.raises((HumanSessionAuthorityError, HumanSessionRepositoryError, HumanDecisionServiceError)):
        if failure == "store":
            service.record(verified, b"bearer")
        elif failure == "read":
            service.read(verified.challenge, b"bearer")
        else:
            service.verify(b"assertion", verified.challenge)
    if failure in {"authority", "challenge"}:
        verifier.register.assert_not_called()
    if failure not in {"store", "read"}:
        decisions.record.assert_not_called()


@pytest.mark.parametrize("field", ["session", "authority", "policy", "evidence", "action", "challenge"])
def test_storage_evidence_mismatch_never_reports_success(field: str) -> None:
    """参数为持久回执漂移字段；验证固定错误，无返回；未拒绝抛断言。"""
    verified = _verified()
    evidence = _evidence(verified)
    if field == "session":
        evidence = replace(evidence, session_id=UUID(int=1))
    elif field == "authority":
        evidence = replace(evidence, authority_id=UUID(int=1))
    elif field == "policy":
        evidence = replace(evidence, policy_version=2)
    elif field == "evidence":
        evidence = replace(evidence, evidence_reference=b"x" * 32)
    elif field == "action":
        evidence = replace(evidence, action=HumanDecisionAction.DEFER)
    else:
        evidence = replace(evidence, challenge_sha256=b"x" * 32)
    decisions = MagicMock()
    decisions.record.return_value = evidence
    authority = MagicMock()
    authority.verify.return_value = verified
    service = HumanDecisionService(authority, MagicMock(), decisions)
    service.verify(b"assertion", verified.challenge)
    with pytest.raises(HumanDecisionServiceError, match="^HUMAN_DECISION_EVIDENCE_MISMATCH$"):
        service.record(verified, b"bearer")


@pytest.mark.parametrize("operation", ["challenge", "verify", "record", "read"])
def test_disabled_and_closed_are_explicitly_unavailable(operation: str) -> None:
    """参数为操作；验证禁用和关闭不能创建任何后备能力，无返回；失配抛断言。"""
    verified = _verified()
    service = HumanDecisionService(MagicMock(), MagicMock(), MagicMock())
    service.close()
    service.close()
    for target, code in ((service, "HUMAN_DECISION_CLOSED"), (UnavailableHumanDecisionService(), "HUMAN_DECISION_DISABLED")):
        with pytest.raises(HumanDecisionServiceError, match=f"^{code}$"):
            if operation == "challenge":
                target.challenge(verified.challenge.target, verified.challenge.action)
            elif operation == "verify":
                target.verify(b"assertion", verified.challenge)
            elif operation == "record":
                target.record(verified, b"bearer")
            else:
                target.read(verified.challenge, b"bearer")


def test_public_receipt_rejects_bool_policy_bad_uuid_and_non_utc_time() -> None:
    """参数无；验证公开回执的严格值边界，无返回；未拒绝抛断言。"""
    verified = _verified()
    decisions = MagicMock()
    decisions.record.return_value = _evidence(verified)
    authority = MagicMock()
    authority.verify.return_value = verified
    service = HumanDecisionService(authority, MagicMock(), decisions)
    service.verify(b"assertion", verified.challenge)
    receipt = service.record(verified, b"bearer")
    with pytest.raises(ValueError, match="HUMAN_DECISION_RECEIPT_INVALID"):
        replace(receipt, policy_version=True)
    with pytest.raises(ValueError, match="HUMAN_DECISION_RECEIPT_INVALID"):
        replace(receipt, actor_id=UUID(int=0))
    with pytest.raises(ValueError, match="HUMAN_DECISION_RECEIPT_INVALID"):
        replace(receipt, recorded_at=receipt.recorded_at.replace(tzinfo=None))


@pytest.mark.parametrize("field", ["subject", "authority", "policy", "evidence", "challenge"])
def test_fabricated_or_drifted_verified_dto_uses_persistent_authority(field: str) -> None:
    """参数为事实漂移类型；返回无，断言完整事实交给原子持久边界且拒绝不变成功；失配抛断言。"""
    verified = _verified()
    authority, verifier, decisions = MagicMock(), MagicMock(), MagicMock()
    authority.verify.return_value = verified
    service = HumanDecisionService(authority, verifier, decisions)
    decisions.record.side_effect = HumanSessionRepositoryError("M3_DECISION_DENIED")
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        service.record(verified, b"ordinary bearer")
    service.verify(b"assertion", verified.challenge)
    if field == "subject":
        wrong = replace(verified, subject_binding=b"x" * 32)
    elif field == "authority":
        wrong = replace(verified, authority_id=UUID(int=1))
    elif field == "policy":
        wrong = replace(verified, policy_version=2)
    elif field == "evidence":
        wrong = replace(verified, evidence_reference=b"x" * 32)
    else:
        wrong = replace(verified, challenge=replace(verified.challenge, action=HumanDecisionAction.DEFER))
    with pytest.raises(HumanSessionRepositoryError, match="^M3_DECISION_DENIED$"):
        service.record(wrong, b"bearer")
    decisions.record.assert_called_with(wrong, b"bearer")


def test_new_service_can_record_persisted_original_fact_without_process_cache() -> None:
    """参数无；返回无，断言重建 Service 不丢失已登记能力且不重验或重签；失配抛断言。"""
    verified = _verified()
    authority, verifier, decisions = MagicMock(), MagicMock(), MagicMock()
    authority.verify.return_value = verifier.register.return_value = verified
    decisions.record.return_value = _evidence(verified)
    first = HumanDecisionService(authority, verifier, decisions)
    confirmed = first.verify(b"assertion", verified.challenge)
    first.close()
    recovered = HumanDecisionService(authority, verifier, decisions)
    assert recovered.record(confirmed, b"bearer").session_id == verified.session_id
    verifier.register.assert_called_once_with(verified)
    assert authority.verify.call_count == 1
