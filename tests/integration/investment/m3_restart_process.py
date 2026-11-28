"""新进程通过正式装配恢复已登记事实；秘密仅从 stdin 进入，不重签或重新核验。"""

from base64 import b64decode
from datetime import datetime
import json
import sys
from uuid import UUID

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_session import (
    HumanDecisionAction, HumanDecisionChallengeV1, HumanDecisionTargetV1, VerifiedHumanSessionV1,
)
from dayu.services.startup_preparation import prepare_human_decision_runtime
from tests.integration.investment.m3_readback_process import _integer, _text

_MAX_HANDOFF_BYTES = 65_536


def main() -> None:
    """参数由有界 stdin 交付；输出持久回执标识；错型、装配或写入失败仅报告固定错误。"""
    try:
        wire = sys.stdin.buffer.read(_MAX_HANDOFF_BYTES + 1)
        if len(wire) > _MAX_HANDOFF_BYTES:
            raise ValueError
        document: JsonValue = json.loads(wire)
        if not isinstance(document, dict):
            raise ValueError
        environment = document["environment"]
        if not isinstance(environment, dict):
            raise ValueError
        admitted: dict[str, str] = {}
        for name, value in environment.items():
            if type(value) is not str:
                raise ValueError
            admitted[name] = value
        target = HumanDecisionTargetV1(
            UUID(_text(document, "tenant")), UUID(_text(document, "input")), _integer(document, "input_version"),
            _text(document, "input_hash"), UUID(_text(document, "brief")), _integer(document, "brief_version"),
            _text(document, "brief_hash"), UUID(_text(document, "operation")),
        )
        challenge = HumanDecisionChallengeV1(
            target, HumanDecisionAction(_text(document, "action")), UUID(_text(document, "challenge")),
            datetime.fromisoformat(_text(document, "issued")), datetime.fromisoformat(_text(document, "challenge_expires")),
        )
        verified = VerifiedHumanSessionV1(
            UUID(_text(document, "authority")), _integer(document, "policy"), bytes.fromhex(_text(document, "subject")),
            UUID(_text(document, "session")), datetime.fromisoformat(_text(document, "authenticated")),
            datetime.fromisoformat(_text(document, "verified")), datetime.fromisoformat(_text(document, "expires")),
            bytes.fromhex(_text(document, "evidence")), challenge,
        )
        runtime = prepare_human_decision_runtime(admitted)
        try:
            receipt = runtime.service.record(verified, b64decode(_text(document, "bearer"), validate=True))
            print(json.dumps({"session": str(receipt.session_id), "action": receipt.challenge.action.value}))
        finally:
            runtime.close()
    except Exception:
        raise SystemExit("M3_RESTART_RECORD_FAILED") from None


if __name__ == "__main__":
    main()
