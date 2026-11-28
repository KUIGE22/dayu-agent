"""独立进程只读核验原人工动作；凭据仅由 stdin 交付，绝不进入 argv、日志或输出。"""

from base64 import b64decode
from dataclasses import asdict
from datetime import datetime
from enum import Enum
import json
import sys
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_session import HumanDecisionAction, HumanDecisionChallengeV1, HumanDecisionTargetV1
from dayu.investment.storage.postgres_human_sessions import PostgresHumanDecisionRepository


def _text(document: dict[str, JsonValue], name: str) -> str:
    """参数为有界测试交接和字段名；返回精确文本；错型抛 ValueError。"""
    value = document[name]
    if type(value) is not str:
        raise ValueError("M3_READBACK_INPUT_INVALID")
    return value


def _integer(document: dict[str, JsonValue], name: str) -> int:
    """参数为测试字段；返回精确正整数；错型抛 ValueError。"""
    value = document[name]
    if type(value) is not int or value < 1:
        raise ValueError("M3_READBACK_INPUT_INVALID")
    return value


def _encode(value: UUID | datetime | bytes | Enum) -> str:
    """参数为只读证据中的标量；返回稳定公开文本；不支持的类型抛 TypeError。"""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, Enum):
        return str(value.value)
    raise TypeError("M3_READBACK_OUTPUT_INVALID")


def main() -> None:
    """参数由 stdin 交付；输出原回执及真实只读状态；失败仅输出固定退出代码，不回显秘密。"""
    try:
        document: JsonValue = json.loads(sys.stdin.buffer.read(65_537))
        if not isinstance(document, dict):
            raise ValueError
        target = HumanDecisionTargetV1(
            UUID(_text(document, "tenant")), UUID(_text(document, "input")), _integer(document, "input_version"),
            _text(document, "input_hash"), UUID(_text(document, "brief")), _integer(document, "brief_version"),
            _text(document, "brief_hash"), UUID(_text(document, "operation")),
        )
        challenge = HumanDecisionChallengeV1(target, HumanDecisionAction(_text(document, "action")),
                                             UUID(_text(document, "challenge")), datetime.fromisoformat(_text(document, "issued")),
                                             datetime.fromisoformat(_text(document, "expires")))
        engine = create_engine(_text(document, "application_dsn"), hide_parameters=True, poolclass=NullPool,
                               connect_args={"options": "-c default_transaction_read_only=on"})
        try:
            with engine.connect() as connection:
                assert connection.exec_driver_sql("SHOW default_transaction_read_only").scalar_one() == "on"
            evidence = PostgresHumanDecisionRepository(engine).read(challenge, b64decode(_text(document, "bearer"), validate=True))
            print(json.dumps({"evidence": asdict(evidence), "read_only": True}, default=_encode, sort_keys=True))
        finally:
            engine.dispose()
    except Exception:
        raise SystemExit("M3_READBACK_FAILED") from None


if __name__ == "__main__":
    main()
