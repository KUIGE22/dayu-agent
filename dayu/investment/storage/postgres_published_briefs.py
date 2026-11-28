"""用隔离数据库应用角色读取原始 Q60 并提交精确确认。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from re import fullmatch
from uuid import UUID

from psycopg import Connection as PsycopgConnection
from psycopg import Cursor as PsycopgCursor
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from dayu.investment.storage.db import PLATFORM_APP_ROLE, TENANT_CONTEXT_SETTING

_READ = text("""
    SELECT b.* FROM dayu_shadow_execution.read_published_brief_v1(
        :tenant,:input_id,:input_version,:input_sha,:bearer) b
""")
_ACK = text("""
    SELECT a.tenant_id,a.actor_id,a.operation_id,a.recorded_at,
           a.brief_input_id,a.brief_input_version,a.brief_input_sha256,
           a.brief_id,a.brief_version,a.brief_sha256
    FROM dayu_shadow_execution.record_published_brief_acknowledgement_v1(
        :tenant,:operation,:brief_id,:brief_version,CAST(:brief_sha AS char(64)),:bearer) a
""")
_SESSION_ACK = text("""
    SELECT a.tenant_id,a.actor_id,a.operation_id,a.recorded_at,
           a.brief_input_id,a.brief_input_version,a.brief_input_sha256,
           a.brief_id,a.brief_version,a.brief_sha256
    FROM dayu_shadow_execution.record_synthetic_session_brief_ack_v1(
        :tenant,:session,:operation,:brief_id,:brief_version,CAST(:brief_sha AS char(64)),:bearer) a
""")
_RECORD_DECISION = text("""
    SELECT (d.ack).*,d.action_code,d.session_id FROM dayu_shadow_execution.record_synthetic_brief_decision_v1(
        :tenant,:session,:operation,:brief_id,:brief_version,CAST(:brief_sha AS char(64)),:bearer,:action) d
""")
_READ_DECISION = text("""
    SELECT dayu_shadow_execution.read_synthetic_brief_decision_v1(
        :tenant,:operation,:brief_id,:brief_version,CAST(:brief_sha AS char(64)),:bearer)
""")
_READ_SESSION_EVIDENCE = text("""
    SELECT e.* FROM dayu_shadow_execution.read_synthetic_session_brief_ack_v1(
        :tenant,:operation,:brief_id,:brief_version,CAST(:brief_sha AS char(64)),:bearer) e
""")
_ISSUE_SESSION = text("""
    SELECT s.tenant_id,s.approval_id,s.session_id,s.operation_id,
           s.brief_id,s.brief_version,s.brief_sha256,s.expires_at,s.claim_sha256
    FROM dayu_shadow_execution.issue_synthetic_brief_session_v1(
        :tenant,:approval,:issuer,:audience,CAST(:subject AS char(64)),:session,:operation,
        :brief_id,:brief_version,CAST(:brief_sha AS char(64)),CAST(:claim_sha AS char(64)),:expires_at) s
""")
_ISSUE_DECISION = text("""
    SELECT s.tenant_id,s.approval_id,s.session_id,s.operation_id,
           s.brief_id,s.brief_version,s.brief_sha256,s.expires_at,s.claim_sha256
    FROM dayu_shadow_execution.issue_synthetic_brief_decision_v1(
        :tenant,:approval,:issuer,:audience,CAST(:subject AS char(64)),:session,:operation,
        :brief_id,:brief_version,CAST(:brief_sha AS char(64)),CAST(:claim_sha AS char(64)),:expires_at,:action) s
""")
_TENANT = text(f"SELECT pg_catalog.set_config('{TENANT_CONTEXT_SETTING}',:tenant,true)")
_TRANSACTION = text(f"""
    SELECT current_setting('{TENANT_CONTEXT_SETTING}',true),current_setting('transaction_isolation'),
           current_setting('transaction_read_only'),current_user
""")
_MAX_BIGINT = (1 << 63) - 1
_REJECTED = frozenset({
    ("42501", "SHADOW_AUTHORIZATION_DENIED"),
    ("23514", "PUBLISHED_BRIEF_READ_TARGET_INVALID"),
    ("23514", "PUBLISHED_BRIEF_ACK_TARGET_INVALID"),
    ("23505", "PUBLISHED_BRIEF_ACK_CONFLICT"),
    ("23505", "SHADOW_REVIEW_ACTION_CONFLICT"),
    ("42501", "SYNTHETIC_BRIEF_ISSUER_DENIED"),
    ("42501", "SYNTHETIC_BRIEF_SESSION_DENIED"),
    ("23514", "SYNTHETIC_BRIEF_SESSION_INVALID"),
    ("23514", "SYNTHETIC_BRIEF_SESSION_EVIDENCE_NOT_FOUND"),
    ("23505", "SYNTHETIC_BRIEF_SESSION_CONFLICT"),
    ("22023", "SYNTHETIC_BRIEF_DECISION_INVALID"),
    ("42501", "SYNTHETIC_BRIEF_DECISION_DENIED"),
    ("23505", "SYNTHETIC_BRIEF_DECISION_CONFLICT"),
    ("23514", "SYNTHETIC_BRIEF_DECISION_REQUIRED"),
    ("23514", "SYNTHETIC_BRIEF_DECISION_NOT_FOUND"),
})


class BriefDecisionAction(StrEnum):
    """人类可记录的三个影子决策动作。"""

    ACCEPT_SHADOW_RECOMMENDATION = "ACCEPT_SHADOW_RECOMMENDATION"
    REJECT = "REJECT"
    DEFER = "DEFER"


class PublishedBriefError(RuntimeError):
    """应用简报操作失败，仅携带固定错误代码。"""


@dataclass(frozen=True, slots=True)
class BriefKey:
    """不可变简报身份，适用于封存 Q68 或发布 Q60。"""

    id: UUID
    version: int
    sha256: str

    def __post_init__(self) -> None:
        """验证完整标识、版本和十六进制摘要，拒绝数据库隐式截断。"""
        if (not isinstance(self.id, UUID) or self.id.int == 0
            or type(self.version) is not int or not 1 <= self.version <= _MAX_BIGINT
            or not isinstance(self.sha256, str) or fullmatch("[0-9a-f]{64}", self.sha256) is None):
            raise PublishedBriefError("PUBLISHED_BRIEF_KEY_INVALID")


@dataclass(frozen=True, slots=True)
class PublishedBrief:
    """同一租户已封存输入、发布身份以及数据库返回的规范正文。"""

    tenant_id: UUID
    input_key: BriefKey
    brief_key: BriefKey
    body: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class PublishedBriefAcknowledgement:
    """已提交的应用确认及数据库验证的主体和记录时间。"""

    tenant_id: UUID
    input_key: BriefKey
    brief_key: BriefKey
    operation_id: UUID
    actor_id: UUID
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class SyntheticBriefSessionEvidence:
    """原应用确认及签发会话的可持久核验摘要。"""

    receipt: PublishedBriefAcknowledgement
    session_id: UUID
    approval_id: UUID
    issuer_id: UUID
    review_sha256: str
    claim_sha256: str
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True, slots=True)
class SyntheticBriefSession:
    """验证声明产生的精确签发数据，持久层只接收其证据摘要。"""

    tenant_id: UUID
    approval_id: UUID
    issuer_id: UUID
    audience: str
    subject_sha256: str
    session_id: UUID
    operation_id: UUID
    brief_key: BriefKey
    expires_at: datetime
    claim_sha256: str
    decision: BriefDecisionAction | None = None


class _CommitUnconfirmed(Exception):
    """确认事务已提交或结果未知，需要使用原操作键恢复。"""

    def __init__(self, receipt: PublishedBriefAcknowledgement) -> None:
        """保留事务返回的预期主体和键，支持独立连接读回。"""
        super().__init__()
        self.receipt = receipt


class _CommitOutcomeUnknown(Exception):
    """连接无法确认事务提交结果。"""


def _commit(conn: Connection) -> None:
    """提交事务，状态未知时废弃原连接以便重放。

    Args:
        conn: 持有已执行事务的连接。
    Returns:
        无。
    Raises:
        _CommitOutcomeUnknown: 连接故障或数据库报告未知提交结果。
        DBAPIError: 已明确的数据库失败。
    """
    try:
        conn.commit()
    except DBAPIError as error:
        cause = error.orig
        state = cause.sqlstate if isinstance(cause, PsycopgError) else None
        if not error.connection_invalidated and state != "40003" and not (state or "").startswith("08"):
            raise
        conn.invalidate()
        raise _CommitOutcomeUnknown from None
    except OSError:
        conn.invalidate()
        raise _CommitOutcomeUnknown from None


def _database_failure(error: DBAPIError) -> PublishedBriefError:
    """映射已有固定拒绝码，其他故障不传播原始参数和数据库详情。"""
    cause = error.orig
    if isinstance(cause, PsycopgError):
        key = cause.sqlstate, cause.diag.message_primary
        if key in _REJECTED:
            return PublishedBriefError(key[1])
    return PublishedBriefError("PUBLISHED_BRIEF_STORAGE_FAILURE")


def _ack_receipt(
    row: RowMapping, target: PublishedBrief, operation: UUID, *, expected_actor: UUID | None = None,
) -> PublishedBriefAcknowledgement:
    """校验写回或只读结果的完整简报键、主体与时间。

    Args:
        row: 原 PostgreSQL 入口返回的行。
        target: 调用方已读回的同一 Q60。
        operation: 持久确认的语义操作键。
        expected_actor: 提交丢失前已知的原主体。
    Returns:
        精确持久确认的应用投影。
    Raises:
        PublishedBriefError: 结果与调用方已知身份失配。
    """
    source = BriefKey(row["brief_input_id"], row["brief_input_version"], row["brief_input_sha256"])
    key = BriefKey(row["brief_id"], row["brief_version"], row["brief_sha256"])
    actor, timestamp = row["actor_id"], row["recorded_at"]
    if (
        (row["tenant_id"], row["operation_id"], source, key)
        != (target.tenant_id, operation, target.input_key, target.brief_key)
        or not isinstance(actor, UUID) or actor.int == 0
        or (expected_actor is not None and expected_actor != actor)
        or not isinstance(timestamp, datetime) or timestamp.utcoffset() is None
    ):
        raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID")
    return PublishedBriefAcknowledgement(target.tenant_id, source, key, operation, actor, timestamp)


def _validate_authority(tenant_id: UUID, bearer: bytes) -> None:
    """验证传输格式，实际用户、租户和权限由原数据库授权入口核对。"""
    if (
        not isinstance(tenant_id, UUID) or tenant_id.int == 0
        or type(bearer) is not bytes or fullmatch(rb"[A-Za-z0-9_-]{43}", bearer) is None
    ):
        raise PublishedBriefError("SHADOW_AUTHORIZATION_DENIED")


class PostgresSyntheticBriefSessionIssuer:
    """仅在隔离数据库中使用独立合成签发登录。"""

    def __init__(self, engine: Engine) -> None:
        """绑定关闭 SQL 参数输出的签发引擎。

        Args:
            engine: 独立 PostgreSQL 签发引擎。
        Returns:
            无。
        Raises:
            PublishedBriefError: 引擎传输或日志配置不满足条件。
        """
        if engine.dialect.name != "postgresql" or engine.dialect.driver != "psycopg" or not engine.hide_parameters or engine.echo:
            raise PublishedBriefError("PUBLISHED_BRIEF_ENGINE_INVALID")
        self._engine = engine

    def issue(self, proof: SyntheticBriefSession) -> None:
        """为精确目标提交或重读已经验证的会话证明。

        Args:
            proof: 经过服务端验证的数据与原声明摘要。
        Returns:
            无。
        Raises:
            PublishedBriefError: 签发被拒绝或返回身份失配。
        """
        try:
            self._issue_once(proof)
        except _CommitOutcomeUnknown:
            try:
                self._issue_once(proof)
            except (_CommitOutcomeUnknown, PublishedBriefError):
                raise PublishedBriefError("SYNTHETIC_BRIEF_ISSUE_COMMIT_UNCONFIRMED") from None

    def _issue_once(self, proof: SyntheticBriefSession) -> None:
        """提交一次签发并核对数据库返回的精确身份。

        Args:
            proof: 服务端已验证的签发数据。
        Returns:
            无。
        Raises:
            _CommitOutcomeUnknown: 需要在新连接恢复提交。
            PublishedBriefError: 签发被拒绝或结果失配。
        """
        values = {
            "tenant": proof.tenant_id, "approval": proof.approval_id, "issuer": proof.issuer_id,
            "audience": proof.audience, "subject": proof.subject_sha256, "session": proof.session_id,
            "operation": proof.operation_id, "brief_id": proof.brief_key.id, "brief_version": proof.brief_key.version,
            "brief_sha": proof.brief_key.sha256, "claim_sha": proof.claim_sha256, "expires_at": proof.expires_at,
            "action": proof.decision,
        }
        try:
            with self._engine.begin() as conn:
                driver = conn.connection.driver_connection
                if not isinstance(driver, PsycopgConnection) or driver.autocommit or driver.cursor_factory is not PsycopgCursor:
                    raise PublishedBriefError("PUBLISHED_BRIEF_ENGINE_INVALID")
                conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ WRITE")
                conn.execute(_TENANT, {"tenant": str(proof.tenant_id)}).scalar_one()
                statement = _ISSUE_SESSION if proof.decision is None else _ISSUE_DECISION
                retained = conn.execute(statement, values).one()
                if tuple(retained) != (
                    proof.tenant_id, proof.approval_id, proof.session_id, proof.operation_id, proof.brief_key.id,
                    proof.brief_key.version, proof.brief_key.sha256, proof.expires_at, proof.claim_sha256,
                ):
                    raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID")
                _commit(conn)
        except DBAPIError as error:
            raise _database_failure(error) from None
        except (SQLAlchemyError, OSError):
            raise PublishedBriefError("PUBLISHED_BRIEF_STORAGE_FAILURE") from None


class PostgresPublishedBriefs:
    """显式接线已部署的隔离 Q60 入口，读取和确认使用各自的应用事务。"""

    def __init__(self, engine: Engine) -> None:
        """绑定关闭参数输出的 PostgreSQL 应用引擎。"""
        if engine.dialect.name != "postgresql" or engine.dialect.driver != "psycopg" or not engine.hide_parameters or engine.echo:
            raise PublishedBriefError("PUBLISHED_BRIEF_ENGINE_INVALID")
        self._engine = engine

    @contextmanager
    def _transaction(self, tenant: UUID, *, read_only: bool) -> Iterator[Connection]:
        """固定原应用角色和租户，保持 DBAPI 错误脱敏。"""
        try:
            with self._engine.connect() as conn:
                driver = conn.connection.driver_connection
                if not isinstance(driver, PsycopgConnection) or driver.autocommit or driver.cursor_factory is not PsycopgCursor:
                    raise PublishedBriefError("PUBLISHED_BRIEF_ENGINE_INVALID")
                with conn.begin():
                    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY"
                                         if read_only else "SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ WRITE")
                    conn.exec_driver_sql(f"SET LOCAL ROLE {PLATFORM_APP_ROLE}")
                    conn.execute(_TENANT, {"tenant": str(tenant)}).scalar_one()
                    expected = str(tenant), "read committed", "on" if read_only else "off", PLATFORM_APP_ROLE
                    if tuple(conn.execute(_TRANSACTION).one()) != expected:
                        raise PublishedBriefError("PUBLISHED_BRIEF_STORAGE_FAILURE")
                    yield conn
        except DBAPIError as error:
            raise _database_failure(error) from None
        except (SQLAlchemyError, OSError):
            raise PublishedBriefError("PUBLISHED_BRIEF_STORAGE_FAILURE") from None

    def read(self, tenant: UUID, input_key: BriefKey, bearer: bytes) -> PublishedBrief:
        """按封存 Q68 取回精确的 Q60 字节，读取事务只读。"""
        _validate_authority(tenant, bearer)
        with self._transaction(tenant, read_only=True) as conn:
            row = conn.execute(_READ, {
                "tenant": tenant, "input_id": input_key.id, "input_version": input_key.version,
                "input_sha": input_key.sha256, "bearer": bearer,
            }).mappings().one()
            source = BriefKey(row["brief_input_id"], row["brief_input_version"], row["brief_input_sha256"])
            key = BriefKey(row["brief_id"], row["brief_version"], row["brief_sha256"])
            body = row["brief_bytes"]
            if source != input_key or type(body) is not bytes or not 1 <= len(body) <= 131072:
                raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID")
            return PublishedBrief(tenant, source, key, body)

    def _acknowledge(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, *,
        session: UUID | None, decision: BriefDecisionAction | None, expected_actor: UUID | None = None,
    ) -> PublishedBriefAcknowledgement:
        """提交完整 Q60 键并核对原 SQL 返回的持久确认。"""
        with self._transaction(target.tenant_id, read_only=False) as conn:
            statement = _ACK if session is None else (_SESSION_ACK if decision is None else _RECORD_DECISION)
            row = conn.execute(statement, {
                "tenant": target.tenant_id, "operation": operation, "brief_id": target.brief_key.id,
                "brief_version": target.brief_key.version, "brief_sha": target.brief_key.sha256, "bearer": bearer,
                "session": session, "action": decision,
            }).mappings().one()
            if decision is not None and (row["action_code"], row["session_id"]) != (decision.value, session):
                raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID")
            receipt = _ack_receipt(row, target, operation, expected_actor=expected_actor)
            try:
                _commit(conn)
            except _CommitOutcomeUnknown:
                raise _CommitUnconfirmed(receipt) from None
            return receipt

    def read_session_evidence(
        self, target: PublishedBrief, operation: UUID, bearer: bytes,
    ) -> SyntheticBriefSessionEvidence:
        """在只读事务核验当前主体的已提交会话确认。

        Args:
            target: 原应用读回的精确 Q60。
            operation: 原确认操作键。
            bearer: 需要当前角色授权的应用凭据。
        Returns:
            历史确认、签发摘要、原有效期与后续撤销时间。
        Raises:
            PublishedBriefError: 目标、授权或持久证据不匹配。
        """
        _validate_authority(target.tenant_id, bearer)
        if not isinstance(operation, UUID) or operation.int == 0:
            raise PublishedBriefError("SHADOW_REVIEW_ACTION_INVALID")
        with self._transaction(target.tenant_id, read_only=True) as conn:
            row = conn.execute(_READ_SESSION_EVIDENCE, {
                "tenant": target.tenant_id, "operation": operation, "brief_id": target.brief_key.id,
                "brief_version": target.brief_key.version, "brief_sha": target.brief_key.sha256, "bearer": bearer,
            }).mappings().one()
            receipt = _ack_receipt(row, target, operation)
            session, approval, issuer = row["session_id"], row["approval_id"], row["issuer_id"]
            review, claim = row["review_sha256"], row["claim_sha256"]
            issued, expires, revoked = row["issued_at"], row["expires_at"], row["revoked_at"]
            if (
                not isinstance(session, UUID) or session.int == 0
                or not isinstance(approval, UUID) or approval.int == 0
                or not isinstance(issuer, UUID) or issuer.int == 0
                or not isinstance(review, str) or fullmatch("[0-9a-f]{64}", review) is None
                or not isinstance(claim, str) or fullmatch("[0-9a-f]{64}", claim) is None
                or not isinstance(issued, datetime) or issued.utcoffset() is None
                or not isinstance(expires, datetime) or expires.utcoffset() is None
                or not issued <= receipt.recorded_at < expires
                or (revoked is not None and (
                    not isinstance(revoked, datetime) or revoked.utcoffset() is None or revoked < receipt.recorded_at
                ))
            ):
                raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID")
            return SyntheticBriefSessionEvidence(receipt, session, approval, issuer, review, claim, issued, expires, revoked)

    def acknowledge(self, target: PublishedBrief, operation: UUID, bearer: bytes) -> PublishedBriefAcknowledgement:
        """由应用显式确认，提交回执未知时用相同操作键恢复一次。"""
        return self._commit_acknowledgement(target, operation, bearer, session=None, decision=None)

    def acknowledge_session(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, session: UUID,
    ) -> PublishedBriefAcknowledgement:
        """把同一发布版本交给已经签发的会话确认入口。

        Args:
            target: 已通过原应用入口读取的 Q60。
            operation: 声明绑定的操作键。
            bearer: 仍需原应用授权验证的凭据。
            session: 通过独立签发角色持久化的同一会话。
        Returns:
            包含原主体及精确 Q60 的持久确认。
        Raises:
            PublishedBriefError: 会话、授权、目标或重放失败。
        """
        if not isinstance(session, UUID) or session.int == 0:
            raise PublishedBriefError("SYNTHETIC_BRIEF_SESSION_DENIED")
        return self._commit_acknowledgement(target, operation, bearer, session=session, decision=None)

    def record_decision(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, session: UUID, decision: BriefDecisionAction,
    ) -> PublishedBriefAcknowledgement:
        """提交由会话签发的影子决策动作。

        Args:
            target: 原应用读回的精确 Q60。
            operation: 声明绑定的操作键。
            bearer: 原应用授权凭据。
            session: 已持久签发的决定会话。
            decision: 确切的影子动作。
        Returns:
            原确认回执，动作在同一事务中持久化。
        Raises:
            PublishedBriefError: 动作、会话、授权或提交恢复失败。
        """
        if not isinstance(session, UUID) or session.int == 0 or not isinstance(decision, BriefDecisionAction):
            raise PublishedBriefError("SYNTHETIC_BRIEF_DECISION_INVALID")
        return self._commit_acknowledgement(target, operation, bearer, session=session, decision=decision)

    def read_decision(self, target: PublishedBrief, operation: UUID, bearer: bytes) -> BriefDecisionAction:
        """在只读事务核对同主体的历史动作。

        Args:
            target: 原应用读回的精确 Q60。
            operation: 原决策操作键。
            bearer: 当前有效的应用授权凭据。
        Returns:
            已提交的原影子动作。
        Raises:
            PublishedBriefError: 找不到、未获授权或返回动作无效。
        """
        _validate_authority(target.tenant_id, bearer)
        if not isinstance(operation, UUID) or operation.int == 0:
            raise PublishedBriefError("SHADOW_REVIEW_ACTION_INVALID")
        with self._transaction(target.tenant_id, read_only=True) as conn:
            result = conn.execute(_READ_DECISION, {
                "tenant": target.tenant_id, "operation": operation, "brief_id": target.brief_key.id,
                "brief_version": target.brief_key.version, "brief_sha": target.brief_key.sha256, "bearer": bearer,
            }).scalar_one()
        try:
            return BriefDecisionAction(result)
        except ValueError:
            raise PublishedBriefError("PUBLISHED_BRIEF_RESPONSE_INVALID") from None

    def _commit_acknowledgement(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, *,
        session: UUID | None, decision: BriefDecisionAction | None,
    ) -> PublishedBriefAcknowledgement:
        """固定动作和会话键，在独立连接恢复未知提交结果。"""
        _validate_authority(target.tenant_id, bearer)
        if not isinstance(operation, UUID) or operation.int == 0:
            raise PublishedBriefError("SHADOW_REVIEW_ACTION_INVALID")
        try:
            return self._acknowledge(target, operation, bearer, session=session, decision=decision)
        except _CommitUnconfirmed as original:
            try:
                return self._acknowledge(
                    target, operation, bearer, session=session, decision=decision, expected_actor=original.receipt.actor_id,
                )
            except (_CommitUnconfirmed, PublishedBriefError):
                raise PublishedBriefError("PUBLISHED_BRIEF_ACK_COMMIT_UNCONFIRMED") from None
