"""通过 M3 的独立新入口持久化映射、已验证会话与原应用人工动作。"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import TypeAlias
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.human_session import (
    HumanDecisionAction, HumanDecisionChallengeV1, VerifiedHumanSessionV1,
    human_decision_challenge_sha256_v1,
)
from dayu.investment.storage.human_session_protocols import (
    HumanDecisionEvidenceV1, HumanSessionRepositoryError, HumanSubjectMappingV1,
)

_Value: TypeAlias = UUID | str | int | bytes | datetime
_TENANT = text("SELECT pg_catalog.set_config('app.tenant_id',:tenant,true)")
_PROVISION = text("SELECT dayu_human_session_v1.provision_subject(:tenant,:mapping,:authority,:subject,:actor,:audit)")
_REVOKE_MAPPING = text("SELECT dayu_human_session_v1.revoke_mapping(:tenant,:mapping,:audit)")
_REVOKE_SESSION = text("SELECT dayu_human_session_v1.revoke_session(:tenant,:session,:audit)")
_REGISTER = text("""
 SELECT dayu_human_session_v1.register_session(
   :tenant,:authority,:subject,:policy,:session,:authenticated,:verified,:expires,:evidence,
   :operation,:input,:input_version,:input_hash,:brief,:brief_version,:brief_hash,:action,
   :challenge,:challenge_issued,:challenge_expires,:challenge_hash)
""")
_RECORD = text("""
 SELECT dayu_human_session_v1.record_decision(:tenant,:session,:operation,:input,:input_version,:input_hash,
   :brief,:brief_version,:brief_hash,:action,:challenge_hash,:bearer,
   :authority,:subject,:policy,:authenticated,:verified,:expires,:evidence)
""")
_READ = text("""
 SELECT * FROM dayu_human_session_v1.read_decision(:tenant,:operation,:input,:input_version,:input_hash,
   :brief,:brief_version,:brief_hash,:action,:challenge_hash,:bearer)
""")
_MAX_CONFIRM_ATTEMPTS = 2
_SHA256_BYTES = 32


class _CommitUnknown(RuntimeError):
    """只在实际 commit 阶段无法确认时产生的内部分类。"""


def _configure(connection: Connection, tenant: UUID, *, application: bool, read_only: bool = False) -> None:
    """固定租户及原应用角色，不赋予额外权限。

    Args:
        connection: 当前新物理连接的事务。
        tenant: 精确租户。
        application: 是否使用原已授予的 app 角色。
        read_only: 是否只读恢复历史。
    Returns:
        无。
    Raises:
        DBAPIError: 当前登录无相应角色或事务配置不允许。
    """
    if read_only:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
    if application:
        connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    connection.execute(_TENANT, {"tenant": str(tenant)})


def _challenge_parameters(challenge: HumanDecisionChallengeV1) -> dict[str, _Value]:
    """展开完整目标与挑战，不使用隐式额外 payload。

    Args:
        challenge: 已验证的 exact challenge。
    Returns:
        固定数据库参数，包含完整 Q60/Q68 和动作摘要。
    Raises:
        HumanSessionContractError: 挑战不满足纯值契约。
    """
    target = challenge.target
    return {
        "tenant": target.tenant_id, "operation": target.operation_id,
        "input": target.brief_input_id, "input_version": target.brief_input_version,
        "input_hash": target.brief_input_sha256, "brief": target.brief_id,
        "brief_version": target.brief_version, "brief_hash": target.brief_sha256,
        "action": challenge.action.value, "challenge": challenge.challenge_id,
        "challenge_issued": challenge.issued_at, "challenge_expires": challenge.expires_at,
        "challenge_hash": human_decision_challenge_sha256_v1(challenge),
    }


def _commit(connection: Connection) -> None:
    """确认当前事务提交；未知结果先使连接失效再分类。

    Args:
        connection: 已执行写入的原连接。
    Returns:
        无。
    Raises:
        _CommitUnknown: 实际 commit 抛驱动或传输错误。
    """
    try:
        connection.commit()
    except (DBAPIError, OSError):
        connection.invalidate()
        raise _CommitUnknown from None


def _uuid(row: RowMapping, name: str) -> UUID:
    """参数为数据库行及列名；返回精确 UUID；类型不符抛仓储错误。"""
    value = row[name]
    if type(value) is not UUID:
        raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
    return value


def _time(row: RowMapping, name: str) -> datetime:
    """参数为数据库行及列名；返回精确时间；类型不符抛仓储错误。"""
    value = row[name]
    if type(value) is not datetime or value.utcoffset() is None:
        raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
    return value.astimezone(UTC)


def _optional_time(row: RowMapping, name: str) -> datetime | None:
    """参数为历史行及列名；返回原撤销时刻或空；错型抛仓储错误。"""
    return None if row[name] is None else _time(row, name)


def _digest(row: RowMapping, name: str) -> bytes:
    """参数为历史行及列名；返回原定长摘要；错型或错长抛仓储错误。"""
    value = row[name]
    if type(value) is not bytes or len(value) != _SHA256_BYTES:
        raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
    return value


def _evidence(connection: Connection, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionEvidenceV1:
    """读取同一原主体的完整历史证据，不从请求接受 actor。

    Args:
        connection: 当前已绑定租户的 app 事务。
        challenge: 原 exact challenge。
        bearer: 原应用 bearer，只在调用栈内使用。
    Returns:
        不可变动作与认证及撤销历史。
    Raises:
        HumanSessionRepositoryError: 持久字段类型不符。
        DBAPIError: 原主体授权或精确历史读取被拒绝。
    """
    row = connection.execute(_READ, {**_challenge_parameters(challenge), "bearer": bearer}).mappings().one()
    action, policy = row["action_code"], row["policy_version"]
    if type(action) is not str or type(policy) is not int or policy < 1:
        raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
    return HumanDecisionEvidenceV1(
        _uuid(row, "actor_id"), _uuid(row, "session_id"), HumanDecisionAction(action), _time(row, "recorded_at"),
        _uuid(row, "authority_id"), policy, _time(row, "authenticated_at"), _time(row, "verified_at"),
        _time(row, "expires_at"), _digest(row, "evidence_reference"), _digest(row, "challenge_sha256"),
        _optional_time(row, "session_revoked_at"), _optional_time(row, "mapping_revoked_at"),
    )


class PostgresHumanSubjectMappingRepository:
    """只持有 owner 连接；不由 verifier、应用或 Agent 预置映射。"""

    def __init__(self, owner: Engine) -> None:
        """参数为显式 owner 引擎；绑定依赖，返回无，无存储副作用或预期异常。"""
        self._owner = owner

    def provision(self, mapping: HumanSubjectMappingV1) -> None:
        """参数为 owner 审核过的唯一映射；确认后无返回；权限、冲突或提交失败抛仓储错误。"""
        _write_verifier_fact(self._owner, mapping.tenant_id, _PROVISION, {
            "tenant": mapping.tenant_id, "mapping": mapping.mapping_id, "authority": mapping.authority_id,
            "subject": mapping.subject_binding, "actor": mapping.actor_id, "audit": mapping.audit_sha256,
        })

    def revoke(self, tenant_id: UUID, mapping_id: UUID, audit_sha256: bytes) -> None:
        """参数为原租户、映射及审核摘要；追加撤销后无返回；权限或确认失败抛仓储错误。"""
        _write_verifier_fact(self._owner, tenant_id, _REVOKE_MAPPING,
                             {"tenant": tenant_id, "mapping": mapping_id, "audit": audit_sha256})


def _write_verifier_fact(engine: Engine, tenant: UUID, statement: TextClause, parameters: dict[str, _Value]) -> datetime | None:
    """提交不可变事实；未知 commit 只换连接重放同一输入一次。

    Args:
        engine: owner 或独立 verifier 的原引擎。
        tenant: 精确租户。
        statement: 固定的不可变登记/撤销入口。
        parameters: 首次与重放共用的原参数。
    Returns:
        登记会话时返回数据库确认的原核验时间；其余命令返回空。
    Raises:
        HumanSessionRepositoryError: 执行被拒绝或两次均未确认提交。
    """
    for attempt in range(_MAX_CONFIRM_ATTEMPTS):
        try:
            with engine.connect() as connection:
                connection.begin()
                _configure(connection, tenant, application=False)
                result = connection.execute(statement, parameters).scalar_one()
                if statement is _REGISTER and (type(result) is not datetime or result.utcoffset() is None):
                    raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
                _commit(connection)
            return result.astimezone(UTC) if type(result) is datetime else None
        except _CommitUnknown:
            if attempt == _MAX_CONFIRM_ATTEMPTS - 1:
                raise HumanSessionRepositoryError("M3_COMMIT_UNCONFIRMED") from None
        except (SQLAlchemyError, OSError, ValueError):
            raise HumanSessionRepositoryError("M3_WRITE_DENIED") from None


class PostgresHumanSessionVerifierRepository:
    """独立 verifier 登录，只登记已验证事实及追加会话撤销。"""

    def __init__(self, verifier: Engine) -> None:
        """参数为独立 verifier 引擎；绑定依赖，返回无，无预期异常。"""
        self._verifier = verifier

    def register(self, verified: VerifiedHumanSessionV1) -> VerifiedHumanSessionV1:
        """参数为原验证事实；返回数据库确认的原事实；映射、时效或提交失败抛仓储错误。"""
        verified.__post_init__()
        parameters = {
            **_challenge_parameters(verified.challenge), "authority": verified.authority_id,
            "subject": verified.subject_binding, "policy": verified.policy_version, "session": verified.session_id,
            "authenticated": verified.authenticated_at, "verified": verified.verified_at,
            "expires": verified.expires_at, "evidence": verified.evidence_reference,
        }
        confirmed = _write_verifier_fact(self._verifier, verified.challenge.target.tenant_id, _REGISTER, parameters)
        if confirmed is None:
            raise HumanSessionRepositoryError("M3_EVIDENCE_TYPE_INVALID")
        return replace(verified, verified_at=confirmed)

    def revoke(self, tenant_id: UUID, session_id: UUID, audit_sha256: bytes) -> None:
        """参数为原租户、会话及审计摘要；撤销确认后无返回；权限或确认失败抛仓储错误。"""
        _write_verifier_fact(self._verifier, tenant_id, _REVOKE_SESSION,
                             {"tenant": tenant_id, "session": session_id, "audit": audit_sha256})


class PostgresHumanDecisionRepository:
    """原应用角色记录和只读核验；不持 verifier 或 bootstrap 权限。"""

    def __init__(self, application: Engine) -> None:
        """参数为原 app 引擎；绑定依赖，返回无，无预期异常。"""
        self._app = application

    def record(self, verified: VerifiedHumanSessionV1, bearer: bytes) -> HumanDecisionEvidenceV1:
        """原子提交原应用确认与真人动作；未知提交仅换连接只读恢复原挑战。

        Args:
            verified: 独立 verifier 已登记的精确会话。
            bearer: 原应用主体凭据，不持久化原文。
        Returns:
            已确认的不可变原动作证据。
        Raises:
            HumanSessionRepositoryError: 会话、原授权、原目标或持久证据失配。
        """
        challenge = verified.challenge
        verified.__post_init__()
        parameters = {**_challenge_parameters(challenge), "session": verified.session_id, "bearer": bearer,
                      "authority": verified.authority_id, "subject": verified.subject_binding,
                      "policy": verified.policy_version, "authenticated": verified.authenticated_at,
                      "verified": verified.verified_at, "expires": verified.expires_at,
                      "evidence": verified.evidence_reference}
        try:
            with self._app.connect() as connection:
                connection.begin()
                _configure(connection, challenge.target.tenant_id, application=True)
                connection.execute(_RECORD, parameters).one()
                result = _evidence(connection, challenge, bearer)
                if result.session_id != verified.session_id:
                    raise HumanSessionRepositoryError("M3_DECISION_BINDING_MISMATCH")
                _commit(connection)
                return result
        except _CommitUnknown:
            recovered = self.read(challenge, bearer)
            if recovered.session_id != verified.session_id:
                raise HumanSessionRepositoryError("M3_DECISION_BINDING_MISMATCH") from None
            return recovered
        except (SQLAlchemyError, OSError, ValueError):
            raise HumanSessionRepositoryError("M3_DECISION_DENIED") from None

    def read(self, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionEvidenceV1:
        """参数为原挑战与原 bearer；以新连接只读返回历史；权限或精确绑定不符抛仓储错误。"""
        try:
            with self._app.connect() as connection:
                connection.begin()
                _configure(connection, challenge.target.tenant_id, application=True, read_only=True)
                return _evidence(connection, challenge, bearer)
        except (SQLAlchemyError, OSError, ValueError):
            raise HumanSessionRepositoryError("M3_DECISION_NOT_FOUND") from None
