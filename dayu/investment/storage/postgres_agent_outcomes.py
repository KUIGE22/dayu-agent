"""F0 同 Session SQL 与严格原持久行解码；不创建连接或拥有事务。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Never, TypeAlias
from uuid import UUID

from psycopg import Error as PsycopgError
from sqlalchemy import text
from sqlalchemy.engine import Result, Row
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from dayu.investment.domain.agent_jobs import validate_agent_run_outcome_wire_v1
from dayu.investment.domain.identifiers import TenantId
from dayu.investment.domain.jobs import (
    AgentRunNativeOutcomeV1,
    AgentRunOutcomeCommitKeyV1,
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    JobCorrelationInvariantError,
    JobDeadlineExceededError,
    JobInputError,
    JobLeaseLostError,
    JobNotFoundError,
    JobRepositoryFailureError,
    JobStateConflictError,
)

_F0Scalar: TypeAlias = UUID | str | int | bytes | datetime
_F0SqlRow: TypeAlias = Row[tuple[_F0Scalar, ...]]
_F0Row: TypeAlias = _F0SqlRow | Mapping[str, _F0Scalar]
_F0Bind: TypeAlias = UUID | str | int | bytes

AGENT_RUN_OUTCOME_ROW_FIELDS = (
    "tenant_id",
    "sink_key_sha256",
    "job_run_id",
    "correlation_id",
    "reserved_host_run_id",
    "original_invocation_attempt_id",
    "original_invocation_attempt_fence",
    "original_invocation_attempt_token_sha256",
    "completing_attempt_id",
    "completing_attempt_fence",
    "completing_attempt_token_sha256",
    "host_outcome",
    "envelope_bytes",
    "envelope_sha256",
    "result_schema_name",
    "result_schema_version",
    "result_document_bytes",
    "result_document_sha256",
    "committed_at",
)
_SELECT_COLUMNS = ",".join("o." + name for name in AGENT_RUN_OUTCOME_ROW_FIELDS)
_COMMIT_SQL = (
    f"SELECT {_SELECT_COLUMNS} FROM dayu_platform.commit_agent_run_outcome_v1("
    "CAST(:tenant_id AS pg_catalog.uuid),CAST(:sink_key_sha256 AS pg_catalog.text),"
    "CAST(:job_run_id AS pg_catalog.uuid),CAST(:correlation_id AS pg_catalog.uuid),"
    "CAST(:reserved_host_run_id AS pg_catalog.text),CAST(:original_invocation_attempt_id AS pg_catalog.uuid),"
    "CAST(:original_invocation_attempt_fence AS pg_catalog.int8),"
    "CAST(:original_invocation_attempt_token_sha256 AS pg_catalog.text),"
    "CAST(:completing_attempt_id AS pg_catalog.uuid),CAST(:completing_attempt_fence AS pg_catalog.int8),"
    "CAST(:completing_attempt_token_sha256 AS pg_catalog.text),CAST(:host_outcome AS pg_catalog.text),"
    "CAST(:envelope_bytes AS pg_catalog.bytea),CAST(:envelope_sha256 AS pg_catalog.text),"
    "CAST(:result_schema_name AS pg_catalog.text),CAST(:result_schema_version AS pg_catalog.int4),"
    "CAST(:result_document_bytes AS pg_catalog.bytea),CAST(:result_document_sha256 AS pg_catalog.text),"
    "CAST(:authorizing_attempt_id AS pg_catalog.uuid),CAST(:authorizing_fence AS pg_catalog.int8),"
    "CAST(:authorizing_token_sha256 AS pg_catalog.text)) AS o"
)
_READ_SQL = (
    f"SELECT {_SELECT_COLUMNS} FROM dayu_platform.read_agent_run_outcome_v1("
    "CAST(:tenant_id AS pg_catalog.uuid),CAST(:sink_key_sha256 AS pg_catalog.text)) AS o"
)
_SAFE_ERROR_TYPES: Mapping[str, type[Exception]] = {
    "AGENT_OUTCOME_INPUT_INVALID": JobInputError,
    "AGENT_OUTCOME_LINEAGE_INVALID": JobCorrelationInvariantError,
    "AGENT_OUTCOME_INTEGRITY_CONFLICT": JobCorrelationInvariantError,
    "AGENT_OUTCOME_PERSISTED_INVALID": JobRepositoryFailureError,
    "AGENT_OUTCOME_CALLER_INVALID": JobRepositoryFailureError,
    "AGENT_OUTCOME_TENANT_CONTEXT_MISMATCH": JobRepositoryFailureError,
    "JOB_NOT_FOUND": JobNotFoundError,
    "JOB_LEASE_LOST": JobLeaseLostError,
    "JOB_STATE_CONFLICT": JobStateConflictError,
    "JOB_DEADLINE_EXCEEDED": JobDeadlineExceededError,
    "JOB_REPOSITORY_FAILURE": JobRepositoryFailureError,
    "AGENT_CORRELATION_INPUT_INVALID": JobInputError,
    "AGENT_CORRELATION_TENANT_CONTEXT_MISMATCH": JobRepositoryFailureError,
    "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID": JobCorrelationInvariantError,
    "AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS": JobCorrelationInvariantError,
    "AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY": JobCorrelationInvariantError,
    "AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND": JobCorrelationInvariantError,
    "AGENT_CORRELATION_CAS_MISMATCH": JobCorrelationInvariantError,
    "AGENT_CORRELATION_OBSERVATION_CONFLICT": JobCorrelationInvariantError,
    "AGENT_CORRELATION_VERSION_EXHAUSTED": JobCorrelationInvariantError,
}


def _raise_safe_database_error(error: DBAPIError) -> Never:
    """只按真实 psycopg P0001 的精确诊断映射闭合错误。

    Args:
        error: SQLAlchemy 包装的数据库异常。
    Returns:
        不返回。
    Raises:
        Exception: 已声明的原生稳定异常；未知诊断固定为仓储失败。
    """
    original = error.orig
    if isinstance(original, PsycopgError) and original.sqlstate == "P0001":
        error_type = _SAFE_ERROR_TYPES.get(original.diag.message_primary or "")
        if error_type is not None:
            raise error_type() from None
    raise JobRepositoryFailureError() from None


def _value(row: _F0Row, name: str) -> _F0Scalar:
    """读取同一原始行的命名值，不做类型或字节转换。

    Args:
        row: 完整 SQL 行或严格合成行。
        name: 固定列名。
    Returns:
        原始列值。
    Raises:
        KeyError: 缺失列。
    """
    return row._mapping[name] if isinstance(row, Row) else row[name]


def _uuid(row: _F0Row, name: str) -> UUID:
    """读取精确 UUID，拒绝字符串和 UUID 子类。

    Args:
        row: 原始行。
        name: 列名。
    Returns:
        原始 UUID。
    Raises:
        JobRepositoryFailureError: nominal 类型非法。
    """
    value = _value(row, name)
    if type(value) is not UUID:
        raise JobRepositoryFailureError()
    return value


def _string(row: _F0Row, name: str) -> str:
    """读取精确字符串，不 trim 或转换摘要。

    Args:
        row: 原始行。
        name: 列名。
    Returns:
        原始文本。
    Raises:
        JobRepositoryFailureError: nominal 类型非法。
    """
    value = _value(row, name)
    if type(value) is not str:
        raise JobRepositoryFailureError()
    return value


def _integer(row: _F0Row, name: str) -> int:
    """读取精确整数，拒绝 bool 和子类。

    Args:
        row: 原始行。
        name: 列名。
    Returns:
        原始整数。
    Raises:
        JobRepositoryFailureError: nominal 类型非法。
    """
    value = _value(row, name)
    if type(value) is not int:
        raise JobRepositoryFailureError()
    return value


def _bytes(row: _F0Row, name: str) -> bytes:
    """读取精确 bytes，不修正其他 buffer 类型。

    Args:
        row: 原始行。
        name: 列名。
    Returns:
        原始 bytes。
    Raises:
        JobRepositoryFailureError: nominal 类型非法。
    """
    value = _value(row, name)
    if type(value) is not bytes:
        raise JobRepositoryFailureError()
    return value


def _committed_at(row: _F0Row) -> datetime:
    """把真实 aware PG 时间转 UTC，拒绝 naive 或溢出。

    Args:
        row: 包含原 committed_at 的持久行。
    Returns:
        同一 instant 的精确 UTC datetime。
    Raises:
        JobRepositoryFailureError: 时间不合法或不可表示。
    """
    value = _value(row, "committed_at")
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise JobRepositoryFailureError()
    try:
        return value.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise JobRepositoryFailureError() from None


def decode_agent_run_outcome_row(row: _F0Row) -> AgentRunOutcomeCommitRecordV1:
    """独立校验十九列原 PG 记录及其完整 C1 wire。

    Args:
        row: 原始十九字段，不能用请求补齐。
    Returns:
        原 C2 完整持久记录。
    Raises:
        JobRepositoryFailureError: 列集、nominal 值、C2 或 C1 关系非法。
    """
    mapping = row._mapping if isinstance(row, Row) else row
    if tuple(mapping) != AGENT_RUN_OUTCOME_ROW_FIELDS:
        raise JobRepositoryFailureError()
    try:
        record = AgentRunOutcomeCommitRecordV1(
            tenant_id=TenantId(str(_uuid(row, "tenant_id"))),
            sink_key_sha256=_string(row, "sink_key_sha256"),
            job_run_id=_uuid(row, "job_run_id"),
            correlation_id=_uuid(row, "correlation_id"),
            reserved_host_run_id=_string(row, "reserved_host_run_id"),
            original_invocation_attempt_id=_uuid(row, "original_invocation_attempt_id"),
            original_invocation_attempt_fence=_integer(row, "original_invocation_attempt_fence"),
            original_invocation_attempt_token_sha256=_string(row, "original_invocation_attempt_token_sha256"),
            completing_attempt_id=_uuid(row, "completing_attempt_id"),
            completing_attempt_fence=_integer(row, "completing_attempt_fence"),
            completing_attempt_token_sha256=_string(row, "completing_attempt_token_sha256"),
            host_outcome=AgentRunNativeOutcomeV1(_string(row, "host_outcome")),
            envelope_bytes=_bytes(row, "envelope_bytes"),
            envelope_sha256=_string(row, "envelope_sha256"),
            result_schema_name=_string(row, "result_schema_name"),
            result_schema_version=_integer(row, "result_schema_version"),
            result_document_bytes=_bytes(row, "result_document_bytes"),
            result_document_sha256=_string(row, "result_document_sha256"),
            committed_at=_committed_at(row),
        )
        validate_agent_run_outcome_wire_v1(record)
        return record
    except (KeyError, ValueError, OverflowError):
        raise JobRepositoryFailureError() from None


def _matches_request(record: AgentRunOutcomeCommitRecordV1, request: AgentRunOutcomeCommitRequestV1) -> bool:
    """逐原十八字段比较，不忽略完整 E 或初始 completing。

    Args:
        record: 已独立验证的原记录。
        request: 已验证的原请求。
    Returns:
        原十八字段全等时为真。
    Raises:
        无。
    """
    return (
        record.tenant_id,
        record.sink_key_sha256,
        record.job_run_id,
        record.correlation_id,
        record.reserved_host_run_id,
        record.original_invocation_attempt_id,
        record.original_invocation_attempt_fence,
        record.original_invocation_attempt_token_sha256,
        record.completing_attempt_id,
        record.completing_attempt_fence,
        record.completing_attempt_token_sha256,
        record.host_outcome,
        record.envelope_bytes,
        record.envelope_sha256,
        record.result_schema_name,
        record.result_schema_version,
        record.result_document_bytes,
        record.result_document_sha256,
    ) == (
        request.tenant_id,
        request.sink_key_sha256,
        request.job_run_id,
        request.correlation_id,
        request.reserved_host_run_id,
        request.original_invocation_attempt_id,
        request.original_invocation_attempt_fence,
        request.original_invocation_attempt_token_sha256,
        request.completing_attempt_id,
        request.completing_attempt_fence,
        request.completing_attempt_token_sha256,
        request.host_outcome,
        request.envelope_bytes,
        request.envelope_sha256,
        request.result_schema_name,
        request.result_schema_version,
        request.result_document_bytes,
        request.result_document_sha256,
    )


def commit_agent_run_outcome_on_session(
    session: Session,
    request: AgentRunOutcomeCommitRequestV1,
    authorizing_attempt_id: UUID,
    authorizing_fence: int,
    authorizing_token_sha256: str,
) -> AgentRunOutcomeCommitRecordV1:
    """在调用方原 Session 作一次21参数提交查询并严格核对返回值。

    Args:
        session: 调用方已完成根前缀的同一 owning Session。
        request: 已通过完整 C1 校验的原请求。
        authorizing_attempt_id: 真实当前 lease attempt，不写入初始 completing。
        authorizing_fence: 真实当前 lease fence。
        authorizing_token_sha256: 由仓储从真实 raw token 独立计算的摘要。
    Returns:
        当前事务内的候选原记录，尚不证明外层 COMMIT。
    Raises:
        Exception: 闭合数据库错误或持久返回校验失败。
    """
    params: dict[str, _F0Bind] = {
        "tenant_id": UUID(request.tenant_id.value),
        "sink_key_sha256": request.sink_key_sha256,
        "job_run_id": request.job_run_id,
        "correlation_id": request.correlation_id,
        "reserved_host_run_id": request.reserved_host_run_id,
        "original_invocation_attempt_id": request.original_invocation_attempt_id,
        "original_invocation_attempt_fence": request.original_invocation_attempt_fence,
        "original_invocation_attempt_token_sha256": request.original_invocation_attempt_token_sha256,
        "completing_attempt_id": request.completing_attempt_id,
        "completing_attempt_fence": request.completing_attempt_fence,
        "completing_attempt_token_sha256": request.completing_attempt_token_sha256,
        "host_outcome": request.host_outcome.value,
        "envelope_bytes": request.envelope_bytes,
        "envelope_sha256": request.envelope_sha256,
        "result_schema_name": request.result_schema_name,
        "result_schema_version": request.result_schema_version,
        "result_document_bytes": request.result_document_bytes,
        "result_document_sha256": request.result_document_sha256,
        "authorizing_attempt_id": authorizing_attempt_id,
        "authorizing_fence": authorizing_fence,
        "authorizing_token_sha256": authorizing_token_sha256,
    }
    try:
        result: Result[tuple[_F0Scalar, ...]] = session.execute(text(_COMMIT_SQL), params)
        rows = result.fetchmany(2)
    except DBAPIError as error:
        _raise_safe_database_error(error)
    if len(rows) != 1:
        raise JobRepositoryFailureError()
    record = decode_agent_run_outcome_row(rows[0])
    if not _matches_request(record, request):
        raise JobRepositoryFailureError()
    return record


def read_agent_run_outcome_on_session(
    session: Session,
    key: AgentRunOutcomeCommitKeyV1,
) -> AgentRunOutcomeCommitRecordV1 | None:
    """在原 Session 精确读回原 nineteen 字段，不创建事务或补造字节。

    Args:
        session: 调用方已完成根前缀的同一 Session。
        key: 已验证的完整租户键。
    Returns:
        原记录或该快照未见记录；None 不是旧事务回滚证明。
    Raises:
        Exception: 闭合数据库错误或持久结果非法。
    """
    try:
        result: Result[tuple[_F0Scalar, ...]] = session.execute(
            text(_READ_SQL), {"tenant_id": UUID(key.tenant_id.value), "sink_key_sha256": key.sink_key_sha256}
        )
        rows = result.fetchmany(2)
    except DBAPIError as error:
        _raise_safe_database_error(error)
    if not rows:
        return None
    if len(rows) != 1:
        raise JobRepositoryFailureError()
    record = decode_agent_run_outcome_row(rows[0])
    if record.tenant_id != key.tenant_id or record.sink_key_sha256 != key.sink_key_sha256:
        raise JobRepositoryFailureError()
    return record
