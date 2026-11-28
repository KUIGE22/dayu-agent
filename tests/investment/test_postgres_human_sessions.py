"""M3 仓储提交未知与精确恢复的无数据库单元测试。"""

from dataclasses import replace
from typing import cast
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from sqlalchemy import Engine

from dayu.investment.storage import postgres_human_sessions as repository
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError, HumanSubjectMappingV1
from tests.investment.test_human_session import _verified

pytestmark = pytest.mark.unit


def _engine() -> tuple[Engine, MagicMock, MagicMock, MagicMock]:
    """参数无；返回两条不同物理连接的替身与完整原证据；无预期异常。"""
    verified = _verified()
    row = {
        "actor_id": UUID(int=88), "session_id": verified.session_id, "action_code": verified.challenge.action.value,
        "recorded_at": verified.verified_at, "authority_id": verified.authority_id, "policy_version": verified.policy_version,
        "authenticated_at": verified.authenticated_at, "verified_at": verified.verified_at, "expires_at": verified.expires_at,
        "evidence_reference": verified.evidence_reference,
        "challenge_sha256": repository.human_decision_challenge_sha256_v1(verified.challenge),
        "session_revoked_at": None, "mapping_revoked_at": None,
    }
    engine, first, second = MagicMock(), MagicMock(), MagicMock()
    for conn in (first, second):
        conn.__enter__.return_value = conn
        conn.execute.return_value.mappings.return_value.one.return_value = row
        conn.execute.return_value.scalar_one.return_value = verified.verified_at
    engine.connect.side_effect = [first, second]
    return cast(Engine, engine), engine, first, second


def test_verifier_commit_unknown_replays_same_fact_on_new_connection() -> None:
    """参数无；验证 verifier 未知 commit 换连接重放原字节；失配抛断言。"""
    engine, mocked, first, second = _engine()
    first.commit.side_effect = OSError("synthetic verifier ACK lost")
    repository.PostgresHumanSessionVerifierRepository(engine).register(_verified())
    assert mocked.connect.call_count == 2
    assert first.execute.call_args_list == second.execute.call_args_list
    first.invalidate.assert_called_once()
    second.commit.assert_called_once()


def test_application_commit_unknown_only_reads_the_original_operation() -> None:
    """参数无；验证应用提交未知不重写、不换 operation，只读原证据；失配抛断言。"""
    engine, mocked, first, second = _engine()
    first.commit.side_effect = OSError("synthetic decision ACK lost")
    verified = _verified()
    result = repository.PostgresHumanDecisionRepository(engine).record(verified, b"synthetic bearer")
    assert mocked.connect.call_count == 2 and result.session_id == verified.session_id
    second.exec_driver_sql.assert_any_call("SET TRANSACTION READ ONLY")
    assert all("record_decision" not in str(call.args[0]) for call in second.execute.call_args_list)
    read_parameters = second.execute.call_args.kwargs if second.execute.call_args.kwargs else second.execute.call_args.args[1]
    assert read_parameters["operation"] == verified.challenge.target.operation_id


@pytest.mark.parametrize("fault", ["execute", "commit", "wrong-session", "wrong-digest", "wrong-policy"])
def test_m3_repositories_fail_closed_without_revealing_private_inputs(fault: str) -> None:
    """参数为故障位置；验证错误脱敏且未确认不成功；失配抛断言。"""
    engine, _, first, second = _engine()
    if fault == "execute":
        first.execute.side_effect = OSError("synthetic private credential")
    elif fault == "commit":
        first.commit.side_effect = OSError("private first")
        second.execute.side_effect = OSError("private readback")
    else:
        row = first.execute.return_value.mappings.return_value.one.return_value.copy()
        if fault == "wrong-session":
            row["session_id"] = UUID(int=1)
        elif fault == "wrong-digest":
            row["evidence_reference"] = b"short"
        else:
            row["policy_version"] = True
        first.execute.return_value.mappings.return_value.one.return_value = row
    with pytest.raises(HumanSessionRepositoryError) as denied:
        repository.PostgresHumanDecisionRepository(engine).record(_verified(), b"synthetic bearer")
    assert "private" not in str(denied.value) and "synthetic bearer" not in str(denied.value)


def test_owner_mapping_and_revocation_keep_explicit_parameters() -> None:
    """参数无；验证 owner 映射与 verifier 撤销不自报 actor 或改旧记录；失配抛断言。"""
    verified = _verified()
    engine, _, first, second = _engine()
    mapping = HumanSubjectMappingV1(verified.challenge.target.tenant_id, UUID(int=5), verified.authority_id,
                                    verified.subject_binding, UUID(int=88), b"a" * 32)
    owner = repository.PostgresHumanSubjectMappingRepository(engine)
    owner.provision(mapping)
    owner.revoke(mapping.tenant_id, mapping.mapping_id, mapping.audit_sha256)
    assert first.execute.call_args.args[1]["actor"] == mapping.actor_id
    assert second.execute.call_args.args[1]["mapping"] == mapping.mapping_id
    other, _, revoked, _ = _engine()
    repository.PostgresHumanSessionVerifierRepository(other).revoke(mapping.tenant_id, verified.session_id, b"b" * 32)
    assert revoked.execute.call_args.args[1]["session"] == verified.session_id


def test_two_unknown_verifier_commits_do_not_report_success() -> None:
    """参数无；两次真实 commit 阶段未知均不得成功；未拒绝抛断言。"""
    engine, _, first, second = _engine()
    first.commit.side_effect = OSError("first")
    second.commit.side_effect = OSError("second")
    with pytest.raises(HumanSessionRepositoryError, match="^M3_COMMIT_UNCONFIRMED$"):
        repository.PostgresHumanSessionVerifierRepository(engine).register(_verified())
